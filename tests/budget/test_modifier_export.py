"""SMOKY BUDGET : fiche d'une opération (corriger sens, montant, date, libellé, catégorie, compte ; virement : comptes,
montant, libellé), retour arrière ostree, export CSV (mois ou tout, colonne Compte, virements sur demande, cellules
neutralisées contre les formules).
    python3 -m unittest discover -s tests/budget
"""
import csv, io, json, os, sys, tempfile, unittest
from pathlib import Path
LIB = os.environ.get("SMOKY_BUDGET_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-budget"))
sys.path.insert(0, LIB)
os.environ["SMOKY_BUDGET_TODAY"] = "2026-12-08"
from smoky_budget import model as m  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_comptes import AncienneOperation, ancien_load, ancien_save  # noqa: E402  (Budget d'avant les comptes)


def fresh():
    d = tempfile.mkdtemp()
    return m.Budget.load(Path(d) / "budget.json")


def jeu(b):
    """Compte courant, un livret au nom long, des espèces ; un loyer fixe payé par le livret (nov. et déc.), une dépense
    en espèces, une bourse, un virement."""
    livret = b.add_account("Livret A jeune de la Banque Postale", 120000)
    especes = b.add_account("Espèces", 4000)
    ordi = b.add(m.EXPENSE, 123456, "Shopping", "Ordinateur de remplacement pour les cours", "2026-12-03",
                 account=especes.id)
    b.add(m.INCOME, 45000, "Bourse", "Bourse CROUS", "2026-12-05")
    b.add_recurring("Loyer", 64850, m.EXPENSE, "Loyer", 5, "2026-11", account=livret.id)
    b.apply_recurring()
    loyer = next(o for o in b.operations if o.recurring and o.date.startswith("2026-12"))
    vir = b.transfer(m.PRINCIPAL, livret.id, 15000, "2026-12-07", "Épargne du mois")
    return b, livret, especes, ordi, loyer, vir


