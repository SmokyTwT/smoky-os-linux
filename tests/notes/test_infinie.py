"""Pages infinies de SMOKY NOTES (v1.15) : agrandissement par paliers, enregistrement dans infinies.json (fichier à
part), retour arrière ostree vers la v1.11 (anciens/model_v1_11.py), fenêtre (stylet, lasso, gomme, formule,
annuler), mémoire bornée (tuiles), chemin du tracé inchangé, export PDF découpé en pages A4.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import importlib.util, json, math, os, statistics, sys, tempfile, time, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import etat_a_part  # noqa: E402,F401
ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_NOTES_LIB", str(ROOT / "system/usr/lib/smoky-notes"))
sys.path.insert(0, LIB)
sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))

from smoky_notes import model as m


def ancien_modele():
    spec = importlib.util.spec_from_file_location("model_v1_11", Path(__file__).parent / "anciens/model_v1_11.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["model_v1_11"] = mod              # requis par @dataclass
    spec.loader.exec_module(mod)
    return mod


def trait(x0, y0, x1, y1, n=12, tool="stylo"):
    return m.Stroke(tool, "auto", 2.0, [(x0 + (x1 - x0) * i / (n - 1), y0 + (y1 - y0) * i / (n - 1), 0.5)
                                        for i in range(n)])


# ---------------------------------------------------------------------------------------------------- modèle
class Modele(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_paliers(self):
        a4 = m.Page("a")
        self.assertFalse(a4.grow_to(5000, 9000))                     # une page A4 ne bouge jamais
        self.assertEqual((a4.width, a4.height), (m.PAGE_W, m.PAGE_H))
        p = m.Page("b", infinite=True)
        self.assertFalse(p.grow_to(700, 800))                        # loin du bas et du bord droit : rien
        self.assertTrue(p.grow_to(700, 900))                         # à moins de 300 du bas : une demi-A4 de plus
        self.assertEqual(p.height, m.PAGE_H + m.PALIER_H)
        self.assertEqual(p.width, m.PAGE_W)                          # une fin de ligne n'élargit pas la page
        self.assertTrue(p.grow_to(790, 100))                         # écrit jusqu'au bord droit : élargie
        self.assertEqual(p.width, m.PAGE_W + m.PALIER_W)
        self.assertTrue(p.grow_to(100, 5000))                        # plusieurs paliers d'un coup (lasso, collage)
        self.assertEqual((p.height - m.PAGE_H) % m.PALIER_H, 0)
        self.assertGreaterEqual(p.height, 5000 + m.MARGE_BAS)
        h = p.height
        self.assertFalse(p.grow_to(10, 10))                          # jamais réduite
        self.assertEqual(p.height, h)
        p.grow_to(10, 10 ** 9)
        self.assertEqual(p.height, m.LIMITE_H)                       # bornée (taille maximale d'un widget Qt)

    def test_creation_enregistrement_relecture(self):
        nb = m.Notebook.create("Long", self.root, infinite=True)
        self.assertTrue(nb.pages[0].infinite)
        a4 = nb.add_page("quadrillage")
        pdf = nb.add_page("pdf:source-1.pdf#0", infinite=True)
        self.assertFalse(a4.infinite)
        self.assertFalse(pdf.infinite)                               # une page de PDF garde la taille du PDF
        p = nb.pages[0]
        p.strokes.append(trait(80, 2000, 400, 2010))
        p.grow_to(400, 2012)
        p.dirty = True
        nb.save()
        data = json.loads((nb.path / m.INFINIES).read_text())
        self.assertEqual(list(data["pages"]), [p.id])
        self.assertEqual(data["pages"][p.id], {"l": m.PAGE_W, "h": p.height})
        nb2 = m.Notebook.open(nb.path)
        self.assertEqual([(q.infinite, q.width, q.height) for q in nb2.pages],
                         [(True, m.PAGE_W, p.height), (False, m.PAGE_W, m.PAGE_H), (False, m.PAGE_W, m.PAGE_H)])
        # page supprimée : elle disparaît aussi de infinies.json
        nb2.remove_page(nb2.pages[0])
        nb2.save()
        self.assertEqual(json.loads((nb.path / m.INFINIES).read_text())["pages"], {})

    def test_cahier_a4_sans_fichier_infinies(self):
        nb = m.Notebook.create("A4", self.root)
        nb.save()
        self.assertFalse((nb.path / m.INFINIES).exists())            # rien de nouveau sur le disque pour l'A4

    def test_fichier_abime_utilise_la_sauvegarde(self):
        nb = m.Notebook.create("Long", self.root, infinite=True)
        p = nb.pages[0]
        p.grow_to(100, 3000)
        nb.save()
        nb.save()                                                    # la même taille passe aussi en .bak
        (nb.path / m.INFINIES).write_text("{ cassé")
        nb2 = m.Notebook.open(nb.path)
        self.assertTrue(nb2.pages[0].infinite)
        self.assertEqual(nb2.pages[0].height, p.height)

    def cahier_long(self):
        """Une page A4 puis une page infinie de ≈ 3 A4 : traits jusqu'à y = 3200, une formule à y = 2100."""
        nb = m.Notebook.create("Mécanique", self.root)
        nb.pages[0].strokes.append(trait(80, 200, 500, 210))
        nb.pages[0].dirty = True
        p = nb.add_page("lignes", infinite=True)
        for y in (150, 1000, 1700, 2600, 3200):
            p.strokes.append(trait(80, y, 600, y + 12))
        p.formulas.append(m.Formula(r"\frac{a}{b}", 100, 2100))
        p.grow_to(600, 3215)
        nb.save()
        return nb, p

    def test_retour_arriere_vers_la_v1_11(self):
        # Smoky revient à la v1.11 (rollback ostree) : elle ouvre le cahier sans planter, en A4, avec tous les traits
        # (ceux d'au-delà de l'A4 gardés tels quels), écrit, ajoute une page, enregistre ; au retour sur la nouvelle
        # version, la page est toujours infinie, de la même taille, avec tous les traits et la formule.
        nb, p = self.cahier_long()
        p = m.Notebook.open(nb.path).pages[1]                       # tel qu'enregistré (coordonnées arrondies)
        avant = (nb.path / m.INFINIES).read_bytes()
        ancien = ancien_modele()
        vieux = ancien.Notebook.open(nb.path)
        self.assertEqual(len(vieux.pages), 2)
        vp = vieux.pages[1]
        self.assertEqual(len(vp.strokes), 5)
        self.assertEqual(max(pt[1] for s in vp.strokes for pt in s.points), 3212.0)
        vp.strokes.append(ancien.Stroke("stylo", "auto", 2.6, [(100, 300, .5), (200, 320, .5)]))
        vp.dirty = True
        vieux.add_page()
        vieux.save()
        self.assertEqual((nb.path / m.INFINIES).read_bytes(), avant)  # l'ancienne version ne touche pas au fichier
        nb2 = m.Notebook.open(nb.path)
        self.assertEqual(len(nb2.pages), 3)
        q = nb2.pages[1]
        self.assertTrue(q.infinite)
        self.assertEqual(q.height, p.height)
        self.assertEqual(len(q.strokes), 6)
        self.assertEqual([s.points for s in q.strokes[:5]], [s.points for s in p.strokes])
        self.assertEqual(q.formulas, p.formulas)
        self.assertFalse(nb2.pages[2].infinite)                      # la page ajoutée par la v1.11 est en A4

    def test_pire_cas_fichier_perdu(self):
        # infinies.json et sa copie perdus (ou effacés à la main) : la page qui a du contenu hors de l'A4 redevient
        # infinie, assez grande pour tout montrer ; une page A4 ordinaire reste A4.
        nb, p = self.cahier_long()
        nb.save()
        for f in (nb.path / m.INFINIES, nb.path / (m.INFINIES + ".bak")):
            f.unlink()
        nb2 = m.Notebook.open(nb.path)
        self.assertFalse(nb2.pages[0].infinite)
        q = nb2.pages[1]
        self.assertTrue(q.infinite)
        self.assertGreaterEqual(q.height, 3212 + m.MARGE_BAS)
        self.assertEqual(len(q.strokes), 5)
        # la v1.11 a réécrit la page sans le fichier : au pire c'est cela, et rien n'est perdu non plus
        ancien = ancien_modele()
        vieux = ancien.Notebook.open(nb.path)
        vieux.pages[1].dirty = True
        vieux.save()
        self.assertEqual(len(m.Notebook.open(nb.path).pages[1].strokes), 5)

    def test_v1_11_supprime_la_page_infinie(self):
        nb, p = self.cahier_long()
        ancien = ancien_modele()
        vieux = ancien.Notebook.open(nb.path)
        vieux.remove_page(vieux.pages[1])
        vieux.save()
        nb2 = m.Notebook.open(nb.path)                               # l'entrée orpheline est ignorée…
        self.assertEqual([q.infinite for q in nb2.pages], [False])
        nb2.save()                                                   # … puis oubliée
        self.assertEqual(json.loads((nb.path / m.INFINIES).read_text())["pages"], {})


