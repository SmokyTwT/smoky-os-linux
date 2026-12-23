"""Cette suite ouvre Planner, Campus, Notes et Helper avec les composants QML de sa copie du dépôt (voir tests/composants.py)."""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import composants  # noqa: E402  (pose SMOKY_QML_DIR pour toute la suite)


class DossierQml(unittest.TestCase):
    def test_composants_de_cette_copie(self):
        composants.verifier(self, "PLANNER", "planner", SMOKY_PLANNER_NO_SYNC="1")


if __name__ == "__main__":
    unittest.main()
