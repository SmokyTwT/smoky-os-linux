"""Carte « Automatique » de Helper : interrupteurs partagés avec smoky-session (auto.json, relu ici par la commande smoky_auto.py) et ce
qui se passe en ce moment.
    python3 tests/lancer.py discover -s tests/helper -p test_automatique.py
"""
import json, os, sys, time, unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from pont import SILENT, SYSTEME, Banc, Fenetre

sys.path.insert(0, os.environ.get("SMOKY_HELPER_DIR", str(SYSTEME / "usr/libexec/smoky-helper")))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
import smoky_auto  # noqa: E402

JEU, COURS, SON, ECRAN = "Automatique en jeu", "Automatique en cours", "Couper le son en cours", "Silence sur un vidéoprojecteur ou un écran externe"
COUPE = "Interrupteur coupé : SMOKY ne touche pas aux notifications."


class Carte(unittest.TestCase):
    def setUp(self):
        self.b = Banc(SILENT); self.addCleanup(self.b.fermer)
        self.f = None

    def ouvrir(self):
        self.f = Fenetre(self.b, SMOKY_PLANNER_DIR=str(self.b.d / "planner")); self.addCleanup(self.f.fermer)
        self.f("passer", ms=400)
        return self.f

    def fichier(self):
        return json.loads((self.b.d / "home/.config/smoky/auto.json").read_text())

    def commande(self, f, **k):
        with mock.patch.dict(os.environ, XDG_CONFIG_HOME=str(self.b.d / "home/.config"), XDG_STATE_HOME=str(self.b.d / "home/.local/state")):
            return f(**k)

    def etat(self, boost=0, **plus):
        (self.b.d / "run/state.env").write_text(f"GAME_BOOST={boost}\n")
        self.b.publier(dict(SILENT, **plus)); self.f("relire")

    def situation(self):
        t = self.f("textes")
        t = t[t.index("Automatique") + 1:]
        return t[:next(i for i, x in enumerate(t) if x.startswith("En jeu : "))]

    def coche(self, n):
        return self.f.gestes()[n][1]

    def test_interrupteurs(self):
        f = self.ouvrir()
        self.assertFalse((self.b.d / "home/.config/smoky/auto.json").exists())
        self.assertEqual([self.coche(n) for n in (JEU, COURS, SON, ECRAN)], [True] * 4)
        f.toucher(SON)
        self.assertFalse(self.commande(smoky_auto.son_voulu))
        f.toucher(COURS)
        self.assertEqual(self.fichier(), {"jeu": True, "cours": False, "son": False})
        self.assertNotIn(SON, f.gestes())                                   # sans objet quand « En cours » est coupé, mais gardé
        f.toucher(COURS)
        self.assertFalse(self.coche(SON))
        f.toucher(ECRAN)
        self.assertFalse(self.commande(smoky_auto.ecran_voulu))
        retenus = self.b.d / "home/.local/state/smoky/auto-ecrans.json"
        retenus.parent.mkdir(parents=True, exist_ok=True); retenus.write_text('{"laisses": ["abc"]}')
        f.toucher(ECRAN)
        self.assertEqual((self.commande(smoky_auto.ecran_voulu), retenus.exists()), (True, False))      # écrans retenus oubliés

    def test_ce_qui_se_passe(self):
        f = self.ouvrir()
        jeu = lambda nom, actif=True: {"game": {"active": actif, "name": nom}}
        self.assertEqual(self.situation(), ["Rien en ce moment"])
        self.etat(**jeu("<b>Hades II</b>"))
        self.assertEqual(self.situation(), ["Jeu en cours : <b>Hades II</b>", "Sur batterie : la puissance n'est pas augmentée."])
        self.etat(1, on_ac=True, mode="SECTEUR", **jeu("Hades II"))
        self.assertEqual(self.situation()[1:], ["Processeur en profil performances, ventilateurs renforcés."])
        self.etat(on_ac=True, mode="BEAST", **jeu(None))
        f.toucher(JEU)
        self.assertEqual("\n".join(self.situation()), "Jeu en cours\nLe matériel reste en BEAST.\n" + COUPE)
        self.etat(**jeu(None, False))
        self.assertEqual(self.situation(), ["Rien en ce moment"])

    def test_cours(self):
        n = datetime.now().replace(second=0, microsecond=0)
        fin = n + timedelta(minutes=45)
        (self.b.d / "planner").mkdir()
        def seance(genre):
            (self.b.d / "planner/planner.json").write_text(json.dumps({"sessions": [{"id": "a", "title": "Maths", "kind": genre,
                "start": (n - timedelta(minutes=30)).isoformat(), "end": fin.isoformat()}]}))
        seance("TD")
        f = self.ouvrir()
        dit = f"Cours jusqu'à {fin.hour} h {fin.minute:02}"
        self.assertEqual(self.situation(), [dit])
        self.etat(game={"active": True, "name": "Hades II"})
        self.assertEqual("\n".join(self.situation()).split("\n")[:2], ["Jeu en cours : Hades II", dit])
        self.etat()
        f.toucher(COURS)
        self.assertEqual(self.situation(), [dit, COUPE])
        seance("Autre")
        self.ouvrir()
        self.assertEqual(self.situation(), ["Rien en ce moment"])

    def test_rien_n_est_lu_hors_de_l_ecran(self):
        """L'emploi du temps et la sauvegarde ne sont lus que carte à l'écran."""
        f = Fenetre(self.b, taille="460x600"); self.addCleanup(f.fermer)
        f("passer", ms=400)
        self.assertEqual(self.b.faits(), [])
        f("ouvrir", "sauvegarde"); f("passer", ms=300)
        self.assertEqual(self.b.faits(), ["smoky-sauvegarde etat --json"])

    def test_reglage_impossible_a_ecrire(self):
        c = self.b.d / "home/.config/smoky"
        f = self.ouvrir()
        for x in c.iterdir():
            x.unlink()
        c.rmdir(); c.write_text("un fichier à la place du dossier")
        f.toucher(JEU)
        self.assertIn("Le réglage n'a pas pu être enregistré.", f("textes"))
        self.assertTrue(self.coche(JEU))


if __name__ == "__main__":
    unittest.main()
