"""Se connecter au doigt, sans clavier : paysage et portrait du Z13 (1920×1200 à 125 %), clavier virtuel fermé
puis ouvert, mot de passe refusé, puis les mêmes gestes quand le clavier virtuel ne se charge pas.
Avant la v1.15, toucher le champ n'affichait aucun clavier, et l'écran cachait dès
l'ouverture l'horloge, « Clavier virtuel », la session, « Veille », « Redémarrer » et « Éteindre ».
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/sddm
"""
import json, os, subprocess, sys, tempfile, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ICI = Path(__file__).resolve().parent
TAILLES = {"paysage": (1536, 960), "portrait": (960, 1536)}
BAS = {"Clavier virtuel", "Plasma (Wayland)", "Veille", "Redémarrer", "Éteindre"}


def lancer(taille, cas, comptes="smoky"):
    # « sans-module » : le module d'entrée de Qt manque aussi, comme si qt6-qtvirtualkeyboard était absent
    module = "absent" if cas == "sans-module" else "qtvirtualkeyboard"
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_IM_MODULE=module, SMOKY_SDDM_TMP=tmp,
                   LC_ALL="fr_FR.UTF-8", LANG="fr_FR.UTF-8")
        r = subprocess.run([sys.executable, str(ICI / "doigt.py"), *map(str, taille), cas, comptes], env=env,
                           capture_output=True, text=True, timeout=60, cwd=str(ICI))
    ligne = next((l for l in r.stdout.splitlines() if l.startswith("RESULTAT ")), None)
    assert ligne, r.stdout[-1500:] + r.stderr[-1500:]
    return json.loads(ligne[9:])