class Modifier(unittest.TestCase):
    def test_corriger_une_operation(self):
        b, livret, especes, ordi, loyer, vir = jeu(fresh())
        avant = b.balance(especes.id)
        b.update_operation(ordi.id, m.EXPENSE, 99900, "Études", "  Ordinateur portable ", "2026-12-02", m.PRINCIPAL)
        self.assertEqual((ordi.amount, ordi.category, ordi.label, ordi.date), (99900, "Études", "Ordinateur portable", "2026-12-02"))
        self.assertEqual(b.account_of(ordi), m.PRINCIPAL)
        self.assertNotIn(ordi.id, b.op_accounts)                                # le principal ne s'écrit pas
        self.assertEqual(b.balance(especes.id), avant + 123456)                 # l'argent revient aux espèces
        self.assertEqual({c["name"] for c in b.summary("2026-12")["categories"]}, {"Études", "Loyer"})
        # dépense → revenu, autre mois, autre compte
        b.update_operation(ordi.id, m.INCOME, 5000, "Job", "", "2026-11-30", livret.id)
        self.assertEqual((ordi.kind, b.account_of(ordi)), (m.INCOME, livret.id))
        self.assertEqual(b.summary("2026-11")["income"], 5000)
        for args in (("inconnu", m.EXPENSE, 100, "Courses", "", "2026-12-01", m.PRINCIPAL),
                     (ordi.id, "cadeau", 100, "Courses", "", "2026-12-01", m.PRINCIPAL),
                     (ordi.id, m.EXPENSE, 0, "Courses", "", "2026-12-01", m.PRINCIPAL),
                     (ordi.id, m.EXPENSE, 100, "", "", "2026-12-01", m.PRINCIPAL),
                     (ordi.id, m.EXPENSE, 100, "Courses", "", "2026-02-30", m.PRINCIPAL),
                     (ordi.id, m.EXPENSE, 100, "Courses", "", "2026-12-01", "inconnu")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                b.update_operation(*args)
        self.assertEqual((ordi.amount, ordi.kind), (5000, m.INCOME))            # rien changé par un refus

    def test_operation_d_une_depense_fixe(self):
        b, livret, especes, ordi, loyer, vir = jeu(fresh())
        self.assertEqual(b.account_of(loyer), livret.id)                        # suit sa dépense fixe
        with self.assertRaises(ValueError):
            b.update_operation(loyer.id, m.EXPENSE, 64850, "Loyer", "Loyer", "2027-01-05", livret.id)
        b.update_operation(loyer.id, m.EXPENSE, 65000, "Loyer", "Loyer révisé", "2026-12-06", m.PRINCIPAL)
        self.assertEqual(b.account_of(loyer), m.PRINCIPAL)                      # lien principal explicite
        self.assertEqual(b.apply_recurring(), 0)                                # jamais recréée
        b.save()
        again = m.Budget.load(b.path)
        self.assertEqual(again.account_of(again.find_operation(loyer.id)), m.PRINCIPAL)
        self.assertEqual(json.loads(b.accounts_path.read_text())["operations"][loyer.id], m.PRINCIPAL)
        again.update_operation(loyer.id, m.EXPENSE, 65000, "Loyer", "Loyer révisé", "2026-12-06", livret.id)
        again.save()
        self.assertEqual(json.loads(b.accounts_path.read_text())["operations"][loyer.id], livret.id)

    def test_corriger_un_virement(self):
        b, livret, especes, ordi, loyer, vir = jeu(fresh())
        total = b.total_balance()
        b.update_transfer(vir.id, livret.id, especes.id, 2000, " Retrait ")
        self.assertEqual((vir.source, vir.dest, vir.amount, vir.label, vir.date),
                         (livret.id, especes.id, 2000, "Retrait", "2026-12-07"))
        self.assertEqual(b.total_balance(), total)                              # les virements s'annulent
        self.assertEqual(b.summary("2026-12")["expense"], 123456 + 64850)
        for args in (("inconnu", livret.id, especes.id, 100), (vir.id, livret.id, livret.id, 100),
                     (vir.id, livret.id, especes.id, 0), (vir.id, "inconnu", especes.id, 100)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                b.update_transfer(*args, "")

    def test_dates(self):
        self.assertEqual(m.parse_day("03/12/2026"), "2026-12-03")
        self.assertEqual(m.parse_day("3/12/26"), "2026-12-03")
        self.assertEqual(m.parse_day("3.12.2026"), "2026-12-03")
        self.assertEqual(m.parse_day("3/12", 2025), "2025-12-03")
        self.assertEqual(m.parse_day("2026-12-03"), "2026-12-03")
        for bad in ("", "31/02/2026", "3/12", "demain", "2026-13-01", "12/2026"):
            self.assertIsNone(m.parse_day(bad), bad)
        self.assertEqual(m.day_text("2026-01-05"), "05/01/2026")


class RetourArriere(unittest.TestCase):
    def test_ancienne_version_relit_les_corrections(self):
        # budget.json garde ses seules clés de toujours ; l'ancienne version relit, réécrit, et la nouvelle retrouve tout
        b, livret, especes, ordi, loyer, vir = jeu(fresh())
        b.update_operation(ordi.id, m.EXPENSE, 99900, "Études", "Ordinateur portable", "2026-12-02", livret.id)
        b.update_operation(loyer.id, m.EXPENSE, 65000, "Loyer", "Loyer révisé", "2026-12-06", m.PRINCIPAL)
        b.update_transfer(vir.id, livret.id, especes.id, 2000, "Retrait")
        b.save()
        data = json.loads(b.path.read_text())
        self.assertEqual(set(data), {"format", "operations", "recurring", "budgets"})
        self.assertTrue(all(set(o) == set(AncienneOperation.__dataclass_fields__) for o in data["operations"]))
        ops, recs, budgets = ancien_load(b.path)                                # ne plante pas
        self.assertEqual(next(o for o in ops if o.id == ordi.id).amount, 99900)
        ops.append(AncienneOperation("ancien1", "2026-12-08", 700, "depense", "Courses", "Ajoutée après le retour"))
        ancien_save(b.path, ops, recs, budgets)
        # comptes.json réécrit par la v1.14 : elle ne garde pas un lien vers le compte principal (limite connue :
        # le loyer remis au principal retourne au compte de sa dépense fixe), tout le reste est intact
        comptes = json.loads(b.accounts_path.read_text())
        comptes["operations"] = {k: v for k, v in comptes["operations"].items() if v != m.PRINCIPAL}
        b.accounts_path.write_text(json.dumps(comptes))
        again = m.Budget.load(b.path)
        o = again.find_operation(ordi.id)
        self.assertEqual((o.amount, o.category, o.date, again.account_of(o)), (99900, "Études", "2026-12-02", livret.id))
        self.assertEqual(again.find_operation(loyer.id).amount, 65000)
        self.assertEqual(again.account_of(again.find_operation(loyer.id)), livret.id)
        t = again.find_transfer(vir.id)
        self.assertEqual((t.source, t.dest, t.amount, t.label), (livret.id, especes.id, 2000, "Retrait"))
        self.assertEqual(again.account_of(again.find_operation("ancien1")), m.PRINCIPAL)


class Export(unittest.TestCase):
    def lire(self, texte):
        return list(csv.reader(io.StringIO(texte), delimiter=";"))

    def test_colonnes_et_comptes(self):
        b, livret, especes, ordi, loyer, vir = jeu(fresh())
        lignes = self.lire(b.csv("2026-12"))
        self.assertEqual(lignes[0], ["Date", "Type", "Catégorie", "Libellé", "Montant (€)", "Compte"])
        self.assertEqual(sorted(lignes[1:]), [                                  # par date (même jour : ordre libre)
            ["2026-12-03", "Dépense", "Shopping", "Ordinateur de remplacement pour les cours", "-1234,56", "Espèces"],
            ["2026-12-05", "Dépense", "Loyer", "Loyer", "-648,50", "Livret A jeune de la Banque Postale"],
            ["2026-12-05", "Revenu", "Bourse", "Bourse CROUS", "450,00", "Compte courant"]])
        self.assertEqual(lignes[1][0], "2026-12-03")
        # tout : novembre aussi
        self.assertEqual([l[0] for l in self.lire(b.csv(None))[1:]], ["2026-11-05", "2026-12-03", "2026-12-05", "2026-12-05"])

    def test_virements_sur_demande(self):
        b, livret, especes, ordi, loyer, vir = jeu(fresh())
        sans, avec = self.lire(b.csv("2026-12")), self.lire(b.csv("2026-12", transfers=True))
        self.assertNotIn("Virement", [l[1] for l in sans])
        virements = [l for l in avec if l[1] == "Virement"]
        self.assertEqual(virements, [
            ["2026-12-07", "Virement", "", "Virement vers Livret A jeune de la Banque Postale : Épargne du mois", "-150,00", "Compte courant"],
            ["2026-12-07", "Virement", "", "Virement de Compte courant : Épargne du mois", "150,00", "Livret A jeune de la Banque Postale"]])
        somme = lambda ls: sum(int(l[4].replace(",", "")) for l in ls[1:])
        self.assertEqual(somme(avec), somme(sans))                              # les totaux ne bougent pas
        self.assertEqual(len(self.lire(b.csv(None, transfers=True))), 1 + 4 + 2)

    def test_pas_de_formule(self):
        b = fresh()
        piege = b.add_account("=HYPERLINK(\"http://x\";\"clic\")")
        b.add(m.EXPENSE, 1250, "Courses", "=SOMME(A1:A9)", "2026-12-01", account=piege.id)
        b.add(m.EXPENSE, 500, "Sorties", "-5 € de réduc", "2026-12-02")
        b.add(m.EXPENSE, 500, "@cmd", "+33 6 12 34 56 78", "2026-12-03")
        b.add(m.EXPENSE, 500, "\tcaché", "", "2026-12-04")                      # catégorie d'un fichier abîmé
        b.add(m.EXPENSE, 500, "Autre", "Un = au milieu, - aussi", "2026-12-05")
        lignes = self.lire(b.csv("2026-12"))[1:]
        self.assertEqual([l[3] for l in lignes], ["'=SOMME(A1:A9)", "'-5 € de réduc", "'+33 6 12 34 56 78", "",
                                                  "Un = au milieu, - aussi"])
        self.assertEqual(lignes[3][2], "'\tcaché")
        self.assertEqual(lignes[0][5], "'=HYPERLINK(\"http://x\";\"clic\")")
        self.assertEqual(lignes[2][2], "'@cmd")
        self.assertEqual([l[4] for l in lignes], ["-12,50", "-5,00", "-5,00", "-5,00", "-5,00"])   # nombres intacts
        self.assertEqual(m.cellule("Leclerc"), "Leclerc")
        self.assertEqual(m.cellule(""), "")
        self.assertEqual(m.cellule("\r=1"), "'\r=1")

    def test_nom_du_fichier(self):
        self.assertEqual(m.export_path("2026-12").name, "budget-2026-12.csv")
        self.assertEqual(m.export_path(None).name, "budget-tout-2026-12-08.csv")


if __name__ == "__main__":
    unittest.main()
