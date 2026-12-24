"""Applis à la demande (smoky-appli, v1.18) : documents Office, vidéos et musique, PDF à remplir s'ouvrent ; l'appli
officielle de Flathub est installée au premier besoin, après une question. v1.20 : scanner, caméra, calculatrice, écran et
voix, dictaphone ; taille du jour, refus hors ligne ou sur connexion limitée, annulation, retrait. flatpak, busctl et kdialog
sont remplacés.
    python3 -m unittest discover -s tests/applis
"""
import configparser, os, re, shutil, subprocess, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_REPO = ROOT / "system/usr/bin/smoky-appli"
SCRIPT = Path(os.environ.get("SMOKY_APPLI_SCRIPT") or (_REPO if _REPO.exists() else "/usr/bin/smoky-appli"))
SYSTEME = ROOT / "system" if _REPO.exists() else Path("/")
FICHES = {"bureautique": "smoky-bureautique", "lecteur": "smoky-lecteur", "pdf": "smoky-pdf"}
# Usages sans document (v1.20) : la fiche porte l'identifiant de l'appli proposée
OUTILS = {"numeriser": "org.kde.skanpage", "camera": "org.kde.kamoso", "calculatrice": "org.kde.kcalc",
          "enregistrer": "com.obsproject.Studio", "dictaphone": "org.kde.krecorder",
          "motsdepasse": "org.keepassxc.KeePassXC"}

# remote-info : mise en page de flatpak 1.16 (print_aligned), tailles de g_format_size avec leur espace insécable
FLATPAK = '''#!/bin/bash
if [ "$1" = remote-info ]; then
  [ -n "$MUET" ] && exit 1
  case "$4" in
    runtime/*) printf '           ID: org.kde.Platform\\nDownload Size: 387.6\\302\\240MB\\n' ;;
    *) printf '\\nAppli - test\\n\\n            ID: %s\\n Download Size: 110.1\\302\\240MB\\nInstalled Size: 152.4\\302\\240MB\\n       Runtime: org.kde.Platform/x86_64/6.11\\n' "$4" ;;
  esac; exit 0
fi
echo "$@" >> "$JOURNAL"
case "$1" in
  remotes) [ -z "$SANS_FLATHUB" ] && echo flathub ;;
  install) [ -n "$LENT" ] && { sleep "$LENT" & trap "kill $!; exit 143" TERM; wait; }
           [ -n "$ECHEC" ] && { echo "error: Unable to load summary from remote flathub" >&2; exit 1; }
           mkdir -p "$SMOKY_FLATPAK_DIRS/app/${@: -1}/current" ;;
  uninstall) rm -rf "$SMOKY_FLATPAK_DIRS/app/${@: -1}" ;;
esac
exit 0
'''
# La fenêtre « Téléchargement en cours » reste ouverte (ANNULER : fermée par le compte ; SANS_ECRAN : impossible à afficher)
KDIALOG = '''#!/bin/bash
case " $* " in *" --msgbox "*)
  [ -n "$SANS_ECRAN" ] && exit 134
  [ -n "$ANNULER" ] && { sleep .5; exit 0; }
  echo $$ > "$HOME/fenetre"; exec sleep 30 ;;
esac
echo "kdialog $*" | tr '\\n' ' ' >> "$JOURNAL"; echo >> "$JOURNAL"
exit ${REPONSE:-0}
'''


def ini(chemin):
    c = configparser.RawConfigParser(strict=True)
    c.optionxform = str
    c.read(chemin, encoding="utf-8")
    return c