def se_touchent(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def contraste(a, b):
    def lum(c):
        c = [x / 255 for x in c]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    haut, bas = sorted((lum(a), lum(b)), reverse=True)
    return (haut + 0.05) / (bas + 0.05)


class AuDoigt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cas = [(n, c) for n in TAILLES for c in ("avec", "sans-module", "sans-panneau")]
        with ThreadPoolExecutor(max_workers=3) as ex:
            travaux = {(n, c): ex.submit(lancer, TAILLES[n], c) for n, c in cas}
            travaux["paysage", "deux-comptes"] = ex.submit(lancer, TAILLES["paysage"], "avec", "smoky,invite")
            cls.r = {k: f.result() for k, f in travaux.items()}

    def chaque(self, *cas):
        for (n, c), r in self.r.items():
            if c in cas:
                self.contexte = f"{n}, {c}"
                yield TAILLES[n], r

    def _formatMessage(self, msg, standard):                   # chaque échec nomme l'écran et le cas
        return f"[{getattr(self, 'contexte', '')}] " + super()._formatMessage(msg, standard)

    def test_a_l_ouverture_tout_est_la(self):
        for _, r in self.chaque("avec", "deux-comptes", "sans-module", "sans-panneau"):
            self.assertIsNone(r["depart"]["clavier"])
            self.assertEqual(set(r["depart"]["bas"]), BAS)
            self.assertEqual(r["depart"]["horloge"], 1)
            self.assertTrue(r["depart"]["focus"], "le mot de passe se tape tout de suite")

    def test_toucher_le_champ_ouvre_le_clavier_sans_rien_recouvrir(self):
        for (w, h), r in self.chaque("avec", "deux-comptes", "sans-panneau"):
            e = r["champ_touche"]
            self.assertIsNotNone(e["clavier"], "toucher le champ doit afficher le clavier")
            self.assertEqual(round(e["clavier"][1] + e["clavier"][3]), h)
            for nom in ("champ", "connecter"):
                self.assertFalse(se_touchent(e[nom], e["clavier"]), nom)
                self.assertGreaterEqual(e[nom][1], 0, nom)
            self.assertFalse(se_touchent(r["refus"]["message"][1:], r["refus"]["clavier"]), "message d'erreur")

    def test_connexion_entierement_au_doigt(self):
        for _, r in self.chaque("avec", "deux-comptes", "sans-panneau"):
            self.assertEqual(r["envoi"], [["smoky", "az", 0]])
            self.assertIsNotNone(r["pendant"]["clavier"], "le clavier reste ouvert pendant la vérification")
            self.assertEqual(r["envois_apres_double_appui"], 1)

    def test_mot_de_passe_refuse(self):
        for _, r in self.chaque("avec", "deux-comptes", "sans-module", "sans-panneau"):
            e = r["refus"]
            self.assertEqual((e["message"][0], e["texte"], e["focus"]), ("Mot de passe incorrect", "", True))
            self.assertEqual(r["second_envoi"], ["smoky", "b", 0])
        for _, r in self.chaque("avec"):
            self.assertIsNotNone(r["refus"]["clavier"], "on retape sans rouvrir le clavier")

    def test_masquer_puis_rouvrir_en_un_geste(self):
        for _, r in self.chaque("avec", "sans-panneau"):
            self.assertIsNone(r["masque"]["clavier"])
            self.assertEqual(set(r["masque"]["bas"]), BAS)
            self.assertIsNotNone(r["bouton_clavier"]["clavier"])

    def test_sans_clavier_virtuel_on_se_connecte_quand_meme(self):
        """Sûreté : module du clavier absent → champ, bouton et commandes marchent toujours."""
        for _, r in self.chaque("sans-module"):
            self.assertIsNone(r["champ_touche"]["clavier"])
            self.assertTrue(all("is not installed" in e and "/Keyboard" in e for e in r["erreurs"]), r["erreurs"])
            self.assertEqual({n for n in ("KeyboardPanel", "KeyboardSecours") for e in r["erreurs"] if n in e},
                             {"KeyboardPanel", "KeyboardSecours"}, "les deux claviers doivent bien manquer dans ce test")
            self.assertEqual(r["envoi"], [["smoky", "az", 0]])
            self.assertEqual(set(r["champ_touche"]["bas"]) - {"Masquer le clavier"}, BAS - {"Clavier virtuel"})

    def test_panneau_en_erreur_le_clavier_de_secours_prend_le_relais(self):
        for _, r in self.chaque("sans-panneau"):
            self.assertEqual(len(r["erreurs"]), 1, r["erreurs"])
            self.assertIn("KeyboardPanel.qml", r["erreurs"][0])

    def test_avec_le_clavier_aucune_erreur_qml(self):
        for _, r in self.chaque("avec", "deux-comptes"):
            self.assertEqual(r["erreurs"], [])

    def test_alimentation_et_session(self):
        for _, r in self.chaque("avec", "deux-comptes", "sans-module", "sans-panneau"):
            self.assertEqual(r["alimentation"], ["suspend", "reboot", "poweroff"])
            self.assertEqual(r["session_change"], [0, 1])

    def test_cibles_44_px_dans_l_ecran_et_separees(self):
        for (w, h), r in self.chaque("avec", "deux-comptes"):
            e = r["depart"]
            cibles = {**e["bas"], "champ": e["champ"], "connecter": e["connecter"],
                      **{f"compte {i}": c for i, c in enumerate(e["comptes"])}}
            for nom, c in cibles.items():
                self.assertGreaterEqual(min(c[2:]), 44, nom)
                self.assertTrue(c[0] >= 0 and c[1] >= 0 and c[0] + c[2] <= w and c[1] + c[3] <= h, (nom, c))
            noms = list(cibles)
            for i, a in enumerate(noms):
                for b in noms[i + 1:]:
                    self.assertFalse(se_touchent(cibles[a], cibles[b]), (a, b))
        deux = self.r["paysage", "deux-comptes"]
        self.assertEqual(len(deux["depart"]["comptes"]), 2)
        self.assertEqual(deux["compte_change"], [0, 1])

    def test_contraste_de_l_indication(self):
        for _, r in self.chaque("avec"):
            self.assertGreaterEqual(contraste(r["encre_indication"], r["fond_champ"]), 4.5)


if __name__ == "__main__":
    unittest.main()
