"""SMOKY BUDGET : fiche d'une opération (corriger sens, montant, date, libellé, catégorie, compte ; virement : comptes,
montant, libellé), retour arrière ostree, export CSV (mois ou tout, colonne Compte, virements sur demande, cellules
neutralisées contre les formules), fenêtres.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/budget
"""
import csv, io, json, os, subprocess, sys, tempfile, textwrap, unittest
from pathlib import Path
from unittest import mock
LIB = os.environ.get("SMOKY_BUDGET_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-budget"))
sys.path.insert(0, LIB)
os.environ["SMOKY_BUDGET_TODAY"] = "2026-12-08"
from smoky_budget import model as m
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
UI = next((str(d) for d in (Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
           if (d / "smoky_ui/capture.py").is_file()), str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-ui"))
sys.path.insert(0, UI)
from smoky_ui.capture import DEFAUTS          # tronqué, déborde, hors cadre, cible < 44
sys.path.insert(0, str(Path(__file__).resolve().parent))
from parallele import lancer_tous            # plusieurs fenêtres de capture à la fois
from test_comptes import AncienneOperation, ancien_load, ancien_save   # le code de Budget d'avant les comptes

_FONTS = Path(__file__).resolve().parents[2] / "system/usr/share/fonts/smoky"
POLICES = {"SMOKY_FONTS_DIR": str(_FONTS), "SMOKY_POLICE": "maquette"} if _FONTS.is_dir() else {}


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


class LienQml(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QCoreApplication
        cls.qapp = QCoreApplication.instance() or QCoreApplication([])
        from smoky_budget import app
        cls.app = app

    def test_fiche_d_une_operation(self):
        b, livret, especes, ordi, loyer, vir = jeu(fresh())
        k = self.app.Backend(b)
        self.assertEqual(k.operationDetail(ordi.id), {
            "id": ordi.id, "transfer": False, "income": False, "category": "Shopping", "amount": "1\u202f234,56",
            "label": "Ordinateur de remplacement pour les cours", "date": "03/12/2026", "account": especes.id,
            "fixed": False})
        self.assertEqual(k.operationDetail("inconnu"), {})
        self.assertFalse(k.updateOperation(ordi.id, "depense", "beaucoup", "Shopping", "", "03/12/2026", especes.id))
        self.assertIn("Montant illisible", k.message)
        self.assertFalse(k.updateOperation(ordi.id, "depense", "999", "Shopping", "", "31/02", especes.id))
        self.assertIn("Date illisible", k.message)
        self.assertFalse(k.updateOperation(loyer.id, "depense", "650", "Loyer", "", "05/01/2027", livret.id))
        self.assertEqual(k.message, "Opération d'une dépense fixe : elle reste en décembre 2026")
        self.assertTrue(k.updateOperation(ordi.id, "depense", "999", "Études", "Ordi", "2/12", m.PRINCIPAL))
        self.assertEqual(k.message, "Dépense de 999,00 € enregistrée")
        self.assertEqual((ordi.date, ordi.amount, b.account_of(ordi)), ("2026-12-02", 99900, m.PRINCIPAL))
        self.assertTrue(k.updateOperation(ordi.id, "revenu", "20", "Job", "", "30/11/2026", "supprime"))
        self.assertEqual(k.message, "Revenu de 20,00 € enregistré (déplacée en novembre 2026)")
        self.assertEqual(m.Budget.load(b.path).find_operation(ordi.id).date, "2026-11-30")   # enregistré
        self.assertFalse(k.updateOperation("inconnu", "depense", "1", "Courses", "", "01/12/2026", m.PRINCIPAL))
        self.assertEqual(k.message, "Cette opération n'existe plus")

    def test_fiche_d_un_virement(self):
        b, livret, especes, ordi, loyer, vir = jeu(fresh())
        k = self.app.Backend(b)
        self.assertEqual(k.operationDetail(vir.id), {"id": vir.id, "transfer": True, "amount": "150,00",
                                                     "label": "Épargne du mois", "source": m.PRINCIPAL,
                                                     "dest": livret.id, "when": "le 7 décembre 2026"})
        self.assertFalse(k.updateTransfer(vir.id, livret.id, livret.id, "10", ""))
        self.assertEqual(k.message, "Choisis deux comptes différents")
        self.assertFalse(k.updateTransfer(vir.id, livret.id, especes.id, "dix", ""))
        self.assertIn("Montant illisible", k.message)
        self.assertTrue(k.updateTransfer(vir.id, livret.id, especes.id, "20", "Retrait"))
        self.assertEqual(k.message, "Virement de 20,00 € enregistré : Livret A jeune de la Banque Postale → Espèces")

    def test_export(self):
        b, livret, especes, ordi, loyer, vir = jeu(fresh())
        k = self.app.Backend(b)
        dossier = Path(tempfile.mkdtemp())
        with mock.patch.object(m, "export_path", lambda key: dossier / f"budget-{key or 'tout'}.csv"):
            chemin = Path(k.exportCsv("mois", False))
            brut = chemin.read_bytes()
            self.assertTrue(brut.startswith(b"\xef\xbb\xbf"))                  # BOM : accents justes dans Excel
            self.assertEqual(chemin.name, "budget-2026-12.csv")
            self.assertEqual(len(brut.decode("utf-8-sig").splitlines()), 1 + 3)
            chemin = Path(k.exportCsv("tout", True))
            self.assertEqual(chemin.name, "budget-tout.csv")
            self.assertEqual(len(chemin.read_text(encoding="utf-8-sig").splitlines()), 1 + 4 + 2)
            self.assertEqual(k.message, f"Exporté : {chemin}")


# Toucher une opération ouvre sa fiche ; on corrige le montant, on enregistre : la fiche se ferme, le fichier change.
TOUCHER = textwrap.dedent('''
    import json, sys
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    qapp = QGuiApplication([])
    from smoky_budget import app, model as m
    from smoky_ui import capture
    k = app.Backend(m.Budget.load())
    moteur = app.moteur(k)
    racine = moteur.rootObjects()[0]
    racine.setProperty("width", 1180)
    racine.setProperty("height", 1000)          # la liste montre la plus ancienne en entier (pas coupée par le bas)
    w = capture.fenetre(racine)
    QTest.qWaitForWindowExposed(w)
    QTest.qWait(400)

    def tous(nom):
        return [it for it in capture._tous(w.contentItem()) if it.objectName() == nom and it.isVisible()]

    def toucher(it):
        p = it.mapToScene(QPointF(it.width() / 2, it.height() / 2))
        QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, QPoint(round(p.x()), round(p.y())))
        QTest.qWait(100)

    sortie = {}
    ligne = sorted(tous("ligneOperation"), key=lambda it: it.mapToScene(QPointF(0, 0)).y())[-1]   # la plus ancienne
    toucher(ligne)
    sortie["fiche"] = w.property("fiche")      # « racine » n'est plus valable après capture.fenetre()
    sortie["ouverte"] = tous("fiche") != []
    montant = tous("ficheMontant")[0]
    sortie["montant"] = montant.property("text")
    montant.setProperty("text", "999")
    toucher(tous("ficheEnregistrer")[0])
    sortie["apres"] = w.property("fiche")
    print("RESULTAT " + json.dumps(sortie, ensure_ascii=False))
''')


class FenetreFiche(unittest.TestCase):
    QUOI = ("op", "fixe", "vir", "export")
    LARGEURS = (760, 960, 1180)                   # 760 : largeur minimale de la fenêtre (tablette, onglets en haut)

    @staticmethod
    def env(d, fiche, largeur, police, hauteur=None):
        return {**os.environ, "SMOKY_MULTI_INSTANCE": "1", "SMOKY_BUDGET_DIR": d, "QT_QPA_PLATFORM": "offscreen",
                "SMOKY_BUDGET_SCREENSHOT": str(Path(d) / "b.png"), "SMOKY_BUDGET_FICHE": fiche,
                "SMOKY_BUDGET_WIDTH": str(largeur), "PYTHONPATH": LIB, "HOME": d, **POLICES,
                **({"SMOKY_POLICE": police} if POLICES else {}),
                **({"SMOKY_BUDGET_HEIGHT": str(hauteur)} if hauteur else {})}

    @classmethod
    def setUpClass(cls):
        """Les 4 fiches (opération, opération fixe, virement, export) à 3 largeurs × 2 polices, et à 760 × 560 (la
        plus petite fenêtre : la fiche défile) ; un seul lot, plusieurs fenêtres à la fois."""
        cls.cas = [(q, l, f, None) for q in cls.QUOI for l in cls.LARGEURS for f in ("maquette", "classique")]
        cls.cas += [(q, 760, "maquette", 560) for q in cls.QUOI]
        envs = []
        for quoi, largeur, police, hauteur in cls.cas:
            d = tempfile.mkdtemp()
            b, livret, especes, ordi, loyer, vir = jeu(m.Budget.load(Path(d) / "budget.json"))
            b.save()
            fiche = {"op": ordi.id, "fixe": loyer.id, "vir": vir.id, "export": "export"}[quoi]
            envs.append(cls.env(d, fiche, largeur, police, hauteur))
        cls.res = lancer_tous(envs)

    def test_rien_de_coupe(self):
        for (quoi, largeur, police, hauteur), r in zip(self.cas, self.res):
            with self.subTest(fiche=quoi, largeur=largeur, police=police, hauteur=hauteur):
                log = "\n".join(l for l in r.stderr.splitlines() if "propagateSizeHints" not in l)
                self.assertEqual(r.returncode, 0, log)
                self.assertNotRegex(log, r"qml.*(Error|Unable)|TypeError|ReferenceError|Invalid|Cannot", log)
                coupes = [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]
                self.assertEqual(coupes, [], f"défauts sur la fiche {quoi} à {largeur} px ({police})")

    def test_toucher_une_operation(self):
        d = tempfile.mkdtemp()
        b, livret, especes, ordi, loyer, vir = jeu(m.Budget.load(Path(d) / "budget.json"))
        b.save()
        env = {**os.environ, "SMOKY_MULTI_INSTANCE": "1", "SMOKY_BUDGET_DIR": d, "QT_QPA_PLATFORM": "offscreen",
               "PYTHONPATH": os.pathsep.join((LIB, UI)), "HOME": d}
        r = subprocess.run([sys.executable, "-c", TOUCHER], env=env, capture_output=True, text=True, timeout=90)
        ligne = next((l for l in r.stdout.splitlines() if l.startswith("RESULTAT ")), None)
        self.assertIsNotNone(ligne, r.stdout + r.stderr)
        res = json.loads(ligne[len("RESULTAT "):])
        self.assertEqual((res["fiche"], res["ouverte"], res["montant"]), (ordi.id, True, "1\u202f234,56"))
        self.assertEqual(res["apres"], "")                                      # enregistré : fiche fermée
        self.assertEqual(m.Budget.load(b.path).find_operation(ordi.id).amount, 99900)


if __name__ == "__main__":
    unittest.main()
