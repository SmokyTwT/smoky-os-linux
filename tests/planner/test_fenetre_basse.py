"""SMOKY PLANNER en fenêtre basse (560 px, ou clavier tactile ouvert) : la colonne de droite défile et ne bouge que si on
la fait défiler. Vraie fenêtre, vrais clics et vraies touches ; l'actualisation est celle de chaque minute.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/planner
"""
import os, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_reglages as reglages  # noqa: E402  (données, faux rappels et heure simulée)
from test_reglages import LIB, erg  # noqa: E402


class FenetreBasse(reglages.Base):
    def setUp(self):
        super().setUp()
        for i in range(8):
            self.p.add_homework(f"Devoir numéro {i}", "TD Allemand", "2026-12-17")
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from smoky_ui import capture
        self.capture = capture
        self.moteur = QQmlApplicationEngine()
        self.moteur.addImportPath(next(str(q) for q in (erg.ROOT / "system/usr/lib/smoky-ui/qml", Path("/usr/lib/smoky-ui/qml"))
                                       if (q / "Smoky/qmldir").is_file()))
        self.moteur.rootContext().setContextProperty("planner", self.b)
        self.moteur.rootContext().setContextProperty("logoUrl", "")
        self.moteur.load(QUrl.fromLocalFile(str(Path(LIB) / "smoky_planner/main.qml")))
        self.fen = capture.fenetre(self.moteur.rootObjects()[0])
        self.fen.requestActivate()
        self.attendre()
        self.volet = self.un("panneauDroite")
        self.liste = next(i for i in capture._tous(self.volet) if i.inherits("QQuickListView"))
        self.champ = next(i for i in capture._tous(self.volet) if i.inherits("QQuickTextField"))

    def tearDown(self):
        self.fen.close()
        del self.moteur
        super().tearDown()

    def attendre(self, ms=200):
        from PySide6.QtTest import QTest
        QTest.qWait(ms)

    def un(self, nom):
        return next(i for i in self.capture._tous(self.fen.contentItem()) if i.objectName() == nom)

    def hauteur(self, h):
        self.fen.resize(1180, h)
        self.attendre()

    def dans_le_volet(self, it):
        from PySide6.QtCore import QPointF
        y = it.mapToItem(self.volet, QPointF(0, 0)).y()
        return y >= 0 and y + it.height() <= self.volet.height() + 0.5

    def lignes(self):
        """Lignes affichées de la liste (l'objet C++ change si elles sont recréées)."""
        import shiboken6
        return sorted(shiboken6.getCppPointer(i)[0] for i in self.capture._tous(self.liste) if i.objectName() == "modifierDevoir")

    def test_la_hauteur_d_origine_ne_defile_pas(self):
        self.assertEqual(self.volet.property("contentHeight"), self.volet.height())
        self.assertTrue(self.un("coursDevoir").isVisible())
        self.hauteur(560)
        self.assertGreater(self.volet.property("contentHeight"), self.volet.height())
        self.assertGreaterEqual(self.liste.height(), 118)
        self.assertTrue(self.un("coursDevoir").isVisible())                # le choix du cours ne se cache plus

    def test_le_champ_reste_a_l_ecran_quand_la_fenetre_retrecit(self):
        """Le clavier tactile s'ouvre après le toucher du champ, et rétrécit la fenêtre."""
        self.champ.forceActiveFocus()
        for h in (560, 420):
            with self.subTest(hauteur=h):
                self.hauteur(h)
                self.assertTrue(self.champ.hasActiveFocus())
                self.assertTrue(self.dans_le_volet(self.champ))

    def test_la_position_ne_saute_pas(self):
        from PySide6.QtTest import QTest
        self.hauteur(480)
        self.champ.forceActiveFocus()
        self.attendre(50)
        bas = self.volet.property("contentHeight") - self.volet.height()
        for y in (bas, bas - 30):                                          # une position choisie au doigt
            self.volet.setProperty("contentY", y)
            for t in "Lire":
                QTest.keyClick(self.fen, t)
            self.b.changed.emit()                                          # actualisation de chaque minute
            self.attendre(100)
            self.assertEqual(self.volet.property("contentY"), y)
        self.assertEqual(self.champ.property("text").lower(), "lirelire")

    def test_la_liste_des_devoirs_garde_sa_position_et_ses_lignes(self):
        self.liste.setProperty("contentY", 124.0)
        self.attendre(100)
        avant = self.lignes()
        self.b.changed.emit()
        self.attendre(100)
        self.assertEqual(self.liste.property("contentY"), 124.0)
        self.assertEqual(self.lignes(), avant)                             # rien n'a changé : rien n'est recréé
        self.b.toggleHomework(self.p.homework[-1].id)                       # un devoir coché : relue, au même endroit
        self.attendre(100)
        self.assertEqual(self.liste.property("contentY"), 124.0)
        for h in list(self.p.homework)[2:]:                                # liste devenue courte : pas de vide au-dessus
            self.b.deleteHomework(h.id)
        self.attendre(100)
        self.assertEqual(self.liste.property("contentY"), 0.0)
        self.assertEqual(self.liste.property("count"), 2)


if __name__ == "__main__":
    unittest.main()
