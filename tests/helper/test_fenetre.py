"""SMOKY Helper : rien de coupé, cibles ≥ 44 px aux largeurs du Z13, clavier, `--ouvrir`.
    python3 tests/lancer.py discover -s tests/helper -p test_fenetre.py
"""
import subprocess, tempfile, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pont import BEAST, HELPER, SILENT, Banc, Fenetre
from test_commandes import CAS, moteur

TAILLES = [(400, 600), (460, 860), (768, 1100), (859, 700), (860, 700), (960, 1160), (1536, 900)]


PAGES = {"": "Mode : Auto, selon la prise", "jeux": "Automatique en jeu", "style": "Police du système : Maquette, Inter + Unbounded",
         "systeme": "Créer un rapport de diagnostic", "sauvegarde": "Sauvegarder maintenant"}
ENTREES = {"Jeux et cours": "jeux", "Écran et style": "style", "Système": "systeme", "Sauvegarde": "sauvegarde"}


class Pages(unittest.TestCase):
    """v1.29 : un accueil court, quatre pages ; rien de perdu."""
    def test_accueil_court_et_tout_est_quelque_part(self):
        b = Banc(CAS["secteur"]["etat"]); self.addCleanup(b.fermer)
        moteur(b, {})
        (b.d / "n.json").write_text("[]")
        with Fenetre(b, SMOKY_NOUVEAUTES=str(b.d / "n.json")) as f:
            f("passer", ms=400)
            tous = set(f.gestes())
            trouves = set()
            for p, repere in PAGES.items():
                f("page", p); f("passer", ms=400)
                g = f("gestes")                                            # fenêtre assez haute pour toute la page
                self.assertIn(repere, [x["nom"] for x in g], p)
                if p == "":                                                # l'essentiel sans défiler
                    self.assertLessEqual(max(x["place"][1] + x["place"][3] for x in g), 860)
                    self.assertLessEqual(len(g), 20)
                trouves |= {x["nom"] for x in g}
            self.assertEqual(trouves - tous, set(ENTREES) | {"Retour"})
            self.assertEqual(tous - trouves, set())

    def test_aller_et_revenir(self):
        b = Banc(SILENT); self.addCleanup(b.fermer)
        with Fenetre(b) as f:
            f("page", "")
            for nom, page in ENTREES.items():
                f.toucher(nom); self.assertEqual(f("ou"), page)
                f.toucher("Retour"); self.assertEqual(f("ou"), "")
                f.toucher(nom); f("touche", "Échap"); self.assertEqual(f("ou"), "")
            self.assertEqual([x for x in b.faits() if not x.startswith("smoky-sauvegarde etat")], [])

    def test_ce_qui_demande_attention_se_voit_de_l_accueil(self):
        for cas, avis in (("en jeu, mise à jour prête", "Système, Mise à jour prête"), ("échec de mise à jour", "Système, À voir")):
            b = Banc(**CAS[cas])
            with Fenetre(b) as f:
                f("page", "")
                self.assertIn(avis, f.gestes())
                self.assertEqual("Garder cette version" in f.gestes(), cas.startswith("échec"))      # retour arrière : dit dès l'accueil
            b.fermer()

    def test_une_confirmation_tombe_en_changeant_de_page(self):
        b = Banc(**CAS["xg actif"]); self.addCleanup(b.fermer)
        with Fenetre(b) as f:
            f("page", "")
            f.toucher("Débrancher le XG Mobile…")
            f("page", "jeux"); f("page", "")
            f.toucher("Débrancher le XG Mobile…")                          # premier toucher, pas le second
            self.assertEqual([x for x in b.faits() if x.startswith("smokyd")], [])


class Ergonomie(unittest.TestCase):
    def test_rien_de_coupe_ni_trop_petit(self):
        def une(c):
            (nom, cas), police = c
            b = Banc(**cas)
            moteur(b, dict(cle="CLÉ <b>USB au nom vraiment long", auto=True))
            (b.d / "home/.config/smoky/police").write_text(police + "\n")
            defauts = []
            with Fenetre(b) as f:
                f("passer", ms=400)
                f.toucher("Restaurer une sauvegarde")
                f.toucher("Choisir les dossiers à sauvegarder")
                f.toucher("Retrouver un fichier sauvegardé")
                for l, p in [(l, "tout") for l, _ in TAILLES] + [(l, p) for p in PAGES for l in (400, 460, 860, 1536)]:
                    if p != f("ou"):
                        f("page", p)
                    f("taille", l=l, h=9000)
                    defauts += [(nom, police, l, p, x) for x in f("coupes")]
                    defauts += [(nom, police, l, "cible", g) for g in f("gestes") if min(g["place"][2:]) < 43.9]
                    defauts += [(nom, police, l, "dehors", g) for g in f("gestes") if g["place"][0] < 0 or g["place"][0] + g["place"][2] > l + .1]
            b.fermer()
            return defauts
        with ThreadPoolExecutor(3) as e:
            for d in e.map(une, [(c, p) for c in CAS.items() for p in ("maquette", "classique")]):
                self.assertEqual(d, [])


