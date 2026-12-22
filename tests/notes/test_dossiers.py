"""Dossiers de cahiers et transformations du lasso (SMOKY NOTES v1.13) : modèle seul, sans fenêtre.
Le rangement vit dans dossiers.json : les cahiers ne bougent pas sur le disque, la v1.11 (retour arrière ostree)
les liste et les ouvre tous.
    python3 -m unittest discover -s tests/notes
"""
import importlib.util, json, os, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, os.environ.get("SMOKY_NOTES_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-notes")))
from smoky_notes import model as m


def ancien_modele():
    spec = importlib.util.spec_from_file_location("model_v1_11", Path(__file__).parent / "anciens/model_v1_11.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["model_v1_11"] = mod              # requis par @dataclass
    spec.loader.exec_module(mod)
    return mod


class Dossiers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.a = m.Notebook.create("Analyse", self.root)
        self.b = m.Notebook.create("Algèbre", self.root)
        self.c = m.Notebook.create("Physique", self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_ranger_enregistrer_relire(self):
        fo = m.Folders.load(self.root)
        self.assertEqual(fo.folders, [])
        maths = fo.create("Maths")
        fo.create("Vide")
        fo.place(self.a.path, maths)
        fo.place(self.b.path, maths)
        fo.set_open(maths, False)
        fo.save()
        fo2 = m.Folders.load(self.root)
        self.assertEqual(fo2.folder_of(self.a.path), maths)
        self.assertIsNone(fo2.folder_of(self.c.path))
        self.assertFalse(fo2.get(maths)["ouvert"])
        arbre = fo2.tree(m.list_notebooks(self.root))
        self.assertEqual([(d["nom"] if d else None, sorted(b[1] for b in books)) for d, books in arbre],
                         [("Maths", ["Algèbre", "Analyse"]), ("Vide", []), (None, ["Physique"])])
        # tous les cahiers apparaissent une et une seule fois
        self.assertEqual(sum(len(books) for _, books in arbre), 3)

    def test_renommer_et_supprimer_sans_perdre_de_cahier(self):
        fo = m.Folders.load(self.root)
        f = fo.create("Semestre 1")
        fo.place(self.a.path, f)
        fo.rename(f, "  S1  ")
        self.assertEqual(fo.get(f)["nom"], "S1")
        fo.rename(f, "   ")                        # nom vide : refusé
        self.assertEqual(fo.get(f)["nom"], "S1")
        self.assertEqual(fo.delete(f), [self.a.path.name])
        fo.save()
        arbre = m.Folders.load(self.root).tree(m.list_notebooks(self.root))
        self.assertEqual(arbre[-1][0], None)
        self.assertEqual(len(arbre[-1][1]), 3)       # le cahier est revenu à la racine
        self.assertTrue((self.a.path / "notebook.json").exists())

    def test_dossier_inconnu_ou_cahier_disparu(self):
        fo = m.Folders.load(self.root)
        f = fo.create("X")
        fo.place(self.a.path, f)
        fo.places[self.b.path.name] = "inexistant"
        fo.place(self.c.path, "inexistant")          # refusé : reste à la racine
        self.assertIsNone(fo.folder_of(self.b.path))
        self.assertIsNone(fo.folder_of(self.c.path))
        fo.places["cahier-efface"] = f
        fo.save()
        data = json.loads((self.root / "dossiers.json").read_text())
        self.assertEqual(data["rangement"], {self.a.path.name: f})

    def test_fichier_abime_utilise_la_sauvegarde(self):
        fo = m.Folders.load(self.root)
        f = fo.create("Maths")
        fo.place(self.a.path, f)
        fo.save()
        fo.create("Autre")
        fo.save()                                   # la version à un dossier passe en .bak
        (self.root / "dossiers.json").write_text("{ cassé")
        fo2 = m.Folders.load(self.root)
        self.assertEqual([d["nom"] for d in fo2.folders], ["Maths"])
        self.assertEqual(fo2.folder_of(self.a.path), f)
        (self.root / "dossiers.json.bak").write_text("[]")
        self.assertEqual(m.Folders.load(self.root).folders, [])   # tout abîmé : pas de dossiers, rien ne plante

    def test_retour_arriere_vers_la_v1_11(self):
        # l'ancienne Notes ignore dossiers.json (et sa copie .bak) : elle liste et ouvre tous les cahiers
        fo = m.Folders.load(self.root)
        f = fo.create("Maths")
        fo.place(self.a.path, f)
        fo.place(self.b.path, f)
        fo.save()
        fo.save()                                   # crée aussi dossiers.json.bak
        self.assertTrue((self.root / "dossiers.json.bak").exists())
        ancien = ancien_modele()
        livres = ancien.list_notebooks(self.root)
        self.assertEqual(sorted(b[1] for b in livres), ["Algèbre", "Analyse", "Physique"])
        for path, *_ in livres:
            self.assertEqual(len(ancien.Notebook.open(path).pages), 1)
        # l'ancienne version crée un cahier : la nouvelle le voit, à la racine, et garde le rangement
        nouveau = ancien.Notebook.create("Chimie", self.root)
        fo2 = m.Folders.load(self.root)
        self.assertIsNone(fo2.folder_of(nouveau.path))
        self.assertEqual(fo2.folder_of(self.a.path), f)


class Transformations(unittest.TestCase):
    def test_redimensionner(self):
        s = m.Stroke("stylo", "auto", 2.0, [(10, 10, .3), (30, 20, .9)])
        g = m.scaled_stroke(s, 10, 10, 2.0)
        self.assertEqual(g.points, [(10, 10, .3), (50, 30, .9)])    # pression inchangée
        self.assertEqual(g.width, 4.0)
        f = m.scaled_formula(m.Formula("x", 20, 30, 28), 10, 10, 0.5)
        self.assertEqual((f.x, f.y, f.size), (15, 20, 14))

    def test_remplace_annuler_retablir(self):
        page = m.Page("a")
        s = m.Stroke("stylo", "auto", 2.0, [(10, 10, .5), (30, 20, .5)])
        f = m.Formula("x", 20, 30)
        page.strokes.append(s)
        page.formulas.append(f)
        h = m.History()
        action = ("remplace", page, [(0, s, m.scaled_stroke(s, 10, 10, 3))], [(0, f, m.scaled_formula(f, 10, 10, 3))])
        m.History._apply(action, False)
        h.push(action)
        self.assertEqual(page.formulas[0].size, 84)
        h.undo()
        self.assertIs(page.strokes[0], s)            # l'objet d'origine exact, sans dérive de calcul
        self.assertIs(page.formulas[0], f)
        h.redo()
        self.assertEqual(page.strokes[0].width, 6.0)

    def test_annuler_un_double_retire_le_double(self):
        # un double collé pile au même endroit est égal à l'original : annuler doit retirer le double, pas l'original
        page = m.Page("a")
        s = m.Stroke("stylo", "auto", 2.0, [(10, 10, .5)])
        page.strokes.append(s)
        double = s.moved(0, 0)
        h = m.History()
        action = ("groupe", page, [("ajout", page, double)])
        m.History._apply(action, False)
        h.push(action)
        h.undo()
        self.assertEqual(len(page.strokes), 1)
        self.assertIs(page.strokes[0], s)


if __name__ == "__main__":
    unittest.main()
