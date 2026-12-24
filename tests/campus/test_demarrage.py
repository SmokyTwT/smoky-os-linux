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

    def test_trousseau_verrouille_ne_retient_pas_la_fenetre(self):
        """KWallet attend son mot de passe : la fenêtre est prête avant la réponse (elle attendait jusqu'à 15 s), dit « En
        ligne », et le jeton arrive ensuite. Le trousseau du test ne répond qu'une fois la fenêtre prête."""
        code = """
import os, pathlib, sys, time
from PySide6.QtCore import QCoreApplication
q = QCoreApplication([])
from smoky_campus import app
b = app.Backend()
vu = []
b.changed.connect(lambda: vu.append(1))
avant = (b.page, b.online)                      # le trousseau n'a pas répondu : sinon ce programme resterait bloqué
def attendre(quoi):
    fin = time.monotonic() + 20
    while quoi() and time.monotonic() < fin:
        q.processEvents(); time.sleep(.01)
pathlib.Path(sys.argv[1]).touch()
attendre(lambda: b._lecture is not None)
print("RESULTAT", avant, b.online, b.token, len(vu), flush=True)
c = app.Backend()                               # une action qui a besoin du jeton l'attend
print("RESULTAT", c.token, flush=True)
d = app.Backend(); d.token = "neuf"             # connexion pendant la lecture : l'ancien jeton ne revient pas
fil = [t for t in __import__("threading").enumerate() if t.daemon]
[t.join(20) for t in fil]; q.processEvents()
print("RESULTAT", d.token, flush=True)
os._exit(0)
"""
        for reponse, attendu in (("echo jeton", ["('main', True) True jeton 0", "jeton", "neuf"]),
                                 ("exit 1", ["('main', True) False None 1", "None", "neuf"])):
            with self.subTest(reponse), tempfile.TemporaryDirectory() as d:
                d = Path(d)
                (d / "campus").mkdir()
                (d / "campus/cache.json").write_text('{"site": "https://moodle.exemple.fr", "courses": []}')
                outil = d / "secret-tool"
                outil.write_text(f"#!/bin/sh\nwhile [ ! -e {d}/pret ]; do sleep 0.02; done\n{reponse}\n")
                outil.chmod(0o755)
                env = dict(os.environ, HOME=str(d), SMOKY_CAMPUS_DIR=str(d / "campus"), SMOKY_CAMPUS_FILES=str(d / "docs"),
                           SMOKY_CAMPUS_NO_SYNC="1", SMOKY_SECRET_TOOL=str(outil), PYTHONPATH=os.pathsep.join([LIB, PLANNER]))
                r = subprocess.run([sys.executable, "-c", code, str(d / "pret")], env=env, capture_output=True, text=True, timeout=60)
                self.assertEqual([l[9:] for l in r.stdout.splitlines() if l.startswith("RESULTAT ")], attendu, r.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
