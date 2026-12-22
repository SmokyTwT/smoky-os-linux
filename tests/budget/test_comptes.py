"""SMOKY BUDGET : comptes (courant, livret, espèces…), soldes, virements, fichier comptes.json, retour arrière, fenêtre.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/budget
"""
import json, os, subprocess, sys, tempfile, unittest
from dataclasses import asdict, dataclass
from datetime import date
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


def jeu_de_comptes(b):
    """3 comptes (principal à découvert, livret, espèces), une dépense fixe sur le livret, deux virements."""
    b.update_account(m.PRINCIPAL, "Compte courant", 32050)
    livret = b.add_account("Livret A", 120000)
    especes = b.add_account("Espèces", 4000)
    b.add(m.INCOME, 45000, "Bourse", "Bourse CROUS échelon 4", "2026-12-05")
    b.add(m.EXPENSE, 3450, "Courses", "Leclerc", "2026-12-01")
    b.add(m.EXPENSE, 850, "Resto & CROUS", "Kebab", "2026-12-06", account=especes.id)
    b.add_recurring("Loyer résidence universitaire CROUS bâtiment B", 64850, m.EXPENSE, "Loyer", 5, "2026-11")
    b.add_recurring("Virement des parents", 20000, m.INCOME, "Parents", 2, "2026-12", account=livret.id)
    b.apply_recurring()
    b.transfer(m.PRINCIPAL, livret.id, 15000, "2026-12-07", "Épargne du mois")
    b.transfer(livret.id, especes.id, 2000, "2026-12-03")
    b.budgets = {"Loyer": 65000, "Courses": 18000}
    return b, livret, especes


# ---------------------------------------------------------------------------------------------------------------
# Le code de chargement et d'écriture de Budget AVANT les comptes (v1.11, avant aussi l'épargne), recopié tel quel :
# c'est lui qui tourne après un retour arrière ostree. Une clé inconnue dans une opération le ferait planter.
@dataclass
class AncienneOperation:
    id: str
    date: str
    amount: int
    kind: str
    category: str
    label: str = ""
    recurring: str = ""


@dataclass
class AncienRecurring:
    id: str
    label: str
    amount: int
    kind: str
    category: str
    day: int = 1
    start: str = ""
    end: str = ""


def ancien_load(path):
    for candidate in (path, path.with_suffix(".json.bak")):
        try:
            raw = json.loads(candidate.read_text())
            break
        except (OSError, ValueError):
            continue
    else:
        return [], [], {}
    return ([AncienneOperation(**o) for o in raw.get("operations", [])],
            [AncienRecurring(**r) for r in raw.get("recurring", [])],
            {k: int(v) for k, v in raw.get("budgets", {}).items()})


def ancien_save(path, operations, recurring, budgets):
    data = {"format": 1, "operations": [asdict(o) for o in operations],
            "recurring": [asdict(r) for r in recurring], "budgets": budgets}
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    if path.exists():
        os.replace(path, path.with_suffix(".json.bak"))
    os.replace(tmp, path)
# ---------------------------------------------------------------------------------------------------------------


