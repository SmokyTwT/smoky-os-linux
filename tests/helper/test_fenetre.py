"""SMOKY Helper : rien de coupé, rien qui déborde, cibles ≥ 44 px, aux largeurs du Z13 (v0.93).
Audit : à 400 px « branché en permanence » sortait de son bouton, 13 libellés touchaient le bord, et
« Redémarrer » (changement de carte graphique en attente) faisait 89 × 28 px.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/helper
"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = Path(os.environ.get("SMOKY_HELPER_DIR", ROOT / "system/usr/libexec/smoky-helper"))
_FONTS = ROOT / "system/usr/share/fonts/smoky"
FONTS = {"SMOKY_FONTS_DIR": str(_FONTS)} if _FONTS.is_dir() else {}

SILENT = {"mode": "SILENT", "on_ac": False, "battery": {"percent": 70, "watts": 8.0, "minutes_left": 300},
          "cpu_temp_c": 45, "cpu_mhz": 1400, "egpu_connected": False, "hint": "none",
          "helper": {"profile": "auto", "gpu_current": "eco", "gpu_target": None, "gpu_pending_reboot": False,
                     "gpu_supported": ["eco", "standard", "xg"], "charge_limit": 80, "fans": "auto",
                     "fan_curves": True, "attributes": "asus-armoury",
                     "kbd_backlight": {"level": 2, "max": 3}}}
BEAST = {"mode": "BEAST", "on_ac": True, "cpu_watts": 64.3,
         "battery": {"percent": 60, "watts": 0.0, "minutes_left": None, "status": "Discharging"},
         "cpu_temp_c": 96, "cpu_mhz": 4210, "egpu_connected": True, "egpu_enabled": True, "hint": "xg_detected",
         "helper": {"profile": "beast", "gpu_current": "xg", "gpu_target": "xg", "gpu_pending_reboot": True,
                    "gpu_supported": ["eco", "standard", "ultimate", "xg"], "charge_limit": 60, "fans": "perf",
                    "fan_curves": True, "attributes": "asus-armoury"}}
# v1.12 : BEAST relâché au débranchement, et BEAST choisi de nouveau sur batterie (une ligne d'explication de plus)
RELACHE = dict(SILENT, hint="beast_released")
BEAST_BATTERIE = dict(SILENT, mode="BEAST", helper=dict(SILENT["helper"], profile="beast", gpu_current="standard"))
# v1.15 : rétroéclairage du clavier (4 niveaux dans SILENT, absent dans BEAST) ; une LED à 2 niveaux, au cas où
CLAVIER_2_NIVEAUX = dict(SILENT, helper=dict(SILENT["helper"], kbd_backlight={"level": 1, "max": 1}))
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))
from smoky_ui.capture import DEFAUTS          # tronqué, déborde, hors cadre, cible < 44 (module partagé, v0.97)


class Fenetre(unittest.TestCase):
    def ouvrir(self, etat, largeur, police):
        d = Path(tempfile.mkdtemp())
        (d / "state.json").write_text(json.dumps(etat))
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(d), XDG_CONFIG_HOME=str(d / "cfg"),
                   SMOKY_RUN_DIR=str(d), SMOKY_MULTI_INSTANCE="1", SMOKY_HELPER_SCREENSHOT=str(d / "h.png"),
                   SMOKY_HELPER_WIDTH=str(largeur), SMOKY_HELPER_HEIGHT="2600", SMOKY_HELPER_DELAY="1500", SMOKY_POLICE=police, **FONTS)
        r = subprocess.run([sys.executable, str(DIR / "smoky_helper.py")], env=env, capture_output=True, text=True, timeout=90)
        self.assertTrue((d / "h.png").is_file(), r.stderr[-1500:])
        return [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]

    def test_rien_de_coupe_ni_trop_petit(self):
        for nom, etat in (("SILENT", SILENT), ("BEAST", BEAST), ("RELACHE", RELACHE), ("BEAST_BATTERIE", BEAST_BATTERIE),
                          ("CLAVIER_2_NIVEAUX", CLAVIER_2_NIVEAUX)):
            for largeur in (400, 460, 770):
                for police in ("maquette", "classique"):
                    with self.subTest(mode=nom, largeur=largeur, police=police):
                        self.assertEqual(self.ouvrir(etat, largeur, police), [])


if __name__ == "__main__":
    unittest.main()
