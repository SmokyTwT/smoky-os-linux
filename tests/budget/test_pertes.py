"""SMOKY BUDGET, aucune perte (audit v1.21) : coupure à chaque étape, disque plein, deux fenêtres, horloge fausse, dépense
fixe supprimée, centimes et calendrier, export relu.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/budget
"""
import csv, io, json, os, sys, tempfile, unittest
from datetime import date
from pathlib import Path
from unittest import mock

LIB = os.environ.get("SMOKY_BUDGET_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-budget"))
sys.path.insert(0, LIB)
os.environ["SMOKY_BUDGET_TODAY"] = "2026-12-08"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QGuiApplication  # noqa: E402
APP = QGuiApplication.instance() or QGuiApplication([])
from smoky_budget import app as a, model as m  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.f = self.d / "budget.json"
        p = mock.patch.dict(os.environ, SMOKY_BUDGET_TODAY="2026-12-08", HOME=str(self.d), PATH="/nulle/part")
        p.start()
        self.addCleanup(p.stop)

    def rempli(self):
        b = m.Budget.load(self.f)
        livret = b.add_account("Livret A", 10000)
        b.add(m.EXPENSE, 1250, "Courses", "Carottes", "2026-12-07")
        b.add(m.INCOME, 5000, "Parents", "Cadeau", "2026-12-06", account=livret.id)
        b.transfer(livret.id, m.PRINCIPAL, 333)
        b.add_goal("Permis", 120000, "2027-06", 5000)
        b.save()
        return b, livret.id


def etat(b):
    """Ce que Smoky voit : opérations et leur compte, soldes, virements, objectifs."""
    return (sorted((o.id, o.date, o.amount, o.label, b.account_of(o)) for o in b.operations),
            sorted((t.amount, t.source, t.dest) for t in b.transfers), {x.id: b.balance(x.id) for x in b.accounts},
            [(g.name, g.saved) for g in b.goals])


class Coupure(Base):
    ACTIONS = {
        "ajout": lambda b, livret: b.add(m.EXPENSE, 990, "Courses", "Pain", account=livret),
        "suppression": lambda b, livret: b.remove(next(o.id for o in b.operations if o.label == "Cadeau")),
        "virement": lambda b, livret: b.transfer(m.PRINCIPAL, livret, 5000),
        "versement": lambda b, livret: b.deposit(b.goals[0].id, 700)}

    def test_coupure_ou_disque_plein_avant_chaque_appel(self):
        """L'appli meurt, ou le disque refuse, avant chaque appel : à la relecture, tout est comme avant ou comme après."""
        for nom, action in self.ACTIONS.items():
            for panne in ("coupure", "plein"):
                k = 0
                while True:
                    k += 1
                    for f in self.d.iterdir():
                        f.unlink()
                    b, livret = self.rempli()
                    m.Budget.load(self.f).save()                  # la copie de secours existe aussi
                    avant = etat(m.Budget.load(self.f))
                    apres_b = m.Budget.load(self.f)
                    with mock.patch.object(m.uuid, "uuid4", return_value=mock.Mock(hex="f" * 32)):
                        action(apres_b, livret)
                    apres = etat(apres_b)
                    pid = os.fork()
                    if not pid:
                        reste = [k]

                        def pannes(vrai):
                            def g(*x, **kw):
                                reste[0] -= 1
                                if not reste[0]:
                                    if panne == "coupure":
                                        os._exit(77)
                                    raise OSError(28, "Aucun espace disponible")
                                return vrai(*x, **kw)
                            return g
                        for n in ("replace", "fsync", "open"):
                            setattr(os, n, pannes(getattr(os, n)))
                        try:
                            apres_b.save()
                            os._exit(0)
                        except OSError:
                            os._exit(77)
                    code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
                    lu = m.Budget.load(self.f)
                    self.assertFalse(lu.perdu)
                    self.assertIn(etat(lu), (avant, apres), f"{nom}, {panne} avant l'appel {k}")
                    if code == 0:
                        break
                    self.assertEqual(code, 77)
                self.assertGreater(k, 8)

    def test_copie_de_secours_jamais_remplacee_par_un_fichier_vide(self):
        """Le fichier s'abîme pendant que Budget est ouvert : la bonne copie .bak reste, la version ouverte est enregistrée."""
        b, _ = self.rempli()
        b.save()
        copie = self.f.with_suffix(".json.bak").read_text()
        self.f.write_text("")
        b.add(m.EXPENSE, 100, "Courses", "Lait")
        b.save()
        self.assertEqual(self.f.with_suffix(".json.bak").read_text(), copie)
        self.assertEqual(len(m.Budget.load(self.f).operations), 3)


