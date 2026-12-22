"""SMOKY BUDGET : montants, dépenses fixes, bilan du mois, export, fichier, fenêtre.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/budget
"""
import json, os, subprocess, sys, tempfile, unittest
from datetime import date
from pathlib import Path
LIB = os.environ.get("SMOKY_BUDGET_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-budget"))
sys.path.insert(0, LIB)
os.environ["SMOKY_BUDGET_TODAY"] = "2026-12-08"
from smoky_budget import model as m
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
sys.path.insert(0, next((str(d) for d in (Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-ui")))
from smoky_ui.capture import DEFAUTS          # tronqué, déborde, hors cadre, cible < 44 (module partagé, v0.97)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from parallele import lancer_tous            # plusieurs fenêtres de capture à la fois

# Les vraies polices de SMOKY (Inter, Unbounded) : sans elles, Qt prend une police de secours aux autres
# largeurs et un texte coupé sur le Z13 peut passer ici (dépôt : system/usr/share/fonts/smoky ; image : en place).
_FONTS = Path(__file__).resolve().parents[2] / "system/usr/share/fonts/smoky"
POLICES = {"SMOKY_FONTS_DIR": str(_FONTS), "SMOKY_POLICE": "maquette"} if _FONTS.is_dir() else {}


def fresh():
    d = tempfile.mkdtemp()
    return m.Budget.load(Path(d) / "budget.json")


class Montants(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(m.parse_amount("12,50 €"), 1250)
        self.assertEqual(m.parse_amount("12.5"), 1250)
        self.assertEqual(m.parse_amount("1 200"), 120000)
        self.assertEqual(m.parse_amount("1 200,05"), 120005)
        self.assertEqual(m.parse_amount("0,07"), 7)
        for bad in ("", "abc", "-3", "12,505", "0", "1.2.3"):
            self.assertIsNone(m.parse_amount(bad), bad)

    def test_affichage(self):
        self.assertEqual(m.euros(123456), "1 234,56 €")
        self.assertEqual(m.euros(-999), "−9,99 €")
        self.assertEqual(m.euros(500, sign=True), "+5,00 €")

    def test_mois(self):
        self.assertEqual(m.shift_month("2026-12", 1), "2027-01")
        self.assertEqual(m.shift_month("2027-01", -1), "2026-12")
        self.assertEqual(m.month_label("2026-12"), "décembre 2026")


class Fixes(unittest.TestCase):
    def test_rattrapage_une_fois_par_mois(self):
        b = fresh()
        b.add_recurring("Loyer", 42000, m.EXPENSE, "Loyer", 5, "2026-09")
        self.assertEqual(b.apply_recurring(), 4)          # sept., oct., nov., déc. (le 5 ≤ 8)
        self.assertEqual(b.apply_recurring(), 0)          # jamais en double
        self.assertEqual(sorted(o.date for o in b.operations)[-1], "2026-12-05")

    def test_pas_avant_le_jour(self):
        b = fresh()
        r = b.add_recurring("APL", 18000, m.INCOME, "APL / CAF", 15, "2026-12")
        self.assertEqual(b.apply_recurring(), 0)
        self.assertEqual(b.apply_recurring(date(2026, 12, 15)), 1)
        self.assertEqual(b.operations[0].recurring, r.id)

    def test_arret(self):
        b = fresh()
        r = b.add_recurring("Spotify", 599, m.EXPENSE, "Abonnements", 1, "2026-11")
        b.apply_recurring()
        self.assertTrue(b.stop_recurring(r.id))
        self.assertEqual(b.apply_recurring(date(2027, 3, 1)), 0)
        self.assertEqual(len(b.operations), 2)            # le passé reste
        self.assertEqual(b.active_recurring(), [r])        # encore actif ce mois-ci
        os.environ["SMOKY_BUDGET_TODAY"] = "2027-01-02"
        try:
            self.assertEqual(b.active_recurring(), [])
        finally:
            os.environ["SMOKY_BUDGET_TODAY"] = "2026-12-08"


class Bilan(unittest.TestCase):
    def test_reste_par_jour_avec_budget(self):
        b = fresh()
        b.budgets = {"Courses": 20000, "Sorties": 5000}
        b.add(m.EXPENSE, 6000, "Courses", "Leclerc", "2026-12-02")
        b.add(m.EXPENSE, 1500, "Sorties", "", "2026-12-04")
        b.add(m.INCOME, 45000, "Bourse", "", "2026-12-05")
        b.add(m.EXPENSE, 999, "Courses", "novembre", "2026-11-30")   # autre mois
        s = b.summary("2026-12")
        self.assertEqual((s["income"], s["expense"], s["balance"]), (45000, 7500, 37500))
        self.assertEqual(s["remaining"], 25000 - 7500)
        self.assertEqual(s["days_left"], 24)
        self.assertEqual(s["per_day"], (25000 - 7500) // 24)
        self.assertEqual([c["name"] for c in s["categories"]], ["Courses", "Sorties"])

    def test_sans_budget_selon_revenus_et_fixes_a_venir(self):
        b = fresh()
        b.add(m.INCOME, 30000, "Job", "", "2026-12-01")
        b.add_recurring("Forfait", 1000, m.EXPENSE, "Abonnements", 20, "2026-12")
        b.apply_recurring()
        s = b.summary("2026-12")
        self.assertEqual(s["upcoming"], 1000)
        self.assertEqual(s["remaining"], 29000)

    def test_depassement(self):
        b = fresh()
        b.budgets = {"Sorties": 2000}
        b.add(m.EXPENSE, 2500, "Sorties", "", "2026-12-01")
        s = b.summary("2026-12")
        self.assertTrue(s["categories"][0]["over"])
        self.assertLess(s["remaining"], 0)
        self.assertEqual(s["per_day"], 0)

    def test_mois_passe(self):
        self.assertEqual(fresh().summary("2026-11")["days_left"], 0)


class Fichier(unittest.TestCase):
    def test_sauvegarde_et_secours(self):
        b = fresh()
        b.add(m.EXPENSE, 330, "Resto & CROUS", "RU")
        b.budgets["Courses"] = 18000
        b.save(); b.save()
        again = m.Budget.load(b.path)
        self.assertEqual((again.operations[0].amount, again.budgets), (330, {"Courses": 18000}))
        b.path.write_text("{abîmé")
        self.assertEqual(len(m.Budget.load(b.path).operations), 1)   # relu depuis la copie .bak

    def test_csv(self):
        b = fresh()
        b.add(m.EXPENSE, 1250, "Courses", "Leclerc; promo", "2026-12-03")
        b.add(m.INCOME, 45000, "Bourse", "", "2026-12-05")
        lines = b.csv("2026-12").splitlines()
        # v1.15 : colonne « Compte » ajoutée à la fin, les cinq premières gardent leur ordre
        self.assertEqual(lines[0], "Date;Type;Catégorie;Libellé;Montant (€);Compte")
        self.assertEqual(lines[1], '2026-12-03;Dépense;Courses;"Leclerc; promo";-12,50;Compte courant')
        self.assertEqual(lines[2], "2026-12-05;Revenu;Bourse;;450,00;Compte courant")


class Fenetre(unittest.TestCase):
    def test_capture(self):
        d = tempfile.mkdtemp()
        b = m.Budget.load(Path(d) / "budget.json")
        b.add_recurring("Loyer", 42000, m.EXPENSE, "Loyer", 5, "2026-11")
        b.add(m.EXPENSE, 3450, "Courses", "Leclerc", "2026-12-01")
        b.budgets = {"Loyer": 42000, "Courses": 18000}
        b.save()
        shot = os.environ.get("SMOKY_BUDGET_CAPTURE") or str(Path(d) / "budget.png")
        env = {**os.environ, "SMOKY_MULTI_INSTANCE": "1", "SMOKY_BUDGET_DIR": d, "SMOKY_BUDGET_SCREENSHOT": shot, "QT_QPA_PLATFORM": "offscreen",
               "PYTHONPATH": LIB, "HOME": d}
        r = subprocess.run([sys.executable, "-m", "smoky_budget.app"], env=env, capture_output=True, text=True, timeout=90)
        log = "\n".join(l for l in (r.stdout + r.stderr).splitlines() if "propagateSizeHints" not in l)
        self.assertEqual(r.returncode, 0, log)
        self.assertNotRegex(log, r"qml.*(Error|Unable)|TypeError|ReferenceError", log)
        self.assertGreater(Path(shot).stat().st_size, 10000)
        # v1.02 : pas de pied de fenêtre vide : la navigation latérale descend jusqu'au bas de la fenêtre
        from PySide6.QtGui import QImage
        img = QImage(shot)
        h = img.height()
        self.assertEqual(img.pixelColor(10, h - 4).name(), img.pixelColor(10, h // 2).name(), "bande vide sous la navigation")
        # le loyer de novembre et de décembre a été compté au lancement
        data = json.loads((Path(d) / "budget.json").read_text())
        self.assertEqual(len([o for o in data["operations"] if o["recurring"]]), 2)

    def test_rien_de_coupe_en_fenetre_etroite(self):
        # Z13 à 125 % : Budget s'ouvrait vers 960 px et « Dépense » / « Revenu » devenaient « D… » / « R… » (v0.88)
        cas = [(page, largeur) for page in ("mois", "fixes", "budgets") for largeur in (960, 1180)]
        envs, dossiers = [], []
        for page, largeur in cas:
            d = tempfile.mkdtemp()
            dossiers.append(d)
            envs.append({**os.environ, "SMOKY_MULTI_INSTANCE": "1", "SMOKY_BUDGET_DIR": d, "QT_QPA_PLATFORM": "offscreen",
                         "SMOKY_BUDGET_SCREENSHOT": str(Path(d) / "b.png"), "SMOKY_BUDGET_PAGE": page,
                         "SMOKY_BUDGET_WIDTH": str(largeur), "PYTHONPATH": LIB, "HOME": d})
        for (page, largeur), d, r in zip(cas, dossiers, lancer_tous(envs)):        # plusieurs fenêtres à la fois
            with self.subTest(page=page, largeur=largeur):
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue((Path(d) / "b.png").exists(), r.stderr)
                coupes = [l for l in r.stderr.splitlines() if l.startswith("tronqué :")]
                self.assertEqual(coupes, [], f"textes coupés à {largeur} px sur la page {page}")

    def test_rien_de_coupe_avec_des_montants_reels(self):
        # Audit v0.93 : avec des montants à 4 chiffres, les tuiles Revenus / Dépenses / Solde affichaient
        # « 1 49… » / « −299… » à 770 et 960 px, et « 1 490,7… » même à 1180 px (le test sans données ne le voyait pas).
        # Les libellés saisis par l'utilisateur (objectName « libelleLibre ») ont le droit de s'élider.
        # v0.97 : tous les défauts du module partagé (aussi « déborde », « hors cadre », « cible < 44 »), 2 polices
        cas = [(p, l, f) for p in ("mois", "fixes", "budgets") for l in (770, 960, 1180) for f in ("maquette", "classique")]
        envs, dossiers = [], []
        for page, largeur, police in cas:
            d = tempfile.mkdtemp()
            dossiers.append(d)
            b = m.Budget.load(Path(d) / "budget.json")
            b.add("revenu", 149075, "Job", "Job étudiant bibliothèque universitaire", "2026-12-05")
            b.add("revenu", 45000, "Bourse", "Bourse CROUS échelon 4", "2026-12-06")
            b.add("depense", 123456, "Shopping", "Ordinateur de remplacement pour les cours " * 2, "2026-12-07")
            b.add("depense", 64850, "Logement", "Loyer", "2026-12-01")
            b.add_recurring("Loyer résidence universitaire CROUS bâtiment B", 64850, "depense", "Logement", day=1)
            b.save()
            envs.append({**os.environ, "SMOKY_MULTI_INSTANCE": "1", "SMOKY_BUDGET_DIR": d, "QT_QPA_PLATFORM": "offscreen",
                         "SMOKY_BUDGET_SCREENSHOT": str(Path(d) / "b.png"), "SMOKY_BUDGET_PAGE": page,
                         "SMOKY_BUDGET_WIDTH": str(largeur), "PYTHONPATH": LIB, "HOME": d, **POLICES,
                         **({"SMOKY_POLICE": police} if POLICES else {})})
        for (page, largeur, police), d, r in zip(cas, dossiers, lancer_tous(envs)):
            with self.subTest(page=page, largeur=largeur, police=police):
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue((Path(d) / "b.png").is_file(), r.stderr[-1500:])
                coupes = [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]
                self.assertEqual(coupes, [], f"défauts à {largeur} px sur la page {page} ({police})")

if __name__ == "__main__":
    unittest.main()