class Comptes(unittest.TestCase):
    def test_compte_principal_par_defaut(self):
        b = fresh()
        self.assertEqual([(a.id, a.name, a.initial) for a in b.accounts], [(m.PRINCIPAL, "Compte courant", 0)])
        self.assertEqual(b.last_account, m.PRINCIPAL)
        op = b.add(m.EXPENSE, 330, "Resto & CROUS", "RU")
        self.assertEqual(b.account_of(op), m.PRINCIPAL)
        self.assertEqual(b.op_accounts, {})                                    # le principal ne s'écrit pas

    def test_anciennes_operations_au_compte_principal(self):
        # budget.json d'avant les comptes, sans comptes.json : tout est au compte principal, rien n'est réécrit
        b = fresh()
        b.path.parent.mkdir(parents=True, exist_ok=True)
        ops = [{"id": "a1", "date": "2026-12-01", "amount": 3450, "kind": "depense", "category": "Courses",
                "label": "Leclerc", "recurring": ""},
               {"id": "a2", "date": "2026-12-05", "amount": 45000, "kind": "revenu", "category": "Bourse",
                "label": "", "recurring": ""}]
        b.path.write_text(json.dumps({"format": 1, "operations": ops, "recurring": [], "budgets": {}}))
        old = m.Budget.load(b.path)
        self.assertEqual([old.account_of(o) for o in old.operations], [m.PRINCIPAL, m.PRINCIPAL])
        self.assertEqual(old.balance(m.PRINCIPAL), 45000 - 3450)
        old.save()
        self.assertEqual(json.loads(b.path.read_text())["operations"], ops)    # opérations identiques
        self.assertEqual(json.loads(old.accounts_path.read_text())["operations"], {})

    def test_creer_renommer_soldes(self):
        b = fresh()
        livret = b.add_account("  Livret   A ", 120000)
        self.assertEqual((livret.name, livret.initial, livret.created), ("Livret A", 120000, "2026-12-08"))
        for nom in ("", "   ", "livret a", "COMPTE COURANT"):
            with self.subTest(nom=nom), self.assertRaises(ValueError):
                b.add_account(nom)
        b.update_account(livret.id, "Livret jeune", 5000)
        self.assertEqual((livret.name, livret.initial), ("Livret jeune", 5000))
        b.update_account(livret.id, "LIVRET JEUNE", 5000)                       # sa propre casse : permis
        with self.assertRaises(ValueError):
            b.update_account(livret.id, "Compte courant", 0)
        with self.assertRaises(ValueError):
            b.update_account("inconnu", "X", 0)
        b.update_account(m.PRINCIPAL, "Compte Société Générale", -2050)        # découvert de départ
        self.assertEqual(b.balance(m.PRINCIPAL), -2050)

    def test_soldes_et_total(self):
        b, livret, especes = jeu_de_comptes(fresh())
        # courant : 320,50 + 450 − 34,50 − 2 × 648,50 (loyers de nov. et déc.) − 150 (virement)
        self.assertEqual(b.balance(m.PRINCIPAL), 32050 + 45000 - 3450 - 2 * 64850 - 15000)
        self.assertEqual(b.balance(livret.id), 120000 + 20000 + 15000 - 2000)
        self.assertEqual(b.balance(especes.id), 4000 - 850 + 2000)
        self.assertEqual(b.total_balance(), sum(b.balance(a.id) for a in b.accounts))
        # les virements s'annulent dans le total
        self.assertEqual(b.total_balance(), 32050 + 120000 + 4000 + 45000 + 20000 - 3450 - 850 - 2 * 64850)
        # solde « aujourd'hui » : une opération datée plus tard n'y est pas encore
        b.add(m.EXPENSE, 10000, "Shopping", "", "2026-12-20", account=livret.id)
        self.assertEqual(b.balance(livret.id), 153000)
        self.assertEqual(b.balance(livret.id, date(2026, 12, 31)), 143000)
        with self.assertRaises(ValueError):
            b.balance("inconnu")

    def test_saisie_sur_un_compte(self):
        b = fresh()
        livret = b.add_account("Livret A")
        op = b.add(m.INCOME, 5000, "Job", "", "2026-12-02", account=livret.id)
        self.assertEqual(b.account_of(op), livret.id)
        self.assertEqual(b.op_accounts, {op.id: livret.id})
        b.add(m.EXPENSE, 100, "Courses", "", "2026-12-03")
        self.assertEqual([o.id for o in b.month_ops("2026-12", livret.id)], [op.id])
        self.assertEqual(len(b.month_ops("2026-12", m.PRINCIPAL)), 1)
        self.assertEqual(len(b.month_ops("2026-12")), 2)
        with self.assertRaises(ValueError):
            b.add(m.EXPENSE, 100, "Courses", account="inconnu")
        with self.assertRaises(ValueError):
            b.add_recurring("X", 100, m.EXPENSE, "Courses", account="inconnu")

    def test_depense_fixe_sur_un_compte(self):
        b = fresh()
        livret = b.add_account("Livret A")
        r = b.add_recurring("Parents", 20000, m.INCOME, "Parents", 2, "2026-10", account=livret.id)
        self.assertEqual(b.apply_recurring(), 3)
        self.assertEqual({b.account_of(o) for o in b.operations}, {livret.id})
        self.assertEqual(b.account_of_recurring(r), livret.id)
        self.assertEqual(b.balance(livret.id), 60000)

    def test_suppression(self):
        b, livret, especes = jeu_de_comptes(fresh())
        with self.assertRaises(ValueError):
            b.remove_account(m.PRINCIPAL)                                      # jamais
        with self.assertRaises(ValueError):
            b.remove_account(especes.id)                                       # 1 opération, 1 virement
        self.assertEqual(b.account_usage(especes.id), (2, 0))
        self.assertEqual(b.account_usage(livret.id), (3, 1))                    # 1 opération fixe, 2 virements ; 1 fixe
        vide = b.add_account("Vide")
        b.last_account = vide.id
        self.assertTrue(b.remove_account(vide.id))
        self.assertFalse(b.remove_account(vide.id))
        self.assertEqual(b.last_account, m.PRINCIPAL)
        # on vide « Espèces » : son opération, puis le virement qui l'alimentait
        for o in b.month_ops("2026-12", especes.id):
            self.assertTrue(b.remove(o.id))
        for t in b.month_transfers("2026-12", especes.id):
            self.assertTrue(b.remove(t.id))
        self.assertEqual(b.account_usage(especes.id), (0, 0))
        self.assertTrue(b.remove_account(especes.id))
        self.assertEqual([a.name for a in b.accounts], ["Compte courant", "Livret A"])

    def test_depense_fixe_arretee_ne_bloque_plus(self):
        b = fresh()
        livret = b.add_account("Livret A")
        r = b.add_recurring("Parents", 20000, m.INCOME, "Parents", 20, "2026-12", account=livret.id)
        b.stop_recurring(r.id)                                                 # rien encore compté (le 20)
        self.assertEqual(b.account_usage(livret.id), (0, 1))                    # encore active ce mois-ci
        os.environ["SMOKY_BUDGET_TODAY"] = "2027-01-02"
        try:
            self.assertEqual(b.account_usage(livret.id), (0, 0))
            self.assertTrue(b.remove_account(livret.id))
            self.assertEqual(b.account_of_recurring(r), m.PRINCIPAL)           # lien orphelin : au principal
        finally:
            os.environ["SMOKY_BUDGET_TODAY"] = "2026-12-08"


