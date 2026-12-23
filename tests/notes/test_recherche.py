"""Recherche de SMOKY NOTES : noms des cahiers et des dossiers, texte des formules ; sans accents ni casse.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import io, os, sys, tempfile, time, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import etat_a_part  # noqa: E402,F401
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.environ.get("SMOKY_NOTES_LIB", str(ROOT / "system/usr/lib/smoky-notes")))
sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))

from smoky_notes import model as m
from smoky_notes import recherche as r

BASEL = r"\sum_{k=1}^{n} \frac{1}{k^2} \to \frac{\pi^2}{6}"
CARRE = r"\int_0^1 x^2\,dx = \frac{1}{3}"
MATRICE = r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}"


def remplir(root):
    def cahier(nom, formules, dossier=None):
        nb = m.Notebook.create(nom, root)
        nb.add_page(); nb.add_page()
        for i, s in formules:
            nb.pages[i].formulas.append(m.Formula(s, 100, 200))
            nb.pages[i].dirty = True
        nb.save()
        if dossier:
            fo = m.Folders.load(root)
            fo.place(nb.path, next((d["id"] for d in fo.folders if d["nom"] == dossier), None) or fo.create(dossier))
            fo.save()
        return nb
    return (cahier("Électricité – régimes transitoires", [(1, r"\tau = RC"), (2, CARRE)], "Physique S1"),
            cahier("Analyse numérique et optimisation – cours magistral", [(0, BASEL)], "Maths S1"),
            cahier("Algèbre", [(2, MATRICE)]))


class Texte(unittest.TestCase):
    def test_normaliser(self):
        self.assertEqual(r.normaliser("  ÉLECTRICITÉ   Œuvre d’été "), "electricite oeuvre d'ete")
        self.assertEqual(r.normaliser("x² ϕ"), "x2 φ")

    def test_formules(self):
        def trouve(q, s):
            return r.formule_correspond(r.normaliser(q), r.cle_formule(s))
        for q in ("somme", "sum", "\\sum", "∑", "pi", "π", "k^2", "k²", "frac", "FRACTION", "1/k2", "k=1", "k = 1"):
            self.assertTrue(trouve(q, BASEL), q)
        for q in ("integrale", "Intégrale", "∫", "x^{2}", "x²", "dx", "dx = 1/3"):
            self.assertTrue(trouve(q, CARRE), q)
        self.assertTrue(trouve("matrice", MATRICE))
        self.assertTrue(trouve("vitésse", r"v_0 = \text{Vitesse initiale}"))
        self.assertFalse(trouve("in", r"\sin x"))              # pas au milieu d'un mot
        self.assertFalse(trouve("matrice", CARRE))
        self.assertFalse(trouve("α", BASEL))

    def test_texte_clair(self):
        self.assertEqual(r.texte_clair(CARRE), "∫_0^1 x^2 dx = 1/3")
        self.assertEqual(r.texte_clair(r"\sqrt{x+1}"), "√(x + 1)")
        self.assertEqual(r.texte_clair(r"\frac{"), r.texte_clair(r"\frac{"))    # incomplète : jamais d'erreur
        self.assertTrue(r.texte_clair("\\"))


class Cahiers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.elec, self.ana, self.alg = remplir(self.root)
        self.index = r.IndexFormules()

    def lire(self):
        n = self.index.preparer(m.list_notebooks(self.root))
        while self.index.avancer():
            pass
        return n

    def noms(self, q):
        return [(b[1].split()[0], [i for i, _ in f]) for b, _d, f in
                r.chercher(m.list_notebooks(self.root), m.Folders.load(self.root), self.index, q)]

    def test_noms_dossiers_formules(self):
        self.assertEqual(self.lire(), 4)
        self.assertEqual(self.noms("electricite"), [("Électricité", [])])
        self.assertEqual(self.noms("REGIMES élec"), [("Électricité", [])])      # mots dans le désordre
        self.assertEqual(self.noms("maths"), [("Analyse", [])])                 # nom du dossier
        self.assertEqual(self.noms("maths cours"), [("Analyse", [])])
        self.assertEqual(self.noms("intégrale"), [("Électricité", [2])])
        self.assertEqual(self.noms("matrice"), [("Algèbre", [2])])
        self.assertEqual(self.noms("introuvable"), [])
        self.assertEqual(self.noms("   "), [])

    def test_relit_seulement_ce_qui_change_et_suit_l_ordre_des_pages(self):
        self.lire()
        self.assertEqual(self.lire(), 0)
        nb = m.Notebook.open(self.elec.path)
        nb.deplacer(nb.pages[2], 0)
        nb.save()
        self.assertEqual(self.lire(), 0)                        # aucune formule n'a changé
        self.assertEqual(self.noms("intégrale"), [("Électricité", [0])])
        nb.pages[0].formulas.clear()
        nb.pages[0].dirty = True
        nb.save()
        self.assertEqual(self.lire(), 1)
        self.assertEqual(self.noms("intégrale"), [])

    def test_fichier_de_formules_abime(self):
        for f in self.alg.path.glob("formules-*"):
            f.write_text("{ cassé")
        self.lire()
        self.assertEqual(self.noms("matrice"), [])
        self.assertEqual(self.noms("algebre"), [("Algèbre", [])])


class Fenetre(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from smoky_notes import main
        cls.app = QApplication.instance() or QApplication([])
        from PySide6.QtGui import QFontDatabase
        polices = ROOT / "system/usr/share/fonts/smoky"      # celles du dépôt, sinon celles de l'image
        for f in sorted((polices if polices.is_dir() else Path("/usr/share/fonts/smoky")).glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(f))
        cls.app.setStyleSheet(main.build_style(main.theme_tokens()))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.avant = os.environ.get("SMOKY_NOTES_DIR")
        os.environ["SMOKY_NOTES_DIR"] = cls.tmp.name
        remplir(Path(cls.tmp.name))
        m.Notebook.create("Intégrales <b>à revoir</b>")
        cls.win = main.NotesWindow()
        cls.win.resize(1536, 960)
        cls.win.show()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        os.environ.pop("SMOKY_NOTES_DIR") if cls.avant is None else os.environ.update(SMOKY_NOTES_DIR=cls.avant)
        cls.tmp.cleanup()

    def chercher(self, q):
        from PySide6.QtTest import QTest
        self.win.recherche.setText(q)
        fin = time.monotonic() + 5
        while (self.win._chercher_bientot.isActive() or self.win._lire_formules.isActive()) and time.monotonic() < fin:
            QTest.qWait(10)
        return [self.win.list.item(i) for i in range(self.win.list.count())]

    def test_resultats_puis_page(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from smoky_ui.capture import defauts_widgets
        win = self.win
        items = self.chercher("integrale")
        # balises montrées telles quelles ; le nom tient à 4 px près avec Inter, il peut être coupé avec une autre police
        self.assertEqual(items[0].data(Qt.AccessibleTextRole), "Intégrales <b>à revoir</b>, 1 page")
        self.assertRegex(items[0].text(), r"^Intégrales <b>à rev.*\n1 page$")
        self.assertNotIn("<b>", items[0].toolTip())             # infobulle échappée : montrée telle quelle
        f = next(it for it in items if it.data(win.ROLE_PAGE) is not None)
        self.assertEqual(f.text(), "∫_0^1 x^2 dx = 1/3\nPage 3")
        self.assertEqual(f.data(Qt.AccessibleTextRole),
                         "Formule ∫_0^1 x^2 dx = 1/3, page 3 de Électricité – régimes transitoires")
        self.assertEqual(defauts_widgets(win, sortie=io.StringIO()), [])
        shot = os.environ.get("SMOKY_NOTES_CAPTURE_RECHERCHE")
        if shot:
            win.grab().save(shot)
        win.list_clicked(f)                                     # une formule : son cahier, à sa page
        self.assertEqual(win.nb.name, "Électricité – régimes transitoires")
        self.assertIs(win.position()[0], win.nb.pages[2])
        self.assertAlmostEqual(win.scroll.verticalScrollBar().value(), win.pages[2].y() - 12, delta=1)
        self.assertTrue(win.recherche.text())                   # les résultats restent : on peut essayer le suivant
        # clavier : Bas va dans la liste, Entrée ouvre, Échap efface et rend tous les cahiers
        self.chercher("algebre")
        win.recherche.setFocus()
        QTest.keyClick(win.recherche, Qt.Key_Down)
        QTest.keyClick(win.list, Qt.Key_Return)
        self.assertEqual(win.nb.name, "Algèbre")
        self.chercher("matrice")
        QTest.keyClick(win.recherche, Qt.Key_Return)
        self.assertEqual(win.nb.name, "Algèbre")
        QTest.keyClick(win.recherche, Qt.Key_Escape)
        self.assertEqual(win.recherche.text(), "")
        self.assertGreaterEqual(len(self.chercher("")), 6)      # 4 cahiers et 2 dossiers

    def test_rien_trouve(self):
        items = self.chercher("zzz")
        self.assertEqual([it.text().split("\n")[0] for it in items], ["Aucun résultat"])
        nom = self.win.nb.name
        self.win.list_clicked(items[0])
        self.assertEqual(self.win.nb.name, nom)
        self.assertEqual(self.win.build_item_menu(items[0]).actions(), [])
        self.assertTrue(self.win.recherche.effacer.isVisible())
        self.win.recherche.effacer.click()
        self.assertEqual(self.win.recherche.text(), "")

    def test_formule_tapee_a_l_instant(self):
        win = self.win
        win.ask_formula = lambda *_a: (r"\oint \vec{B} = \mu_0 I", 28.0)
        win.edit_formula(win.pages[0], 100, 300, -1)
        del win.ask_formula
        items = self.chercher("mu_0")
        self.assertEqual(items[1].text().split("\n")[1], "Page 1")
        win.undo()
        win.save()                                              # l'enregistrement refait la recherche affichée
        self.assertEqual(self.chercher("mu_0")[0].text().split("\n")[0], "Aucun résultat")

    def test_page_deplacee_le_resultat_ouvre_la_bonne_page(self):
        win = self.win
        nb = m.Notebook.create("Mécanique")
        nb.add_page(); nb.add_page()
        nb.pages[0].formulas.append(m.Formula(r"\hbar\omega", 100, 200))
        nb.pages[0].dirty = True
        nb.save()
        win.open_notebook(nb.path)
        self.assertEqual([it.text().split("\n")[-1] for it in self.chercher("hbar") if it.data(win.ROLE_PAGE) is not None], ["Page 1"])
        win.ouvrir_vue()
        win.deplacer_page(0, 2)
        win.save()
        fin = time.monotonic() + 3
        while (win._chercher_bientot.isActive() or win._lire_formules.isActive()) and time.monotonic() < fin:
            self.app.processEvents()
        l = [win.list.item(i) for i in range(win.list.count())]
        self.assertEqual([it.data(win.ROLE_PAGE) for it in l if it.data(win.ROLE_PAGE) is not None], [2])


if __name__ == "__main__":
    unittest.main()
