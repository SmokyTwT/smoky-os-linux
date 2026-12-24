"""v1.12 : avis « BEAST arrêté sur batterie » (smoky-session, session/src/avis.rs), une seule fois.
    python3 -m unittest discover -s tests/notify
"""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
from pont import Pont  # noqa: E402


class AvisBeastRelache(unittest.TestCase):
    def setUp(self):
        self.m = Pont()
        self.st = {"mode": "SILENT", "hint": "beast_released",
                   "hint_message": "Sur batterie, BEAST est arrêté pour l'autonomie : mode automatique (SILENT). "
                                   "Pour le reprendre : « smokyctl profil beast »"}

    def test_dit_une_fois_avec_le_moyen_de_reprendre(self):
        titre, texte = self.m.avis_beast_relache("beast_released", "none", self.st)
        self.assertIn("batterie", titre)
        self.assertIn("smokyctl profil beast", texte)
        self.assertIsNone(self.m.avis_beast_relache("beast_released", "beast_released", self.st))

    def test_au_demarrage_de_la_session_aussi(self):
        self.assertIsNotNone(self.m.avis_beast_relache("beast_released", None, self.st))

    def test_rien_pour_les_autres_avis(self):
        for h in ("none", "xg_detected", "xg_enabled_but_absent", None):
            self.assertIsNone(self.m.avis_beast_relache(h, "none", self.st))


if __name__ == "__main__":
    unittest.main()
