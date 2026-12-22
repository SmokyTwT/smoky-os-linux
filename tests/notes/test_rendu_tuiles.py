"""Rendu par tuiles de SMOKY NOTES (v1.15) comparé au canevas v1.14 figé (anciens/canvas_v1_14.py, une image de
toute la page) : même image sur une page A4 (papier, surligneur sous l'encre, formules, sélection au lasso, aperçu
d'un déplacement : pixel pour pixel à l'échelle 1, à 8/255 près à 125 %), aucun trait manquant aux jointures des tuiles, repeint partiel identique au repeint complet,
à l'échelle 1 et à 125 % (celle du Z13), et chemin du tracé pas plus lent qu'avant.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import importlib.util, math, os, statistics, subprocess, sys, time, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_NOTES_LIB", str(ROOT / "system/usr/lib/smoky-notes"))
sys.path.insert(0, LIB)

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QFontDatabase, QImage, QInputDevice, QPainter, QPointingDevice, QRegion, QTabletEvent
from PySide6.QtWidgets import QApplication, QScrollArea

app = QApplication.instance() or QApplication([])
_fonts = Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky"))
if not _fonts.is_dir():
    _fonts = ROOT / "system/usr/share/fonts/smoky"
for _f in sorted(_fonts.glob("*.ttf")):
    QFontDatabase.addApplicationFont(str(_f))

from smoky_notes import canvas as neuf
from smoky_notes import model as m


def _ancien():
    nom = "smoky_notes.canvas_v1_14"
    spec = importlib.util.spec_from_file_location(nom, Path(__file__).parent / "anciens/canvas_v1_14.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[nom] = mod
    spec.loader.exec_module(mod)
    return mod


ancien = _ancien()
ZOOM = 1.3
PEN = QPointingDevice("stylet", 7, QInputDevice.DeviceType.Stylus, QPointingDevice.PointerType.Pen,
                      QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)


def page_de_test(fond="lignes"):
    """Surligneurs, traits à pression variable et formules, dont beaucoup à cheval sur les jointures des tuiles
    (512 px réels : 394 unités page à l'échelle 1, 315 à 125 %, au zoom 1,3)."""
    p = m.Page("t", fond)
    for y in (300, 315, 394, 630, 788):
        p.strokes.append(m.Stroke("surligneur", "#ffe14d", 14.0, [(60 + 8 * i, y + 3 * math.sin(i / 5), .5)
                                                                  for i in range(90)]))
    for k in range(40):
        y0 = 40 + k * 26
        p.strokes.append(m.Stroke("stylo", "auto" if k % 3 else "#6ea8ff", 2.6,
                                  [(30 + 9 * i, y0 + 12 * math.sin(i / 4 + k), .2 + .7 * abs(math.sin(i / 9)))
                                   for i in range(82)]))
    for x in (315, 394, 630, 788):                                  # verticales pile sur les jointures
        p.strokes.append(m.Stroke("stylo", "#ff6a45", 4.2, [(x, 20 + 11 * i, .8) for i in range(100)]))
    p.strokes.append(m.Stroke("stylo", "auto", 2.6, [(394, 394, .6)]))  # un point seul, au coin de 4 tuiles
    for x, y in ((300, 300), (360, 760), (100, 1000)):
        p.formulas.append(m.Formula(r"\int_0^1 x^2\,dx = \frac{1}{3}", x, y, 30))
    return p


def rendre(mod, page, prepare=None):
    tools = mod.ToolState()
    w = mod.PageWidget(m.Notebook(Path("/tmp"), "rendu"), page, tools, m.History(), None)
    w.set_zoom(ZOOM)
    if prepare:
        prepare(w)
    return w, w.grab().toImage().convertToFormat(QImage.Format_ARGB32)


def ecarts(a, b):
    """(pixels qui diffèrent de plus de 2 sur un canal, plus grand écart)."""
    if a.size() != b.size():
        return (a.width() * a.height(), 255)
    if bytes(a.constBits()) == bytes(b.constBits()):
        return (0, 0)
    da, db = bytes(a.constBits()), bytes(b.constBits())
    ligne = a.bytesPerLine()
    n, pire = 0, 0
    for y in range(a.height()):                   # seules les lignes qui diffèrent sont parcourues pixel à pixel
        la, lb = da[y * ligne:(y + 1) * ligne], db[y * ligne:(y + 1) * ligne]
        if la == lb:
            continue
        for i in range(0, len(la), 4):
            e = max(abs(la[i + k] - lb[i + k]) for k in range(4))
            n += e > 2
            pire = max(pire, e)
    return (n, pire)


def identique(test, a, b):
    """À l'échelle 1 : pixel pour pixel. À 125 % : l'anticrénelage du texte des formules peut varier d'un ou deux
    centièmes de teinte selon la tuile (mesuré : 68 pixels, écart 4/255, invisible) ; un trait manquant ou décalé
    donnerait un écart de plus de 100."""
    n, pire = ecarts(a, b)
    if float(os.environ.get("QT_SCALE_FACTOR", "1")) == 1.0:
        test.assertEqual((n, pire), (0, 0))
    else:
        test.assertLessEqual(pire, 8, f"{n} pixels différents")


def selection(w):
    w.tools.tool = "lasso"
    w._selection = [2, 7, 8, 9, 46]
    w._sel_formulas = [1]


def deplacement(w):
    selection(w)
    w._drag_from = (400.0, 400.0)
    w._drag = (37.0, 52.0)
    w.invalidate()


class Rendu(unittest.TestCase):
    def test_echelle(self):
        dpr = float(os.environ.get("QT_SCALE_FACTOR", "1"))
        w, _ = rendre(neuf, page_de_test())
        self.assertAlmostEqual(w.devicePixelRatioF(), dpr, places=3)

    def test_meme_image_que_la_v1_14(self):
        for fond in ("lignes", "quadrillage", "points", "blanc"):
            for nom, prep in (("page", None), ("lasso", selection), ("déplacement", deplacement)):
                with self.subTest(fond=fond, cas=nom):
                    _, a = rendre(ancien, page_de_test(fond), prep)
                    w, b = rendre(neuf, page_de_test(fond), prep)
                    identique(self, a, b)
                    # les tuiles ont bien servi : plusieurs, chacune de 512 px réels
                    self.assertGreater(len(w.tools.tuiles.tiles), 4)

    def test_jointures_encre_presente(self):
        # sur chaque jointure verticale de tuile, la verticale rouge qui la recouvre est bien dessinée des deux côtés
        w, img = rendre(neuf, page_de_test("blanc"))
        dpr = w.devicePixelRatioF()
        t = neuf.PageWidget.TUILE
        for x in (315, 394, 630, 788):
            px = x * ZOOM * dpr
            if abs(px / t - round(px / t)) > 0.02:
                continue                                            # pas une jointure à cette échelle
            for dx in (-1, 0):
                c = img.pixelColor(int(round(px)) + dx, int(600 * ZOOM * dpr))
                self.assertGreater(c.red(), 180, (x, dx, c.name()))
                self.assertLess(c.green(), 160, (x, dx, c.name()))

    def test_repeint_partiel_identique(self):
        # pendant l'écriture, seule une petite zone est repeinte (papier limité à la zone, tuiles touchées) : le
        # résultat, morceau par morceau, est la même image qu'un repeint complet
        for fond in ("lignes", "quadrillage", "points"):
            with self.subTest(fond=fond):
                w, complet = rendre(neuf, page_de_test(fond))
                dpr = w.devicePixelRatioF()
                img = QImage(complet.size(), QImage.Format_ARGB32)
                img.setDevicePixelRatio(dpr)
                img.fill(Qt.black)
                p = QPainter(img)
                for y in range(0, w.height(), 173):
                    for x in range(0, w.width(), 211):
                        zone = QRect(x, y, 211, 173)
                        w.render(p, QPoint(x, y), QRegion(zone))
                p.end()
                identique(self, img.convertToFormat(QImage.Format_ARGB32), complet)

    def test_cache_borne(self):
        c = neuf.TileCache(limit=3)
        for k in range(5):
            c.put((1, k, 0), QImage(4, 4, QImage.Format_ARGB32))
        self.assertEqual([k[1] for k in c.tiles], [2, 3, 4])        # les plus anciennes oubliées
        c.get((1, 2, 0))
        c.put((2, 0, 0), QImage(4, 4, QImage.Format_ARGB32))
        self.assertEqual(list(c.tiles), [(1, 4, 0), (1, 2, 0), (2, 0, 0)])   # une tuile revue reste
        c.drop(1)
        self.assertEqual(list(c.tiles), [(2, 0, 0)])

    def test_trace_pas_plus_lent_que_la_v1_14(self):
        def mesurer(mod):
            page = page_de_test("points")
            sa = QScrollArea()
            sa.resize(1100, 900)
            w = mod.PageWidget(m.Notebook(Path("/tmp"), "mesure"), page, mod.ToolState(), m.History(), None)
            w.set_zoom(ZOOM)
            sa.setWidget(w)
            sa.show()
            for _ in range(3):
                app.processEvents()
            durees = []
            for k in range(4):
                y = (200 + 30 * k) * ZOOM
                ev = QTabletEvent(QTabletEvent.Type.TabletPress, PEN, QPointF(100, y), QPointF(100, y), .6,
                                  0, 0, 0, 0, 0, Qt.NoModifier, Qt.LeftButton, Qt.LeftButton)
                QApplication.sendEvent(w, ev)
                app.processEvents()
                for i in range(1, 80):
                    pos = QPointF(100 + 6 * i, y + 8 * math.sin(i / 4))
                    t0 = time.perf_counter()
                    QApplication.sendEvent(w, QTabletEvent(QTabletEvent.Type.TabletMove, PEN, pos, pos, .6, 0, 0, 0,
                                                           0, 0, Qt.NoModifier, Qt.LeftButton, Qt.LeftButton))
                    app.processEvents()
                    durees.append(time.perf_counter() - t0)
                QApplication.sendEvent(w, QTabletEvent(QTabletEvent.Type.TabletRelease, PEN, pos, pos, 0, 0, 0, 0,
                                                       0, 0, Qt.NoModifier, Qt.LeftButton, Qt.NoButton))
                app.processEvents()
            sa.close()
            return statistics.median(durees)

        avant, apres = mesurer(ancien), mesurer(neuf)
        print(f"\n  tracé sur une page A4 à points, temps médian par événement : v1.14 {avant * 1000:.2f} ms · "
              f"tuiles {apres * 1000:.2f} ms", file=sys.stderr)
        self.assertLessEqual(apres, avant * 1.5 + 0.001)

    @unittest.skipIf(os.environ.get("QT_SCALE_FACTOR"), "déjà dans le second passage")
    def test_a_125_pour_cent(self):
        # le Z13 affiche à 125 % : même comparaison avec des pixels réels non entiers par unité
        env = dict(os.environ, QT_SCALE_FACTOR="1.25", QT_QPA_PLATFORM="offscreen")
        r = subprocess.run([sys.executable, "-m", "unittest", "-q", "test_rendu_tuiles.Rendu"], cwd=Path(__file__).parent,
                           env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])


if __name__ == "__main__":
    unittest.main()