class DeuxFenetres(Base):
    def test_chacune_garde_ce_que_l_autre_a_enregistre(self):
        self.rempli()
        x, y = m.Budget.load(self.f), m.Budget.load(self.f)
        x.add(m.EXPENSE, 100, "Courses", "de x")
        x.remove(next(o.id for o in x.operations if o.label == "Carottes"))
        x.deposit(x.goals[0].id, 100)
        x.save()
        y.add(m.EXPENSE, 200, "Courses", "de y")
        y.deposit(y.goals[0].id, 200)
        y.budgets["Courses"] = 20000
        y.save()
        lu = m.Budget.load(self.f)
        self.assertEqual({o.label for o in lu.operations}, {"Cadeau", "de x", "de y"})
        self.assertEqual((lu.goals[0].saved, lu.budgets), (5300, {"Courses": 20000}))
        self.assertEqual(etat(y), etat(lu))                          # la fenêtre montre aussi ce qui est venu de l'autre
        x.add(m.EXPENSE, 300, "Courses", "encore x")
        x.save()
        self.assertEqual(len(m.Budget.load(self.f).operations), 4)

    def test_supprime_d_un_cote_corrige_de_l_autre(self):
        self.rempli()
        x, y = m.Budget.load(self.f), m.Budget.load(self.f)
        o = next(o for o in y.operations if o.label == "Cadeau")
        x.remove(o.id)
        x.save()
        y.update_operation(o.id, m.INCOME, 6000, "Parents", "Cadeau", "2026-12-06", y.account_of(o))
        y.save()
        lu = m.Budget.load(self.f)
        self.assertEqual([(p.amount, lu.account_of(p)) for p in lu.operations if p.id == o.id], [(6000, y.accounts[1].id)])

    def test_loyer_cree_une_seule_fois(self):
        b, _ = self.rempli()
        b.add_recurring("Loyer", 45000, m.EXPENSE, "Loyer", 5)
        b.save()
        x, y = m.Budget.load(self.f), m.Budget.load(self.f)
        self.assertEqual((x.apply_recurring(), y.apply_recurring()), (1, 1))
        x.save()
        y.save()
        self.assertEqual([o.label for o in m.Budget.load(self.f).operations].count("Loyer"), 1)


class Fixes(Base):
    def test_supprimee_elle_ne_revient_pas(self):
        """Loyer de décembre supprimé (pas payé ce mois-ci) : il revenait à la prochaine ouverture, sans un mot."""
        b, _ = self.rempli()
        b.add_recurring("Loyer", 45000, m.EXPENSE, "Loyer", 5, "2026-11")
        b.apply_recurring()
        k = a.Backend(b)
        k.removeOperation(next(o.id for o in b.operations if o.label == "Loyer" and o.date == "2026-12-05"))
        self.assertIn("ne reviendra pas en décembre 2026", k.message)
        lu = m.Budget.load(self.f)
        self.assertEqual(lu.apply_recurring(), 0)
        self.assertEqual([o.date for o in lu.operations if o.label == "Loyer"], ["2026-11-05"])
        self.assertEqual(lu.summary("2026-12")["upcoming"], 0)
        os.environ["SMOKY_BUDGET_TODAY"] = "2027-01-06"
        self.assertEqual(lu.apply_recurring(), 1)                    # le mois suivant, normal
        lu.save()
        self.assertEqual(set(json.loads(self.f.read_text())), {"format", "operations", "recurring", "budgets"})

    def test_rien_de_neuf_sur_le_disque_sans_suppression(self):
        self.rempli()
        self.assertFalse((self.d / "fixes.json").exists())

    def test_horloge_en_2099(self):
        """Pile de l'horloge vide, date fausse à l'ouverture : 877 loyers étaient créés et enregistrés."""
        b, _ = self.rempli()
        b.add_recurring("Loyer", 45000, m.EXPENSE, "Loyer", 5, "2026-11")
        self.assertEqual(b.apply_recurring(date(2099, 12, 8)), 0)
        self.assertEqual(b.apply_recurring(date(2020, 1, 1)), 0)
        self.assertEqual(b.apply_recurring(date(2026, 12, 8)), 2)
        self.assertEqual(b.apply_recurring(date(2028, 6, 8)), 18)    # un an et demi sans ouvrir Budget : tout est rattrapé