class Clavier(unittest.TestCase):
    def setUp(self):
        self.b = Banc(SILENT)
        self.addCleanup(self.b.fermer)

    def test_tour_complet_entree_espace_et_focus_garde(self):
        for taille, page in [((460, 860), "tout"), ((1100, 700), "tout")] + [((460, 600), p) for p in PAGES] + [((1100, 700), "")]:
            with self.subTest(taille=taille, page=page), Fenetre(self.b) as f:
                f("page", page)
                f("passer", ms=300)
                actifs = {n for n, (actif, _) in f.gestes().items() if actif}
                f("taille", l=taille[0], h=taille[1])
                tour = []
                for _ in range(120):
                    n = f("touche", "Tab")
                    if tour and n == tour[0]:
                        break
                    tour.append(n)
                    f("passer", ms=20)
                    # montré par le défilement : dans la page, sous la barre de titre
                    ici = [g["place"] for g in f("gestes") if g["nom"] == n]
                    self.assertTrue(ici and (ici[0][1] >= 40 or n == tour[0]) and ici[0][1] + ici[0][3] <= taille[1] + 1, (n, ici))
                self.assertEqual(len(set(tour)), len(tour))
                self.assertEqual(set(tour), actifs)                      # aucun bouton oublié, aucun bouton coupé atteint
        with Fenetre(self.b) as f:
            f("passer", ms=300)
            self.b.faits()
            while f("touche", "Tab") != "Ventilateurs : Silencieux, cours, lecture":
                pass
            f("touche", "Entrée"); f("touche", "Espace")
            self.assertEqual(self.b.faits(), ["smokyd ventilos silencieux"] * 2)
            # smokyd publie un nouvel état : le focus reste où il est
            self.b.publier(dict(SILENT, cpu_temp_c=61, helper=dict(SILENT["helper"], fans="silencieux")))
            f("relire")
            self.assertTrue(f.gestes()["Ventilateurs : Silencieux, cours, lecture"][1])
            f("touche", "Entrée")
            self.assertEqual(self.b.faits(), ["smokyd ventilos silencieux"])


class Ouvrir(unittest.TestCase):
    CARTES = ("mode", "gpu", "ecran", "clavier", "charge", "automatique", "jeux", "ventilateurs", "police", "animations", "essais",
              "systeme", "sauvegarde")

    def test_chaque_carte_montree_et_rien_de_regle(self):
        b = Banc(SILENT); self.addCleanup(b.fermer)
        repere = {"mode": "Mode : Auto", "gpu": "Carte graphique : Éco", "ecran": "Écran : Auto", "clavier": "Clavier : Éteint", "charge": "Limite de charge : 60",
                  "automatique": "Automatique en jeu", "jeux": "Réglage des jeux : Le jeu", "ventilateurs": "Ventilateurs : Auto", "police": "Police du système : M",
                  "animations": "Animations : Normales", "essais": "OK : ", "systeme": "Chercher une mise à jour", "sauvegarde": "Sauvegarder maintenant"}
        for taille in ((460, 860), (1100, 700)):
            with Fenetre(b) as f:
                f("page", "")
                f("taille", l=taille[0], h=taille[1])
                for c in self.CARTES:
                    f("ouvrir", c)
                    self.assertEqual(f("visee"), c)
                    g = [g for g in f("gestes") if g["nom"].startswith(repere[c])]
                    self.assertTrue(g and g[0]["place"][1] > 40 and g[0]["place"][1] + 40 < taille[1], (taille, c, g))
                f("passer", ms=2600)
                self.assertEqual(f("visee"), "")
                f("ouvrir", "inconnue")
                self.assertIn("Cette carte n'est pas affichée en ce moment", f("textes"))
        self.assertEqual({x for x in b.faits() if not x.startswith("smoky-sauvegarde etat")}, set())

    def test_carte_absente_et_confirmation_en_attente(self):
        b = Banc(dict(BEAST, helper=dict(BEAST["helper"], gpu_pending_reboot=False))); self.addCleanup(b.fermer)
        with Fenetre(b) as f:
            f("ouvrir", "clavier")                                         # pas de LED dans cet état
            self.assertIn("Cette carte n'est pas affichée en ce moment", f("textes"))
            avant = f.gestes()
            f.toucher("Débrancher le XG Mobile…")
            arme = set(f.gestes()) - set(avant)
            self.assertEqual(len(arme), 1, arme)
            f("ouvrir", "essais")
            self.assertEqual(f("visee"), "")                               # la confirmation reste à l'écran
            self.assertEqual([x for x in b.faits() if x.startswith("smokyd")], [])


class Commande(unittest.TestCase):
    def test_taux_sans_fenetre(self):
        b = Banc(SILENT); self.addCleanup(b.fermer)
        r = subprocess.run([HELPER, "--taux", "120"], env=b.env(), capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0)
        self.assertIn("120 Hz", r.stdout)
        self.assertEqual(b.faits(), ["kscreen-doctor output.eDP-1.mode.2"])
        for mauvais in (["--taux"], ["--taux", "beaucoup"], ["--taux", "-3"], ["--inconnue"]):
            self.assertEqual(subprocess.run([HELPER, *mauvais], env=b.env(), capture_output=True, timeout=30).returncode, 2)

    def test_captures(self):
        d = Path(tempfile.mkdtemp())
        for e in ("beast", "xg"):
            subprocess.run([HELPER, "--capture", str(d / "x.png"), e], check=True, timeout=60)
            self.assertGreater((d / "x.png").stat().st_size, 10_000)


if __name__ == "__main__":
    unittest.main()
