"""Lanceur Epic (smoky-epic) : télécharge l'AppImage officielle une fois, refuse un faux fichier, la lance.
curl est remplacé par un faux.
    python3 -m unittest discover -s tests/applis
"""
import os, subprocess, tempfile, time, unittest
from pathlib import Path

from binaire import LANCEUR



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
        r = subprocess.run(["smoky-epic", "--test"], executable=LANCEUR, env=env, capture_output=True, text=True, timeout=30)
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
        r = self.installee('echo lance "$@" dmabuf=$WEBKIT_DISABLE_DMABUF_RENDERER')
        self.assertEqual(r.stdout.strip(), "lance x dmabuf=1")      # contournement de la fenêtre noire
        r = self.installee('echo "[$WEBKIT_DISABLE_DMABUF_RENDERER]"', SMOKY_EPIC_DMABUF="1")
        self.assertEqual(r.stdout.strip(), "[]")

    def installee(self, corps, jeu="exit 0", **env):
        """Epic déjà là : un faux lanceur, et un faux smoky-jeu."""
        d = Path(tempfile.mkdtemp()); (d / "Applications").mkdir()
        app = d / "Applications/EpicGamesLauncher-x86_64.AppImage"
        app.write_text(f"#!/bin/sh\n{corps}\n"); app.chmod(0o755)
        (d / "jeu").write_text(f"#!/bin/sh\n{jeu}\n"); (d / "jeu").chmod(0o755)
        return subprocess.run(["smoky-epic", "x"], executable=LANCEUR, capture_output=True, text=True, timeout=30,
                              env=dict(PATH="/usr/bin:/bin", HOME=str(d), SMOKY_JEU=str(d / "jeu")) | env)

    def test_prereglage_de_jeu_donne_a_epic(self):
        r = self.installee('echo "$A|$B|$C"', jeu='[ "$1" = epic ] && printf "A=1\\nB=x = y\\n9Z=1\\nC=coupe"')
        self.assertEqual(r.stdout, "1|x = y|\n")                    # ligne inachevée : jamais une valeur coupée
        self.assertEqual(self.installee("echo ok", jeu="exit 3").stdout, "ok\n")
        self.assertEqual(self.installee("echo ok", SMOKY_JEU="/nulle-part").stdout, "ok\n")

    def test_dossier_de_jeux_qui_ne_repond_plus(self):
        t = time.monotonic()
        self.assertEqual(self.installee("echo ok", jeu="exec sleep 25").stdout, "ok\n")
        self.assertLess(time.monotonic() - t, 15)

    def test_appimage_abimee_jamais_lue_par_un_shell(self):
        r, d = self.lancer("\x7fELF\ntouch \"$HOME/execute\"\n")
        self.assertEqual(r.returncode, 126)
        self.assertFalse((d / "execute").exists())

    def test_code_de_sortie_et_secours_sans_fuse(self):
        self.assertEqual(self.installee("exit 7").returncode, 7)
        self.assertEqual(self.installee("kill -9 $$").returncode, 137)
        r = self.installee('[ -n "$APPIMAGE_EXTRACT_AND_RUN" ] && { echo extrait "$@"; exit 0; }; exit 127')
        self.assertEqual((r.returncode, r.stdout), (0, "extrait x\n"))


if __name__ == "__main__":
    unittest.main()
