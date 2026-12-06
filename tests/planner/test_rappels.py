"""Rappels de SMOKY PLANNER avec une fausse heure et un faux notify-send."""
import os, stat, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner")))
from smoky_planner import model as m, reminders as r


class Rappels(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        os.environ["SMOKY_PLANNER_DIR"] = str(d)
        self.log = d / "notifs.log"
        fake = d / "bin" / "notify-send"
        fake.parent.mkdir()
        fake.write_text(f'#!/bin/sh\necho "$@" >> {self.log}\n')
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        os.environ["PATH"] = f"{fake.parent}:{os.environ['PATH']}"
        self.p = m.Planner()
        self.p.add_session(title="TD Allemand", start="2026-12-08T10:15", end="2026-12-08T12:15",
                           room="B204", weekly_until="2027-01-19")
        self.p.add_homework("Exercices 3 à 7", "TD Maths", "2026-12-09")
        self.p.save()

    def tearDown(self):
        os.environ.pop("SMOKY_PLANNER_NOW", None)
        self.tmp.cleanup()

    def at(self, t, sent):
        os.environ["SMOKY_PLANNER_NOW"] = t
        return r.check(self.p, sent)

    def test_rappel_avant_le_cours_une_seule_fois(self):
        sent = {}
        self.assertEqual(self.at("2026-12-08T09:50", sent), [])            # trop tôt (25 min)
        self.assertEqual(len(self.at("2026-12-08T10:01", sent)), 1)        # 14 min avant
        self.assertEqual(self.at("2026-12-08T10:05", sent), [])            # déjà envoyé
        self.assertIn("Dans 14 min : TD Allemand", self.log.read_text())
        self.assertIn("B204", self.log.read_text())
        self.assertEqual(len(self.at("2026-12-15T10:05", sent)), 1)        # semaine suivante

    def test_devoirs_pour_demain_le_soir(self):
        sent = {}
        self.assertEqual(self.at("2026-12-08T17:30", sent), [])
        self.assertEqual(self.at("2026-12-08T18:02", sent), ["devoirs:2026-12-09"])
        self.assertEqual(self.at("2026-12-08T21:00", sent), [])
        self.assertIn("Pour demain : 1 devoir", self.log.read_text())

    def test_service_complet_une_passe(self):
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-08T10:00"
        os.environ["SMOKY_PLANNER_ONCE"] = "1"
        try:
            r.main()
            r.main()   # 2e passage : le rappel est mémorisé dans rappels.json, pas de doublon
        finally:
            os.environ.pop("SMOKY_PLANNER_ONCE")
        self.assertEqual(self.log.read_text().count("TD Allemand"), 1)


if __name__ == "__main__":
    unittest.main()
