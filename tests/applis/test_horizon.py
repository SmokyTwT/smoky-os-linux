"""Lanceur Horizon (smoky-horizon, v1.03) : archive officielle téléchargée une fois, installée seulement si son
SHA-256 est celui de la version épinglée, et seulement le binaire du lanceur. curl est remplacé par un faux.
    python3 -m unittest discover -s tests/applis
"""
import hashlib, io, os, re, subprocess, tarfile, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_REPO = ROOT / "system/usr/bin/smoky-horizon"
SCRIPT = os.environ.get("SMOKY_HORIZON_SCRIPT") or (str(_REPO) if _REPO.exists() else "/usr/bin/smoky-horizon")
_DESKTOP = ROOT / "system/usr/share/applications/horizon-launcher.desktop"
DESKTOP = _DESKTOP if _DESKTOP.exists() else Path("/usr/share/applications/horizon-launcher.desktop")
FAUX_ELF = b"\x7fELF" + b"\0" * 60


def archive(membres):
    """membres : liste de (nom, contenu bytes) ou (nom, ('lien', cible))."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for nom, contenu in membres:
            info = tarfile.TarInfo(nom)
            if isinstance(contenu, tuple):
                info.type, info.linkname = tarfile.SYMTYPE, contenu[1]
                t.addfile(info)
            else:
                info.size, info.mode = len(contenu), 0o755
                t.addfile(info, io.BytesIO(contenu))
    return buf.getvalue()


class Horizon(unittest.TestCase):
    def lancer(self, donnees, sha=None, reseau=True, args=("--version",)):
        d = Path(tempfile.mkdtemp()); b = d / "bin"; b.mkdir()
        (d / "telecharge").write_bytes(donnees)
        (b / "curl").write_text(f'''#!/bin/sh
echo "$@" >> {d}/curl.log
[ -n "{'' if reseau else 'x'}" ] && exit 6
while [ $# -gt 0 ]; do [ "$1" = "-o" ] && out="$2"; shift; done
cp {d}/telecharge "$out"
''')
        (b / "curl").chmod(0o755)
        (b / "notify-send").write_text("#!/bin/sh\nexit 0\n"); (b / "notify-send").chmod(0o755)
        env = dict(PATH=f"{b}:/usr/bin:/bin", HOME=str(d),
                   SMOKY_HORIZON_SHA256=sha or hashlib.sha256(donnees).hexdigest())
        r = subprocess.run(["bash", SCRIPT, *args], env=env, capture_output=True, text=True, timeout=30)
        return r, d, d / ".local/share/smoky/horizon"

    def test_premier_lancement_installe_le_binaire(self):
        r, d, dossier = self.lancer(archive([("horizon-launcher", FAUX_ELF)]))
        binaire = dossier / "horizon-launcher"
        self.assertEqual(binaire.read_bytes(), FAUX_ELF, r.stderr)
        self.assertEqual(binaire.stat().st_mode & 0o777, 0o755)
        self.assertEqual(dossier.stat().st_mode & 0o777, 0o700)
        self.assertEqual([p.name for p in dossier.iterdir()], ["horizon-launcher"])     # aucun reste
        appel = (d / "curl.log").read_text()
        self.assertIn("https://github.com/horizon-rust/horizon/releases/download/launcher-v", appel)
        self.assertIn("--proto =https", appel)
        self.assertIn("--proto-redir =https", appel)

    def test_somme_differente_refusee(self):
        r, d, dossier = self.lancer(archive([("horizon-launcher", FAUX_ELF)]), sha="0" * 64)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(list(dossier.iterdir()), [])

    def test_lien_symbolique_refuse(self):
        r, d, dossier = self.lancer(archive([("horizon-launcher", ("lien", "/bin/sh"))]))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(list(dossier.iterdir()), [])

    def test_pas_un_executable_refuse(self):
        r, d, dossier = self.lancer(archive([("horizon-launcher", b"<html>erreur</html>")]))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(list(dossier.iterdir()), [])

    def test_seul_le_lanceur_est_extrait(self):
        r, d, dossier = self.lancer(archive([("../../../../evil", b"x"), ("horizon-launcher", FAUX_ELF),
                                             ("autre", b"y")]))
        self.assertTrue((dossier / "horizon-launcher").exists(), r.stderr)
        self.assertFalse((d / ".local/evil").exists())
        self.assertFalse(any(p.name in ("evil", "autre") for p in d.rglob("*")))

    def test_hors_ligne(self):
        r, d, dossier = self.lancer(b"", reseau=False)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(list(dossier.iterdir()), [])

    def test_deja_installe_lance_sans_telecharger(self):
        d = Path(tempfile.mkdtemp()); dossier = d / ".local/share/smoky/horizon"; dossier.mkdir(parents=True)
        (dossier / "horizon-launcher").write_text("#!/bin/sh\necho lance \"$@\"\n")
        (dossier / "horizon-launcher").chmod(0o755)
        r = subprocess.run(["bash", SCRIPT, "a", "b c"], env=dict(PATH="/usr/bin:/bin", HOME=str(d)),
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout.strip(), "lance a b c")

    def test_version_et_somme_epinglees(self):
        s = Path(SCRIPT).read_text()
        self.assertRegex(s, r'VERSION="launcher-v\d+\.\d+\.\d+"')
        self.assertRegex(s, r"SMOKY_HORIZON_SHA256:-[0-9a-f]{64}\}")

    def test_entree_du_menu(self):
        e = DESKTOP.read_text()
        self.assertIn("Exec=smoky-horizon", e)
        self.assertIn("Icon=horizon", e)
        self.assertIn("Categories=Game;", e)
        # même nom que l'entrée que le lanceur écrit lui-même : jamais deux « Horizon » dans le menu
        self.assertEqual(DESKTOP.name, "horizon-launcher.desktop")
        self.assertTrue(re.search(r"^Name=Horizon$", e, re.M))


if __name__ == "__main__":
    unittest.main()