class Lanceur(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        b = self.d / "bin"
        b.mkdir()
        for nom, corps in (("flatpak", FLATPAK), ("notify-send", '#!/bin/sh\necho "notif $*" >> "$JOURNAL"\n'),
                           ("kdialog", KDIALOG),
                           ("busctl", '#!/bin/sh\nprintf "u %s\\nu %s\\n" ${RESEAU:-4 4}\n')):
            (b / nom).write_text(corps)
            (b / nom).chmod(0o755)
        self.journal = self.d / "journal"

    def lancer(self, *args, installees=(), attendre=True, sortie=False, **env):
        for a in installees:
            (self.d / "flatpak/app" / a / "current").mkdir(parents=True, exist_ok=True)
        self.journal.unlink(missing_ok=True)
        env = {"PATH": f"{self.d / 'bin'}:/usr/bin:/bin", "HOME": str(self.d), "XDG_RUNTIME_DIR": str(self.d),
               "JOURNAL": str(self.journal), "SMOKY_FLATPAK_DIRS": str(self.d / "flatpak"), **env}
        if not attendre:
            return subprocess.Popen(["bash", str(SCRIPT), *args], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        r = subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, timeout=30, env=env)
        return r.stdout if sortie else r.returncode, self.journal.read_text().splitlines() if self.journal.exists() else []

    def test_deja_installee_ouvre_sans_rien_demander(self):
        code, j = self.lancer("bureautique", "/home/x/Mon rapport.docx", installees=["org.libreoffice.LibreOffice"])
        self.assertEqual((code, j), (0, ["run --file-forwarding org.libreoffice.LibreOffice @@ /home/x/Mon rapport.docx @@"]))

    def test_une_autre_suite_deja_choisie_est_respectee(self):
        _, j = self.lancer("bureautique", "/a.docx", installees=["org.onlyoffice.desktopeditors"])
        self.assertEqual(j, ["run --file-forwarding org.onlyoffice.desktopeditors @@ /a.docx @@"])

    def test_premier_besoin_demande_installe_puis_ouvre(self):
        for cle, appli in (("bureautique", "org.libreoffice.LibreOffice"), ("lecteur", "org.kde.haruna"),
                           ("pdf", "org.kde.okular"), *OUTILS.items()):
            shutil.rmtree(self.d / "flatpak", ignore_errors=True)
            code, j = self.lancer(cle, "/a b")
            self.assertEqual(code, 0)
            self.assertTrue(j[0].startswith("kdialog"), j)
            self.assertIn(f"install --system -y --noninteractive flathub {appli}", j)
            self.assertEqual(j[-1], f"run --file-forwarding {appli} @@ /a b @@")

    def test_refus_n_installe_rien(self):
        code, j = self.lancer("pdf", "/a.pdf", REPONSE="1")
        self.assertEqual(code, 0)
        self.assertTrue(j[0].startswith("kdialog"))
        self.assertFalse([l for l in j if l.startswith(("install", "remote", "run", "notif"))], j)

    def test_sans_reseau_le_dit(self):
        code, j = self.lancer("lecteur", "/a.mp4", ECHEC="1")
        self.assertEqual(code, 1)
        self.assertIn("notif", j[-1])
        self.assertIn("Internet", j[-1])
        self.assertFalse([l for l in j if l.startswith("run")])

    def test_taille_du_jour_et_base_commune(self):
        _, j = self.lancer("numeriser", REPONSE="1")
        self.assertIn("À télécharger : 110,1 Mo, plus 387,6 Mo pour la base commune", j[0])
        (self.d / "flatpak/runtime/org.kde.Platform/x86_64/6.11/active").mkdir(parents=True)
        _, j = self.lancer("numeriser", REPONSE="1")
        self.assertIn("À télécharger : 110,1 Mo.", j[0])                 # base déjà là : pas comptée
        _, j = self.lancer("numeriser", REPONSE="1", MUET="1")
        self.assertIn("environ 110 Mo ; la première fois", j[0])          # Flathub muet : taille relevée d'avance

    def test_hors_ligne_ou_connexion_limitee_rien_n_est_telecharge(self):
        """Connectivity et Metered de NetworkManager : aucune, page de connexion, limitée ; oui, sans doute."""
        for reseau, dit in (("1 0", "Internet"), ("3 2", "Internet"), ("2 4", "page web"), ("4 1", "forfait"), ("4 3", "forfait")):
            code, j = self.lancer("camera", RESEAU=reseau)
            self.assertEqual((code, len(j)), (1, 1), (reseau, j))
            self.assertTrue(j[0].startswith("notif") and dit in j[0], (reseau, j))
        # déjà installée : le réseau ne compte pas
        self.assertEqual(self.lancer("camera", RESEAU="1 0", installees=["org.kde.kamoso"]), (0, ["run org.kde.kamoso"]))

    def test_annuler_arrete_le_telechargement(self):
        t = time.monotonic()
        code, j = self.lancer("enregistrer", ANNULER="1", LENT="20")
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual(code, 0)
        self.assertIn("annulé", j[-1])
        self.assertFalse([l for l in j if l.startswith("run")], j)
        self.assertFalse((self.d / "flatpak/app/com.obsproject.Studio").exists())

    def test_fenetre_impossible_n_annule_pas(self):
        code, j = self.lancer("calculatrice", SANS_ECRAN="1", LENT="1")
        self.assertEqual((code, j[-1]), (0, "run org.kde.kcalc"))

    def test_rien_ne_reste_en_fond(self):
        """Fenêtre fermée à la fin ; script tué (fin de session) : le téléchargement s'arrête avec lui."""
        self.lancer("dictaphone")
        self.assertFalse(Path("/proc", (self.d / "fenetre").read_text().strip()).exists())
        p = self.lancer("pdf", LENT="41.7", attendre=False)
        fin = time.monotonic() + 10
        while time.monotonic() < fin and "install --system" not in (self.journal.read_text() if self.journal.exists() else ""):
            time.sleep(.1)
        p.terminate()
        self.assertEqual(p.wait(10), 143)
        time.sleep(.5)
        self.assertFalse((self.d / "flatpak/app/org.kde.okular").exists())
        self.assertFalse(Path("/proc", (self.d / "fenetre").read_text().strip()).exists())

    def test_retirer(self):
        code, j = self.lancer("retirer", "calculatrice", installees=["org.kde.kcalc"], REPONSE="1")
        self.assertEqual((code, len(j)), (0, 1))                          # « Garder »
        code, j = self.lancer("retirer", "calculatrice")
        self.assertEqual(j[1], "uninstall --user -y --noninteractive org.kde.kcalc")
        self.assertIn("retiré", j[2])
        code, j = self.lancer("retirer", "calculatrice")
        self.assertIn("n'est pas installé", j[0])
        # une appli choisie par le compte n'est jamais retirée
        _, j = self.lancer("retirer", "camera", installees=["org.gnome.Snapshot"])
        self.assertFalse([l for l in j if l.startswith("uninstall")], j)
        self.assertEqual(self.lancer("retirer", "autre"), (2, []))

    def test_liste_ne_change_rien(self):
        r, j = self.lancer("liste", installees=["org.gnome.SimpleScan"], sortie=True)
        self.assertEqual(j, [])
        self.assertEqual(len(r.splitlines()), len(FICHES) + len(OUTILS))
        self.assertRegex(r, r"(?m)^numeriser .*installée : org.gnome.SimpleScan$")
        self.assertRegex(r, r"(?m)^camera .*à la demande : org.kde.kamoso$")

    def test_flathub_absent_ajoute(self):
        _, j = self.lancer("pdf", SANS_FLATHUB="1")
        self.assertIn("remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo", j)
        self.assertEqual(j[-1], "run org.kde.okular")                   # ouverte depuis le menu, sans document

    def test_deux_ouvertures_une_seule_installation(self):
        verrou = subprocess.Popen(["flock", "--no-fork", str(self.d / "smoky-appli-pdf.lock"), "sleep", "20"])
        self.addCleanup(verrou.wait)
        self.addCleanup(verrou.kill)
        time.sleep(.5)
        code, j = self.lancer("pdf", "/a.pdf")
        self.assertEqual(code, 0)
        self.assertEqual(len(j), 1)
        self.assertIn("déjà en cours", j[0])

    def test_nom_de_fichier_jamais_pris_pour_une_option(self):
        """Un document « @@ » ou « --command=sh » vient peut-être d'un téléchargement."""
        for mauvais in ("--command=sh", "@@", "@@u"):
            code, j = self.lancer("pdf", mauvais, installees=["org.kde.okular"])
            self.assertEqual(j, [f"run --file-forwarding org.kde.okular @@ {self.d.cwd()}/{mauvais} @@"])

    def test_cle_inconnue(self):
        self.assertEqual(self.lancer("autre"), (2, []))


class Associations(unittest.TestCase):
    ESSAIS = {"smoky-bureautique": ("docx", "doc", "odt", "rtf", "xlsx", "xls", "ods", "pptx", "ppt", "odp"),
              "smoky-lecteur": ("mp4", "mkv", "webm", "avi", "mov", "mp3", "flac", "ogg", "m4a", "wav", "opus")}

    def setUp(self):
        self.defaut = ini(SYSTEME / "etc/xdg/mimeapps.list")["Default Applications"]

    def fiche(self, nom):
        return ini(SYSTEME / f"usr/share/applications/{nom}.desktop")["Desktop Entry"]

    def test_chaque_type_courant_a_son_appli(self):
        """Avant : un .docx s'ouvrait comme une archive zip, une vidéo dans rien."""
        from PySide6.QtCore import QMimeDatabase
        base = QMimeDatabase()
        for appli, extensions in self.ESSAIS.items():
            for e in extensions:
                t = base.mimeTypeForFile(f"x.{e}", QMimeDatabase.MatchExtension)
                noms = [t.name(), *t.aliases()]
                self.assertTrue(any(self.defaut.get(n, "").startswith(appli + ".desktop") for n in noms), (e, noms))

    def test_fiches_et_associations_d_accord(self):
        for appli in ("smoky-bureautique", "smoky-lecteur"):
            declares = {t for t in self.fiche(appli)["MimeType"].split(";") if t}
            self.assertEqual(declares, {t for t, a in self.defaut.items() if a.startswith(appli)})

    def test_la_visionneuse_reste_l_appli_des_pdf(self):
        self.assertTrue(self.defaut["application/pdf"].startswith("smoky-visionneuse.desktop"))
        self.assertIn("application/pdf", self.fiche("smoky-pdf")["MimeType"])      # proposée par « Ouvrir avec »
        self.assertNotIn("NoDisplay", self.fiche("smoky-pdf"))

    def test_fiches(self):
        for cle, nom in FICHES.items():
            f = self.fiche(nom)
            self.assertEqual(f["Exec"], f"smoky-appli {cle} %F")
            self.assertTrue(f["Name"] and f["Comment"] and f["Icon"])
            self.assertRegex(SCRIPT.read_text(), rf"(?m)^  {cle}\)")

    def test_outils_fiche_au_nom_de_l_appli(self):
        """Une fois l'appli installée, sa fiche (dossiers Flatpak, lus en premier) remplace celle de SMOKY OS : une icône."""
        script = SCRIPT.read_text()
        for cle, appli in OUTILS.items():
            f = self.fiche(appli)
            self.assertEqual(f["Exec"], f"smoky-appli {cle}")
            self.assertTrue(f["Name"] and f["Comment"] and f["Icon"] and f["Categories"])
            self.assertNotIn("MimeType", f)
            self.assertRegex(script, rf"(?s)\n  {cle}\)((?!;;).)*?applis=\({re.escape(appli)}[ )]")

    def test_archives_ark(self):
        for t in ("application/zip", "application/vnd.rar", "application/x-7z-compressed", "application/x-compressed-tar"):
            self.assertTrue(self.defaut[t].startswith("org.kde.ark.desktop"), t)


if __name__ == "__main__":
    unittest.main()
