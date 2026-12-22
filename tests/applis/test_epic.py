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
    def lancer(self, contenu_telecharge, reseau=True, curl_corps=None):
        d = Path(tempfile.mkdtemp()); b = d / "bin"; b.mkdir()
        # curl_corps : la fin du faux curl ($out = fichier demandé par -o, {d} = dossier du test)
        corps = (curl_corps or 'printf \'%s\' "$CONTENU" > "$out"').format(d=d)
        (b / "curl").write_text(f'''#!/bin/sh
echo "$@" >> {d}/curl.log
[ -n "{'' if reseau else 'x'}" ] && exit 6
while [ $# -gt 0 ]; do [ "$1" = "-o" ] && out="$2"; shift; done
echo "$out" > {d}/sortie.log
# fichier de sortie déjà créé (mktemp) et ses droits, avant que curl écrive
if [ -e "$out" ]; then stat -c %a "$out" >> {d}/sortie.log; else echo absent >> {d}/sortie.log; fi
{corps}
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

    # --- revue de sécurité (v1.13) ---

    def test_https_seulement_redirections_comprises(self):
        # pas de SHA-256 publié par Epic : HTTPS de bout en bout est la seule garantie d'origine
        r, d = self.lancer("\x7fELF\n")
        appel = (d / "curl.log").read_text()
        for option in ("--proto =https", "--proto-redir =https", "--tlsv1.2", "--max-filesize"):
            self.assertIn(option, appel)
        self.assertNotIn("--insecure", appel)

    def test_fichier_temporaire_unique_et_prive(self):
        # nom imprévisible créé par mktemp (0600) dans le même dossier : renommage atomique, jamais deux
        # lancements dans le même fichier partiel
        r, d = self.lancer("\x7fELF\n")
        sortie, droits = (d / "sortie.log").read_text().split()
        self.assertEqual(Path(sortie).parent, d / "Applications")
        self.assertNotEqual(Path(sortie).name, "EpicGamesLauncher-x86_64.AppImage.partiel")
        self.assertEqual(droits, "600")
        self.assertEqual([p.name for p in (d / "Applications").iterdir()], ["EpicGamesLauncher-x86_64.AppImage"])

    def test_telechargement_interrompu_ne_laisse_rien(self):
        r, d = self.lancer("\x7fELF\n", curl_corps='printf "\\177EL" > "$out"; kill -TERM $PPID; exit 0')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(list((d / "Applications").iterdir()), [])

    def test_deja_installee_pas_de_telechargement(self):
        d = Path(tempfile.mkdtemp()); (d / "Applications").mkdir()
        app = d / "Applications/EpicGamesLauncher-x86_64.AppImage"
        app.write_text("#!/bin/sh\necho lance \"$@\" dmabuf=$WEBKIT_DISABLE_DMABUF_RENDERER\n"); app.chmod(0o755)
        r = subprocess.run(["bash", SCRIPT, "x"], env=dict(PATH="/usr/bin:/bin", HOME=str(d), SMOKY_EPIC_DIR=str(d / "Applications")),
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout.strip(), "lance x dmabuf=1")      # contournement de la fenêtre noire


if __name__ == "__main__":
    unittest.main()
