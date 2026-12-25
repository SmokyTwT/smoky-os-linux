"""Fenêtre « XG Mobile détecté » : smoky-session lance « smoky-helper --xg » ; la fenêtre elle-même : helper/tests/ecrans.rs."""
import os, sys, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
from pont import Pont  # noqa: E402


class Repli(unittest.TestCase):
    """Sans fenêtre possible, le service garde la notification classique."""
    def test_fenetre_absente(self):
        with mock.patch.dict(os.environ, SMOKY_XG_FENETRE="/nulle/part.py"):
            self.assertFalse(Pont().fenetre_beast())


if __name__ == "__main__":
    unittest.main()
