"""Lanceur Ounce2NX (smoky-ounce2nx, v1.09) : AppImage officielle téléchargée une fois, gardée seulement si son
SHA-256 est celui de la version épinglée et si c'est un exécutable ELF. curl est remplacé par un faux.
    python3 -m unittest discover -s tests/applis
"""
import hashlib, os, re, subprocess, tempfile, unittest
from pathlib import Path

from binaire import LANCEUR

ROOT = Path(__file__).resolve().parents[2]
_DESKTOP = ROOT / "system/usr/share/applications/ounce2nx.desktop"
DESKTOP = _DESKTOP if _DESKTOP.exists() else Path("/usr/share/applications/ounce2nx.desktop")
FAUX_ELF = b"\x7fELF" + b"\0" * 60
ETAT = subprocess.run([LANCEUR], capture_output=True, text=True).stdout
VERSION = re.search(r"^smoky-ounce2nx : (v[\d.]+)$", ETAT, re.M).group(1)
NOM = f"Ounce2NX-{VERSION}-x86_64.AppImage"


class Ounce2NX(unittest.TestCase):
    def lancer(self, donnees, sha=None, reseau=True, avant=(), curl_corps=None, env_sup=None, cwd=None,
               dossier=None):
        d = Path(tempfile.mkdtemp()); b = d / "bin"; b.mkdir()
        dossier = dossier or d / ".local/share/smoky/ounce2nx"
        for nom in avant:
            dossier.mkdir(parents=True, exist_ok=True)
            (dossier / nom).write_bytes(FAUX_ELF)
        (d / "telecharge").write_bytes(donnees)
        # curl_corps : la fin du faux curl ($out = fichier demandé par -o, {d} = dossier du test)
        corps = (curl_corps or 'cp {d}/telecharge "$out"').format(d=d)
        (b / "curl").write_text(f'''#!/bin/sh
echo "$@" >> {d}/curl.log
[ -n "{'' if reseau else 'x'}" ] && exit 6
while [ $# -gt 0 ]; do [ "$1" = "-o" ] && out="$2"; shift; done
{corps}
''')
        (b / "curl").chmod(0o755)
        (b / "notify-send").write_text(f'#!/bin/sh\necho "$@" >> {d}/notify.log\n'); (b / "notify-send").chmod(0o755)
        env = dict(PATH=f"{b}:/usr/bin:/bin", HOME=str(d),
                   SMOKY_OUNCE2NX_SHA256=sha or hashlib.sha256(donnees).hexdigest())
        env.update(env_sup or {})
        r = subprocess.run(["smoky-ounce2nx", "--version"], executable=LANCEUR, env=env, capture_output=True, text=True, timeout=30,
                           cwd=cwd)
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
        r = subprocess.run(["smoky-ounce2nx", "a", "b c"], executable=LANCEUR, env=dict(PATH="/usr/bin:/bin", HOME=str(d)),
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout.strip(), "lance a b c")

    # --- revue de sécurité (v1.13) ---

    def test_tls_et_https_imposes(self):
        r, d, dossier = self.lancer(FAUX_ELF)
        appel = (d / "curl.log").read_text()
        self.assertIn("--tlsv1.2", appel)
        self.assertNotIn("--insecure", appel)
        self.assertNotRegex(appel, r"(^| )-k( |$)")

    def test_telechargement_tronque_refuse(self):
        # curl répond 0 mais le fichier est coupé : la somme le refuse, rien n'est rendu exécutable
        complet = FAUX_ELF + b"\1" * 4096
        r, d, dossier = self.lancer(complet, curl_corps='head -c 100 {d}/telecharge > "$out"')
        self.assertEqual(r.returncode, 1)
        self.assertEqual(list(dossier.iterdir()), [])
        self.assertIn("pas la version officielle", (d / "notify.log").read_text())

    def test_telechargement_interrompu_ne_laisse_rien(self):
        # fermeture de session pendant le téléchargement : SIGTERM au lanceur, le fichier partiel disparaît
        r, d, dossier = self.lancer(FAUX_ELF, curl_corps='head -c 10 {d}/telecharge > "$out"; kill -TERM $PPID; exit 0')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(list(dossier.iterdir()), [])

    def test_ancien_reste_de_telechargement_retire(self):
        d0 = Path(tempfile.mkdtemp()) / "o2nx"; d0.mkdir(mode=0o700)
        vieux, recent = d0 / ".telechargement.vieux1", d0 / ".telechargement.recent"
        vieux.write_bytes(b"partiel"); recent.write_bytes(b"en cours")
        os.utime(vieux, (0, 0))
        r, d, dossier = self.lancer(FAUX_ELF, env_sup={"SMOKY_OUNCE2NX_DIR": str(d0)}, dossier=d0)
        self.assertTrue((d0 / NOM).exists(), r.stderr)
        self.assertFalse(vieux.exists())
        self.assertTrue(recent.exists())          # peut-être un autre lancement en train de télécharger

    def test_xdg_data_home_absolu_respecte(self):
        base = Path(tempfile.mkdtemp())
        r, d, dossier = self.lancer(FAUX_ELF, env_sup={"XDG_DATA_HOME": str(base)},
                                    dossier=base / "smoky/ounce2nx")
        self.assertTrue((base / "smoky/ounce2nx" / NOM).exists(), r.stderr)

    def test_xdg_data_home_relatif_ignore(self):
        cwd = Path(tempfile.mkdtemp())
        r, d, dossier = self.lancer(FAUX_ELF, env_sup={"XDG_DATA_HOME": "relatif"}, cwd=cwd)
        self.assertTrue((dossier / NOM).exists(), r.stderr)
        self.assertFalse((cwd / "relatif").exists())

    def test_version_et_somme_epinglees(self):
        self.assertRegex(ETAT, r"smoky-ounce2nx : v\d+(\.\d+)+\n  adresse  https://\S+\n  SHA-256  [0-9a-f]{64}\n")

    def test_transfert_coupe_repris_puis_verifie(self):
        """curl 18 (incomplet) : repris là où il en était, et la somme porte sur l'ensemble."""
        complet = FAUX_ELF + os.urandom(4096)
        coupe = ('if [ -s "$out" ]; then tail -c +101 {d}/telecharge >> "$out"; '
                 'else head -c 100 {d}/telecharge > "$out"; exit 18; fi')
        r, d, dossier = self.lancer(complet, curl_corps=coupe)
        self.assertEqual((dossier / NOM).read_bytes(), complet, r.stderr)
        premier, second = (d / "curl.log").read_text().splitlines()
        self.assertNotIn("-C -", premier)
        self.assertIn("-C -", second)

    def test_disque_plein(self):
        r, d, dossier = self.lancer(FAUX_ELF, curl_corps='exit 23')
        self.assertEqual((r.returncode, list(dossier.iterdir())), (1, []))
        self.assertIn("place libre", (d / "notify.log").read_text())

    def test_entree_du_menu(self):
        e = DESKTOP.read_text()
        self.assertTrue(re.search(r"^Name=Ounce2NX$", e, re.M))
        self.assertTrue(re.search(r"^Exec=smoky-ounce2nx$", e, re.M))
        self.assertTrue(re.search(r"^Icon=ounce2nx$", e, re.M))
        self.assertIn("Categories=Game;", e)


if __name__ == "__main__":
    unittest.main()
