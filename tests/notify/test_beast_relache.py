"""v1.12 : avis « BEAST arrêté sur batterie » (smoky_notify.avis_beast_relache), une seule fois.
    python3 -m unittest discover -s tests/notify
"""
import importlib.util, os, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTIFY = os.environ.get("SMOKY_NOTIFY", str(ROOT / "system/usr/libexec/smoky-helper/smoky_notify.py"))


class AvisBeastRelache(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("smoky_notify", NOTIFY)
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)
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
