"""Paume (SMOKY NOTES) : de vrais contacts (QTest.touchEvent, distribués par Qt depuis la fenêtre comme sur la tablette)
pendant que le stylet écrit (QTabletEvent). Mesuré avant correction : la page défilait de 220 px sous la pointe, un
second contact zoomait à 300 %, et la main qui se levait coupait le trait (32 points gardés sur 40).
Ce que ces tests ne disent pas : ce que l'écran du Z13 envoie vraiment quand la main se pose.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import os, sys, tempfile, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import etat_a_part  # noqa: E402,F401
sys.path.insert(0, os.environ.get("SMOKY_NOTES_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-notes")))

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QInputDevice, QPointingDevice, QTabletEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
from smoky_notes import model as m
from smoky_notes.main import NotesWindow

ECRAN = QTest.createTouchDevice()
STYLET = QPointingDevice("stylet paume", 17, QInputDevice.DeviceType.Stylus, QPointingDevice.PointerType.Pen,
                         QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)


class Paume(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.avant = os.environ.get("SMOKY_NOTES_DIR")
        os.environ["SMOKY_NOTES_DIR"] = cls.tmp.name
        m.Notebook.create("Autre cahier")
        nb = m.Notebook.create("Cours")
        nb.add_page(); nb.add_page(); nb.save()
        os.utime(nb.path / "notebook.json", (2e9, 2e9))         # le plus récent : ouvert
        cls.win = NotesWindow()
        cls.win.resize(1536, 960)
        cls.win.show()
        QTest.qWait(100)

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        os.environ.pop("SMOKY_NOTES_DIR") if cls.avant is None else os.environ.update(SMOKY_NOTES_DIR=cls.avant)
        cls.tmp.cleanup()

    def setUp(self):
        self.barre = self.win.scroll.verticalScrollBar()
        self.barre.setValue(300)
        self.win.finger_btn.setChecked(False)
        self.w = self.win.pages[0]
        for w in self.win.pages:
            w.page.strokes.clear()
            w.invalidate()
        self.win.tools.stylet_jusqua = 0.0                      # le stylet est loin
        self.zoom = self.win.zoom

    # -- gestes
    def stylet(self, genre, x, y=400, pression=.5):
        """(x, y) dans la fenêtre."""
        pos = QPointF(self.w.mapFrom(self.win, QPoint(int(x), int(y))))
        t = QTabletEvent.Type
        QApplication.sendEvent(self.w, QTabletEvent(
            {"pose": t.TabletPress, "bouge": t.TabletMove, "leve": t.TabletRelease}[genre], STYLET, pos,
            QPointF(self.w.mapToGlobal(pos.toPoint())), pression, 0, 0, 0, 0, 0, Qt.NoModifier, Qt.LeftButton,
            Qt.NoButton if genre == "leve" else Qt.LeftButton))

    def main(self, *contacts):
        h = self.win.windowHandle()
        s = QTest.touchEvent(h, ECRAN)
        for genre, n, x, y in contacts:
            getattr(s, {"pose": "press", "bouge": "move", "leve": "release"}[genre])(n, QPoint(int(x), int(y)), h)
        s.commit()

    def glisser(self, x=800, y=700, dy=-190, n=12):
        self.main(("pose", 0, x, y))
        QTest.qWait(10)
        for i in range(1, n + 1):
            self.main(("bouge", 0, x, y + dy * i / n))
            QTest.qWait(8)
        self.main(("leve", 0, x, y + dy))
        QTest.qWait(60)

    def immobile(self):
        QTest.qWait(150)                                        # un défilement lancé aurait continué sur son élan
        self.assertEqual((self.barre.value(), self.win.zoom), (300, self.zoom))

    def traits(self):
        return [len(w.page.strokes) for w in self.win.pages]

    # -- tests
    def test_doigt_seul_defile_toujours(self):
        self.glisser()
        self.assertGreater(self.barre.value(), 400)
        self.assertEqual(self.traits(), [0, 0, 0])

    def test_paume_posee_pendant_le_trait(self):
        for doigt in (False, True):
            with self.subTest(dessiner_au_doigt=doigt):
                self.setUp()
                self.win.finger_btn.setChecked(doigt)
                self.stylet("pose", 500)
                for i in range(1, 8):
                    self.stylet("bouge", 500 + 5 * i)
                self.main(("pose", 0, 700, 700))
                for i in range(8, 32):
                    self.stylet("bouge", 500 + 5 * i)
                    self.main(("bouge", 0, 700 - 3 * i, 700 - 5 * i))
                    QTest.qWait(3)
                self.main(("leve", 0, 604, 540))                # la main se lève avant la pointe
                for i in range(32, 39):
                    self.stylet("bouge", 500 + 5 * i)
                self.stylet("leve", 695)
                self.immobile()
                self.assertEqual(self.traits(), [1, 0, 0])
                p = self.w.page.strokes[0].points
                self.assertGreaterEqual(len(p), 39)             # aucun morceau perdu
                self.assertAlmostEqual((p[-1][0] - p[0][0]) * self.zoom, 195, delta=2)

    def test_paume_posee_avant_la_pointe(self):
        for doigt in (False, True):
            with self.subTest(dessiner_au_doigt=doigt):
                self.setUp()
                self.win.finger_btn.setChecked(doigt)
                self.main(("pose", 0, 700, 700))
                self.main(("bouge", 0, 702, 701))
                self.stylet("bouge", 500, pression=0)           # la pointe approche, puis se pose
                self.stylet("pose", 500)
                for i in range(1, 20):
                    self.stylet("bouge", 500 + 5 * i)
                    self.main(("bouge", 0, 700 - 3 * i, 700 - 5 * i))
                    QTest.qWait(3)
                self.stylet("leve", 595)
                self.main(("leve", 0, 640, 600))
                self.immobile()
                self.assertEqual(self.traits(), [1, 0, 0])

    def test_paume_qui_reste_apres_le_stylet(self):
        self.stylet("pose", 500)
        self.main(("pose", 0, 700, 700))
        self.stylet("bouge", 540)
        self.stylet("leve", 560)
        self.win.tools.stylet_jusqua = 0.0                      # le stylet est reparti depuis longtemps
        for i in range(1, 12):
            self.main(("bouge", 0, 700, 700 - 12 * i))
            QTest.qWait(3)
        self.main(("leve", 0, 700, 560))
        self.immobile()
        self.glisser()                                          # la main levée, le doigt fait de nouveau défiler
        self.assertNotEqual(self.barre.value(), 300)

    def test_deux_contacts_ne_zooment_pas(self):
        self.stylet("pose", 500)
        self.main(("pose", 0, 700, 700), ("pose", 1, 760, 760))
        for i in range(1, 15):
            self.stylet("bouge", 500 + 5 * i)
            self.main(("bouge", 0, 700 - 5 * i, 700), ("bouge", 1, 760 + 5 * i, 760 + 2 * i))
            QTest.qWait(3)
        self.main(("leve", 0, 630, 700), ("leve", 1, 830, 790))
        self.stylet("leve", 580)
        self.immobile()
        self.assertEqual(self.traits(), [1, 0, 0])

    def test_pincement_a_deux_doigts_zoome_toujours(self):
        self.main(("pose", 0, 700, 600), ("pose", 1, 760, 660))
        for i in range(1, 15):
            self.main(("bouge", 0, 700 - 5 * i, 600), ("bouge", 1, 760 + 5 * i, 660 + 2 * i))
            QTest.qWait(3)
        self.main(("leve", 0, 630, 600), ("leve", 1, 830, 690))
        self.assertGreater(self.win.zoom, self.zoom)
        self.win.fit_width = True
        self.win._fit()

    def test_paume_sur_le_volet_pendant_un_trait(self):
        # main gauche : la paume est sur la liste des cahiers ; elle n'en ouvre pas un autre au milieu d'un mot
        liste = self.win.list
        it = next(liste.item(i) for i in range(liste.count()) if liste.item(i).toolTip() == "Autre cahier")
        c = liste.viewport().mapTo(self.win, liste.visualItemRect(it).center())
        self.stylet("pose", 400)
        self.main(("pose", 0, c.x(), c.y()))
        self.stylet("bouge", 420)
        self.main(("leve", 0, c.x(), c.y()))
        self.stylet("leve", 440)
        QTest.qWait(30)
        self.assertEqual(self.win.nb.name, "Cours")
        self.assertEqual(self.traits(), [1, 0, 0])

    def test_stylet_en_survol_les_boutons_repondent_a_l_autre_main(self):
        self.stylet("bouge", 500, pression=0)
        c = self.win.tool_buttons["gomme"].mapTo(self.win, QPoint(22, 22))
        self.main(("pose", 0, c.x(), c.y()))
        self.main(("leve", 0, c.x(), c.y()))
        self.assertEqual(self.win.tools.tool, "gomme")
        self.win.set_tool("stylo")
        self.glisser()                                          # mais la page, elle, ne bouge pas
        self.immobile()

    def test_dessiner_au_doigt_ne_fait_pas_defiler(self):
        # avant : le doigt dessinait ET faisait défiler la page sous le trait
        self.win.finger_btn.setChecked(True)
        self.glisser()
        self.immobile()
        self.assertEqual(self.traits(), [1, 0, 0])

    def test_geste_de_la_main_oublie_quand_le_stylet_arrive(self):
        # « Dessiner au doigt », paume posée sur la page suivante : ni trait, ni effacement
        w1 = self.win.pages[1]
        w1.page.strokes.append(m.Stroke("stylo", "auto", 2.6, [(100 + i, 100, .5) for i in range(30)]))
        self.win.finger_btn.setChecked(True)
        for outil in ("stylo", "gomme"):
            self.win.set_tool(outil)
            w1._press(QPointF(110 * w1.zoom, 100 * w1.zoom), .5)
            w1._geste_stylet = False
            self.win.tools.stylet_jusqua = 0.0
            self.stylet("bouge", 500, pression=0)
            self.assertIsNone(w1._live_tool)
            self.assertEqual(self.traits(), [0, 1, 0], outil)
        self.win.set_tool("stylo")


if __name__ == "__main__":
    unittest.main()
