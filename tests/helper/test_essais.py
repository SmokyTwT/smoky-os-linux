"""Parcours « À essayer » de Helper : catalogue, réponses, rapport.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/helper
"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = Path(os.environ.get("SMOKY_HELPER_DIR", ROOT / "system/usr/libexec/smoky-helper"))
CAT = Path(os.environ.get("SMOKY_ESSAIS", ROOT / "system/usr/share/smoky/essais.json"))
sys.path.insert(0, str(DIR))
import essais  # noqa: E402


class Catalogue(unittest.TestCase):
    def test_bien_forme(self):
        c = json.loads(CAT.read_text())
        ids = [e["id"] for e in c]
        self.assertEqual(len(ids), len(set(ids)))
        for e in c:
            self.assertTrue(e["titre"] and e["comment"] and e["depuis"])


class Reponses(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        os.environ["XDG_CONFIG_HOME"] = str(self.d)
        os.environ["SMOKY_ESSAIS"] = str(CAT)
        essais.CATALOGUE = CAT

    def test_marquer_puis_effacer(self):
        self.assertTrue(essais.marquer("veille", "ok", "SMOKY OS 0.66 (Fedora 44)"))
        l = {e["id"]: e for e in essais.liste()}
        self.assertEqual(l["veille"]["etat"], "ok")
        self.assertEqual(essais.liste()[-1]["id"], "veille")        # essayés à la fin
        essais.marquer("veille", "", "SMOKY OS 0.66")
        self.assertEqual({e["id"]: e for e in essais.liste()}["veille"]["etat"], "")
        self.assertFalse(essais.marquer("veille", "bof"))

    def test_reponse_trop_ancienne_a_refaire(self):
        essais.marquer("beast", "ok", "SMOKY OS 0.50")             # avant la version de l'essai (0.53)
        self.assertEqual({e["id"]: e for e in essais.liste()}["beast"]["etat"], "")

    def test_resume_pour_le_rapport(self):
        essais.marquer("stylet", "probleme", "SMOKY OS 0.66")
        essais.marquer("hz", "ok", "SMOKY OS 0.66")
        r = essais.resume()
        self.assertTrue(r.startswith("2 essai(s) sur "))
        lignes = r.splitlines()
        self.assertIn("PROBLÈME Écrire au stylet", lignes[1])        # problèmes en premier
        self.assertIn("OK       60 Hz", lignes[2])


class Fenetre(unittest.TestCase):
    def test_carte_et_clic(self):
        d = Path(tempfile.mkdtemp())
        shot = d / "h.png"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", XDG_CONFIG_HOME=str(d), SMOKY_ESSAIS=str(CAT),
                   SMOKY_HELPER_SCREENSHOT=str(shot), SMOKY_RUN_DIR=str(d), SMOKY_POLICE="classique")
        r = subprocess.run([sys.executable, str(DIR / "smoky_helper.py")], env=env, capture_output=True, text=True, timeout=90)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        self.assertEqual([l for l in r.stderr.splitlines() if "main.qml" in l and ("Error" in l or "Type" in l)], [])


if __name__ == "__main__":
    unittest.main()
