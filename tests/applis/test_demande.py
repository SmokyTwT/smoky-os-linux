"""Applis à la demande (smoky-appli, v1.19) : documents Office, vidéos et musique, PDF à remplir s'ouvrent ; l'appli
officielle de Flathub est installée au premier besoin, après une question. flatpak et kdialog sont remplacés.
    python3 -m unittest discover -s tests/applis
"""
import configparser, os, re, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_REPO = ROOT / "system/usr/bin/smoky-appli"
SCRIPT = Path(os.environ.get("SMOKY_APPLI_SCRIPT") or (_REPO if _REPO.exists() else "/usr/bin/smoky-appli"))
SYSTEME = ROOT / "system" if _REPO.exists() else Path("/")
FICHES = {"bureautique": "smoky-bureautique", "lecteur": "smoky-lecteur", "pdf": "smoky-pdf"}

FLATPAK = '''#!/bin/bash
echo "$@" >> "$JOURNAL"
case "$1" in
  remotes) [ -z "$SANS_FLATHUB" ] && echo flathub ;;
  install) [ -n "$ECHEC" ] && { echo "error: Unable to load summary from remote flathub" >&2; exit 1; }
           mkdir -p "$SMOKY_FLATPAK_DIRS/app/${@: -1}/current" ;;
esac
exit 0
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
                           ("kdialog", '#!/bin/sh\necho "kdialog $*" >> "$JOURNAL"\nexit ${REPONSE:-0}\n')):
            (b / nom).write_text(corps)
            (b / nom).chmod(0o755)
        self.journal = self.d / "journal"

    def lancer(self, *args, installees=(), **env):
        for a in installees:
            (self.d / "flatpak/app" / a / "current").mkdir(parents=True, exist_ok=True)
        self.journal.unlink(missing_ok=True)
        r = subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, timeout=30, env={
            "PATH": f"{self.d / 'bin'}:/usr/bin:/bin", "HOME": str(self.d), "XDG_RUNTIME_DIR": str(self.d),
            "JOURNAL": str(self.journal), "SMOKY_FLATPAK_DIRS": str(self.d / "flatpak"), **env})
        return r.returncode, self.journal.read_text().splitlines() if self.journal.exists() else []

    def test_deja_installee_ouvre_sans_rien_demander(self):
        code, j = self.lancer("bureautique", "/home/x/Mon rapport.docx", installees=["org.libreoffice.LibreOffice"])
        self.assertEqual((code, j), (0, ["run --file-forwarding org.libreoffice.LibreOffice @@ /home/x/Mon rapport.docx @@"]))

    def test_une_autre_suite_deja_choisie_est_respectee(self):
        _, j = self.lancer("bureautique", "/a.docx", installees=["org.onlyoffice.desktopeditors"])
        self.assertEqual(j, ["run --file-forwarding org.onlyoffice.desktopeditors @@ /a.docx @@"])

    def test_premier_besoin_demande_installe_puis_ouvre(self):
        for cle, appli in (("bureautique", "org.libreoffice.LibreOffice"), ("lecteur", "org.kde.haruna"),
                           ("pdf", "org.kde.okular")):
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

    def test_flathub_absent_ajoute(self):
        _, j = self.lancer("pdf", SANS_FLATHUB="1")
        self.assertIn("remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo", j)
        self.assertEqual(j[-1], "run org.kde.okular")                   # ouverte depuis le menu, sans document

    def test_deux_ouvertures_une_seule_installation(self):
        verrou = subprocess.Popen(["flock", str(self.d / "smoky-appli-pdf.lock"), "sleep", "20"])
        self.addCleanup(verrou.wait)
        self.addCleanup(verrou.kill)
        import time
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

    def test_archives_ark(self):
        for t in ("application/zip", "application/vnd.rar", "application/x-7z-compressed", "application/x-compressed-tar"):
            self.assertTrue(self.defaut[t].startswith("org.kde.ark.desktop"), t)


if __name__ == "__main__":
    unittest.main()