class Comptes(Base):
    """Vérifié sans défaut : ces essais passaient déjà."""
    def test_centimes(self):
        self.assertEqual([m.parse_amount(t) for t in ("0,01", "0,1", "19,99", "1 234,56 €", "0,10", "1,999", "1.234,5")],
                         [1, 10, 1999, 123456, 10, None, None])
        b, livret = self.rempli()
        total = b.total_balance()
        for i in range(1000):
            b.transfer(m.PRINCIPAL if i % 2 else livret, livret if i % 2 else m.PRINCIPAL, i + 1)
        self.assertEqual(b.total_balance(), total)
        for _ in range(1000):
            b.add(m.EXPENSE, 10, "Courses")
        self.assertEqual(b.total_balance(), total - 10000)
        self.assertEqual(sum(m.percentages([1, 1, 1])), 100)

    def test_calendrier(self):
        b = m.Budget(path=self.f)
        b.add_recurring("Loyer", 100, m.EXPENSE, "Loyer", 31, "2027-01")
        self.assertEqual(b.apply_recurring(date(2028, 2, 29)), 14)
        self.assertEqual(sorted(o.date for o in b.operations)[-1], "2028-02-28")
        for jour, mois, reste in (("2028-02-01", "2028-02", 29), ("2027-02-28", "2027-02", 1), ("2026-12-31", "2026-12", 1)):
            os.environ["SMOKY_BUDGET_TODAY"] = jour
            self.assertEqual(b.summary(mois)["days_left"], reste)
        self.assertEqual((m.shift_month("2026-12", 1), m.shift_month("2027-01", -1), m.parse_day("29/02/2028"),
                          m.parse_day("29/02/2027")), ("2027-01", "2026-12", "2028-02-29", None))


class Export(Base):
    def test_relu_a_l_identique(self):
        b, _ = self.rempli()
        for texte in ('Pain ; "bio"', "ligne\nsuivante", "Crêperie d’été", "=SOMME(A1)"):
            b.add(m.EXPENSE, 1999, "Courses", texte, "2026-12-07")
        lignes = list(csv.DictReader(io.StringIO(b.csv(None, True), newline=""), delimiter=";"))
        cents = [int(x["Montant (€)"].replace(",", "")) for x in lignes]
        self.assertEqual(sum(cents), b.total_balance() - 10000)
        self.assertLessEqual({'Pain ; "bio"', "ligne\nsuivante", "Crêperie d’été", "'=SOMME(A1)"}, {x["Libellé"] for x in lignes})

    def test_disque_plein_garde_l_export_precedent(self):
        k = a.Backend(self.rempli()[0])
        chemin = Path(k.exportCsv("mois", False))
        avant = chemin.read_bytes()
        vrai = Path.write_text

        def write_text(p, texte, **o):
            vrai(p, texte[:20], **o)
            raise OSError(28, "Aucun espace disponible")
        with mock.patch.object(Path, "write_text", write_text):
            self.assertEqual(k.exportCsv("mois", False), "")
        self.assertEqual(chemin.read_bytes(), avant)
        self.assertEqual([p.name for p in chemin.parent.iterdir()], [chemin.name])


if __name__ == "__main__":
    unittest.main()
