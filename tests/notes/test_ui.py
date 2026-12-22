"""Test de SMOKY NOTES sans écran : on écrit au stylet (pression), à la souris, on gomme,
on déplace au lasso, on annule, on exporte en PDF, et on capture la fenêtre.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import os, sys, tempfile, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
LIB = os.environ.get("SMOKY_NOTES_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-notes"))
sys.path.insert(0, LIB)

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QInputDevice, QPointingDevice, QTabletEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

_tmp = tempfile.TemporaryDirectory()
os.environ["SMOKY_NOTES_DIR"] = _tmp.name
from smoky_notes import model as m
from smoky_notes.main import NotesWindow, build_style, export_pdf, theme_tokens

app = QApplication.instance() or QApplication([])
# polices SMOKY comme sur le système (Inter + Unbounded)
from PySide6.QtGui import QFontDatabase
_fonts = Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky"))
if not _fonts.is_dir():
    _fonts = Path(__file__).resolve().parents[2] / "system/usr/share/fonts/smoky"
for _f in sorted(_fonts.glob("*.ttf")):
    QFontDatabase.addApplicationFont(str(_f))
app.setStyleSheet(build_style(theme_tokens()))

PEN = QPointingDevice("stylet", 7, QInputDevice.DeviceType.Stylus, QPointingDevice.PointerType.Pen,
                      QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)
ERASER = QPointingDevice("gomme", 8, QInputDevice.DeviceType.Stylus, QPointingDevice.PointerType.Eraser,
                         QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)


def tablet(widget, kind, pos, pressure, device=PEN):
    t = {"press": QTabletEvent.Type.TabletPress, "move": QTabletEvent.Type.TabletMove,
         "release": QTabletEvent.Type.TabletRelease}[kind]
    gpos = QPointF(widget.mapToGlobal(pos.toPoint()))
    ev = QTabletEvent(t, device, pos, gpos, pressure, 0.0, 0.0, 0.0, 0.0, 0.0, Qt.NoModifier,
                      Qt.LeftButton, Qt.LeftButton if kind != "release" else Qt.NoButton)
    QApplication.sendEvent(widget, ev)


def pen_line(w, a, b, n=20, pressure=lambda t: 0.3 + 0.6 * t, device=PEN):
    for i in range(n):
        t = i / (n - 1)
        pos = QPointF(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        tablet(w, "press" if i == 0 else ("release" if i == n - 1 else "move"), pos, pressure(t), device)


class Interface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = NotesWindow()
        cls.win.resize(1180, 820)
        cls.win.show()
        QTest.qWait(200)

    def page(self):
        return self.win.pages[0]

    def test_1_stylet_avec_pression(self):
        w = self.page()
        z = w.zoom
        pen_line(w, (120 * z, 160 * z), (420 * z, 170 * z))
        s = w.page.strokes[-1]
        self.assertEqual(s.tool, "stylo")
        self.assertGreater(len(s.points), 5)
        self.assertLess(s.points[0][2], s.points[-1][2])      # pression qui augmente
        self.assertAlmostEqual(s.points[0][0], 120, delta=1)  # coordonnées page, pas écran

    def test_2b_clic_imite_par_le_doigt_ignore(self):
        w = self.page()
        QTest.qWait(700)
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        n = len(w.page.strokes)
        z = w.zoom
        for kind, x in ((QEvent.MouseButtonPress, 100), (QEvent.MouseMove, 200), (QEvent.MouseButtonRelease, 300)):
            pos = QPointF(x * z, 900 * z)
            ev = QMouseEvent(kind, pos, pos, QPointF(w.mapToGlobal(pos.toPoint())), Qt.LeftButton,
                             Qt.LeftButton if kind != QEvent.MouseButtonRelease else Qt.NoButton, Qt.NoModifier,
                             Qt.MouseEventSource.MouseEventSynthesizedBySystem)
            QApplication.sendEvent(w, ev)
        self.assertEqual(len(w.page.strokes), n)   # le doigt fait défiler, il ne dessine pas

    def test_2_souris_et_doigt(self):
        w = self.page()
        QTest.qWait(700)   # juste après le stylet, les clics souris sont ignorés exprès (0,6 s)
        n = len(w.page.strokes)
        z = w.zoom
        QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, QPointF(120 * z, 260 * z).toPoint())
        for i in range(1, 10):
            QTest.mouseMove(w, QPointF((120 + 30 * i) * z, (260 + 8 * i) * z).toPoint())
        QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, QPointF(420 * z, 340 * z).toPoint())
        self.assertEqual(len(w.page.strokes), n + 1)

    def test_3_surligneur_puis_gomme_du_stylet(self):
        w = self.page()
        z = w.zoom
        self.win.set_tool("surligneur")
        pen_line(w, (110 * z, 165 * z), (430 * z, 165 * z), pressure=lambda t: 0.5)
        self.assertEqual(w.page.strokes[-1].tool, "surligneur")
        self.win.set_tool("stylo")
        n = len(w.page.strokes)
        pen_line(w, (150 * z, 120 * z), (150 * z, 200 * z), device=ERASER)   # bout gomme
        self.assertLess(len(w.page.strokes), n)
        self.win.undo()
        self.assertEqual(len(w.page.strokes), n)

    def test_4_lasso_et_deplacement(self):
        w = self.page()
        z = w.zoom
        pen_line(w, (500 * z, 600 * z), (600 * z, 650 * z))
        target = w.page.strokes[-1]
        x0 = target.points[0][0]
        self.win.set_tool("lasso")
        QTest.qWait(700)
        pts = [(480, 580), (640, 580), (640, 680), (480, 680), (480, 582)]
        QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, QPointF(pts[0][0] * z, pts[0][1] * z).toPoint())
        for x, y in pts[1:]:
            QTest.mouseMove(w, QPointF(x * z, y * z).toPoint())
        QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, QPointF(pts[-1][0] * z, pts[-1][1] * z).toPoint())
        self.assertEqual(len(w._selection), 1)
        QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, QPointF(550 * z, 625 * z).toPoint())
        QTest.mouseMove(w, QPointF(570 * z, 640 * z).toPoint())
        QTest.mouseMove(w, QPointF(600 * z, 700 * z).toPoint())
        QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, QPointF(600 * z, 700 * z).toPoint())
        moved = w.page.strokes[w._selection[0]]
        self.assertAlmostEqual(moved.points[0][0], x0 + 50, delta=2)
        self.win.set_tool("stylo")

    def test_5_sauvegarde_et_export(self):
        self.win.add_page("quadrillage")
        self.win.save()
        nb = m.Notebook.open(self.win.nb.path)
        self.assertEqual(len(nb.pages), 2)
        self.assertEqual(sum(len(p.strokes) for p in nb.pages), len(self.win.nb.pages[0].strokes))
        out = Path(_tmp.name) / "export.pdf"
        export_pdf(self.win.nb, out, self.win.pdf_cache)
        data = out.read_bytes()
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertGreater(len(data), 2000)

    def test_5b_formules(self):
        # v1.12 : outil Formule. Appui du stylet → saisie (remplacée ici par une réponse toute prête) → formule posée ;
        # appui sur la formule → modification ; glisser → déplacement ; lasso + Supprimer ; annuler ; export PDF.
        w = self.page()
        z = w.zoom
        demandes = []
        reponses = []
        self.win.ask_formula = lambda src, size, editing: (demandes.append((src, size, editing)), reponses.pop(0))[1]

        def appui(x, y):
            QTest.qWait(10)
            tablet(w, "press", QPointF(x * z, y * z), 0.5)
            tablet(w, "release", QPointF(x * z, y * z), 0.5)
            QTest.qWait(30)                     # la saisie s'ouvre en différé, hors de l'événement du stylet

        self.win.formula_btn.click()            # le bouton de la barre choisit l'outil
        self.assertEqual(self.win.tools.tool, "formule")
        reponses.append((r"\lim_{x \to 0} \frac{\sin x}{x} = 1", 28.0))
        appui(110, 545)
        self.assertEqual(demandes[-1], ("", 28.0, False))
        self.assertEqual(len(w.page.formulas), 1)
        f = w.page.formulas[0]
        self.assertAlmostEqual(f.x, 110, delta=1)
        reponses.append(None)                   # annulé : rien ne change
        appui(f.x + 20, f.y + 20)
        self.assertEqual(demandes[-1][2], True)
        self.assertEqual(len(w.page.formulas), 1)
        reponses.append((r"\lim_{x \to 0} \frac{\sin x}{x} = 1", 40.0))
        appui(f.x + 20, f.y + 20)               # même formule, plus grande
        self.assertEqual(w.page.formulas[0].size, 40.0)
        reponses.append((r"x = \frac{-b \pm \sqrt{\Delta}}{2a}", 28.0))
        appui(380, 525)
        self.assertEqual(len(w.page.formulas), 2)
        # glisser la 2e formule : déplacée, pas de fenêtre de saisie
        n = len(demandes)
        g = w.page.formulas[1]
        pen_line(w, ((g.x + 30) * z, (g.y + 20) * z), ((g.x + 80) * z, (g.y + 50) * z), n=8)
        QTest.qWait(30)
        self.assertEqual(len(demandes), n)
        self.assertAlmostEqual(w.page.formulas[1].x, g.x + 50, delta=1.5)
        self.win.undo()
        self.assertAlmostEqual(w.page.formulas[1].x, g.x, delta=0.01)
        self.win.redo()
        # lasso autour de la 2e formule, puis Supprimer, puis Annuler
        self.win.set_tool("lasso")
        QTest.qWait(700)
        h = w.page.formulas[1]
        from smoky_notes.canvas import formula_box
        bx0, by0, bx1, by1 = formula_box(h)
        pts = [(bx0 - 10, by0 - 10), (bx1 + 10, by0 - 10), (bx1 + 10, by1 + 10), (bx0 - 10, by1 + 10), (bx0 - 10, by0 - 8)]
        QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, QPointF(pts[0][0] * z, pts[0][1] * z).toPoint())
        for x, y in pts[1:]:
            QTest.mouseMove(w, QPointF(x * z, y * z).toPoint())
        QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, QPointF(pts[-1][0] * z, pts[-1][1] * z).toPoint())
        self.assertEqual(w._sel_formulas, [1])
        self.win.delete_selection()
        self.assertEqual(len(w.page.formulas), 1)
        self.win.undo()
        self.assertEqual(len(w.page.formulas), 2)
        self.win.set_tool("stylo")
        # sauvegarde et relecture
        self.win.save()
        nb = m.Notebook.open(self.win.nb.path)
        self.assertEqual([x.source for x in nb.pages[0].formulas], [x.source for x in w.page.formulas])
        # export PDF : la formule est du vrai texte (vectoriel, sélectionnable)
        out = Path(_tmp.name) / "formules.pdf"
        export_pdf(self.win.nb, out, self.win.pdf_cache)
        from PySide6.QtPdf import QPdfDocument
        doc = QPdfDocument(None)
        doc.load(str(out))
        texte = doc.getAllText(0).text()
        self.assertIn("sin", texte)
        self.assertIn("lim", texte)
        del self.win.ask_formula

    def test_6_capture(self):
        import math
        shot = os.environ.get("SMOKY_NOTES_CAPTURE")
        QTest.qWait(300)
        w = self.page()
        z = w.zoom
        QTest.qWait(700)
        # Une « courbe » de sinus, un cercle et un trait souligné, en couleurs, pour l'aperçu
        self.win.set_color(1)
        pts = [(110 + i * 4, 420 + 40 * math.sin(i / 8)) for i in range(120)]
        for i, (x, y) in enumerate(pts):
            tablet(w, "press" if i == 0 else ("release" if i == len(pts) - 1 else "move"),
                   QPointF(x * z, y * z), 0.35 + 0.5 * abs(math.sin(i / 15)))
        self.win.set_color(2)
        circle = [(600 + 60 * math.cos(a / 20), 430 + 60 * math.sin(a / 20)) for a in range(0, 130)]
        for i, (x, y) in enumerate(circle):
            tablet(w, "press" if i == 0 else ("release" if i == len(circle) - 1 else "move"), QPointF(x * z, y * z), 0.6)
        self.win.set_color(0)
        self.win.scroll.verticalScrollBar().setValue(0)
        QTest.qWait(200)
        img = self.win.grab()
        self.assertFalse(img.isNull())
        if shot:
            img.save(shot)


class Jetons(unittest.TestCase):
    def test_style_depuis_les_jetons(self):
        t = theme_tokens()
        self.assertEqual(t["glacier"].upper(), "#9FB8FF")      # bleu SILENT de la maquette
        css = build_style(t)
        self.assertIn(t["bg"], css)
        self.assertNotIn("{t[", css)


class NomChrome(unittest.TestCase):
    def test_nom_de_l_appli_en_unbounded(self):
        from PySide6.QtGui import QFontInfo
        from PySide6.QtWidgets import QWidget
        w = NotesWindow()
        nom = w.findChild(QWidget, "nomAppli")
        self.assertIsNotNone(nom, "le nom « notes » en chrome doit être en haut de la colonne")
        self.assertEqual(nom.text(), "Notes")
        self.assertEqual(QFontInfo(nom._font).family(), "Unbounded")    # titres de la maquette
        img = nom.grab().toImage()
        self.assertGreater(img.width(), 30)
        w.close()

    def test_titres_du_volet_alignes_sur_16_px(self):
        # v1.02 : « Notes » commençait à 12 px et « CAHIERS » à 20 px ; les autres applis posent leur nom à 16 px
        from PySide6.QtWidgets import QWidget, QLabel
        w = NotesWindow(); w.resize(1180, 820); w.show(); QTest.qWait(100)
        img = w.side.grab().toImage()
        ratio = img.devicePixelRatio()

        def premier_trait(widget):
            r = widget.geometry()
            if widget.parentWidget() is not w.side:
                r.moveTopLeft(widget.mapTo(w.side, widget.rect().topLeft()))
            for x in range(0, 80):
                for y in range(r.top(), r.bottom()):
                    if img.pixelColor(int(x * ratio), int(y * ratio)).lightness() > 120:
                        return x
            return None

        nom = w.findChild(QWidget, "nomAppli")
        lab = next(l for l in w.side.findChildren(QLabel) if l.text() == "CAHIERS")
        for widget, quoi in ((nom, "Notes"), (lab, "CAHIERS")):
            with self.subTest(titre=quoi):
                self.assertAlmostEqual(premier_trait(widget), 16, delta=1.5)
        w.close()


if __name__ == "__main__":
    unittest.main()
