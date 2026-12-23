"""Écrire et gommer sur une page chargée : le travail par geste ne dépend ni de la longueur du trait ni du nombre de traits,
et l'image obtenue est exactement celle d'une page redessinée en entier.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import math, os, random, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import etat_a_part  # noqa: E402,F401
sys.path.insert(0, os.environ.get("SMOKY_NOTES_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-notes")))
from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QInputDevice, QPointingDevice, QRegion, QTabletEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

app = QApplication.instance() or QApplication([])
from smoky_notes import canvas, model as m  # noqa: E402

PEN = QPointingDevice("stylet", 7, QInputDevice.DeviceType.Stylus, QPointingDevice.PointerType.Pen,
                      QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)
T = QTabletEvent.Type


class Page(canvas.PageWidget):
    """Note ce qui est demandé à repeindre, pour rejouer exactement ce que l'écran montrerait."""
    dpr = 1.25

    def __init__(self, page):
        self.zones = []
        super().__init__(m.Notebook(Path("."), "x", [page]), page, canvas.ToolState(), m.History(), None)

    def devicePixelRatioF(self):
        return self.dpr

    def update(self, *a):
        self.zones.append(QRegion(a[0]) if a else QRegion(self.rect()))


def page_chargee(n=300):
    alea, page = random.Random(4), m.Page("p", "blanc")
    for k in range(n):
        x, y = alea.uniform(30, 600), alea.uniform(30, 1050)
        pts = [(x + 3 * i, y + 8 * math.sin(i / 3 + k), alea.random()) for i in range(40)]
        page.strokes.append(m.Stroke("surligneur", "#ffe14d", 14.0, pts) if k % 9 == 0 else m.Stroke("stylo", "auto", 2.6, pts))
    page.formulas = [m.Formula(r"\frac{a}{b}+x^2", 200, 300), m.Formula("e^{i\\pi}", 420, 700)]
    return page


class Latence(unittest.TestCase):
    def feuille(self, zoom=1.37, n=300):
        w = Page(page_chargee(n))
        w.set_zoom(zoom)
        self.addCleanup(w.deleteLater)
        self.ecran = QImage(w.size(), QImage.Format_RGB32)
        self.ecran.fill(Qt.white)
        self.peindre(w)
        return w

    def peindre(self, w):
        for z in w.zones:
            z = z.intersected(QRegion(w.rect()))
            if not z.isEmpty():
                w.render(self.ecran, z.boundingRect().topLeft(), QRegion(z.boundingRect()), QWidget.RenderFlags())
        w.zones.clear()

    def geste(self, w, points):
        for i, (x, y, p) in enumerate(points):
            t = T.TabletPress if i == 0 else T.TabletRelease if i == len(points) - 1 else T.TabletMove
            pos = QPointF(x * w.zoom, y * w.zoom)
            w.tabletEvent(QTabletEvent(t, PEN, pos, pos, p, 0., 0., 0., 0., 0., Qt.NoModifier, Qt.LeftButton,
                                       Qt.LeftButton if t != T.TabletRelease else Qt.NoButton))
            self.peindre(w)
            if t == T.TabletMove and i % 25 == 0:
                self.comme_neuve(w, f"point {i}")

    def comme_neuve(self, w, quand):
        """L'écran, repeint morceau par morceau, est identique à une page repeinte en entier, tuiles refaites."""
        entier = QImage(w.size(), QImage.Format_RGB32)
        entier.fill(Qt.white)
        for (_u, c, r), img in w.tools.tuiles.owned(w._uid):
            self.assertEqual(img, w._build_tile(c, r, w._tile_side()), f"{quand}, tuile {c},{r}")
        w.render(entier, QPoint(0, 0), QRegion(w.rect()), QWidget.RenderFlags())
        w.zones.clear()
        if entier != self.ecran:
            n = sum(entier.pixel(x, y) != self.ecran.pixel(x, y) for x in range(0, w.width(), 2) for y in range(0, w.height(), 2))
            self.fail(f"{quand} : {n} pixels (sur un quart) diffèrent")

    BOUCLES = [(300 + 180 * math.cos(i / 11) + i / 3, 420 + 150 * math.sin(i / 7), .5 + .5 * math.sin(i / 5)) for i in range(260)]

    def test_image_identique(self):
        for zoom in (1.0, 1.37):
            for outil in ("stylo", "surligneur", "gomme"):
                with self.subTest(outil=outil, zoom=zoom):
                    w = self.feuille(zoom)
                    w.tools.tool = outil
                    avant = len(w.page.strokes)
                    self.geste(w, self.BOUCLES if outil != "gomme" else self.BOUCLES[:60])
                    self.comme_neuve(w, "fin")
                    self.assertNotEqual(len(w.page.strokes), avant)
                    self.assertEqual(w._boxes, [s.bbox() for s in w.page.strokes])

    def test_ecran_apres_une_selection(self):
        """Écrire alors qu'un lasso est affiché : son cadre disparaît partout."""
        w = self.feuille()
        w._selection = [3]
        w.zones.append(QRegion(w.rect()))
        self.peindre(w)
        self.geste(w, self.BOUCLES[:20])
        self.comme_neuve(w, "fin")

    def test_travail_par_point_constant(self):
        """v1.20 : tout le trait en cours redessiné à chaque point (7,6 ms par point après 1 000 points, mesuré)."""
        w = self.feuille(n=20)
        compte = []
        vrai = m.pen_width
        long_ = [(100 + abs((3 * i) % 1000 - 500), 200 + i / 2, .5) for i in range(900)]
        with mock.patch.object(m, "pen_width", lambda *a: (compte.append(1), vrai(*a))[1]):
            for i, (x, y, p) in enumerate(long_):
                pos = QPointF(x * w.zoom, y * w.zoom)
                w.tabletEvent(QTabletEvent(T.TabletPress if i == 0 else T.TabletMove, PEN, pos, pos, p, 0., 0., 0., 0., 0.,
                                           Qt.NoModifier, Qt.LeftButton, Qt.LeftButton))
                if i == 850:
                    compte.clear()
                self.peindre(w)
        self.assertLess(len(compte) / 49, 40)

    def test_gomme_et_surligneur_ne_refont_pas_les_tuiles(self):
        """v1.20 : un trait gommé = toutes les tuiles visibles refaites (≈ 190 ms mesurés, page de 500 traits)."""
        w = self.feuille()
        for outil in ("gomme", "surligneur"):
            w.tools.tool = outil
            n = len(w.page.strokes)
            with mock.patch.object(Page, "_build_tile", side_effect=AssertionError("tuile refaite en entier")):
                for i, (x, y, p) in enumerate(self.BOUCLES[:40]):
                    pos = QPointF(x * w.zoom, y * w.zoom)
                    t = T.TabletPress if i == 0 else T.TabletRelease if i == 39 else T.TabletMove
                    w.tabletEvent(QTabletEvent(t, PEN, pos, pos, p, 0., 0., 0., 0., 0., Qt.NoModifier, Qt.LeftButton,
                                               Qt.LeftButton if i < 39 else Qt.NoButton))
                    self.peindre(w)
            self.assertNotEqual(len(w.page.strokes), n)


if __name__ == "__main__":
    unittest.main()
