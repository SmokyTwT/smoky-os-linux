"""smokyd lent, muet, absent ; programme manquant ou refusé : dit clairement, jamais figé, jamais de faux succès.
    python3 tests/lancer.py discover -s tests/helper -p test_reponses.py
"""
import time, unittest

from pont import SILENT, Banc, Fenetre

ABSENT = "smokyd ne répond pas (systemctl status smokyd)"
ATTENTE = "en attente de la réponse…"


class Reponses(unittest.TestCase):
    def fenetre(self, **cas):
        self.b = Banc(**{"etat": SILENT, **cas})
        self.addCleanup(self.b.fermer)
        f = Fenetre(self.b)
        self.addCleanup(lambda: f.p.poll() is None and f.fermer())
        f("passer", ms=300); self.b.faits()
        return f

    def test_smokyd_muet(self):
        """La fenêtre vit pendant les 5 s d'attente, le dit, puis dit l'échec ; les commandes suivantes partent dans l'ordre."""
        f = self.fenetre(reponse="muet")
        debut = time.monotonic()
        self.assertEqual(f("clic", "Mode : Silent, autonomie"), "touché")
        self.assertTrue(f("vivre", ms=1200))
        self.assertIn(ATTENTE, f("textes"))
        self.assertEqual(f("clic", "Limite de charge : 60 %, toujours branché"), "touché")
        self.assertLess(time.monotonic() - debut, 3)
        self.assertEqual(self.b.faits(), ["smokyd profil silent"])
        f.attendre(lambda: ABSENT in f("textes"))
        self.b.reponse = None
        f("passer", ms=50)
        self.assertEqual(self.b.faits(), ["smokyd charge 60"])

    def test_fermee_avec_une_commande_en_route(self):
        """Fenêtre fermée juste après l'appui : la commande part quand même."""
        f = self.fenetre()
        f("clic", "Limite de charge : 60 %, toujours branché"); f("clic", "Animations : Réduites, tout s'affiche d'un coup")
        f.fermer()
        self.assertEqual(self.b.faits(), ["smokyd charge 60", "animations reduites"])

    def test_refus_et_absence(self):
        for cas, dit in ((dict(reponse="err Standard vers Éco à chaud : refusé"), "Standard vers Éco à chaud : refusé"),
                         (dict(smokyd=False), ABSENT)):
            f = self.fenetre(**cas)
            f.toucher("Carte graphique : Éco, 3050 Ti coupée")
            self.assertIn(dit, f("textes"))
            self.assertNotIn("gpu eco", f("textes"))
            f.fermer()

    def test_programmes_refuses_ou_absents(self):
        for casse in ("refusé", "absent"):
            f = self.fenetre(maj={"state": "ready"})
            for p in ("kscreen-doctor", "police", "animations", "smoky-jeu", "systemctl", "diag"):
                if casse == "absent":
                    (self.b.d / "bin" / p).unlink()
                else:
                    self.b.programme(p, "echo 'Interactive authentication required.' >&2; exit 1")
            env_path = set(f("textes"))
            for bouton in ("Écran : 60 Hz, économie", "Police du système : Classique, Nunito, plus sobre",
                           "Animations : Réduites, tout s'affiche d'un coup", "Réglage des jeux : Perf max, latence minimale",
                           "Redémarrer pour installer", "Créer un rapport de diagnostic"):
                with self.subTest(casse=casse, bouton=bouton):
                    avant = f.gestes()
                    self.assertEqual(f.toucher(bouton, ms=150), "touché")
                    neufs = [t for t in f("textes") if t not in env_path]
                    self.assertTrue(any(m in " ".join(neufs) for m in ("impossible", "n'a pas", "introuvable", "pas pu", "échou", "refus", " non ")), neufs)
                    if " : " in bouton and "Écran" not in bouton:
                        self.assertEqual(f.gestes()[bouton][1], avant[bouton][1], "coché alors que rien n'a changé")
            f.fermer()

    def test_autre_dossier(self):
        f = self.fenetre()
        self.b.programme("smoky-sauvegarde", 'echo \'{"dossier": "/x", "defaut": true}\'')
        f("passer", ms=200)
        f.fermer()
        f = Fenetre(self.b); self.addCleanup(f.fermer)
        f("passer", ms=400); self.b.faits()
        self.b.programme("kdialog", "echo '/media/Clé à moi'")
        f.toucher("Sauvegarder dans un autre dossier", ms=200)
        self.assertEqual(self.b.faits(), [f"kdialog --title Dossier des sauvegardes --getexistingdirectory …/home",
                                          "smoky-sauvegarde dossier /media/Clé à moi --json", "smoky-sauvegarde etat --json"])
        self.b.programme("kdialog", "exit 1")                                 # annulé : rien
        f.toucher("Sauvegarder dans un autre dossier", ms=200)
        self.assertEqual(len(self.b.faits()), 1)
        f.fermer()
        (self.b.d / "bin/kdialog").unlink()                                   # absent : dans l'image, le vrai est dans /usr/bin
        f = Fenetre(self.b, PATH=str(self.b.d / "bin")); self.addCleanup(f.fermer)
        f("passer", ms=400)
        f.toucher("Sauvegarder dans un autre dossier", ms=200)
        self.assertTrue(any("impossible d'ouvrir le choix de dossier" in t for t in f("textes")))

    def test_ecran_muet_ne_retient_pas_la_fenetre(self):
        """Les trois réglages sont lus à côté ; un choix fait avant leur réponse n'est pas perdu."""
        b = self.b = Banc(SILENT); self.addCleanup(b.fermer)
        for p, dit in (("police", "maquette"), ("animations", "normales")):
            b.programme(p, f'if [ "$1" = etat ]; then while [ ! -e {b.d}/pret ]; do sleep .02; done; echo {dit}; fi')
        with Fenetre(b) as f:
            g = f.gestes()
            self.assertFalse(g["Animations : Normales, fondus et glissements"][1])
            f.toucher("Animations : Réduites, tout s'affiche d'un coup")
            (b.d / "pret").touch()
            f.attendre(lambda: f.gestes()["Animations : Réduites, tout s'affiche d'un coup"][1])
            self.assertIn("animations reduites", b.faits())


if __name__ == "__main__":
    unittest.main()
