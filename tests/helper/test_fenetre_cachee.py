"""Fenêtre cachée ou réduite : Helper ne relit plus rien (v1.21 ; rapport du Z13 du 23 déc. : ouvert derrière un jeu).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/helper
"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = Path(os.environ.get("SMOKY_HELPER_DIR", ROOT / "system/usr/libexec/smoky-helper"))

ESSAI = r"""
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import smoky_helper as sh
from PySide6.QtGui import QGuiApplication, QWindow
app = QGuiApplication(sys.argv[:1])
h = sh.Helper()
h._timer.setInterval(100)
relus = []
h._timer.timeout.connect(lambda: relus.append(1))
def attendre(s):
    fin = time.monotonic() + s
    while time.monotonic() < fin:
        app.processEvents(); time.sleep(0.01)
def reveils():
    relus.clear(); attendre(1); return len(relus)
def etat(n):
    (sh.RUN_DIR / "state.json").write_text(json.dumps({"mode": "SILENT", "time": n}))
w = QWindow(); h.suivre(w)
out = {}
w.show(); attendre(0.3); out["vue"] = reveils()
w.showMinimized(); attendre(0.3); out["reduite"] = reveils()
etat(2); w.showNormal(); attendre(0.05); out["retour"] = h._state.get("time"); out["revue"] = reveils()
w.hide(); attendre(0.3); out["cachee"] = reveils()
print(json.dumps(out))
"""


class FenetreCachee(unittest.TestCase):
    def test_plus_rien_quand_elle_est_cachee(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "state.json").write_text(json.dumps({"mode": "SILENT", "time": 1}))
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=d, XDG_CONFIG_HOME=d + "/cfg", SMOKY_RUN_DIR=d,
                       PYTHONDONTWRITEBYTECODE="1")
            r = subprocess.run([sys.executable, "-c", ESSAI, str(DIR)], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        v = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertGreaterEqual(v["vue"], 3, v)
        self.assertGreaterEqual(v["revue"], 3, v)
        self.assertEqual((v["reduite"], v["cachee"]), (0, 0), v)
        self.assertEqual(v["retour"], 2, "au retour, l'état affiché doit être à jour tout de suite")

    def test_la_vraie_fenetre_est_suivie(self):
        self.assertIn("helper.suivre(engine.rootObjects()[0])", (DIR / "smoky_helper.py").read_text())


if __name__ == "__main__":
    unittest.main()
