"""SMOKY Moniteur fenêtre ouverte plus sobre (v1.16).

Mesuré (A/B entrelacé, faux Z13 à 400 processus, 8 s fenêtre ouverte) : ≈ 27 ms de processeur par seconde avant,
≈ 13,5 après. Causes : /proc relu par Path.glob + Path.read_text (≈ 13 ms par relevé), toutes les lignes des listes
recréées chaque seconde (modèle = nouveau tableau), les 4 courbes redessinées même identiques. Ce test garde ces gains
sans chronomètre : mêmes lignes d'un relevé à l'autre, courbes constantes non redessinées, liste cachée relue 1 fois
sur 3, mêmes chiffres qu'avant.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/moniteur
"""
import os, sys, tempfile, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_moniteur import LIB, ROOT, avancer, ecrire, faux_z13  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        faux_z13(self.d)
        for pid in range(500, 520):
            ecrire(self.d, f"/proc/{pid}/stat", f"{pid} (programme {pid}) S 1 1 1 0 -1 0 0 0 0 0 {pid} 0 0 0 20 0 1 0 0 0 {pid * 10} 0")
        ecrire(self.d, "/proc/self/stat", "pas un pid")           # ignoré, comme les autres entrées non numériques
        self._racine = os.environ.get("SMOKY_RACINE")
        os.environ["SMOKY_RACINE"] = str(self.d)
        for m in [m for m in sys.modules if m.startswith("smoky_moniteur")]:
            del sys.modules[m]
        sys.path.insert(0, LIB)
        from smoky_moniteur import core
        self.core = core
        self.lus = 0
        vrai = core._processus

        def compte():
            self.lus += 1
            return vrai()
        core._processus = compte

    def tearDown(self):
        if self._racine is None:
            os.environ.pop("SMOKY_RACINE", None)
        else:
            os.environ["SMOKY_RACINE"] = self._racine


class Releve(Base):
    def test_lecture_de_proc_inchangee(self):
        procs = self.core._processus()
        self.assertEqual(len(procs), 23)
        self.assertEqual(procs[202][:2], ("firefox", 400))
        self.assertEqual(procs[515][0], "programme 515")           # nom avec espace
        self.assertEqual(procs[101][2], 25000 * os.sysconf("SC_PAGE_SIZE"))

    def test_liste_gardee_quand_elle_nest_pas_montree(self):
        m = self.core.Moniteur()
        avancer(self.d)
        self.lus = 0
        cachee = m.releve(processus=False)                       # premier relevé : la liste est quand même calculée
        self.assertEqual(self.lus, 1)
        self.assertEqual(cachee["processus"][0]["nom"], "firefox")
        ecrire(self.d, "/proc/202/stat", "202 (firefox) S 1 1 1 0 -1 0 0 0 0 0 480 0 0 0 20 0 1 0 0 0 25000 0")
        self.assertIs(m.releve(processus=False)["processus"], cachee["processus"])
        self.assertEqual(self.lus, 1)                               # /proc pas relu
        self.assertEqual(m.releve()["processus"][0]["nom"], "firefox")
        self.assertEqual(self.lus, 2)


