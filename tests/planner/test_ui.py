"""La fenêtre de SMOKY PLANNER s'ouvre sans erreur QML (sans écran) et l'ajout d'un cours marche."""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path
LIB = os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner"))
sys.path.insert(0, LIB)


class Fenetre(unittest.TestCase):
    def test_ouverture_et_capture(self):
        with tempfile.TemporaryDirectory() as d:
            shot = os.environ.get("SMOKY_PLANNER_CAPTURE") or str(Path(d) / "planner.png")
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SMOKY_MULTI_INSTANCE="1", SMOKY_PLANNER_DIR=d, SMOKY_PLANNER_NO_SYNC="1",
                       SMOKY_PLANNER_SCREENSHOT=shot, PYTHONPATH=LIB, SMOKY_PLANNER_NOW="2026-12-08T10:40", HOME=d)
            r = subprocess.run([sys.executable, "-m", "smoky_planner.app"], env=env, capture_output=True,
                               text=True, timeout=90)
            errors = [l for l in r.stderr.splitlines() if any(k in l for k in ("Error", "error:", "is not defined", "Cannot"))]
            self.assertEqual(errors, [], r.stderr[-2000:])
            self.assertTrue(Path(shot).stat().st_size > 5000)

    def test_backend_ajout_cours(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication.instance() or QGuiApplication([])
        from smoky_planner import app as a, model as m
        with tempfile.TemporaryDirectory() as d:
            os.environ["SMOKY_PLANNER_NOW"] = "2026-12-08T10:40"
            b = a.Backend(m.Planner(Path(d) / "planner.json"))
            self.assertFalse(b.saveSession({"title": "", "date": "2026-12-09", "start": 480, "end": 600}))
            self.assertFalse(b.saveSession({"title": "TD", "date": "2026-12-09", "start": 600, "end": 480}))
            self.assertTrue(b.saveSession({"title": "TD Physique", "kind": "", "date": "2026-12-09", "start": 480,
                                           "end": 600, "room": "C3", "teacher": "", "weeks": 3}))
            ev = b.events
            self.assertEqual([(e["title"], e["kind"], e["day"], e["time"]) for e in ev],
                             [("TD Physique", "TD", 2, "08:00 – 10:00")])
            b.next(); b.next(); b.next()
            self.assertEqual(len(b.events), 1)          # encore là 3 semaines plus tard
            b.next()
            self.assertEqual(len(b.events), 0)
            self.assertTrue(m.Planner(Path(d) / "planner.json").sessions)   # bien enregistré
            os.environ.pop("SMOKY_PLANNER_NOW")


    def test_prochain_partiel(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication.instance() or QGuiApplication([])
        from smoky_planner import app as a, model as m
        with tempfile.TemporaryDirectory() as d:
            os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T10:00"
            p = m.Planner(Path(d) / "planner.json")
            p.add_session(title="TD Allemand", start="2026-12-15T14:00", end="2026-12-15T16:00")
            p.add_session(title="Partiel Allemand", start="2026-12-18T09:00", end="2026-12-18T11:00", room="Amphi A")
            b = a.Backend(p)
            e = b.nextExam
            self.assertTrue(e["valid"])
            self.assertEqual((e["title"], e["count"], e["room"]), ("Partiel Allemand", "J-3", "Amphi A"))
            os.environ["SMOKY_PLANNER_NOW"] = "2026-12-17T20:00"
            self.assertEqual(b.nextExam["count"], "demain")
            os.environ["SMOKY_PLANNER_NOW"] = "2026-12-18T12:00"
            self.assertFalse(b.nextExam["valid"])        # passé
            os.environ.pop("SMOKY_PLANNER_NOW")

    def test_defilement_initial_garde_le_cours_en_cours(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication.instance() or QGuiApplication([])
        from smoky_planner import app as a, model as m
        with tempfile.TemporaryDirectory() as d:
            p = m.Planner(Path(d) / "planner.json")
            p.add_session(title="CM Mécanique", start="2026-12-15T08:00", end="2026-12-15T10:30")
            b = a.Backend(p)
            os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T10:00"
            self.assertEqual(b.scrollMinutes, 7 * 60 + 45)        # le CM de 8 h reste visible
            os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T14:00"
            self.assertEqual(b.scrollMinutes, 13 * 60)            # cours fini : une heure avant maintenant
            os.environ.pop("SMOKY_PLANNER_NOW")

    def test_capture_avec_partiel(self):
        with tempfile.TemporaryDirectory() as d:
            sys.path.insert(0, LIB)
            from smoky_planner import model as m
            os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T10:00"
            p = m.Planner(Path(d) / "planner.json")
            p.add_session(title="TD Allemand", start="2026-12-15T14:00", end="2026-12-15T16:00", room="B204")
            p.add_session(title="Partiel Allemand", start="2026-12-18T09:00", end="2026-12-18T11:00", room="Amphi A")
            p.save()
            os.environ.pop("SMOKY_PLANNER_NOW")
            shot = os.environ.get("SMOKY_PLANNER_CAPTURE_PARTIEL") or str(Path(d) / "partiel.png")
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SMOKY_MULTI_INSTANCE="1", SMOKY_PLANNER_DIR=d, SMOKY_PLANNER_NO_SYNC="1",
                       SMOKY_PLANNER_SCREENSHOT=shot, PYTHONPATH=LIB, SMOKY_PLANNER_NOW="2026-12-15T10:00", HOME=d)
            r = subprocess.run([sys.executable, "-m", "smoky_planner.app"], env=env, capture_output=True, text=True, timeout=90)
            errors = [l for l in r.stderr.splitlines() if any(k in l for k in ("Error", "error:", "is not defined", "Cannot"))]
            self.assertEqual(errors, [], r.stderr[-2000:])
            self.assertTrue(Path(shot).stat().st_size > 5000)


if __name__ == "__main__":
    unittest.main()
