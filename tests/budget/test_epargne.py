"""SMOKY BUDGET : objectifs d'épargne (création, versements, retraits, progression, mensualité, fichier, fenêtre).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/budget
"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
LIB = os.environ.get("SMOKY_BUDGET_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-budget"))
sys.path.insert(0, LIB)
os.environ["SMOKY_BUDGET_TODAY"] = "2026-12-08"
from smoky_budget import model as m
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
sys.path.insert(0, next((str(d) for d in (Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-ui")))
from smoky_ui.capture import DEFAUTS          # tronqué, déborde, hors cadre, cible < 44
sys.path.insert(0, str(Path(__file__).resolve().parent))
from parallele import lancer_tous            # plusieurs fenêtres de capture à la fois

_FONTS = Path(__file__).resolve().parents[2] / "system/usr/share/fonts/smoky"
POLICES = {"SMOKY_FONTS_DIR": str(_FONTS), "SMOKY_POLICE": "maquette"} if _FONTS.is_dir() else {}


def fresh():
    d = tempfile.mkdtemp()
    return m.Budget.load(Path(d) / "budget.json")


def jeu_d_objectifs(b):
    """2 objectifs en cours (dont un avec date limite et un nom très long) et un atteint."""
    v = b.add_goal("Vacances d'été à Lisbonne avec les copains de la promo de licence", 120000, "2027-06", 30000)
    b.deposit(v.id, 4550, "2026-12-03")
    b.add_goal("Permis de conduire", 150000, initial=12345)
    o = b.add_goal("Ordinateur", 89900, "2026-11", 50000)
    b.deposit(o.id, 39900)
    return b


class Objectifs(unittest.TestCase):
    def test_creation(self):
        b = fresh()
        g = b.add_goal("  Vacances  ", 120000, "6/2027", 15000)
        self.assertEqual((g.name, g.target, g.deadline, g.created), ("Vacances", 120000, "2027-06", "2026-12-08"))
        self.assertEqual(g.saved, 15000)
        self.assertEqual(len(g.deposits), 1)
        self.assertEqual(b.find_goal(g.id), g)
        self.assertEqual(b.add_goal("Permis", 100000).deposits, [])          # rien de côté : aucun versement

    def test_creation_refusee(self):
        b = fresh()
        for args in (("", 1000), ("   ", 1000), ("X", 0), ("X", -5), ("X", 1000, "juin"), ("X", 1000, "2027-13"),
                     ("X", 1000, "", -1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                b.add_goal(*args)
        self.assertEqual(b.goals, [])

    def test_mois(self):
        self.assertEqual(m.parse_month("2027-06"), "2027-06")
        self.assertEqual(m.parse_month(" 2027-6 "), "2027-06")
        self.assertEqual(m.parse_month("06/2027"), "2027-06")
        for bad in ("", "2027", "2027-00", "13/2027", "juin 2027", "27-06"):
            self.assertIsNone(m.parse_month(bad), bad)
        self.assertEqual(m.months_between("2026-12", "2027-06"), 7)
        self.assertEqual(m.months_between("2026-12", "2026-12"), 1)
        self.assertEqual(m.months_between("2026-12", "2026-11"), 0)

    def test_versements_et_retraits(self):
        b = fresh()
        g = b.add_goal("Permis", 100000)
        b.deposit(g.id, 25000, "2026-12-01")
        b.deposit(g.id, 5000)
        self.assertEqual(g.saved, 30000)
        b.withdraw(g.id, 10000)
        self.assertEqual(g.saved, 20000)
        self.assertEqual([d["amount"] for d in g.deposits], [25000, 5000, -10000])
        self.assertEqual(g.deposits[0]["date"], "2026-12-01")
        self.assertEqual(g.deposits[1]["date"], "2026-12-08")

    def test_retrait_jamais_negatif(self):
        b = fresh()
        g = b.add_goal("Permis", 100000, initial=3000)
        with self.assertRaises(ValueError):
            b.withdraw(g.id, 3001)
        self.assertEqual((g.saved, len(g.deposits)), (3000, 1))              # rien n'a bougé
        b.withdraw(g.id, 3000)
        self.assertEqual(g.saved, 0)
        with self.assertRaises(ValueError):
            b.withdraw(g.id, 1)
        for bad in (0, -100):
            with self.assertRaises(ValueError):
                b.deposit(g.id, bad)
            with self.assertRaises(ValueError):
                b.withdraw(g.id, bad)
        with self.assertRaises(ValueError):
            b.deposit("inconnu", 100)

    def test_progression(self):
        b = fresh()
        g = b.add_goal("Ordi", 90000, initial=30000)
        s = b.goal_status(g)
        self.assertEqual((s["saved"], s["remaining"], s["percent"]), (30000, 60000, 33))
        self.assertAlmostEqual(s["ratio"], 1 / 3)
        self.assertFalse(s["reached"])
        b.deposit(g.id, 59999)
        self.assertEqual(b.goal_status(g)["percent"], 99)                    # jamais 100 % avant d'y être
        b.deposit(g.id, 5000)
        s = b.goal_status(g)
        self.assertTrue(s["reached"])
        self.assertEqual((s["remaining"], s["percent"], s["ratio"]), (0, 100, 1.0))

    def test_mensualite_conseillee(self):
        b = fresh()
        g = b.add_goal("Vacances", 100000, "2027-06", 30000)                 # 700 € en 7 mois (déc. → juin)
        s = b.goal_status(g)
        self.assertEqual((s["months_left"], s["per_month"]), (7, 10000))
        g2 = b.add_goal("Concert", 10000, "2027-02")                         # 100 € en 3 mois : 33,34 €
        self.assertEqual(b.goal_status(g2)["per_month"], 3334)
        g3 = b.add_goal("Cadeau", 5000, "2026-12")                           # ce mois-ci : tout
        self.assertEqual(b.goal_status(g3)["per_month"], 5000)
        g4 = b.add_goal("Permis", 150000)                                    # sans date limite
        self.assertEqual((b.goal_status(g4)["months_left"], b.goal_status(g4)["per_month"]), (0, 0))
        self.assertEqual(b.goals_summary()["per_month"], 10000 + 3334 + 5000)

    def test_date_limite_depassee(self):
        b = fresh()
        g = b.add_goal("Ordi", 90000, "2026-11", 50000)
        s = b.goal_status(g)
        self.assertTrue(s["overdue"])
        self.assertEqual(s["per_month"], 0)
        b.deposit(g.id, 40000)
        self.assertFalse(b.goal_status(g)["overdue"])                         # atteint : plus « dépassé »
        self.assertTrue(b.goal_status(g)["reached"])

    def test_ordre_et_suppression(self):
        b = jeu_d_objectifs(fresh())
        noms = [g.name for g in b.sorted_goals()]
        self.assertEqual(noms[0][:8], "Vacances")
        self.assertEqual(noms[1:], ["Permis de conduire", "Ordinateur"])     # l'atteint à la fin
        self.assertEqual(b.goals_summary()["reached"], 1)
        ordi = b.goals[2]
        self.assertTrue(b.remove_goal(ordi.id))
        self.assertFalse(b.remove_goal(ordi.id))
        self.assertEqual(len(b.goals), 2)


class FichierEpargne(unittest.TestCase):
    """Objectifs dans epargne.json, à côté de budget.json : une ancienne version de Budget (retour arrière
    ostree) réécrit budget.json sans les connaître, elle ne doit pas pouvoir les effacer."""

    def test_aller_retour(self):
        b = jeu_d_objectifs(fresh())
        b.add(m.EXPENSE, 330, "Resto & CROUS", "RU")
        b.save()
        again = m.Budget.load(b.path)
        self.assertEqual([(g.id, g.name, g.target, g.deadline, g.saved, g.deposits) for g in again.goals],
                         [(g.id, g.name, g.target, g.deadline, g.saved, g.deposits) for g in b.goals])
        self.assertEqual(len(again.operations), 1)
        data = json.loads(b.goals_path.read_text())
        self.assertEqual(data["format"], m.FORMAT)
        self.assertNotIn("saved", data["goals"][0])                           # toujours recalculé des versements

    def test_fichier_separe(self):
        b = jeu_d_objectifs(fresh())
        b.save()
        self.assertEqual(b.goals_path, b.path.parent / "epargne.json")
        self.assertEqual(len(json.loads(b.goals_path.read_text())["goals"]), 3)
        self.assertNotIn("goals", json.loads(b.path.read_text()))              # budget.json sans objectifs
        self.assertEqual(b.goals_path.stat().st_mode, b.path.stat().st_mode)   # mêmes droits

    def test_retour_arriere_ancien_code(self):
        b = jeu_d_objectifs(fresh())
        b.add(m.EXPENSE, 330, "Resto & CROUS", "RU")
        b.save()
        # l'ancienne version de Budget relit puis réécrit budget.json avec ses seules clés
        ancien = json.loads(b.path.read_text())
        ancien = {k: ancien[k] for k in ("format", "operations", "recurring", "budgets")}
        ancien["operations"].append({"id": "x1", "date": "2026-12-09", "amount": 500, "kind": "depense",
                                     "category": "Courses", "label": "", "recurring": ""})
        b.path.write_text(json.dumps(ancien))
        again = m.Budget.load(b.path)
        self.assertEqual([g.name for g in again.goals], [g.name for g in b.goals])   # objectifs toujours là
        self.assertEqual(len(again.operations), 2)

    def test_migration_depuis_la_cle_goals(self):
        b = fresh()
        b.path.parent.mkdir(parents=True, exist_ok=True)
        b.path.write_text(json.dumps({"format": 1, "operations": [], "recurring": [], "budgets": {},
                                      "goals": [{"id": "a", "name": "Permis", "target": 100000, "deadline": "2027-06",
                                                 "deposits": [{"id": "d", "date": "2026-12-01", "amount": 2500}]}]}))
        self.assertFalse(b.goals_path.exists())
        old = m.Budget.load(b.path)
        self.assertEqual([(g.name, g.saved, g.deadline) for g in old.goals], [("Permis", 2500, "2027-06")])
        old.save()
        self.assertEqual(json.loads(b.goals_path.read_text())["goals"][0]["name"], "Permis")
        self.assertNotIn("goals", json.loads(b.path.read_text()))
        self.assertEqual(len(m.Budget.load(b.path).goals), 1)

    def test_epargne_prioritaire_sur_la_cle_goals(self):
        # epargne.json existe (même vide) : une vieille clé « goals » de budget.json ne ressuscite rien
        b = fresh()
        b.add_goal("Permis", 100000)
        b.save()
        b.remove_goal(b.goals[0].id)
        b.save()
        data = json.loads(b.path.read_text())
        data["goals"] = [{"id": "z", "name": "Fantôme", "target": 1000}]
        b.path.write_text(json.dumps(data))
        self.assertEqual(m.Budget.load(b.path).goals, [])

    def test_ancien_fichier_sans_objectifs(self):
        b = fresh()
        b.path.parent.mkdir(parents=True, exist_ok=True)
        b.path.write_text(json.dumps({"format": 1, "operations": [], "recurring": [], "budgets": {"Courses": 18000}}))
        old = m.Budget.load(b.path)
        self.assertEqual((old.goals, old.budgets), ([], {"Courses": 18000}))
        old.add_goal("Permis", 100000)
        old.save()
        self.assertEqual(len(json.loads(b.goals_path.read_text())["goals"]), 1)

    def test_copie_de_secours(self):
        b = fresh()
        b.add_goal("Permis", 100000, initial=2000)
        b.save(); b.save()
        self.assertTrue(b.goals_path.with_suffix(".json.bak").is_file())
        b.goals_path.write_text("{abîmé")
        self.assertEqual(m.Budget.load(b.path).goals[0].saved, 2000)          # relu depuis epargne.json.bak
        b.goals_path.unlink()
        self.assertEqual(m.Budget.load(b.path).goals[0].saved, 2000)
        b.path.write_text("{abîmé")                                             # budget.json abîmé : objectifs intacts
        self.assertEqual(len(m.Budget.load(b.path).goals), 1)

    def test_objectif_abime_ignore(self):
        b = fresh()
        b.path.parent.mkdir(parents=True, exist_ok=True)
        b.goals_path.write_text(json.dumps({"format": 1, "goals": [
            {"id": "a", "name": "Bon", "target": 1000, "deposits": [{"date": "2026-12-01", "amount": 300}], "futur": 1},
            {"id": "b", "name": "Sans montant"},
            {"id": "c", "name": "Montant illisible", "target": "beaucoup"}]}))
        goals = m.Budget.load(b.path).goals
        self.assertEqual([(g.name, g.saved) for g in goals], [("Bon", 300)])

    def test_csv_inchange(self):
        b = jeu_d_objectifs(fresh())
        b.add(m.EXPENSE, 1250, "Courses", "Leclerc", "2026-12-03")
        self.assertEqual(b.csv("2026-12").splitlines(),
                         ["Date;Type;Catégorie;Libellé;Montant (€);Compte",
                          "2026-12-03;Dépense;Courses;Leclerc;-12,50;Compte courant"])


class LienQml(unittest.TestCase):
    """Le Backend (sans fenêtre) : messages et textes envoyés à la page Épargne."""
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QCoreApplication
        cls.qapp = QCoreApplication.instance() or QCoreApplication([])
        from smoky_budget import app
        cls.app = app

    def backend(self):
        return self.app.Backend(fresh())

    def test_creer_verser_retirer(self):
        k = self.backend()
        self.assertFalse(k.addGoal("", "100", "", ""))
        self.assertIn("nom", k.message)
        self.assertFalse(k.addGoal("Permis", "beaucoup", "", ""))
        self.assertFalse(k.addGoal("Permis", "1 000", "juin", ""))
        self.assertIn("Date limite illisible", k.message)
        self.assertTrue(k.addGoal("Permis", "1 000", "2027-06", "100"))
        self.assertEqual(k.message, f"Objectif « Permis » créé : {m.euros(100000)}")
        gid = k.goals[0]["id"]
        self.assertFalse(k.moveGoal(gid, "200", True))                        # plus que les 100 € de côté
        self.assertIn("il n'y a que 100,00 €", k.message)
        self.assertTrue(k.moveGoal(gid, "50", True))
        self.assertTrue(k.moveGoal(gid, "950", False))
        self.assertEqual(k.message, "Objectif « Permis » atteint !")
        g = k.goals[0]
        self.assertEqual((g["progress"], g["percent"], g["reached"]), (f"{m.euros(100000)} sur {m.euros(100000)}", "100 %", True))
        self.assertTrue(m.Budget.load(k.b.path).goals)                        # enregistré (epargne.json)
        self.assertTrue(k.b.goals_path.is_file())
        k.removeGoal(gid)
        self.assertEqual(k.goals, [])

    def test_conseils(self):
        k = self.backend()
        jeu_d_objectifs(k.b)
        conseils = [g["advice"] for g in k.goals]
        self.assertEqual(conseils[0], "Encore 854,50 € : 122,08 € par mois jusqu'à fin juin 2027 (7 mois)")
        self.assertEqual(conseils[1], f"Encore {m.euros(137655)} à mettre de côté, sans date limite")
        self.assertEqual(conseils[2], "Objectif atteint")
        self.assertEqual(k.goalsSummary["saved"], m.euros(34550 + 12345 + 89900))
        self.assertEqual(k.goalsSummary["perMonth"], "122,08 €")
        g = k.b.add_goal("Concert", 5000, "2026-10")
        self.assertIn("Date limite dépassée (octobre 2026) : il manque encore 50,00 €",
                      [x["advice"] for x in k.goals])


class FenetreEpargne(unittest.TestCase):
    def env(self, d, page, largeur, police, shot=None):
        return {**os.environ, "SMOKY_MULTI_INSTANCE": "1", "SMOKY_BUDGET_DIR": d, "QT_QPA_PLATFORM": "offscreen",
                "SMOKY_BUDGET_SCREENSHOT": shot or str(Path(d) / "b.png"), "SMOKY_BUDGET_PAGE": page,
                "SMOKY_BUDGET_WIDTH": str(largeur), "PYTHONPATH": LIB, "HOME": d, **POLICES,
                **({"SMOKY_POLICE": police} if POLICES else {})}

    def test_rien_de_coupe_avec_des_objectifs(self):
        # Largeurs du Z13 à 125 % (770 : tablette, onglets en haut ; 960 ; 1180) et les deux polices
        cas = [(l, f) for l in (770, 960, 1180) for f in ("maquette", "classique")]
        envs, shots = [], []
        for largeur, police in cas:
            d = tempfile.mkdtemp()
            b = jeu_d_objectifs(m.Budget.load(Path(d) / "budget.json"))
            b.save()
            shot = os.environ.get("SMOKY_BUDGET_EPARGNE_CAPTURE") if (largeur, police) == (1180, "maquette") else None
            shots.append(shot or str(Path(d) / "b.png"))
            envs.append(self.env(d, "epargne", largeur, police, shot))
        for (largeur, police), shot, r in zip(cas, shots, lancer_tous(envs)):
            with self.subTest(largeur=largeur, police=police):
                log = "\n".join(l for l in r.stderr.splitlines() if "propagateSizeHints" not in l)
                self.assertEqual(r.returncode, 0, log)
                self.assertNotRegex(log, r"qml.*(Error|Unable)|TypeError|ReferenceError", log)
                self.assertTrue(Path(shot).is_file(), log[-1500:])
                coupes = [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]
                self.assertEqual(coupes, [], f"défauts à {largeur} px sur la page Épargne ({police})")

    def test_page_vide(self):
        largeurs = (770, 1180)
        for largeur, r in zip(largeurs, lancer_tous([self.env(tempfile.mkdtemp(), "epargne", l, "maquette") for l in largeurs])):
            with self.subTest(largeur=largeur):
                self.assertEqual(r.returncode, 0, r.stderr)
                coupes = [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]
                self.assertEqual(coupes, [], f"défauts à {largeur} px sur la page Épargne vide")

if __name__ == "__main__":
    unittest.main()