# ---------------------------------------------------------------------------------------------------- fenêtre
from PySide6.QtCore import QPointF, QRectF, Qt                                      # noqa: E402
from PySide6.QtGui import QFontDatabase, QInputDevice, QPointingDevice, QTabletEvent  # noqa: E402
from PySide6.QtTest import QTest                                                     # noqa: E402
from PySide6.QtWidgets import QApplication                                           # noqa: E402

app = QApplication.instance() or QApplication([])
_fonts = Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky"))
if not _fonts.is_dir():
    _fonts = ROOT / "system/usr/share/fonts/smoky"
for _f in sorted(_fonts.glob("*.ttf")):
    QFontDatabase.addApplicationFont(str(_f))

from smoky_notes.canvas import PageWidget, ToolState, formula_box                   # noqa: E402
from smoky_notes.main import NotesWindow, bandes, build_style, export_pdf, theme_tokens  # noqa: E402

PEN = QPointingDevice("stylet", 7, QInputDevice.DeviceType.Stylus, QPointingDevice.PointerType.Pen,
                      QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)
ERASER = QPointingDevice("gomme", 8, QInputDevice.DeviceType.Stylus, QPointingDevice.PointerType.Eraser,
                         QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)


def tablet(widget, kind, pos, pressure=0.6, device=PEN):
    t = {"press": QTabletEvent.Type.TabletPress, "move": QTabletEvent.Type.TabletMove,
         "release": QTabletEvent.Type.TabletRelease}[kind]
    ev = QTabletEvent(t, device, pos, QPointF(widget.mapToGlobal(pos.toPoint())), pressure, 0.0, 0.0, 0.0, 0.0, 0.0,
                      Qt.NoModifier, Qt.LeftButton, Qt.LeftButton if kind != "release" else Qt.NoButton)
    QApplication.sendEvent(widget, ev)