class Fenetre(Base):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtGui import QGuiApplication
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def ouvrir(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuick import QQuickWindow  # noqa: F401  (racine vue comme QQuickWindow : contentItem())
        from smoky_moniteur.app import HERE as APP, build_backend
        self.mon = build_backend()(3_600_000)                      # relevés déclenchés par le test seulement
        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(ROOT / "system/usr/lib/smoky-ui/qml"))
        self.engine.rootContext().setContextProperty("logoUrl", "")
        self.engine.rootContext().setContextProperty("moniteur", self.mon)
        self.engine.load(QUrl.fromLocalFile(str(APP / "main.qml")))
        self.win = self.engine.rootObjects()[0]
        self.attendre(300)
        return self.win

    def tearDown(self):
        if getattr(self, "win", None) is not None:
            self.win.close()
            del self.engine
        super().tearDown()

    def attendre(self, ms):
        from PySide6.QtCore import QDeadlineTimer, QEventLoop
        fin = QDeadlineTimer(ms)
        while not fin.hasExpired():
            self.app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)

    def items(self, nom=None):
        """Arbre visuel (les lignes d'une ListView n'ont pas de parent QObject : findChildren ne les voit pas)."""
        out, pile = [], [self.win.contentItem()]
        while pile:
            it = pile.pop()
            if nom is None or it.objectName() == nom:
                out.append(it)
            pile.extend(it.childItems())
        return out

    def lignes(self):
        import shiboken6
        noms = ("libelleLibre", "carte", "ligneSmokyd")
        return {n: sorted(shiboken6.getCppPointer(o)[0] for o in self.items(n)) for n in noms}

    def test_lignes_gardees_dun_releve_a_lautre(self):
        self.ouvrir()
        avant = self.lignes()
        self.assertEqual(len(avant["libelleLibre"]), 8)
        self.assertEqual(len(avant["carte"]), 2)
        self.assertEqual(len(avant["ligneSmokyd"]), 3)
        avancer(self.d)
        self.mon.actualiser()
        self.attendre(100)
        self.assertEqual(self.lignes(), avant)
        noms = [o.property("text") for o in self.items("libelleLibre")]
        self.assertIn("firefox", noms)                             # les textes, eux, suivent le relevé

    def test_courbes_constantes_pas_redessinees(self):
        from PySide6.QtCore import SIGNAL
        self.ouvrir()
        for _ in range(self.core.Moniteur.HISTO):                   # historique plein, valeurs constantes
            self.mon.actualiser()
        self.attendre(200)
        courbes = [o for o in self.items() if o.metaObject().className().startswith("Courbe")]
        self.assertEqual(len(courbes), 4)
        peintes = []
        for c in courbes:
            c.connect(SIGNAL("paint(QRect)"), lambda *_: peintes.append(1))
        for _ in range(3):
            self.mon.actualiser()
            self.attendre(80)
        self.assertEqual(peintes, [])
        avancer(self.d)                                            # le processeur travaille : la courbe bouge
        self.mon.actualiser()
        self.attendre(200)
        self.assertGreater(len(peintes), 0)

    def test_liste_sans_ligne_visible_relue_une_fois_sur_trois(self):
        self.ouvrir()
        self.assertTrue(self.mon.property("processusVus"))
        self.lus = 0
        for _ in range(6):
            self.mon.actualiser()
        self.assertEqual(self.lus, 6)                               # liste montrée : chaque seconde, comme avant
        self.mon.setProperty("processusVus", False)
        self.lus = 0
        for _ in range(6):
            self.mon.actualiser()
        self.assertEqual(self.lus, 2)

    def test_fenetre_basse_liste_sous_le_bord_comptee_cachee(self):
        """La page défile en fenêtre basse : la liste a toujours sa hauteur, mais sous le bord elle n'est pas montrée.
        Elle n'est relue chaque seconde qu'une fois une ligne entière à l'écran, et la page ne remonte pas toute seule."""
        self.ouvrir()
        page = self.items("page")[0]
        self.assertEqual(page.property("contentHeight"), page.height())       # hauteur d'origine : rien ne défile
        self.win.setProperty("height", 480)
        self.attendre(200)
        self.assertGreater(page.property("contentHeight"), page.height())
        liste = self.items("listeProcessus")[0]
        self.assertGreaterEqual(liste.height(), 120)
        self.assertFalse(self.mon.property("processusVus"))
        bas = page.property("contentHeight") - page.height()
        page.setProperty("contentY", bas)
        self.attendre(100)
        self.assertTrue(self.mon.property("processusVus"))
        avancer(self.d)
        self.mon.actualiser()
        self.attendre(100)
        self.assertEqual(page.property("contentY"), bas)


if __name__ == "__main__":
    unittest.main()
