"""Formules de SMOKY NOTES (v1.12) : analyse du LaTeX simple, mise en page, rien hors cadre, sauvegarde,
retour arrière ostree (la v1.11 rouvre un cahier avec formules sans planter ni rien perdre), fenêtre de saisie.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import importlib.util, io, json, os, sys, tempfile, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_NOTES_LIB", str(ROOT / "system/usr/lib/smoky-notes"))
sys.path.insert(0, LIB)
sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from smoky_notes import formule as fm
from smoky_notes import model as m

app = QApplication.instance() or QApplication([])

EXEMPLES = (
    r"\frac{-b \pm \sqrt{b^2-4ac}}{2a}",
    r"\sum_{i=1}^{n} i = \frac{n(n+1)}{2}",
    r"\int_0^1 x^2\,dx = \frac{1}{3}",
    r"\lim_{x \to 0} \frac{\sin x}{x} = 1",
    r"e^{i\pi} + 1 = 0",
    r"\vec{u} \cdot \vec{v} = \|u\| \|v\| \cos\theta",
    r"A = \begin{pmatrix} a & b \\ c & d \end{pmatrix}",
    r"\forall x \in \mathbb{R},\ f'(x) \geq 0 \Rightarrow f \text{ croissante}",
    r"\sqrt[3]{x} \neq \left( \frac{a}{b} \right)^{2}",
    r"|x| = \begin{cases} x & \text{si } x \ge 0 \\ -x & \text{sinon} \end{cases}",
    r"\binom{n}{k} = \frac{n!}{k!(n-k)!}",
    r"x_{i,j}^{n+1} \approx \hat{x} + \bar{z} + \tilde{y} + \dot{x} + \underline{w}",
    r"\prod_{k=1}^{n} \left[ 1 + \frac{1}{k^2} \right] \leq e^{\pi^2/6}",
    r"\oint_C \vec{F} \cdot d\vec{r} = \iint_S (\nabla \times \vec{F}) \cdot d\vec{S}",
    r"\det \begin{vmatrix} 1 & 2 \\ 3 & 4 \end{vmatrix} = -2",
    r"\operatorname{rg}(A) + \dim \ker A = n",
)


def encre(img, fond):
    """Pixels qui diffèrent nettement du fond."""
    pts = []
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if abs(c.red() - fond.red()) + abs(c.green() - fond.green()) + abs(c.blue() - fond.blue()) > 60:
                pts.append((x, y))
    return pts


class Analyse(unittest.TestCase):
    def test_fraction_exposant_indice(self):
        el, av = fm.analyser(r"\frac{a}{b} + x^2_i")
        self.assertEqual(av, [])
        self.assertIsInstance(el[0], fm.Frac)
        self.assertEqual(el[1], fm.Sym("+", "bin", "rm"))
        s = el[2]
        self.assertIsInstance(s, fm.Scripts)
        self.assertEqual(s.base, fm.Sym("x", "ord", "it"))
        self.assertEqual(s.sup, fm.Sym("2", "ord", "rm"))
        self.assertEqual(s.sub, fm.Sym("i", "ord", "it"))

    def test_racine_grec_fleches(self):
        el, av = fm.analyser(r"\sqrt[3]{\alpha} \to \Omega \Rightarrow \infty")
        self.assertEqual(av, [])
        self.assertIsInstance(el[0], fm.Racine)
        self.assertIsNotNone(el[0].indice)
        self.assertEqual([e.texte for e in el[1:]], ["→", "Ω", "⇒", "∞"])
        self.assertEqual(el[1].classe, "rel")

    def test_grands_operateurs(self):
        el, _ = fm.analyser(r"\sum_{i=1}^n \int_a^b \lim_{x\to 0} \sin")
        self.assertTrue(el[0].base.bornes)
        self.assertTrue(el[1].base.integrale)
        self.assertTrue(el[2].base.en_texte and el[2].base.bornes)
        self.assertTrue(el[3].en_texte)

    def test_matrice_et_cases(self):
        el, av = fm.analyser(r"\begin{pmatrix} 1 & 2 & 3 \\ 4 & 5 & 6 \\ \end{pmatrix}")
        self.assertEqual(av, [])
        self.assertEqual([len(l) for l in el[0].lignes], [3, 3])     # le \\ final n'ajoute pas de ligne
        el, av = fm.analyser(r"\begin{cases} 1 & x>0 \\ 0 & \text{sinon} \end{cases}")
        self.assertEqual((el[0].sorte, len(el[0].lignes)), ("cases", 2))
        self.assertEqual(el[0].lignes[1][1].elements[0], fm.Texte("sinon", "rm"))

    def test_texte_garde_ses_espaces_et_alphabets(self):
        el, _ = fm.analyser(r"\text{si x} \mathbb{R} \mathbf{v}")
        self.assertEqual(el, [fm.Texte("si x", "rm"), fm.Texte("ℝ", "rm"), fm.Texte("v", "bf")])

    def test_moins_et_prime(self):
        el, _ = fm.analyser("f'(x)-1")
        self.assertEqual(el[1], fm.Sym("′", "ord", "rm"))
        self.assertEqual(el[-2], fm.Sym("−", "bin", "rm"))      # vrai signe moins, pas le trait d'union

    def test_erreurs_tolerees_et_signalees(self):
        for source, morceau in ((r"\foo x", "\\foo"), (r"\frac{a}{b", "non fermée"), ("a}", "en trop"),
                                (r"x^", "manquant"), (r"\left( x", "\\right"), (r"\begin{pmatrix} a", "\\end")):
            with self.subTest(source=source):
                el, av = fm.analyser(source)
                self.assertTrue(any(morceau in a for a in av), av)
        self.assertEqual(fm.analyser(""), ([], []))

    def test_exemples_sans_avertissement(self):
        for s in EXEMPLES:
            with self.subTest(s=s):
                self.assertEqual(fm.analyser(s)[1], [])

    def test_palette_sans_avertissement(self):
        from smoky_notes.dialogue_formule import PALETTE
        for libelle, texte, _ in PALETTE:
            with self.subTest(bouton=libelle):
                source = "x" + texte.replace("¦", "y").replace("{}", "{z}")
                self.assertEqual(fm.analyser(source)[1], [], source)


class MiseEnPage(unittest.TestCase):
    def test_dimensions(self):
        w1, h1 = fm.dimensions("x", 28)
        wf, hf = fm.dimensions(r"\frac{a}{b}", 28)
        ws, hs = fm.dimensions(r"\sum_{i=1}^{n} i", 28)
        self.assertGreater(hf, 1.5 * h1)            # numérateur au-dessus, dénominateur dessous
        self.assertGreater(hs, 1.5 * h1)            # bornes de la somme dessus / dessous
        w2, h2 = fm.dimensions("x", 40)
        self.assertGreater(w2, w1)
        self.assertAlmostEqual(h2 / h1, 40 / 28, delta=0.05)
        self.assertGreater(fm.dimensions("abc", 28)[0], fm.dimensions("a", 28)[0])

    def test_exemples_dessines_sans_rien_hors_cadre(self):
        # aucune encre hors de la boîte de la formule (sinon elle serait coupée à l'écran et dans la sélection)
        fond = QColor("#1A1C22")
        for s in EXEMPLES + (r"\frac{\frac{1}{x}}{\sqrt{\frac{a}{b}}}", r"\sqrt[n]{x^{2^{k}}}"):
            with self.subTest(s=s):
                f = fm.formule(s, 28)
                ech, marge = 2.0, 30
                img = QImage(int(f.largeur * ech) + 2 * marge, int(f.hauteur * ech) + 2 * marge,
                             QImage.Format_ARGB32)
                img.fill(fond)
                p = QPainter(img)
                p.setRenderHint(QPainter.Antialiasing)
                f.dessiner(p, marge / ech, marge / ech, ech, QColor("#F2F2F4"))
                p.end()
                pts = encre(img, fond)
                self.assertGreater(len(pts), 50)
                xs, ys = [x for x, _ in pts], [y for _, y in pts]
                self.assertGreaterEqual(min(xs), marge - 1)
                self.assertGreaterEqual(min(ys), marge - 1)
                self.assertLessEqual(max(xs), marge + f.largeur * ech + 1)
                self.assertLessEqual(max(ys), marge + f.hauteur * ech + 1)


class Sauvegarde(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def cahier(self):
        nb = m.Notebook.create("Algèbre", self.root)
        page = nb.pages[0]
        page.strokes.append(m.Stroke("stylo", "auto", 2.6, [(10, 10, .5), (90, 40, .7)]))
        page.formulas.append(m.Formula(r"\frac{a}{b}", 100, 200, 28, "auto"))
        page.formulas.append(m.Formula(r"\sum_{i=1}^n i", 120, 400, 40, "#6ea8ff"))
        page.dirty = True
        nb.add_page("quadrillage")
        nb.save()
        return nb

    def test_aller_retour(self):
        nb = self.cahier()
        self.assertTrue((nb.path / f"formules-{nb.pages[0].id}.json").exists())
        self.assertFalse((nb.path / f"formules-{nb.pages[1].id}.json").exists())   # pas de fichier inutile
        nb2 = m.Notebook.open(nb.path)
        self.assertEqual(nb2.pages[0].formulas, nb.pages[0].formulas)
        self.assertEqual(len(nb2.pages[0].strokes), 1)
        self.assertEqual(nb2.pages[1].formulas, [])

    def test_fichier_abime_utilise_la_sauvegarde(self):
        nb = self.cahier()
        nb.pages[0].formulas.append(m.Formula("x^2", 0, 0)); nb.pages[0].dirty = True
        nb.save()                                  # la version à 2 formules passe en .bak
        (nb.path / f"formules-{nb.pages[0].id}.json").write_text("{ cassé")
        self.assertEqual(len(m.Notebook.open(nb.path).pages[0].formulas), 2)

    def test_toutes_supprimees_puis_page_supprimee(self):
        nb = self.cahier()
        nb.pages[0].formulas.clear(); nb.pages[0].dirty = True
        nb.save()
        self.assertEqual(m.Notebook.open(nb.path).pages[0].formulas, [])
        self.assertTrue(nb.pages[1].empty)
        page = nb.pages[0]
        nb.remove_page(page)
        self.assertFalse((nb.path / f"formules-{page.id}.json").exists())

    def test_historique(self):
        page = m.Page("a")
        f = m.Formula("x", 10, 10)
        h = m.History()
        for action in (("ajout_f", page, f), ("modif_f", page, 0, f, m.Formula("y", 10, 10)),
                       ("deplace", page, [], 5, 7, [0])):
            m.History._apply(action, False)
            h.push(action)
        self.assertEqual(page.formulas, [m.Formula("y", 15, 17)])
        h.undo()
        self.assertEqual(page.formulas, [m.Formula("y", 10, 10)])
        h.undo()
        self.assertEqual(page.formulas, [f])
        h.undo()
        self.assertEqual(page.formulas, [])
        h.redo(); h.redo(); h.redo()
        action = ("suppr_f", page, [(0, page.formulas[0])])
        m.History._apply(action, False); h.push(action)
        self.assertEqual(page.formulas, [])
        h.undo()
        self.assertEqual(page.formulas, [m.Formula("y", 15, 17)])

    def test_selection_au_lasso(self):
        boites = [(0, 0, 40, 20), (200, 200, 260, 240)]
        self.assertEqual(m.boxes_in_lasso(boites, [(-5, -5), (50, -5), (50, 30), (-5, 30)]), [0])

    def test_retour_arriere_vers_la_v1_11(self):
        # Smoky revient à la version précédente (rollback ostree) : l'ancienne Notes ouvre le cahier sans planter,
        # garde les traits, ignore les formules ; elle réécrit la page… et les formules sont toujours là ensuite.
        spec = importlib.util.spec_from_file_location("model_v1_11", Path(__file__).parent / "anciens/model_v1_11.py")
        ancien = importlib.util.module_from_spec(spec)
        sys.modules["model_v1_11"] = ancien          # requis par @dataclass
        spec.loader.exec_module(ancien)
        nb = self.cahier()
        vieux = ancien.Notebook.open(nb.path)
        self.assertEqual(len(vieux.pages), 2)
        self.assertEqual(len(vieux.pages[0].strokes), 1)
        vieux.pages[0].strokes.append(ancien.Stroke("stylo", "auto", 2.6, [(0, 0, .5), (5, 5, .5)]))
        vieux.pages[0].dirty = True
        vieux.save()
        self.assertEqual(ancien.list_notebooks(self.root)[0][1], "Algèbre")
        nb2 = m.Notebook.open(nb.path)
        self.assertEqual(len(nb2.pages[0].strokes), 2)
        self.assertEqual(nb2.pages[0].formulas, nb.pages[0].formulas)

    def test_json_lisible(self):
        nb = self.cahier()
        data = json.loads((nb.path / f"formules-{nb.pages[0].id}.json").read_text())
        self.assertEqual(data["formules"][0], {"src": r"\frac{a}{b}", "x": 100.0, "y": 200.0, "s": 28.0, "c": "auto"})


class Dialogue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtGui import QFontDatabase
        polices = Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky"))
        if not polices.is_dir():
            polices = ROOT / "system/usr/share/fonts/smoky"
        for f in sorted(polices.glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(f))
        from smoky_notes.main import build_style, theme_tokens
        app.setStyleSheet(build_style(theme_tokens()))
        cls.jetons = theme_tokens()

    def test_palette_insere_au_curseur(self):
        from PySide6.QtTest import QTest
        from smoky_notes.dialogue_formule import DialogueFormule
        d = DialogueFormule(self.jetons)
        d.show()
        frac = next(b for b in d.boutons_palette if b.text() == "a/b")
        frac.click()
        QTest.keyClicks(d.champ, "1")
        d.champ.setCursorPosition(d.champ.cursorPosition() + 2)
        QTest.keyClicks(d.champ, "n")
        self.assertEqual(d.champ.text(), r"\frac{1}{n}")
        self.assertTrue(d.valider_btn.isEnabled())
        d.valider()
        self.assertEqual(d.resultat, (r"\frac{1}{n}", fm.TAILLE_DEFAUT))
        d.close()

    def test_alerte_et_vide(self):
        from smoky_notes.dialogue_formule import DialogueFormule
        d = DialogueFormule(self.jetons)
        d.show()
        self.assertFalse(d.valider_btn.isEnabled())
        d.champ.setText(r"\foo")
        self.assertTrue(d.alerte.isVisible())
        self.assertIn("\\foo", d.alerte.text())
        d.close()

    def test_ergonomie_et_capture(self):
        from smoky_ui.capture import defauts_widgets
        from smoky_notes.dialogue_formule import DialogueFormule
        for police in ("Inter", "Nunito"):
            with self.subTest(police=police):
                ancienne = app.font()
                from PySide6.QtGui import QFont
                app.setFont(QFont(police))
                d = DialogueFormule(self.jetons, r"\int_0^1 x^2\,dx = \frac{1}{3}", 40, modification=True)
                d.show()
                app.processEvents()
                self.assertEqual(defauts_widgets(d, sortie=io.StringIO()), [])
                self.assertGreater(d.apercu.echelle, 0.5)
                img = d.grab()
                chemin = os.environ.get("SMOKY_NOTES_CAPTURE_FORMULE")
                if chemin and police == "Inter":
                    img.save(chemin)
                # la formule est bien dessinée dans l'aperçu (de l'encre claire au centre)
                ap = d.apercu.grab().toImage()
                self.assertGreater(len(encre(ap.scaled(ap.width() // 4, ap.height() // 4),
                                             QColor(self.jetons["raised"]))), 20)
                d.supprimer()
                self.assertEqual(d.resultat, "supprimer")
                d.close()
                app.setFont(ancienne)


if __name__ == "__main__":
    unittest.main()
