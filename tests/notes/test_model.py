"""Tests du modèle de SMOKY NOTES : python3 -m unittest discover -s tests/notes"""
import json, os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, os.environ.get("SMOKY_NOTES_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-notes")))
from smoky_notes import model as m


def trait(x0, y0, x1, y1, n=10, tool="stylo"):
    return m.Stroke(tool, "#ffffff", 2.0, [(x0 + (x1 - x0) * i / (n - 1), y0 + (y1 - y0) * i / (n - 1), 0.5) for i in range(n)])


class Modele(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_cahier_aller_retour(self):
        nb = m.Notebook.create("Maths L1", self.root)
        nb.pages[0].strokes.append(trait(10, 10, 100, 10))
        nb.pages[0].dirty = True
        p2 = nb.add_page("quadrillage")
        p2.strokes.append(trait(0, 0, 50, 50, tool="surligneur"))
        nb.save()
        nb2 = m.Notebook.open(nb.path)
        self.assertEqual(nb2.name, "Maths L1")
        self.assertEqual([p.background for p in nb2.pages], ["lignes", "quadrillage"])
        self.assertEqual(nb2.pages[1].strokes[0].tool, "surligneur")
        self.assertEqual(len(nb2.pages[0].strokes[0].points), 10)
        self.assertEqual(m.list_notebooks(self.root)[0][1], "Maths L1")

    def test_noms_en_double_et_caracteres(self):
        a = m.Notebook.create("Cours/Physique", self.root)
        b = m.Notebook.create("Cours/Physique", self.root)
        self.assertNotEqual(a.path, b.path)
        self.assertTrue(a.path.name.startswith("CoursPhysique"))

    def test_fichier_abime_utilise_la_sauvegarde(self):
        nb = m.Notebook.create("Test", self.root)
        nb.pages[0].strokes.append(trait(0, 0, 10, 10)); nb.pages[0].dirty = True
        nb.save()
        nb.pages[0].strokes.append(trait(0, 0, 20, 20)); nb.pages[0].dirty = True
        nb.save()  # la version à 1 trait passe en .bak
        f = nb.path / f"page-{nb.pages[0].id}.json"
        f.write_text("{ cassé")
        self.assertEqual(len(m.Notebook.open(nb.path).pages[0].strokes), 1)

    def test_gomme_et_annulation(self):
        page = m.Page("a")
        s1, s2, s3 = trait(0, 0, 100, 0), trait(0, 50, 100, 50), trait(0, 100, 100, 100)
        page.strokes += [s1, s2, s3]
        h = m.History()
        g = []
        g.append(("suppr", page, m.erase_at(page, 50, 1, 3)))
        g.append(("suppr", page, m.erase_at(page, 50, 99, 3)))
        h.push(("groupe", page, g))
        self.assertEqual(page.strokes, [s2])
        h.undo()
        self.assertEqual(page.strokes, [s1, s2, s3])
        h.redo()
        self.assertEqual(page.strokes, [s2])

    def test_lasso_et_deplacement(self):
        page = m.Page("a")
        page.strokes += [trait(10, 10, 40, 40), trait(200, 200, 260, 260)]
        poly = [(0, 0), (60, 0), (60, 60), (0, 60)]
        idx = m.lasso_select(page.strokes, poly)
        self.assertEqual(idx, [0])
        h = m.History()
        action = ("deplace", page, idx, 100, 5)
        h._apply(action, False); h.push(action)
        self.assertAlmostEqual(page.strokes[0].points[0][0], 110)
        h.undo()
        self.assertAlmostEqual(page.strokes[0].points[0][0], 10)

    def test_epaisseur_et_lissage(self):
        self.assertAlmostEqual(m.pen_width(2, 1.0, "stylo"), 2.8)
        self.assertAlmostEqual(m.pen_width(2, 0.0, "stylo"), 0.8)
        self.assertEqual(m.pen_width(12, 0.1, "surligneur"), 12)
        pts = [(0, 0, .5), (0.1, 0, .5), (0.2, 0, .5), (5, 0, .5)]
        self.assertEqual(m.smooth_points(pts), [(0, 0, .5), (5, 0, .5)])

    def test_import_pdf(self):
        nb = m.Notebook.create("PDF", self.root)
        pdf = self.root / "cours.pdf"; pdf.write_bytes(b"%PDF-1.4 faux")
        pages = nb.import_pdf_file(pdf, 3)
        self.assertEqual(len(nb.pages), 3)  # la page vide de départ est remplacée
        self.assertEqual(pages[2].pdf_source, ("source-1.pdf", 2))
        nb.save()
        self.assertEqual(m.Notebook.open(nb.path).pages[1].pdf_source, ("source-1.pdf", 1))

    def test_gros_cahier_nombres_partages(self):
        """Un nombre qui revient (une décimale : il revient sans arrêt) n'est gardé qu'une fois : la mémoire d'un gros cahier
        est divisée par deux. Le ramasse-miettes, arrêté pendant l'ouverture, repart, même après un cahier illisible."""
        import gc
        if not gc.isenabled():                          # tests/lancer.py l'arrête pendant les tests
            gc.enable()
            self.addCleanup(gc.disable)
        nb = m.Notebook.create("Gros", self.root)
        for _ in range(2):
            nb.pages[-1].strokes = [trait(10.5, 20.5, 100.5, 20.5) for _ in range(3)]
            nb.pages[-1].dirty = True
            nb.add_page()
        nb.save()
        lu = m.Notebook.open(nb.path)
        self.assertEqual([[s.points for s in p.strokes] for p in lu.pages], [[[(round(x, 1), y, p) for x, y, p in s.points]
                         for s in page.strokes] for page in nb.pages])
        points = [pt for p in lu.pages for s in p.strokes for pt in s.points]
        self.assertEqual(len({id(v) for pt in points for v in pt}), len({v for pt in points for v in pt}))
        self.assertTrue(gc.isenabled())
        with self.assertRaises(OSError):
            m.Notebook.open(self.root / "absent")
        self.assertTrue(gc.isenabled())


if __name__ == "__main__":
    unittest.main()
