"""Lanceur Ounce2NX (smoky-ounce2nx, v1.09) : AppImage officielle téléchargée une fois, gardée seulement si son
SHA-256 est celui de la version épinglée et si c'est un exécutable ELF. curl est remplacé par un faux.
    python3 -m unittest discover -s tests/applis
"""
import hashlib, os, re, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_REPO = ROOT / "system/usr/bin/smoky-ounce2nx"
SCRIPT = os.environ.get("SMOKY_OUNCE2NX_SCRIPT") or (str(_REPO) if _REPO.exists() else "/usr/bin/smoky-ounce2nx")
_DESKTOP = ROOT / "system/usr/share/applications/ounce2nx.desktop"
DESKTOP = _DESKTOP if _DESKTOP.exists() else Path("/usr/share/applications/ounce2nx.desktop")
FAUX_ELF = b"\x7fELF" + b"\0" * 60
VERSION = re.search(r'^VERSION="(v[\d.]+)"', Path(SCRIPT).read_text(), re.M).group(1)
NOM = f"Ounce2NX-{VERSION}-x86_64.AppImage"


class Ounce2NX(unittest.TestCase):
    def lancer(self, donnees, sha=None, reseau=True, avant=()):
        d = Path(tempfile.mkdtemp()); b = d / "bin"; b.mkdir()
        dossier = d / ".local/share/smoky/ounce2nx"
        for nom in avant:
            dossier.mkdir(parents=True, exist_ok=True)
            (dossier / nom).write_bytes(FAUX_ELF)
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
                   SMOKY_OUNCE2NX_SHA256=sha or hashlib.sha256(donnees).hexdigest())
        r = subprocess.run(["bash", SCRIPT, "--version"], env=env, capture_output=True, text=True, timeout=30)
        return r, d, dossier

    def test_premier_lancement_installe_l_appimage(self):
        r, d, dossier = self.lancer(FAUX_ELF)
        app = dossier / NOM
        self.assertEqual(app.read_bytes(), FAUX_ELF, r.stderr)
        self.assertEqual(app.stat().st_mode & 0o777, 0o755)
        self.assertEqual(dossier.stat().st_mode & 0o777, 0o700)
        self.assertEqual([p.name for p in dossier.iterdir()], [NOM])                    # aucun reste
        appel = (d / "curl.log").read_text()
        self.assertIn(f"https://github.com/traumzip/Ounce2NX/releases/download/{VERSION}/Ounce2NX-x86_64.AppImage", appel)
        self.assertIn("--proto =https", appel)
        self.assertIn("--proto-redir =https", appel)
        self.assertIn("--max-filesize", appel)

    def test_somme_differente_refusee(self):
        r, d, dossier = self.lancer(FAUX_ELF, sha="0" * 64)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(list(dossier.iterdir()), [])

    def test_pas_un_executable_refuse(self):
        r, d, dossier = self.lancer(b"<html>erreur</html>")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(list(dossier.iterdir()), [])

    def test_hors_ligne(self):
        r, d, dossier = self.lancer(b"", reseau=False)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(list(dossier.iterdir()), [])

    def test_ancienne_version_epinglee_retiree(self):
        r, d, dossier = self.lancer(FAUX_ELF, avant=["Ounce2NX-v0.1.5-x86_64.AppImage", "a-moi.txt"])
        self.assertEqual(sorted(p.name for p in dossier.iterdir()), sorted([NOM, "a-moi.txt"]))

    def test_deja_installe_lance_sans_telecharger(self):
        d = Path(tempfile.mkdtemp()); dossier = d / ".local/share/smoky/ounce2nx"; dossier.mkdir(parents=True)
        (dossier / NOM).write_text("#!/bin/sh\necho lance \"$@\"\n")
        (dossier / NOM).chmod(0o755)
        r = subprocess.run(["bash", SCRIPT, "a", "b c"], env=dict(PATH="/usr/bin:/bin", HOME=str(d)),
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout.strip(), "lance a b c")

    def test_version_et_somme_epinglees(self):
        s = Path(SCRIPT).read_text()
        self.assertRegex(s, r'VERSION="v\d+(\.\d+)+"')
        self.assertRegex(s, r"SMOKY_OUNCE2NX_SHA256:-[0-9a-f]{64}\}")

    def test_entree_du_menu(self):
        e = DESKTOP.read_text()
        self.assertTrue(re.search(r"^Name=Ounce2NX$", e, re.M))
        self.assertTrue(re.search(r"^Exec=smoky-ounce2nx$", e, re.M))
        self.assertTrue(re.search(r"^Icon=ounce2nx$", e, re.M))
        self.assertIn("Categories=Game;", e)


if __name__ == "__main__":
    unittest.main()