def ecrire(w, pts, device=PEN, pendant=None):
    """Trait au stylet (unités page) ; `pendant()` est appelé après chaque événement de déplacement."""
    z = w.zoom
    for i, (x, y) in enumerate(pts):
        kind = "press" if i == 0 else ("release" if i == len(pts) - 1 else "move")
        tablet(w, kind, QPointF(x * z, y * z), 0.6, device)
        if kind == "move" and pendant:
            pendant()


def ligne(x0, y0, x1, y1, n=24):
    return [(x0 + (x1 - x0) * i / (n - 1), y0 + (y1 - y0) * i / (n - 1) + 6 * math.sin(i / 2)) for i in range(n)]


class Fenetre(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls._env = os.environ.get("SMOKY_NOTES_DIR")
        os.environ["SMOKY_NOTES_DIR"] = str(cls.root)            # rendu à la fin : les autres tests ont le leur
        app.setStyleSheet(build_style(theme_tokens()))
        m.Notebook.create("Cahier A4", cls.root)
        cls.nb = m.Notebook.create("Mécanique du point – page infinie", cls.root, infinite=True)
        cls.win = NotesWindow()
        cls.win.resize(1180, 820)
        cls.win.show()
        cls.win.open_notebook(cls.nb.path)
        QTest.qWait(200)

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        if cls._env is None:
            os.environ.pop("SMOKY_NOTES_DIR", None)
        else:
            os.environ["SMOKY_NOTES_DIR"] = cls._env
        cls.tmp.cleanup()

    def w(self):
        return self.win.pages[0]

    def test_1_agrandie_au_lever_du_stylet_jamais_pendant(self):
        w = self.w()
        self.assertTrue(w.page.infinite)
        h0 = w.height()
        self.assertEqual(h0, round(m.PAGE_H * w.zoom))
        tailles = []
        ecrire(w, ligne(90, 960, 640, 990), pendant=lambda: tailles.append((w.width(), w.height())))
        self.assertEqual(set(tailles), {(round(m.PAGE_W * w.zoom), h0)})   # aucune retaille pendant le tracé
        self.assertEqual(w.page.height, m.PAGE_H + m.PALIER_H)              # un palier au lever du stylet
        self.assertEqual(w.height(), round(w.page.height * w.zoom))
        # on continue plus bas : nouveau palier ; puis jusqu'au bord droit : la page s'élargit
        ecrire(w, ligne(90, 1450, 500, 1470))
        self.assertEqual(w.page.height, m.PAGE_H + 2 * m.PALIER_H)
        ecrire(w, ligne(600, 300, 820, 320))
        self.assertEqual(w.page.width, m.PAGE_W + m.PALIER_W)
        self.assertEqual(w.width(), round(w.page.width * w.zoom))

    def test_2_lasso_gomme_formule_annuler(self):
        w = self.w()
        z = w.zoom
        n = len(w.page.strokes)
        # lasso autour du trait du bas, glissé plus bas : la page suit ; annuler le remet, la page ne rétrécit pas
        self.win.set_tool("lasso")
        QTest.qWait(700)
        pts = [(70, 1420), (520, 1420), (520, 1500), (70, 1500), (70, 1422)]
        QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, QPointF(pts[0][0] * z, pts[0][1] * z).toPoint())
        for x, y in pts[1:]:
            QTest.mouseMove(w, QPointF(x * z, y * z).toPoint())
        QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, QPointF(pts[-1][0] * z, pts[-1][1] * z).toPoint())
        self.assertEqual(len(w._selection), 1)
        i = w._selection[0]
        y_avant = w.page.strokes[i].points[0][1]
        QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, QPointF(300 * z, 1460 * z).toPoint())
        QTest.mouseMove(w, QPointF(300 * z, 1700 * z).toPoint())
        QTest.mouseMove(w, QPointF(300 * z, 2060 * z).toPoint())
        QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, QPointF(300 * z, 2060 * z).toPoint())
        self.assertAlmostEqual(w.page.strokes[i].points[0][1], y_avant + 600, delta=2)
        h = w.page.height
        self.assertGreaterEqual(h, w.page.strokes[i].bbox()[3] + m.MARGE_BAS)
        self.win.undo()
        self.assertAlmostEqual(w.page.strokes[i].points[0][1], y_avant, delta=0.01)
        self.assertEqual(w.page.height, h)
        # gomme du stylet dans la partie agrandie, puis annuler
        self.win.set_tool("stylo")
        ecrire(w, [(150, 1430 + 2 * k) for k in range(36)], device=ERASER)
        self.assertEqual(len(w.page.strokes), n - 1)
        self.win.undo()
        self.assertEqual(len(w.page.strokes), n)
        # formule posée bas sur la page : pas ramenée dans l'A4
        self.win.ask_formula = lambda src, size, editing: (r"\int_0^1 x^2\,dx = \frac{1}{3}", 28.0)
        self.win.set_tool("formule")
        QTest.qWait(10)
        tablet(w, "press", QPointF(120 * z, 1640 * z))
        tablet(w, "release", QPointF(120 * z, 1640 * z))
        QTest.qWait(50)
        f = w.page.formulas[-1]
        self.assertGreater(f.y, 1600)
        self.assertGreaterEqual(w.page.height, formula_box(f)[3] + m.MARGE_BAS)
        del self.win.ask_formula
        self.win.set_tool("stylo")

    def test_3_memoire_bornee_sur_une_tres_longue_page(self):
        w = self.w()
        w.page.grow_to(100, 40 * m.PAGE_H)                     # ≈ 40 A4 de haut (63 000 px à l'écran)
        w.setFixedSize(w._page_size())
        QTest.qWait(50)
        sb = self.win.scroll.verticalScrollBar()
        for v in range(0, sb.maximum() + 1, max(1, sb.pageStep())):
            sb.setValue(v)
            app.processEvents()
        cache = self.win.tools.tuiles
        self.assertLessEqual(len(cache.tiles), cache.limit)
        self.assertGreater(len(cache.tiles), 0)
        tailles = {(img.width(), img.height()) for img in cache.tiles.values()}
        self.assertEqual(tailles, {(PageWidget.TUILE, PageWidget.TUILE)})   # jamais une image de toute la page
        sb.setValue(0)

    def test_4_chemin_du_trace(self):
        # Le tracé ne retaille rien et ne construit aucune tuile ; le temps par événement (envoi + dessin) est le
        # même sur une page A4 et tout en bas d'une page de 40 A4 (affiché ; borne large, pas un chronomètre fin).
        tools = ToolState()
        nb = m.Notebook(self.root, "mesure")

        def mesurer(page, y):
            from PySide6.QtWidgets import QScrollArea
            for k in range(300):
                y0 = (k * 37) % int(page.height - 40) + 20
                page.strokes.append(trait(60, y0, 300, y0 + 8, n=40))
            sa = QScrollArea()
            sa.resize(1300, 900)
            w = PageWidget(nb, page, tools, m.History(), None)
            w.set_zoom(1.5)
            sa.setWidget(w)
            sa.show()
            sa.ensureVisible(0, int(y * 1.5), 0, 300)
            for _ in range(3):
                app.processEvents()
            construites = []
            vraie = w._build_tile
            w._build_tile = lambda *a: (construites.append(a), vraie(*a))[1]
            taille = w.size()
            durees = []
            for k in range(4):
                tablet(w, "press", QPointF(100 * 1.5, (y + 20 * k) * 1.5))
                app.processEvents()
                for i in range(1, 80):
                    t0 = time.perf_counter()
                    tablet(w, "move", QPointF((100 + 5 * i) * 1.5, (y + 20 * k + 6 * math.sin(i / 4)) * 1.5))
                    app.processEvents()
                    durees.append(time.perf_counter() - t0)
                    self.assertEqual(w.size(), taille)
                tablet(w, "release", QPointF(500 * 1.5, (y + 20 * k) * 1.5))
                app.processEvents()
            sa.close()
            return statistics.median(durees), construites

        a4, construites_a4 = mesurer(m.Page("a", "points"), 500)
        long_, construites = mesurer(m.Page("b", "points", infinite=True, height=40 * m.PAGE_H), 40 * m.PAGE_H - 600)
        print(f"\n  tracé, temps médian par événement : A4 {a4 * 1000:.2f} ms · bas d'une page de 40 A4 "
              f"{long_ * 1000:.2f} ms", file=sys.stderr)
        self.assertEqual(construites_a4, [])
        self.assertEqual(construites, [])
        self.assertLess(long_, 4 * a4 + 0.002)

    def test_5_enregistree_et_rouverte(self):
        w = self.w()
        self.win.save()
        nb = m.Notebook.open(self.win.nb.path)
        self.assertTrue(nb.pages[0].infinite)
        self.assertEqual((nb.pages[0].width, nb.pages[0].height), (w.page.width, w.page.height))
        self.assertEqual(len(nb.pages[0].strokes), len(w.page.strokes))
        self.win.open_notebook(self.win.nb.path)
        QTest.qWait(50)
        self.assertEqual(self.w().height(), round(nb.pages[0].height * self.w().zoom))

    def test_6_menus(self):
        noms = [a.text() for a in self.win.new_btn.menu().actions()]
        self.assertEqual(noms, ["Cahier à pages A4…", "Cahier à page infinie…"])
        self.win.add_page("quadrillage", True)
        self.assertTrue(self.win.nb.pages[-1].infinite)
        self.assertEqual(self.win.nb.pages[-1].background, "quadrillage")
        self.win.remove_last_empty_page()

    def test_7_capture(self):
        # cahier neuf à page infinie : on écrit sous la fin de l'A4 ; la page a grandi d'un palier, mêmes lignes,
        # et le chevron du bas dit qu'elle continue
        nb = m.Notebook.create("Mécanique du point – page infinie", self.root, infinite=True)
        self.win.open_notebook(nb.path)
        w = self.w()
        QTest.qWait(700)
        for k, y in enumerate((1000, 1032, 1064, 1096, 1128, 1160, 1192, 1224)):
            ecrire(w, [(110 + 3 * i, y + 4 * math.sin(i / 3 + k)) for i in range(90 + 45 * (k % 3))])
        self.assertEqual(w.page.height, m.PAGE_H + m.PALIER_H)
        self.assertEqual(w.page.width, m.PAGE_W)
        QTest.qWait(100)                                  # la colonne des pages a pris la nouvelle hauteur
        sb = self.win.scroll.verticalScrollBar()
        sb.setValue(sb.maximum())
        QTest.qWait(200)
        self.assertEqual(self.win.scroll.horizontalScrollBar().maximum(), 0)     # pas plus large que l'écran
        img = self.win.grab()
        self.assertFalse(img.isNull())
        shot = os.environ.get("SMOKY_NOTES_CAPTURE_INFINIE")
        if shot:
            img.save(shot)


