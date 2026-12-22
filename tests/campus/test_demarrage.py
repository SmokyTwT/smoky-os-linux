"""SMOKY CAMPUS : démarrage léger (v1.16, « faible empreinte »).
Mesuré : urllib.request (http.client, ssl, email) coûtait ≈ 60 ms de processeur à chaque lancement, alors que la
fenêtre et les cours gardés hors ligne n'en ont pas besoin. Il est importé à la première requête à la Moodle
(moodle.py : _post, download) ; ce test garde ce gain sans chronomètre. Les requêtes elles-mêmes restent
vérifiées contre le faux Moodle (test_client, test_app).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/campus
"""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = os.environ.get("SMOKY_CAMPUS_LIB", str(HERE.parents[1] / "system/usr/lib/smoky-campus"))
PLANNER = os.environ.get("SMOKY_PLANNER_LIB", str(HERE.parents[1] / "system/usr/lib/smoky-planner"))
LOURDS = ("urllib.request", "http.client", "ssl")

# Lance l'appli entière (mode capture : elle se ferme après la capture) et liste, à la sortie, les modules lourds
# importés pendant ce démarrage.
SONDE = """
import atexit, runpy, sys
LOURDS = %r
atexit.register(lambda: print("LOURDS :", ",".join(m for m in LOURDS if m in sys.modules), file=sys.stderr))
sys.argv = ["smoky-campus"]
runpy.run_module("smoky_campus.app", run_name="__main__", alter_sys=True)
""" % (LOURDS,)


class Demarrage(unittest.TestCase):
    def test_client_http_pas_importe_au_lancement(self):
        with tempfile.TemporaryDirectory() as d:
            shot = Path(d) / "c.png"
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SMOKY_MULTI_INSTANCE="1", HOME=d,
                       SMOKY_CAMPUS_DIR=str(Path(d) / "campus"), SMOKY_CAMPUS_FILES=str(Path(d) / "docs"),
                       SMOKY_CAMPUS_NO_SYNC="1", SMOKY_SECRET_TOOL="/nonexistent", SMOKY_CAMPUS_SCREENSHOT=str(shot),
                       PYTHONPATH=os.pathsep.join([LIB, PLANNER]))
            r = subprocess.run([sys.executable, "-c", SONDE], env=env, capture_output=True, text=True, timeout=90)
            self.assertTrue(shot.is_file(), r.stderr[-1500:])
            lignes = [l for l in r.stderr.splitlines() if l.startswith("LOURDS :")]
            self.assertEqual(lignes, ["LOURDS : "], r.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
