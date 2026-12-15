"""Clavier virtuel de l'écran de connexion (Qt Virtual Keyboard).
Sur le Z13 (15 déc.), le bouton « Clavier virtuel » ne faisait rien : le module n'était pas activé dans
l'écran de connexion. On vérifie la configuration, puis le vrai comportement dans un processus à part.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/sddm
"""
import json, os, subprocess, sys, unittest
from pathlib import Path

ICI = Path(__file__).resolve().parent
CONF = Path(os.environ.get("SMOKY_SDDM_CONF", ICI.parents[1] / "system/etc/sddm.conf.d/zz-smoky.conf"))


def lancer(module):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_IM_MODULE=module)
    r = subprocess.run([sys.executable, str(ICI / "clavier_virtuel.py")], env=env, capture_output=True, text=True,
                       timeout=90, cwd=str(ICI))
    ligne = next((l for l in r.stdout.splitlines() if l.startswith("RESULTAT ")), None)
    assert ligne, r.stdout[-1500:] + r.stderr[-1500:]
    return json.loads(ligne[9:])


class Configuration(unittest.TestCase):
    def test_module_transmis_a_l_ecran_de_connexion(self):
        conf = CONF.read_text()
        env = next(l for l in conf.splitlines() if l.startswith("GreeterEnvironment="))
        self.assertIn("QT_IM_MODULE=qtvirtualkeyboard", env)
        self.assertIn("InputMethod=qtvirtualkeyboard", conf)


class Clavier(unittest.TestCase):
    def test_bouton_ouvre_le_clavier_et_on_peut_taper(self):
        r = lancer("qtvirtualkeyboard")
        self.assertTrue(r["panneau"] and r["visible"] and r["actif"], r)
        self.assertGreater(r["hauteur"], 100)
        self.assertEqual(r["texte_tape"], 3, r)
        self.assertEqual(r["erreurs"], [])


if __name__ == "__main__":
    unittest.main()
