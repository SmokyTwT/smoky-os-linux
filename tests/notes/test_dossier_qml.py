"""SMOKY Notes (Qt Widgets) lit ses couleurs dans Theme.qml : celui de sa copie du dépôt, pas d'une autre
(voir tests/composants.py)."""
import os, sys, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import composants  # noqa: E402  (pose SMOKY_QML_DIR pour toute la suite)

LIB = os.environ.get("SMOKY_NOTES_LIB", str(composants.RACINE / "system/usr/lib/smoky-notes"))


class DossierQml(unittest.TestCase):
    def test_couleurs_de_cette_copie(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        sys.path.insert(0, LIB)
        from smoky_notes import main
        lus, lire = [], Path.read_text
        with mock.patch.object(Path, "read_text", lambda f, *a, **k: (lus.append(f), lire(f, *a, **k))[1]):
            main.theme_tokens()
        self.assertEqual(lus, [composants.ATTENDU / "Smoky/Theme.qml"])


if __name__ == "__main__":
    unittest.main()
