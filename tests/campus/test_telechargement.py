"""SMOKY CAMPUS v1.12 : « Tout télécharger » un cours pour le hors ligne (2 fichiers à la fois au plus, reprise,
progression « 3 / 12 », annulation, erreur par fichier sans tout arrêter, espace disque vérifié avant), et la
fenêtre pendant un téléchargement (détecteur smoky_ui.capture). Faux Moodle local, aucune requête réseau réelle.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/campus
"""
import os, re, stat, subprocess, sys, tempfile, time, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LIB = os.environ.get("SMOKY_CAMPUS_LIB", str(ROOT / "system/usr/lib/smoky-campus"))
PLANNER = os.environ.get("SMOKY_PLANNER_LIB", str(ROOT / "system/usr/lib/smoky-planner"))
sys.path[:0] = [str(HERE), LIB, PLANNER]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import fake_moodle  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication.instance() or QGuiApplication([])

sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))
from smoky_ui.capture import DEFAUTS  # noqa: E402

_FONTS = ROOT / "system/usr/share/fonts/smoky"
FONTS = {"SMOKY_FONTS_DIR": str(_FONTS)} if _FONTS.is_dir() else {}
MINI = int(re.search(r"minimumWidth:\s*(\d+)", (Path(LIB) / "smoky_campus/main.qml").read_text()).group(1))
FICHIERS = ["chapitre1.pdf", "td1.pdf", "td2.pdf", "annexe.pdf"]      # cours 7 du faux Moodle


def faux_trousseau(d: Path) -> Path:
    vault, fake = d / "vault", d / "secret-tool"
    fake.write_text(f'#!/bin/sh\ncase "$1" in store) cat > {vault};; lookup) [ -f {vault} ] && cat {vault};; '
                    f'clear) rm -f {vault};; esac\n')
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    return fake


def attendre(cond, timeout=20):
    """Traite les évènements Qt en rendant la main aux fils de téléchargement : time.sleep libère le verrou
    global de Python, QTest.qWait non (chaque requête du faux Moodle prenait alors ≈ 0,3 s)."""
    t = time.time()
    app.processEvents()
    while not cond() and time.time() - t < timeout:
        time.sleep(0.01)
        app.processEvents()
    app.processEvents()


