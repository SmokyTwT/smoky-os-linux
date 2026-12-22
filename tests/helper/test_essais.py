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


    ANCIENS = {"beast": "0.53", "xg-retrait": "0.30", "veille": "0.39", "stylet": "0.20", "rotation": "0.70", "hz": "0.32",
               "apparence": "0.62", "planner": "0.56", "nas": "0.25", "jeu": "0.45", "fortnite": "0.72", "chaleur": "0.77"}

    def test_essais_deja_faits_intacts(self):
        """Les réponses déjà données tiennent à l'identifiant et à « depuis » : les changer les effacerait."""
        c = json.loads(CAT.read_text())
        self.assertEqual({e["id"]: e["depuis"] for e in c[:12]}, self.ANCIENS)

    def test_nouveaux_essais_courts_et_simples(self):
        nouveaux = json.loads(CAT.read_text())[12:]
        self.assertTrue(1 <= len(nouveaux) <= 6)
        for e in nouveaux:
            self.assertLessEqual(len(e["titre"]), 40, e["id"])
            self.assertLessEqual(len(e["comment"]), 160, e["id"])
            self.assertEqual(e["comment"].count(". ") + e["comment"].count("? "), 0, e["id"])      # une seule phrase
            self.assertIn(" : ", e["comment"], e["id"])                                        # quoi faire : quoi regarder
            for mot in ("smokyd", "SDDM", "PL1", "S0ix", "LED", "EC ", "tr/min", "veille matérielle"):
                self.assertNotIn(mot, e["titre"] + e["comment"], e["id"])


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

    def test_reponses_d_avant_gardees_et_nouveaux_a_faire(self):
        """Compte de Smoky : 12 réponses données en 0.90 ; les nouveaux essais passent devant, rien n'est perdu."""
        for i in Catalogue.ANCIENS:
            essais.marquer(i, "probleme" if i == "fortnite" else "ok", "SMOKY OS 0.90 (Fedora 44)")
        l = essais.liste()
        n = len(l) - 12
        self.assertEqual([e["etat"] for e in l], [""] * n + ["ok"] * 10 + ["probleme", "ok"])
        r = essais.resume()                                          # ce que le rapport de diagnostic reprend
        self.assertTrue(r.startswith(f"12 essai(s) sur {n + 12}"))
        self.assertEqual(r.count("à faire "), n)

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
