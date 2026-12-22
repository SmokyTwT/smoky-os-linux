"""SMOKY PLANNER : modifier un cours qui se répète depuis une semaine plus tardive (bug repéré en v1.12).
La fenêtre calculait la date du cours à partir de la semaine AFFICHÉE : modifier le TD du 8 déc. (répété jusqu'au
19 janv.) depuis la semaine du 5 janv. recalait sa première séance au 6 janv. et repoussait la fin au 17 févr.
Les séances de décembre disparaissaient.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/planner
"""
import os, sys, tempfile, unittest
from datetime import date
from pathlib import Path
LIB = os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner"))
sys.path.insert(0, LIB)
from smoky_planner import model as m


class Edition(unittest.TestCase):
    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtGui import QGuiApplication
        self.app = QGuiApplication.instance() or QGuiApplication([])
        from smoky_planner import app as a
        self.a = a
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-08T09:00"
        self.p = m.Planner(Path(self.tmp.name) / "planner.json")
        self.td = self.p.add_session(title="TD Allemand", start="2026-12-08T10:15", end="2026-12-08T12:15",
                                     room="B204", weekly_until="2027-01-19", exdates=["2026-12-22", "2026-12-29"])
        self.b = self.a.Backend(self.p)

    def tearDown(self):
        os.environ.pop("SMOKY_PLANNER_NOW", None)
        self.tmp.cleanup()

    def dates(self):
        return [b.date().isoformat() for b, _, _ in self.p.occurrences(date(2026, 12, 1), date(2027, 3, 1))]

    def modifier_depuis(self, semaines_plus_tard, jour, **champs):
        """Ce que fait la fenêtre : on avance de N semaines, on touche le cours, « Modifier », « Enregistrer »."""
        for _ in range(semaines_plus_tard):
            self.b.next()
        ev = next(e for e in self.b.events if e["id"] == self.td.id)
        info = self.b.sessionInfo(ev["id"])
        d = {"id": info["id"], "title": info["title"], "kind": info["kind"], "start": info["start"], "end": info["end"],
             "room": info["room"], "teacher": info["teacher"], "weeks": info["weeks"],
             "date": self.b.dateFor(info["id"], jour)}
        d.update(champs)
        self.assertTrue(self.b.saveSession(d))

    def test_modifier_depuis_une_semaine_plus_tardive_garde_les_seances(self):
        avant = self.dates()
        self.assertEqual(avant[0], "2026-12-08")
        self.modifier_depuis(4, 1, room="C12")                    # semaine du 5 janv., même jour (mardi)
        self.assertEqual(self.dates(), avant)                     # aucune séance perdue ni ajoutée
        self.assertEqual((self.td.start, self.td.weekly_until, self.td.room),
                         ("2026-12-08T10:15", "2027-01-19", "C12"))

    def test_changer_de_jour_deplace_toute_la_serie_et_ses_exceptions(self):
        self.modifier_depuis(4, 3)                                # mardi → jeudi, depuis la semaine du 5 janv.
        self.assertEqual(self.td.start, "2026-12-10T10:15")
        self.assertEqual(self.td.weekly_until, "2027-01-21")
        self.assertEqual(self.td.exdates, ["2026-12-24", "2026-12-31"])     # les vacances suivent le cours
        self.assertEqual(self.dates()[:3], ["2026-12-10", "2026-12-17", "2027-01-07"])

    def test_nouveau_cours_dans_la_semaine_affichee(self):
        self.b.next()
        self.assertEqual(self.b.dateFor("", 2), "2026-12-16")
        self.assertEqual(self.b.untilFor("", 2, 3), "6 janv. 2027")
        self.assertEqual(self.b.untilFor(self.td.id, 1, 6), "19 janv. 2027")


if __name__ == "__main__":
    unittest.main()