class ToutTelecharger(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.url = fake_moodle.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.docs = d / "docs"
        os.environ.update(SMOKY_CAMPUS_DIR=str(d / "data"), SMOKY_CAMPUS_FILES=str(self.docs),
                          SMOKY_PLANNER_DIR=str(d / "planner"), SMOKY_SECRET_TOOL=str(faux_trousseau(d)),
                          SMOKY_CAMPUS_NO_OPEN="1", SMOKY_CAMPUS_NO_SYNC="1", SMOKY_PLANNER_LIB=PLANNER)
        self.srv.lenteur, self.srv.telecharges[:], self.srv.max_en_cours = {}, [], 0
        from smoky_campus import app as a, store
        self.a, self.store = a, store
        b = a.Backend()
        b.login(self.url, "etudiant", "secret")
        attendre(lambda: b.page == "main" and not b.busy)
        attendre(lambda: not b.busy)
        b.openCourse(7)
        self.b = b
        self.vus = []
        b.changed.connect(lambda: self.vus.append(b.dlText))

    def tearDown(self):
        self.srv.lenteur = {}
        self.tmp.cleanup()

    def dossier(self):
        return self.docs / "Automatique L1"

    def lancer(self):
        self.b.downloadCourse()
        attendre(lambda: not self.b.dlActive)
        self.assertFalse(self.b.dlActive)

    def test_tout_le_cours_hors_ligne_malgre_une_erreur(self):
        b = self.b
        self.assertEqual((b.offlineTotal, b.offlineLocal), (4, 0))
        self.srv.lenteur = {f: 0.3 for f in FICHIERS}
        self.lancer()
        self.assertEqual(sorted(p.name for p in self.dossier().iterdir()), ["chapitre1.pdf", "td1.pdf", "td2.pdf"])
        self.assertEqual((self.dossier() / "td2.pdf").read_bytes(), fake_moodle.PDF)
        # le fichier hors de la Moodle est refusé AVANT toute connexion (jeton jamais envoyé ailleurs)…
        self.assertNotIn("annexe.pdf", self.srv.telecharges)
        # … sans arrêter les autres, et le message le dit
        self.assertEqual(b.message, "3 / 4 fichiers téléchargés, 1 en erreur (annexe.pdf : fichier hors de la Moodle : refusé)")
        self.assertEqual((b.offlineTotal, b.offlineLocal), (4, 3))
        self.assertEqual(self.srv.max_en_cours, 2)                          # 2 en parallèle, jamais plus
        self.assertIn("1 / 4", self.vus)
        self.assertIn("4 / 4", self.vus)
        for p in self.docs.rglob("*"):                                       # jamais de jeton dans un nom de fichier
            self.assertNotIn(fake_moodle.TOKEN, p.name)
        self.assertNotIn(fake_moodle.TOKEN, b.message)
        self.assertFalse(list(self.docs.rglob("*.part*")))
        b.locaux                                                              # « hors ligne ✓ » sur chaque fichier
        self.assertTrue(all(f["path"] in b.locaux for s in b.sections for i in s["items"] for f in i["files"]
                            if f["name"] != "annexe.pdf"))

    def test_reprise_des_fichiers_deja_la(self):
        self.dossier().mkdir(parents=True)
        (self.dossier() / "td1.pdf").write_bytes(fake_moodle.PDF)          # complet : gardé
        (self.dossier() / "td2.pdf").write_bytes(b"%PDF interrompu")            # taille fausse : retéléchargé
        self.assertEqual(self.b.offlineLocal, 1)
        self.lancer()
        self.assertEqual(sorted(self.srv.telecharges), ["chapitre1.pdf", "td2.pdf"])
        self.assertEqual((self.dossier() / "td2.pdf").read_bytes(), fake_moodle.PDF)
        self.assertTrue(self.b.message.startswith("2 / 3 fichiers téléchargés, 1 en erreur"), self.b.message)

    def test_annulation(self):
        self.srv.lenteur = {"td1.pdf": 1.5, "td2.pdf": 1.5}
        self.b.downloadCourse()
        attendre(lambda: "chapitre1.pdf" in self.srv.telecharges and self.b.dlText.startswith("1 /"))
        self.b.cancelDownload()
        attendre(lambda: not self.b.dlActive)
        self.assertTrue(self.b.message.startswith("Téléchargement annulé : "), self.b.message)
        self.assertFalse(list(self.docs.rglob("*.part*")))
        self.assertFalse((self.dossier() / "td1.pdf").exists())
        self.assertFalse((self.dossier() / "td2.pdf").exists())

    def test_espace_disque_verifie_avant(self):
        orig = self.store.espace_libre
        self.store.espace_libre = lambda p: 100 * 1024 * 1024               # 100 Mo libres < marge de 200 Mo
        try:
            self.b.downloadCourse()
        finally:
            self.store.espace_libre = orig
        self.assertFalse(self.b.dlActive)
        self.assertTrue(self.b.message.startswith("Espace disque insuffisant"), self.b.message)
        self.assertEqual(self.srv.telecharges, [])

    def test_deja_complet_et_hors_ligne(self):
        self.lancer()
        n = len(self.srv.telecharges)
        for f in ("annexe.pdf",):                                             # le seul qui manque : hors Moodle
            (self.dossier() / f).write_bytes(b"x" * 10)
        self.b.downloadCourse()
        self.assertEqual(self.b.message, "Tout ce cours est déjà disponible hors ligne")
        self.assertEqual(len(self.srv.telecharges), n)
        (self.dossier() / "td1.pdf").unlink()
        self.b.token = None                                                   # connexion expirée / hors ligne
        self.b.downloadCourse()
        self.assertEqual(self.b.message, "Hors ligne : reconnecte-toi pour télécharger ce cours")
        self.assertFalse(self.b.dlActive)

    def test_un_seul_a_la_fois_et_deconnexion(self):
        self.srv.lenteur = {"chapitre1.pdf": 1.0, "td1.pdf": 1.0}
        self.b.downloadCourse()
        self.b.downloadCourse()
        self.assertEqual(self.b.message, "Un téléchargement de cours est déjà en cours")
        f = self.b.sections[1]["items"][0]["files"][0]                     # td1.pdf, déjà dans la file
        self.b.openFile(f["url"], f["name"])
        self.assertEqual(self.b.message, "Ce fichier arrive avec le téléchargement du cours en cours")
        self.assertFalse(self.b.busy)
        self.b.logout()                                                       # annule aussi le téléchargement
        attendre(lambda: not self.b.dlActive)
        self.assertFalse(list(self.docs.rglob("*.part*")))


class FenetrePendantTelechargement(unittest.TestCase):
    """Fenêtre de Campus capturée pendant « Tout télécharger » (puce « Annuler · 2 / 4 ») : zéro défaut."""

    @classmethod
    def setUpClass(cls):
        cls.srv, cls.url = fake_moodle.start()
        cls.srv.lenteur = {"td1.pdf": 8, "td2.pdf": 8}                      # encore en cours à la capture

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def ouvrir(self, largeur, police):
        d = Path(tempfile.mkdtemp())
        data = d / "data"
        env_sync = dict(os.environ, SMOKY_CAMPUS_DIR=str(data))
        # copie hors ligne obtenue du faux Moodle (dans un processus à part : pas d'état partagé)
        subprocess.run([sys.executable, "-c", "import sys; sys.path[:0]=[sys.argv[1]]; "
                        "from smoky_campus import moodle, store; "
                        "store.sync(moodle.Moodle(sys.argv[2], sys.argv[3]), store.Cache())",
                        LIB, self.url, fake_moodle.TOKEN], env=env_sync, check=True, timeout=30)
        (d / "vault").write_text(fake_moodle.TOKEN)
        shot = d / "c.png"
        if os.environ.get("SMOKY_CAMPUS_CAPTURE_TELECHARGEMENT") and largeur == 1180 and police == "maquette":
            shot = Path(os.environ["SMOKY_CAMPUS_CAPTURE_TELECHARGEMENT"])
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SMOKY_MULTI_INSTANCE="1", PYTHONPATH=LIB, HOME=str(d),
                   XDG_CONFIG_HOME=str(d / "cfg"), SMOKY_CAMPUS_SCREENSHOT=str(shot), SMOKY_CAMPUS_WIDTH=str(largeur),
                   SMOKY_POLICE=police, SMOKY_CAMPUS_NO_SYNC="1", SMOKY_SECRET_TOOL=str(faux_trousseau(d)),
                   SMOKY_CAMPUS_FILES=str(d / "docs"), SMOKY_CAMPUS_DIR=str(data), SMOKY_PLANNER_DIR=str(d / "pl"),
                   SMOKY_CAMPUS_TOUT_TELECHARGER="1", SMOKY_CAMPUS_SHOT_DELAY="1500", **FONTS)
        r = subprocess.run([sys.executable, "-m", "smoky_campus.app"], env=env, capture_output=True, text=True, timeout=90)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        self.assertNotIn(fake_moodle.TOKEN, r.stderr + r.stdout)              # rien dans les journaux
        for p in (d / "docs").rglob("*"):
            self.assertNotIn(fake_moodle.TOKEN, p.name)
        return [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]

    def test_sans_defaut_pendant_le_telechargement(self):
        for largeur, police in ((MINI, "maquette"), (770, "classique"), (1180, "maquette")):
            with self.subTest(largeur=largeur, police=police):
                self.assertEqual(self.ouvrir(largeur, police), [])


if __name__ == "__main__":
    unittest.main()
