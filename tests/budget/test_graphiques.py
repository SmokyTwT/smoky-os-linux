"""SMOKY BUDGET : page Graphiques (revenus et dépenses sur 6 ou 12 mois, dépenses par catégorie), lecture seule.
    python3 -m unittest discover -s tests/budget
"""
import os, sys, tempfile, unittest
from pathlib import Path
LIB = os.environ.get("SMOKY_BUDGET_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-budget"))
sys.path.insert(0, LIB)
os.environ["SMOKY_BUDGET_TODAY"] = "2026-12-08"
from smoky_budget import model as m


def fresh():
    d = tempfile.mkdtemp()
    return m.Budget.load(Path(d) / "budget.json")


def une_annee(b):
    """Un an d'étudiant (janv. → déc. 2026) : loyer et bourse fixes, un job variable, toutes les catégories de
    dépenses, un livret et des virements (qui ne comptent jamais), une catégorie d'une autre version (« Logement »)."""
    b.add_recurring("Loyer résidence universitaire CROUS bâtiment B", 64850, m.EXPENSE, "Loyer", 5, "2026-01")
    b.add_recurring("Bourse CROUS échelon 4", 45000, m.INCOME, "Bourse", 5, "2026-01")
    b.apply_recurring()
    livret = b.add_account("Livret A", 120000)
    cats = [c for c, _ in m.EXPENSE_CATEGORIES if c != "Loyer"]
    for mois in range(1, 13):
        for i, c in enumerate(cats):
            b.add(m.EXPENSE, 1000 + 731 * ((mois * 7 + i * 3) % 11), c, "", f"2026-{mois:02d}-0{1 + i % 8}")
        b.add(m.INCOME, 20000 + 12345 * (mois % 5), "Job", "Job étudiant bibliothèque", f"2026-{mois:02d}-03",
              account=livret.id if mois % 2 else m.PRINCIPAL)
        b.transfer(m.PRINCIPAL, livret.id, 15000, f"2026-{mois:02d}-07", "Épargne du mois")
    b.add(m.EXPENSE, 123456, "Logement", "Caution", "2026-11-02")
    return b


class Calculs(unittest.TestCase):
    def test_mois_par_mois(self):
        b = fresh()
        b.add(m.EXPENSE, 1250, "Courses", "", "2026-12-03")
        b.add(m.INCOME, 45000, "Bourse", "", "2026-12-05")
        b.add(m.EXPENSE, 700, "Sorties", "", "2026-10-31")
        b.add(m.EXPENSE, 999, "Courses", "", "2026-06-30")                     # avant la période de 6 mois
        b.add(m.INCOME, 5000, "Job", "", "2027-01-02")                         # après
        livret = b.add_account("Livret A")
        b.transfer(m.PRINCIPAL, livret.id, 30000, "2026-12-06")                # ni dépense ni revenu
        t = b.monthly_totals("2026-12", 6)
        self.assertEqual([x["key"] for x in t], ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"])
        self.assertEqual([(x["income"], x["expense"]) for x in t],
                         [(0, 0), (0, 0), (0, 0), (0, 700), (0, 0), (45000, 1250)])
        self.assertEqual(t[-1]["balance"], 45000 - 1250)
        self.assertEqual(t[3]["balance"], -700)
        # sur 12 mois, en passant l'année : l'opération de juin entre, celle de janvier 2027 aussi
        t = b.monthly_totals("2027-01", 12)
        self.assertEqual((t[0]["key"], t[-1]["key"]), ("2026-02", "2027-01"))
        self.assertEqual((t[4]["expense"], t[-1]["income"]), (999, 5000))
        # même résultat que le bilan du mois, tous comptes confondus
        b2 = une_annee(fresh())
        for x in b2.monthly_totals("2026-12", 12):
            s = b2.summary(x["key"])
            self.assertEqual((x["income"], x["expense"]), (s["income"], s["expense"]), x["key"])

    def test_par_categorie(self):
        b = fresh()
        b.add(m.EXPENSE, 6000, "Courses", "", "2026-12-02")
        b.add(m.EXPENSE, 4000, "Courses", "", "2026-08-02")
        b.add(m.EXPENSE, 3000, "Sorties", "", "2026-11-02")
        b.add(m.EXPENSE, 3000, "Logement", "", "2026-10-02")                   # catégorie inconnue : gardée
        b.add(m.EXPENSE, 9900, "Sorties", "", "2026-06-30")                    # hors période
        b.add(m.INCOME, 45000, "Bourse", "", "2026-12-05")                     # un revenu n'est pas une dépense
        r = b.category_breakdown("2026-12", 6)
        self.assertEqual([(c["name"], c["total"], c["percent"]) for c in r],
                         [("Courses", 10000, 62), ("Sorties", 3000, 19), ("Logement", 3000, 19)])   # 62,5 · 18,75 · 18,75
        self.assertEqual(sum(c["percent"] for c in r), 100)
        self.assertEqual(r[2]["color"], m.COLORS["Autre"])
        self.assertEqual(r[0]["color"], m.COLORS["Courses"])
        self.assertEqual(fresh().category_breakdown("2026-12", 12), [])
        self.assertEqual(len(b.category_breakdown("2026-12", 12)), 3)
        self.assertEqual(b.category_breakdown("2026-12", 12)[0]["name"], "Sorties")      # 30 € + 99 € de juin : en tête sur 12 mois
        self.assertEqual(b.category_breakdown("2026-12", 12)[0]["total"], 3000 + 9900)

    def test_pour_cent_qui_font_100(self):
        self.assertEqual(m.percentages([1, 1, 1]), [34, 33, 33])
        self.assertEqual(m.percentages([5, 3, 2]), [50, 30, 20])
        self.assertEqual(sum(m.percentages([1] * 7)), 100)
        self.assertEqual(sum(m.percentages([123456, 777, 1, 1, 98765])), 100)
        self.assertEqual(m.percentages([]), [])
        self.assertEqual(m.percentages([0, 0]), [0, 0])

    def test_echelle(self):
        self.assertEqual(m.nice_scale(150000), (150000, 50000))               # 1 500 € : pas de 500 €
        self.assertEqual(m.nice_scale(194075), (200000, 50000))
        self.assertEqual(m.nice_scale(4567), (6000, 2000))
        self.assertEqual(m.nice_scale(0), (1000, 250))                         # rien : 10 € de haut
        for top in (1, 999, 12345, 64850, 99999, 100001, 123456789):
            haut, pas = m.nice_scale(top)
            self.assertGreaterEqual(haut, top)
            self.assertLessEqual(haut // pas, 4)
            self.assertEqual(haut % pas, 0)
            mantisse = pas
            while mantisse >= 1000 and mantisse % 10 == 0:
                mantisse //= 10
            self.assertIn(mantisse, (100, 200, 250, 500), pas)              # 1, 2, 2,5 ou 5 × 10ⁿ euros
        self.assertEqual(m.euros_ronds(150000), "1\u202f500 €")
        self.assertEqual(m.euros_ronds(25050), "250,50 €")
        self.assertEqual(m.euros_ronds(0), "0 €")


if __name__ == "__main__":
    unittest.main()
