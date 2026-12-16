"""Lanceur Epic (smoky-epic) : télécharge l'AppImage officielle une fois, refuse un faux fichier, la lance.
curl est remplacé par un faux.
    python3 -m unittest discover -s tests/applis
"""
import os, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_REPO = ROOT / "system/usr/bin/smoky-epic"
SCRIPT = os.environ.get("SMOKY_EPIC_SCRIPT") or (str(_REPO) if _REPO.exists() else "/usr/bin/smoky-epic")


class Epic(unittest.TestCase):
    def lancer(self, contenu_telecharge, reseau=True):
        d = Path(tempfile.mkdtemp()); b = d / "bin"; b.mkdir()
        (b / "curl").write_text(f'''#!/bin/sh
echo "$@" >> {d}/curl.log
[ -n "{'' if reseau else 'x'}" ] && exit 6
while [ $# -gt 0 ]; do [ "$1" = "-o" ] && out="$2"; shift; done
printf '%s' "$CONTENU" > "$out"
''')
        (b / "curl").chmod(0o755)
        (b / "notify-send").write_text("#!/bin/sh\nexit 0\n"); (b / "notify-send").chmod(0o755)
        env = dict(PATH=f"{b}:/usr/bin:/bin", HOME=str(d), SMOKY_EPIC_DIR=str(d / "Applications"),
                   CONTENU=contenu_telecharge)
        r = subprocess.run(["bash", SCRIPT, "--test"], env=env, capture_output=True, text=True, timeout=30)
        return r, d

    def test_premier_lancement_telecharge_puis_lance(self):
        # « AppImage » factice : un vrai ELF n'est pas nécessaire au test, seulement son en-tête
        faux = "\x7fELF"
        r, d = self.lancer(faux + "\n")
        app = d / "Applications/EpicGamesLauncher-x86_64.AppImage"
        self.assertTrue(app.exists())
        self.assertTrue(os.access(app, os.X_OK))
        self.assertIn("EpicGamesLauncher-x86_64.AppImage", (d / "curl.log").read_text())
        self.assertIn("launcher-public-service-prod06.ol.epicgames.com", (d / "curl.log").read_text())

    def test_page_html_refusee(self):
        r, d = self.lancer("<html>erreur</html>")
        self.assertEqual(r.returncode, 1)
        self.assertFalse((d / "Applications/EpicGamesLauncher-x86_64.AppImage").exists())

    def test_hors_ligne(self):
        r, d = self.lancer("", reseau=False)
        self.assertEqual(r.returncode, 1)
        self.assertFalse(any((d / "Applications").glob("*")))

    def test_deja_installee_pas_de_telechargement(self):
        d = Path(tempfile.mkdtemp()); (d / "Applications").mkdir()
        app = d / "Applications/EpicGamesLauncher-x86_64.AppImage"
        app.write_text("#!/bin/sh\necho lance \"$@\" dmabuf=$WEBKIT_DISABLE_DMABUF_RENDERER\n"); app.chmod(0o755)
        r = subprocess.run(["bash", SCRIPT, "x"], env=dict(PATH="/usr/bin:/bin", HOME=str(d), SMOKY_EPIC_DIR=str(d / "Applications")),
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout.strip(), "lance x dmabuf=1")      # contournement de la fenêtre noire


if __name__ == "__main__":
    unittest.main()
