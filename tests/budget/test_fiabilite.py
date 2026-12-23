"""SMOKY BUDGET, fiabilité (audit v1.18) : coupure pendant une écriture, fichiers abîmés, disque plein.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/budget
"""
import json, os, sys, tempfile, unittest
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

    def rempli(self):
        b = m.Budget.load(self.f)
        b.add(m.EXPENSE, 1250, m.EXPENSE_CATEGORIES[0][0], "Courses", "2026-12-07")
        b.save()
        return b


class Fichier(Base):
    def test_lisible_par_soi_seul(self):
        ancien = os.umask(0o022)
        self.addCleanup(os.umask, ancien)
        self.rempli()
        self.assertEqual({oct(x.stat().st_mode & 0o777) for x in self.d.glob("*.json")}, {"0o600"})

    def test_donnees_sur_le_disque_avant_le_renommage(self):
        ordre, vrai_fsync, vrai_replace = [], os.fsync, os.replace
        with mock.patch("os.fsync", lambda fd: (ordre.append("fsync"), vrai_fsync(fd))[1]), \
             mock.patch("os.replace", lambda s, c: (ordre.append(Path(s).name), vrai_replace(s, c))[1]):
            self.rempli()
        self.assertIn("fsync", ordre)
        for f in ("budget.json.tmp", "comptes.json.tmp", "epargne.json.tmp"):
            self.assertEqual(ordre[max(0, ordre.index(f) - 2):].count("fsync") > 0, True, f)
        self.assertEqual(ordre.count("fsync"), 3)

    def test_deux_fichiers_abimes_jamais_ecrases(self):
        self.rempli().save()
        self.f.write_text('{"operations": [{"id": "x", "label": "Cour')
        self.f.with_suffix(".json.bak").write_text("")
        b = m.Budget.load(self.f)
        b.save()
        gardes = [f.read_text() for f in self.d.iterdir() if ".abime" in f.name]
        self.assertTrue(any("Cour" in g for g in gardes), "le fichier abîmé a été écrasé")
        self.assertTrue(b.perdu)
        self.assertFalse(m.Budget.load(self.f).perdu)

    def test_la_bonne_copie_n_est_pas_remplacee_par_le_fichier_abime(self):
        self.rempli().save()
        self.f.write_text("{")
        b = m.Budget.load(self.f)
        self.assertEqual(len(b.operations), 1)
        b.save()
        self.assertEqual(len(json.loads(self.f.with_suffix(".json.bak").read_text())["operations"]), 1)

    def test_structure_abimee_reprend_la_copie(self):
        self.rempli().save()
        for contenu in ('{"operations": 3}', '{"operations": ["x"]}', '{"budgets": []}', '{"operations": [{"id": "x"}]}'):
            self.f.write_text(contenu)
            self.assertEqual(len(m.Budget.load(self.f).operations), 1, contenu)

    def test_cle_inconnue_ajoutee_par_une_version_plus_recente(self):
        self.rempli()
        d = json.loads(self.f.read_text())
        d["operations"][0]["photo"] = "ticket.jpg"
        self.f.write_text(json.dumps(d))
        self.assertEqual(len(m.Budget.load(self.f).operations), 1)


class DisquePlein(Base):
    plein = mock.patch.object(m.Budget, "_write", side_effect=OSError(28, "Aucun espace disponible"))

    def test_l_appli_s_ouvre(self):
        """Une dépense fixe due à l'ouverture était enregistrée hors de tout « try » : Budget ne s'ouvrait plus."""
        b = self.rempli()
        b.recurring.append(m.Recurring(id="r1", kind=m.EXPENSE, amount=5000, category=m.EXPENSE_CATEGORIES[0][0], label="Loyer",
                                       day=1, start="2026-12"))
        with self.plein:
            back = a.Backend(b)
        self.assertIn("Enregistrement impossible", back.message)

    def test_l_operation_reste_affichee(self):
        """Gardée en mémoire mais pas montrée, elle était saisie une deuxième fois : doublon."""
        back, vus = a.Backend(self.rempli()), []
        back.changed.connect(lambda: vus.append(1))
        with self.plein:
            back._commit("ajoutée")
        self.assertTrue(vus)
        self.assertIn("Enregistrement impossible", back.message)


if __name__ == "__main__":
    unittest.main()
