"""Test de SMOKY NOTES sans écran : on écrit au stylet (pression), à la souris, on gomme,
on déplace au lasso, on annule, on exporte en PDF, et on capture la fenêtre.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import os, sys, tempfile, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import etat_a_part  # noqa: E402,F401
LIB = os.environ.get("SMOKY_NOTES_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-notes"))
sys.path.insert(0, LIB)
_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, next((str(d) for d in (_ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(_ROOT / "system/usr/lib/smoky-ui")))

from PySide6.QtCore import QPointF, QRectF, Qt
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


def lasso(w, pts):
    """Entoure à la souris (unités page)."""
    z = w.zoom
    QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, QPointF(pts[0][0] * z, pts[0][1] * z).toPoint())
    for x, y in pts[1:]:
        QTest.mouseMove(w, QPointF(x * z, y * z).toPoint())
    QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, QPointF(pts[-1][0] * z, pts[-1][1] * z).toPoint())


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

    def test_5c_lasso_dupliquer_copier_redimensionner(self):
        # v1.13 : barre flottante de la sélection (Dupliquer, Copier, Supprimer) et poignée de 44 px
        w = self.page()
        z = w.zoom
        self.win.set_tool("stylo")
        pen_line(w, (560 * z, 210 * z), (680 * z, 270 * z))
        s = w.page.strokes[-1]
        n = len(w.page.strokes)
        self.win.set_tool("lasso")
        QTest.qWait(700)
        lasso(w, [(540, 190), (700, 190), (700, 290), (540, 290), (540, 192)])
        self.assertEqual(w._selection, [n - 1])
        rects = w._overlay_rects()
        for nom in ("dupliquer", "copier", "suppr", "poignee"):
            self.assertEqual((rects[nom].width(), rects[nom].height()), (44, 44), nom)
        self.assertTrue(QRectF(w.rect()).contains(rects["barre"]))
        QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, rects["dupliquer"].center().toPoint())
        self.assertEqual(len(w.page.strokes), n + 1)
        double = w.page.strokes[-1]
        self.assertAlmostEqual(double.points[0][0], s.points[0][0] + 24, delta=0.01)
        self.assertEqual(w._selection, [n])                       # le double est sélectionné
        shot = os.environ.get("SMOKY_NOTES_CAPTURE_LASSO")
        if shot:
            QTest.qWait(50)
            self.win.scroll.verticalScrollBar().setValue(0)
            QTest.qWait(50)
            self.win.grab().save(shot)
        self.win.undo()
        self.assertEqual(len(w.page.strokes), n)
        self.assertIs(w.page.strokes[-1], s)
        self.win.redo()
        # agrandir le double de 30 % à la poignée (souris), puis annuler : l'objet d'origine revient
        # lasso fin le long du double : l'original, décalé de ≈ 10,7 unités en travers, reste dehors
        (ax, ay), (bx, by) = double.points[0][:2], double.points[-1][:2]
        lg = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
        dx, dy = (bx - ax) / lg, (by - ay) / lg
        nx, ny = -dy * 5, dx * 5
        a0, b0 = (ax - 6 * dx, ay - 6 * dy), (bx + 6 * dx, by + 6 * dy)
        lasso(w, [(a0[0] + nx, a0[1] + ny), (b0[0] + nx, b0[1] + ny), (b0[0] - nx, b0[1] - ny),
                  (a0[0] - nx, a0[1] - ny), (a0[0] + nx, a0[1] + ny)])
        self.assertEqual(w._selection, [n])
        avant = w.page.strokes[n]
        b = w._selection_bbox()
        h = w._overlay_rects()["poignee"].center()
        ancre = QPointF(b[0] * z, b[1] * z)
        cible = ancre + (h - ancre) * 1.3                       # la poignée tirée de 1.3 × sa distance à l'ancre
        QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, h.toPoint())
        QTest.mouseMove(w, ((h + cible) / 2).toPoint())
        QTest.mouseMove(w, cible.toPoint())
        QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, cible.toPoint())
        nb = w._selection_bbox()
        self.assertAlmostEqual((nb[2] - nb[0]) / (b[2] - b[0]), 1.3, delta=0.05)
        self.assertAlmostEqual(w.page.strokes[n].width, avant.width * 1.3, delta=0.1)
        self.win.undo()
        self.assertIs(w.page.strokes[n], avant)
        self.win.redo()
        # copier, puis « Coller ici » sur la 2e page (simple appui du lasso)
        lasso(w, [(570, 220), (760, 220), (760, 340), (570, 340), (570, 222)])
        copies = len(w._selection)
        self.assertGreaterEqual(copies, 1)
        QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, w._overlay_rects()["copier"].center().toPoint())
        self.assertIsNotNone(self.win.tools.clipboard)
        p2 = self.win.pages[1]
        n2 = len(p2.page.strokes)
        QTest.mouseClick(p2, Qt.LeftButton, Qt.NoModifier, QPointF(200 * z, 300 * z).toPoint())
        self.assertIsNotNone(p2._paste_at)
        rc = p2._overlay_rects()["coller"]
        self.assertGreaterEqual(min(rc.width(), rc.height()), 44)
        QTest.mouseClick(p2, Qt.LeftButton, Qt.NoModifier, rc.center().toPoint())
        self.assertEqual(len(p2.page.strokes), n2 + copies)
        self.assertAlmostEqual(p2._selection_bbox()[0], 200, delta=1.5)
        # au doigt : « Supprimer » de la barre flottante répond (événement imité par le système)
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        pos = p2._overlay_rects()["suppr"].center()
        for kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            ev = QMouseEvent(kind, pos, pos, QPointF(p2.mapToGlobal(pos.toPoint())), Qt.LeftButton,
                             Qt.LeftButton if kind == QEvent.MouseButtonPress else Qt.NoButton, Qt.NoModifier,
                             Qt.MouseEventSource.MouseEventSynthesizedBySystem)
            QApplication.sendEvent(p2, ev)
        self.assertEqual(len(p2.page.strokes), n2)
        self.win.undo()
        self.assertEqual(len(p2.page.strokes), n2 + copies)
        # une formule se redimensionne avec la sélection (taille du texte comprise)
        from smoky_notes.canvas import formula_box
        f = w.page.formulas[0]
        x0, y0, x1, y1 = formula_box(f)
        lasso(w, [(x0 - 8, y0 - 8), (x1 + 8, y0 - 8), (x1 + 8, y1 + 8), (x0 - 8, y1 + 8), (x0 - 8, y0 - 6)])
        self.assertEqual((w._selection, w._sel_formulas), ([], [0]))
        b = w._selection_bbox()
        h = w._overlay_rects()["poignee"].center()
        ancre = QPointF(b[0] * z, b[1] * z)
        cible = ancre + (h - ancre) * 0.75                       # la poignée tirée de 0.75 × sa distance à l'ancre
        QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, h.toPoint())
        QTest.mouseMove(w, cible.toPoint())
        QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, cible.toPoint())
        self.assertAlmostEqual(w.page.formulas[0].size, f.size * 0.75, delta=0.6)
        self.win.undo()
        self.assertIs(w.page.formulas[0], f)
        # Ctrl+C / Ctrl+D au clavier
        lasso(w, [(x0 - 8, y0 - 8), (x1 + 8, y0 - 8), (x1 + 8, y1 + 8), (x0 - 8, y1 + 8), (x0 - 8, y0 - 6)])
        nf = len(w.page.formulas)
        self.win.duplicate_selection()
        self.assertEqual(len(w.page.formulas), nf + 1)
        self.win.undo()
        self.assertEqual(len(w.page.formulas), nf)
        self.win.set_tool("stylo")

    def test_5d_dossiers(self):
        from smoky_ui.capture import LISTE_MARGES, defauts_widgets
        from smoky_notes.dialogue_dossiers import BoutonConfirmation, DialogueDossiers
        import io
        win = self.win
        root = Path(_tmp.name)
        fid = win.folders.create("Semestre 1 – Analyse, algèbre linéaire et probabilités")
        win.place_notebook(win.nb.path, fid)
        self.assertEqual(m.Folders.load(root).folder_of(win.nb.path), fid)      # enregistré tout de suite
        items = [win.list.item(i) for i in range(win.list.count())]
        self.assertEqual(items[0].data(win.ROLE_DOSSIER), fid)
        self.assertIn("…", items[0].text().split("\n")[0])                      # nom long élidé, pas coupé net
        self.assertEqual(items[1].data(Qt.UserRole), str(win.nb.path))
        self.assertFalse(items[1].icon().isNull())                              # cahier rangé : en retrait
        fm = win.list.fontMetrics()
        for it in items:
            r = win.list.visualItemRect(it)
            place = (min(r.right(), win.list.viewport().width()) - max(r.left(), 0) - LISTE_MARGES
                     - (0 if it.icon().isNull() else win.ICONE_LISTE + 6))
            for ligne in it.text().split("\n"):
                self.assertLessEqual(fm.horizontalAdvance(ligne), place, ligne)
        self.assertEqual(defauts_widgets(win, sortie=io.StringIO()), [])
        # un appui sur le dossier le replie (et c'est retenu), un autre le rouvre
        n = win.list.count()
        win.list_clicked(items[0])
        self.assertEqual(win.list.count(), n - 1)
        self.assertFalse(m.Folders.load(root).get(fid)["ouvert"])
        win.list_clicked(win.list.item(0))
        self.assertEqual(win.list.count(), n)
        # menu d'un cahier (clic droit ou appui long) : Renommer, Ranger dans ▸
        item = next(win.list.item(i) for i in range(win.list.count()) if win.list.item(i).data(Qt.UserRole))
        menu = win.build_item_menu(item)
        self.assertEqual(menu.actions()[0].text(), "Renommer")
        sous = next(a.menu() for a in menu.actions() if a.menu())
        noms = [a.text() for a in sous.actions()]
        self.assertIn("Sans dossier", noms)
        self.assertIn("Semestre 1 – Analyse, algèbre linéaire et probabilités", noms)
        next(a for a in sous.actions() if a.text() == "Sans dossier").trigger()
        self.assertIsNone(win.folders.folder_of(win.nb.path))
        # fenêtre « Dossiers » : créer, renommer, ranger, supprimer (deux appuis), deux polices, aucun défaut
        from PySide6.QtGui import QFont
        for police in ("Nunito", "Inter"):
            ancienne = app.font()
            app.setFont(QFont(police))
            dlg = DialogueDossiers(win.folders, win.nb.path, win.nb.name, win.refresh_list, win)
            dlg.show()
            QTest.qWait(30)
            fid2 = dlg.nouveau()
            champ = dlg.champs[fid2]
            champ.setText("Archives")
            champ.editingFinished.emit()
            self.assertEqual(m.Folders.load(root).get(fid2)["nom"], "Archives")
            from PySide6.QtWidgets import QToolButton
            ranger = next(b for b in champ.parentWidget().findChildren(QToolButton) if b.objectName() == "ranger")
            ranger.click()
            self.assertEqual(win.folders.folder_of(win.nb.path), fid2)
            dlg.show()
            QTest.qWait(30)
            self.assertEqual(defauts_widgets(dlg, sortie=io.StringIO()), [], police)
            shot = os.environ.get("SMOKY_NOTES_CAPTURE_DOSSIERS")
            suppr = dlg.champs[fid2].parentWidget().findChild(BoutonConfirmation)
            suppr.click()                                        # 1er appui : armé, rien n'est supprimé
            self.assertTrue(suppr.armed)
            self.assertIsNotNone(win.folders.get(fid2))
            self.assertEqual(suppr.text(), "Toucher pour confirmer")
            self.assertEqual(defauts_widgets(dlg, sortie=io.StringIO()), [], police)   # texte armé : pas tronqué
            if shot and police == "Inter":
                dlg.grab().save(shot)
            suppr.click()                                        # 2e appui : supprimé, le cahier revient
            self.assertIsNone(win.folders.get(fid2))
            self.assertIsNone(m.Folders.load(root).folder_of(win.nb.path))
            self.assertIn("Son cahier est dans « Sans dossier »", dlg.message.text())
            self.assertIn(str(win.nb.path), [win.list.item(i).data(Qt.UserRole) for i in range(win.list.count())])
            dlg.close()
            app.setFont(ancienne)
        # pour la capture : le cahier rangé dans « Semestre 1 », plus un dossier replié
        win.place_notebook(win.nb.path, fid)
        vide = win.folders.create("Archives 2025")
        win.folders.set_open(vide, False)
        win.save_folders()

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