class Virements(unittest.TestCase):
    def test_virement(self):
        b = fresh()
        livret = b.add_account("Livret A")
        t = b.transfer(m.PRINCIPAL, livret.id, 5000, label=" Épargne ")
        self.assertEqual((t.date, t.amount, t.source, t.dest, t.label), ("2026-12-08", 5000, m.PRINCIPAL, livret.id, "Épargne"))
        self.assertEqual((b.balance(m.PRINCIPAL), b.balance(livret.id), b.total_balance()), (-5000, 5000, 0))
        for args in ((m.PRINCIPAL, m.PRINCIPAL, 100), (m.PRINCIPAL, livret.id, 0), (m.PRINCIPAL, livret.id, -1),
                     (m.PRINCIPAL, "inconnu", 100), ("inconnu", livret.id, 100)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                b.transfer(*args)
        self.assertEqual(len(b.transfers), 1)
        self.assertTrue(b.remove(t.id))
        self.assertEqual((b.transfers, b.balance(livret.id)), ([], 0))

    def test_ni_depense_ni_revenu(self):
        # bilan du mois, budgets par catégorie, reste par jour et export CSV : identiques avec ou sans virements
        b, livret, especes = jeu_de_comptes(fresh())
        avec = (b.summary("2026-12"), b.csv("2026-12"))
        b.transfers = []
        sans = (b.summary("2026-12"), b.csv("2026-12"))
        self.assertEqual(avec, sans)
        s = avec[0]
        self.assertEqual((s["income"], s["expense"]), (45000 + 20000, 3450 + 850 + 64850))
        self.assertEqual({c["name"] for c in s["categories"]}, {"Loyer", "Courses", "Resto & CROUS"})
        self.assertEqual(avec[1].splitlines()[0], "Date;Type;Catégorie;Libellé;Montant (€);Compte")
        self.assertNotIn("Virement", avec[1].replace("Virement des parents", ""))
        self.assertEqual(len(avec[1].splitlines()), 1 + 5)                     # 5 opérations, 0 virement

    def test_virements_du_mois(self):
        b, livret, especes = jeu_de_comptes(fresh())
        b.transfer(livret.id, m.PRINCIPAL, 100, "2026-11-30")
        self.assertEqual([t.date for t in b.month_transfers("2026-12")], ["2026-12-07", "2026-12-03"])
        self.assertEqual(len(b.month_transfers("2026-12", especes.id)), 1)
        self.assertEqual(len(b.month_transfers("2026-11")), 1)


class FichierComptes(unittest.TestCase):
    def test_aller_retour(self):
        b, livret, especes = jeu_de_comptes(fresh())
        b.last_account = especes.id
        b.save()
        again = m.Budget.load(b.path)
        self.assertEqual([asdict(a) for a in again.accounts], [asdict(a) for a in b.accounts])
        self.assertEqual([asdict(t) for t in again.transfers], [asdict(t) for t in b.transfers])
        self.assertEqual((again.op_accounts, again.rec_accounts, again.last_account),
                         (b.op_accounts, b.rec_accounts, especes.id))
        self.assertEqual([again.balance(a.id) for a in again.accounts], [b.balance(a.id) for a in b.accounts])
        self.assertEqual(b.accounts_path, b.path.parent / "comptes.json")
        self.assertEqual(json.loads(b.accounts_path.read_text())["format"], m.FORMAT)

    def test_budget_json_sans_rien_de_nouveau(self):
        # aucun champ nouveau dans budget.json : ni dans le fichier, ni dans une opération ou une dépense fixe
        b, livret, especes = jeu_de_comptes(fresh())
        b.save()
        data = json.loads(b.path.read_text())
        self.assertEqual(set(data), {"format", "operations", "recurring", "budgets"})
        champs_op = set(AncienneOperation.__dataclass_fields__)
        champs_rec = set(AncienRecurring.__dataclass_fields__)
        self.assertTrue(all(set(o) == champs_op for o in data["operations"]))
        self.assertTrue(all(set(r) == champs_rec for r in data["recurring"]))
        self.assertNotIn(livret.id, b.path.read_text())                         # aucun id de compte

    def test_ancienne_version_relit_et_reecrit(self):
        # retour arrière ostree : l'ancienne version relit budget.json (Operation(**o) : une clé inconnue planterait),
        # ajoute et supprime des opérations, réécrit le fichier avec ses seules clés ; puis on revient à la nouvelle
        b, livret, especes = jeu_de_comptes(fresh())
        b.save()
        ops, recs, budgets = ancien_load(b.path)                                # ne plante pas
        self.assertEqual(len(ops), len(b.operations))
        self.assertEqual(len(recs), 2)
        kebab = next(o for o in ops if o.label == "Kebab")
        ops = [o for o in ops if o.id != kebab.id]                              # supprimée par l'ancienne version
        ops.append(AncienneOperation("ancien1", "2026-12-08", 700, "depense", "Courses", "Ajoutée après le retour"))
        parents = next(r for r in recs if r.category == "Parents")
        ops.append(AncienneOperation("ancien2", "2027-01-02", 20000, "revenu", "Parents", parents.label, parents.id))
        ancien_save(b.path, ops, recs, budgets)
        again = m.Budget.load(b.path)
        self.assertEqual([a.name for a in again.accounts], ["Compte courant", "Livret A", "Espèces"])
        self.assertEqual(len(again.transfers), 2)
        par_id = {o.id: again.account_of(o) for o in again.operations}
        self.assertEqual(par_id["ancien1"], m.PRINCIPAL)                        # inconnue de comptes.json : principal
        self.assertEqual(par_id["ancien2"], livret.id)                          # créée par la dépense fixe du livret
        self.assertEqual(again.account_usage(especes.id), (1, 0))               # le kebab supprimé ne compte plus
        again.save()
        ancien_load(again.path)                                                 # toujours relisible

    def test_copie_de_secours(self):
        b, livret, especes = jeu_de_comptes(fresh())
        b.save(); b.save()
        self.assertTrue(b.accounts_path.with_suffix(".json.bak").is_file())
        self.assertEqual(b.accounts_path.stat().st_mode, b.path.stat().st_mode)  # mêmes droits
        b.accounts_path.write_text("{abîmé")
        self.assertEqual(len(m.Budget.load(b.path).accounts), 3)                # relu depuis comptes.json.bak
        b.accounts_path.unlink()
        self.assertEqual(len(m.Budget.load(b.path).transfers), 2)
        b.path.write_text("{abîmé")                                              # budget.json abîmé : comptes intacts
        self.assertEqual(len(m.Budget.load(b.path).accounts), 3)

    def test_fichier_abime_en_partie(self):
        b = fresh()
        b.path.parent.mkdir(parents=True, exist_ok=True)
        b.accounts_path.write_text(json.dumps({"format": 1, "accounts": [
            {"id": "l", "name": "Livret", "initial": 1000, "futur": 1},
            {"id": "x"}, {"id": "y", "name": "   "}, {"id": "z", "name": "Illisible", "initial": "beaucoup"},
            {"id": "l", "name": "Doublon"}],
            "operations": {"o1": "l", "o2": "inconnu", "o3": m.PRINCIPAL}, "recurring": [],
            "transfers": [{"id": "t1", "date": "2026-12-01", "amount": 500, "source": m.PRINCIPAL, "dest": "l"},
                          {"id": "t2", "date": "2026-12-01", "amount": 500, "source": "l", "dest": "l"},
                          {"id": "t3", "date": "hier", "amount": 500, "source": m.PRINCIPAL, "dest": "l"},
                          {"id": "t4", "date": "2026-12-01", "amount": -5, "source": m.PRINCIPAL, "dest": "l"},
                          {"id": "t5", "date": "2026-12-01", "amount": 5, "source": "fantome", "dest": "l"}],
            "last": "fantome"}))
        again = m.Budget.load(b.path)
        self.assertEqual([(a.id, a.name) for a in again.accounts], [(m.PRINCIPAL, "Compte courant"), ("l", "Livret")])
        self.assertEqual((again.op_accounts, again.rec_accounts), ({"o1": "l"}, {}))
        self.assertEqual([t.id for t in again.transfers], ["t1"])
        self.assertEqual(again.last_account, m.PRINCIPAL)
        self.assertEqual(again.balance("l"), 1500)

    def test_principal_renomme_garde(self):
        b = fresh()
        b.update_account(m.PRINCIPAL, "Banque postale", 1000)
        b.add_account("Livret A")
        b.save()
        data = json.loads(b.accounts_path.read_text())
        data["accounts"] = data["accounts"][::-1]                               # principal pas en tête dans le fichier
        b.accounts_path.write_text(json.dumps(data))
        again = m.Budget.load(b.path)
        self.assertEqual([a.name for a in again.accounts], ["Banque postale", "Livret A"])
        data["accounts"] = data["accounts"][:1]                                 # principal absent du fichier
        b.accounts_path.write_text(json.dumps(data))
        self.assertEqual([a.id for a in m.Budget.load(b.path).accounts], [m.PRINCIPAL, again.accounts[1].id])

    def test_montant_signe(self):
        self.assertEqual(m.parse_signed(""), 0)
        self.assertEqual(m.parse_signed("0,00 €"), 0)
        self.assertEqual(m.parse_signed("1 200,50"), 120050)
        self.assertEqual(m.parse_signed("-20,5"), -2050)
        self.assertEqual(m.parse_signed("−3 €"), -300)
        for bad in ("abc", "--3", "12,505"):
            self.assertIsNone(m.parse_signed(bad), bad)
        self.assertEqual(m.month_short("2026-09"), "sept. 2026")


class LienQml(unittest.TestCase):
    """Le Backend (sans fenêtre) : textes et messages envoyés aux pages Comptes et Mois."""
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QCoreApplication
        cls.qapp = QCoreApplication.instance() or QCoreApplication([])
        from smoky_budget import app
        cls.app = app

    def test_creer_modifier_supprimer(self):
        k = self.app.Backend(fresh())
        self.assertEqual(k.accountsTotal["count"], 1)
        self.assertFalse(k.addAccount("  ", ""))
        self.assertIn("Donne un nom", k.message)
        self.assertFalse(k.addAccount("Livret A", "beaucoup"))
        self.assertIn("Solde de départ illisible", k.message)
        self.assertTrue(k.addAccount("Livret A", "1 200"))
        self.assertEqual(k.message, "Compte « Livret A » créé")
        self.assertFalse(k.addAccount("livret a", ""))
        self.assertEqual(k.message, "Un compte s'appelle déjà « livret a »")
        livret = k.accounts[1]
        self.assertEqual((livret["name"], livret["balance"], livret["initial"], livret["principal"]),
                         ("Livret A", m.euros(120000), m.euros(120000).replace(" €", ""), False))
        self.assertEqual(livret["info"], "aucune opération · départ\u00a01\u202f200,00\u00a0€")
        self.assertTrue(k.updateAccount(livret["id"], "Livret jeune", "-5"))
        self.assertEqual((k.accounts[1]["name"], k.accounts[1]["negative"]), ("Livret jeune", True))
        self.assertFalse(k.updateAccount(livret["id"], "", "0"))
        self.assertIn("ne peut pas être vide", k.message)
        k.removeAccount(m.PRINCIPAL)
        self.assertIn("compte principal : il ne se supprime pas", k.message)
        self.assertTrue(k.addOperation("depense", "12", "Courses", "", "", livret["id"]))
        self.assertEqual(k.lastAccount, livret["id"])                           # proposé à la prochaine saisie
        k.removeAccount(livret["id"])
        self.assertEqual(k.message, "Impossible de supprimer « Livret jeune » : il a encore 1 opération, supprime-les d'abord")
        self.assertEqual(len(k.accounts), 2)
        k.removeOperation(k.operations[0]["id"])
        k.removeAccount(livret["id"])
        self.assertEqual(k.message, "Compte « Livret jeune » supprimé")
        self.assertEqual((len(k.accounts), k.lastAccount), (1, m.PRINCIPAL))
        self.assertTrue(m.Budget.load(k.b.path).accounts_path.is_file())       # enregistré

    def test_suppression_refusee_avec_fixe(self):
        k = self.app.Backend(fresh())
        k.addAccount("Livret A", "")
        lid = k.accounts[1]["id"]
        self.assertTrue(k.addRecurring("revenu", "200", "Parents", "Parents", 2, lid))
        k.removeAccount(lid)
        self.assertEqual(k.message, "Impossible de supprimer « Livret A » : il a encore 1 opération et "
                                    "1 dépense fixe, supprime-les ou arrête-les d'abord")
        self.assertEqual(k.recurring[0]["category"], "Parents · Livret A")

    def test_virement_et_liste_du_mois(self):
        k = self.app.Backend(fresh())
        k.addAccount("Livret A", "")
        lid = k.accounts[1]["id"]
        self.assertFalse(k.addTransfer(m.PRINCIPAL, m.PRINCIPAL, "10", ""))
        self.assertEqual(k.message, "Choisis deux comptes différents")
        self.assertFalse(k.addTransfer(m.PRINCIPAL, lid, "dix", ""))
        self.assertIn("Montant illisible", k.message)
        self.assertTrue(k.addTransfer(m.PRINCIPAL, lid, "150", "Épargne"))
        self.assertEqual(k.message, "Virement de 150,00 € : Compte courant → Livret A")
        self.assertTrue(k.addOperation("depense", "12", "Courses", "Leclerc", "", m.PRINCIPAL))
        self.assertEqual(k.summary["expense"], m.euros(1200))                   # le virement n'est pas une dépense
        ops = k.operations
        vir = next(o for o in ops if o["transfer"])
        self.assertEqual((vir["label"], vir["category"], vir["amount"]),
                         ("Virement : Épargne", "Compte courant → Livret A", "150,00 €"))
        self.assertEqual(next(o for o in ops if not o["transfer"])["category"], "Courses · Compte courant")
        self.assertEqual([o["day"] != "" for o in ops], [True, False])         # même jour : un seul en-tête
        k.setAccountFilter(lid)
        self.assertEqual(k.accountFilter, lid)
        self.assertEqual([(o["label"], o["amount"]) for o in k.operations], [("Virement : Épargne", "+150,00 €")])
        k.setAccountFilter(m.PRINCIPAL)
        self.assertEqual(sorted(o["amount"] for o in k.operations), ["−12,00 €", "−150,00 €"])
        self.assertEqual(next(o for o in k.operations if not o["transfer"])["category"], "Courses")   # filtré : le compte va de soi
        k.setAccountFilter("inconnu")
        self.assertEqual((k.accountFilter, len(k.operations)), ("", 2))
        k.removeOperation(vir["id"])
        self.assertEqual(k.message, "Virement supprimé")
        self.assertEqual(k.accountsTotal["total"], m.euros(-1200))

    def test_compte_inconnu_a_la_saisie(self):
        k = self.app.Backend(fresh())
        self.assertTrue(k.addOperation("depense", "5", "Courses", "", "", "supprime"))
        self.assertEqual(k.b.account_of(k.b.operations[0]), m.PRINCIPAL)
        self.assertEqual(k.monthShort, "déc. 2026")


class FenetreComptes(unittest.TestCase):
    def env(self, d, page, largeur, police, shot=None, mois=""):
        return {**os.environ, "SMOKY_MULTI_INSTANCE": "1", "SMOKY_BUDGET_DIR": d, "QT_QPA_PLATFORM": "offscreen",
                "SMOKY_BUDGET_SCREENSHOT": shot or str(Path(d) / "b.png"), "SMOKY_BUDGET_PAGE": page,
                "SMOKY_BUDGET_WIDTH": str(largeur), "PYTHONPATH": LIB, "HOME": d, **POLICES,
                **({"SMOKY_POLICE": police} if POLICES else {}), **({"SMOKY_BUDGET_MONTH": mois} if mois else {})}

    def test_rien_de_coupe_avec_trois_comptes(self):
        # Largeurs du Z13 à 125 % (770 : tablette, onglets en haut ; 960 ; 1180), deux polices ; pages Comptes et
        # Mois (choix du compte, filtre, virement dans la liste) ; Fixes en fenêtre étroite ; un autre mois à 770 px
        # (« Ce mois » devient « ↺ », le mois s'abrège : la barre de titre a un onglet de plus)
        cas = [(p, l, f, "") for p in ("comptes", "mois") for l in (770, 960, 1180) for f in ("maquette", "classique")]
        cas += [("fixes", 770, f, "") for f in ("maquette", "classique")]
        cas += [("mois", 770, f, "2026-09") for f in ("maquette", "classique")]
        envs, shots = [], []
        for page, largeur, police, mois in cas:
            d = tempfile.mkdtemp()
            b, _, _ = jeu_de_comptes(m.Budget.load(Path(d) / "budget.json"))
            b.save()
            shot = (os.environ.get("SMOKY_BUDGET_COMPTES_CAPTURE")
                    if (page, largeur, police, mois) == ("comptes", 1180, "maquette", "") else None)
            shots.append(shot or str(Path(d) / "b.png"))
            envs.append(self.env(d, page, largeur, police, shot, mois))
        for (page, largeur, police, mois), shot, r in zip(cas, shots, lancer_tous(envs)):
            with self.subTest(page=page, largeur=largeur, police=police, mois=mois):
                log = "\n".join(l for l in r.stderr.splitlines() if "propagateSizeHints" not in l)
                self.assertEqual(r.returncode, 0, log)
                self.assertNotRegex(log, r"qml.*(Error|Unable)|TypeError|ReferenceError|Invalid", log)
                self.assertTrue(Path(shot).is_file(), log[-1500:])
                coupes = [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]
                self.assertEqual(coupes, [], f"défauts à {largeur} px sur la page {page} ({police}, {mois or 'ce mois'})")

    def test_page_comptes_avec_le_seul_compte_principal(self):
        # ce que tout le monde voit d'abord (anciens fichiers compris) : un compte, pas de virement possible
        largeurs = (770, 1180)
        for largeur, r in zip(largeurs, lancer_tous([self.env(tempfile.mkdtemp(), "comptes", l, "maquette") for l in largeurs])):
            with self.subTest(largeur=largeur):
                self.assertEqual(r.returncode, 0, r.stderr)
                coupes = [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]
                self.assertEqual(coupes, [], f"défauts à {largeur} px sur la page Comptes d'un seul compte")

if __name__ == "__main__":
    unittest.main()