class Export(unittest.TestCase):
    def test_bandes(self):
        H = m.PAGE_H
        self.assertEqual(bandes([], H), [(0.0, H)])                              # page vide : une page A4
        self.assertEqual(bandes([(0, 100, 10, 1200)], H), [(0.0, H), (H, 2 * H)])
        # une ligne d'écriture à cheval sur la coupe : la coupe remonte juste au-dessus
        c = bandes([(0, 100, 10, 140), (0, 1100, 10, 1140), (0, 2000, 10, 2040)], H)
        self.assertEqual(c[0], (0.0, 1098))
        self.assertEqual(c[1], (1098, 1098 + H))
        # rien de libre dans le dernier quart de page : coupe à la hauteur de la page
        self.assertEqual(bandes([(0, 0, 10, 5000)], H)[0], (0.0, H))
        self.assertEqual(len(bandes([(0, 0, 10, 5000)], H)), 5)

    def test_pdf_pages_a4_successives(self):
        from PySide6.QtPdf import QPdfDocument
        with tempfile.TemporaryDirectory() as d:
            nb = m.Notebook.create("Export", Path(d))
            nb.pages[0].strokes.append(trait(80, 200, 500, 210))
            p = nb.add_page("lignes", infinite=True)
            for y in (150, 1100, 1700, 2600, 3200):
                p.strokes.append(trait(80, y, 600, y + 30))
            p.formulas.append(m.Formula(r"\lim_{x \to 0} \frac{\sin x}{x} = 1", 100, 2400))
            p.grow_to(600, 3232)
            large = nb.add_page("blanc", infinite=True)                 # élargie : réduite à la largeur A4
            large.strokes.append(trait(80, 100, 1150, 100))
            large.grow_to(1180, 500)
            nb.save()
            out = Path(d) / "export.pdf"
            export_pdf(nb, out, None)
            doc = QPdfDocument(None)
            doc.load(str(out))
            # A4 (1) + page infinie jusqu'à y ≈ 3232, coupée en 0 → 1096 (au-dessus de la ligne de y = 1100),
            # 1096 → 2219, 2219 → 3342 (3) + page élargie (1)
            self.assertEqual(doc.pageCount(), 5)
            for i in range(doc.pageCount()):
                s = doc.pagePointSize(i)
                self.assertAlmostEqual(s.width(), 595.3, delta=1.5)
                self.assertAlmostEqual(s.height(), 841.9, delta=1.5)
            pages_avec_lim = [i for i in range(doc.pageCount()) if "lim" in doc.getAllText(i).text()]
            self.assertEqual(pages_avec_lim, [3])                       # y = 2400 : 3e bande de la page infinie
            # la ligne de y = 1100 est entière en haut de la 2e page de la page infinie (pas coupée en deux)
            from PySide6.QtCore import QSize
            from PySide6.QtGui import QColor
            img = doc.render(2, QSize(397, 562))                       # moitié de l'A4 : 1 px = 2 unités
            encre = [y for y in range(0, 40) for x in range(40, 300, 4)
                     if img.pixelColor(x, y).lightness() < 120]
            self.assertTrue(encre, "le trait de y = 1100 doit être en haut de la page")


if __name__ == "__main__":
    unittest.main()
