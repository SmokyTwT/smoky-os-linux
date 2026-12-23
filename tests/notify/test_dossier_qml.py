"""Cette suite teste les composants QML de sa copie du dépôt, pas ceux d'une autre (voir tests/composants.py)."""
import os, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import composants  # noqa: E402  (pose SMOKY_QML_DIR pour toute la suite)


class DossierQml(unittest.TestCase):
    def test_composants_de_cette_copie(self):
        dossier = Path(os.environ.get("SMOKY_HELPER_DIR") or composants.RACINE / "system/usr/libexec/smoky-helper")
        composants.verifier(self, "XG", commande=[dossier / "smoky_xg.py"], SMOKY_RUN_DIR="/nonexistent", SMOKY_XG_REBOOT="true")


if __name__ == "__main__":
    unittest.main()
