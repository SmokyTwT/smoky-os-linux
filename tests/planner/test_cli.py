"""SMOKY PLANNER : commandes du widget (fait / afaire / devoir) et relecture par l'appli ouverte."""
import os, sys, tempfile, unittest
from pathlib import Path
LIB = os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner"))
sys.path.insert(0, LIB)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class Cli(unittest.TestCase):
    def setUp(self):
        os.environ["XDG_DATA_HOME"] = tempfile.mkdtemp()
        from smoky_planner import model as m, cli
        self.m, self.cli = m, cli
        p = m.Planner(); self.h = p.add_homework("Rédaction anglais", "Anglais", "2026-12-10"); p.save()

    def test_fait_puis_afaire(self):
        self.assertEqual(self.cli.main(["fait", self.h.id]), 0)
        self.assertTrue(self.m.Planner().homework[0].done)
        self.assertEqual(self.cli.main(["afaire", self.h.id]), 0)
        self.assertFalse(self.m.Planner().homework[0].done)

    def test_devoir_et_erreurs(self):
        self.assertEqual(self.cli.main(["devoir", "Vocabulaire", "2026-12-11", "Allemand"]), 0)
        self.assertEqual(len(self.m.Planner().homework), 2)
        self.assertEqual(self.cli.main(["devoir", "x", "11/12"]), 1)
        self.assertEqual(self.cli.main(["fait", "inconnu"]), 1)
        self.assertEqual(self.cli.main(["n'importe"]), 64)

    def test_appli_ouverte_relit_le_fichier(self):
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtTest import QTest
        app = QGuiApplication.instance() or QGuiApplication([])
        from smoky_planner.app import Backend
        b = Backend(self.m.Planner())
        QTest.qWait(50)
        self.cli.main(["fait", self.h.id])                     # le widget coche le devoir
        for _ in range(40):
            QTest.qWait(50)
            if b.p.homework[0].done:
                break
        self.assertTrue(b.p.homework[0].done)
        b.addHomework("Partiel", "Maths", "")                  # puis l'appli enregistre à son tour…
        self.assertTrue(self.m.Planner().homework[0].done)     # …sans écraser la coche du widget


if __name__ == "__main__":
    unittest.main()
