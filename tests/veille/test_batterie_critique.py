"""v1.25 : à la batterie critique, extinction propre et non veille (l'hibernation est bloquée par le verrouillage du noyau).

Clés et valeurs lues dans PowerDevil 6.8.4 : PowerDevilGlobalSettings.kcfg ([BatteryManagement]) et powerdevilenums.h
(Sleep = 1, Hibernate = 2, Shutdown = 8). Sans hibernation, son défaut est Sleep (powerdevilsettingsdefaults.cpp).
"""
import configparser, os, shutil, subprocess, tempfile, unittest
from pathlib import Path

DEPOT = Path(__file__).resolve().parents[2] / "system/etc/xdg"
XDG = Path(os.environ.get("SMOKY_XDG") or (DEPOT if DEPOT.is_dir() else "/etc/xdg"))


class Critique(unittest.TestCase):
    def test_extinction_par_defaut_jamais_imposee(self):
        texte = (XDG / "powerdevilrc").read_text()
        c = configparser.ConfigParser(interpolation=None, delimiters=("=",))
        c.optionxform = str
        c.read_string(texte)
        b = c["BatteryManagement"]
        self.assertEqual(b["BatteryCriticalAction"], "8")
        # un avis bien avant, et assez de réserve pour fermer les applis (jusqu'à 2 min si l'une résiste)
        self.assertGreaterEqual(int(b["BatteryCriticalLevel"]), 5)
        self.assertGreater(int(b["BatteryLowLevel"]), int(b["BatteryCriticalLevel"]))
        self.assertNotIn("[$", texte)                  # « [$i] » interdirait le choix du compte

    @unittest.skipUnless(shutil.which("kreadconfig6"), "kreadconfig6 absent")
    def test_le_choix_du_compte_passe_avant(self):
        with tempfile.TemporaryDirectory() as h:
            def lire():
                return subprocess.run(["kreadconfig6", "--file", "powerdevilrc", "--group", "BatteryManagement", "--key",
                                       "BatteryCriticalAction"], capture_output=True, text=True, timeout=30,
                                      env={**os.environ, "HOME": h, "XDG_CONFIG_HOME": h, "XDG_CONFIG_DIRS": str(XDG)}).stdout.strip()
            self.assertEqual(lire(), "8")
            Path(h, "powerdevilrc").write_text("[BatteryManagement]\nBatteryCriticalAction=1\n")
            self.assertEqual(lire(), "1")


if __name__ == "__main__":
    unittest.main()
