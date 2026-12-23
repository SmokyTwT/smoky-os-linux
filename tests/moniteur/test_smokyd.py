"""SMOKY Moniteur : ce que smokyd publie dans /run/smoky/state.json (v1.13).

Avant, le Moniteur n'en lisait que « mode ». Il montre maintenant la puissance du processeur (RAPL, cpu_watts), la
limite longue (cpu_pl1_w), mode choisi dans Helper ou automatique (forced), l'avis de smokyd (hint, hint_message,
ex. beast_released de la v1.12) et le temps restant de smokyd (battery.minutes_left, le même que la barre).
Clés exactes : smokyd/src/lib.rs, state_json. Valeurs absentes, null ou mal formées : « — », jamais d'erreur.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/moniteur
"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_moniteur import LIB, ROOT, ecrire, faux_z13  # noqa: E402
from test_ergonomie import DEFAUTS, FONTS, MINI  # noqa: E402

# Ce qu'écrit smokyd v1.12 sur batterie après un BEAST relâché (format de state_json)
COMPLET = {
    "version": 1, "time": 1766400000, "mode": "SILENT", "forced": False, "on_ac": False,
    "battery": {"percent": 58, "status": "Discharging", "watts": 6.4, "minutes_left": 287},
    "egpu_connected": False, "egpu_enabled": False, "dgpu_disabled": True, "cpu_temp_c": 61, "cpu_mhz": 2400,
    "cpu_watts": 12.4, "cpu_pl1_w": 35, "hint": "beast_released",
    "hint_message": "Sur batterie, BEAST est arrêté pour l'autonomie : mode automatique (SILENT). "
                    "Pour le reprendre : « smokyctl profil beast »",
}


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        faux_z13(self.d)
        self._racine = os.environ.get("SMOKY_RACINE")
        os.environ["SMOKY_RACINE"] = str(self.d)
        for m in [m for m in sys.modules if m.startswith("smoky_moniteur")]:
            del sys.modules[m]
        sys.path.insert(0, LIB)
        from smoky_moniteur import core
        self.core = core

    def tearDown(self):
        if self._racine is None:
            os.environ.pop("SMOKY_RACINE", None)
        else:
            os.environ["SMOKY_RACINE"] = self._racine

    def etat(self, contenu):
        f = self.d / "run/smoky/state.json"
        if contenu is None:
            f.unlink(missing_ok=True)
        else:
            ecrire(self.d, "/run/smoky/state.json", contenu if isinstance(contenu, str) else json.dumps(contenu))


class Lecture(Base):
    def test_etat_complet(self):
        self.etat(COMPLET)
        r = self.core.Moniteur().releve()
        sd = r["smokyd"]
        self.assertTrue(sd["present"])
        self.assertEqual((sd["mode"], sd["choisi"], sd["cpu_watts"], sd["cpu_pl1_w"], sd["minutes_left"]),
                         ("SILENT", False, 12.4, 35, 287))
        self.assertEqual((sd["avis"], sd["avis_titre"], sd["avis_alerte"]), ("beast_released", "BEAST arrêté sur batterie", False))
        self.assertIn("smokyctl profil beast", sd["avis_message"])
        self.assertEqual(r["mode"], "SILENT")
        self.assertEqual(r["batterie"]["reste"], "4 h 47")     # celui de smokyd (287 min), comme la barre

    def test_choisi_dans_helper_et_alerte(self):
        self.etat(dict(COMPLET, mode="BEAST", forced=True, hint="xg_enabled_but_absent", hint_message="eGPU activé"))
        sd = self.core.smokyd()
        self.assertEqual((sd["mode"], sd["choisi"], sd["avis_titre"], sd["avis_alerte"]),
                         ("BEAST", True, "XG Mobile absent", True))

    def test_sans_avis(self):
        self.etat(dict(COMPLET, hint="none", hint_message=""))
        self.assertEqual(self.core.smokyd()["avis_titre"], "")

    def test_avis_inconnu_garde_le_message(self):
        self.etat(dict(COMPLET, hint="nouveau_code", hint_message="Message futur"))
        sd = self.core.smokyd()
        self.assertEqual((sd["avis_titre"], sd["avis_message"]), ("Avis de smokyd", "Message futur"))

    def test_valeurs_null(self):
        """Sans RAPL ni batterie (smokyd écrit null) : None partout, et le Moniteur garde son propre temps restant."""
        self.etat(dict(COMPLET, forced=None, cpu_watts=None, cpu_pl1_w=None, hint=None, hint_message=None,
                       battery={"percent": 58, "status": "Discharging", "watts": None, "minutes_left": None}))
        r = self.core.Moniteur().releve()
        sd = r["smokyd"]
        self.assertEqual((sd["choisi"], sd["cpu_watts"], sd["cpu_pl1_w"], sd["minutes_left"], sd["avis_titre"]),
                         (None, None, None, None, ""))
        self.assertEqual(r["batterie"]["reste"], "5 h 10")    # 31 Wh / 6 W (calcul du Moniteur)

    def test_ancien_format_sans_les_cles(self):
        self.etat({"mode": "silent"})
        sd = self.core.smokyd()
        self.assertTrue(sd["present"])
        self.assertEqual((sd["mode"], sd["choisi"], sd["cpu_watts"], sd["cpu_pl1_w"]), ("SILENT", None, None, None))

    def test_mal_forme(self):
        for contenu in ("{tronqué", "[1, 2]", "", json.dumps(dict(COMPLET, cpu_watts="beaucoup", cpu_pl1_w=-1,
                                                                    forced="oui", battery="?", hint=3))):
            with self.subTest(contenu=contenu[:20]):
                self.etat(contenu)
                sd = self.core.Moniteur().releve()["smokyd"]
                self.assertEqual((sd["cpu_watts"], sd["cpu_pl1_w"], sd["choisi"], sd["minutes_left"]), (None,) * 4)

    def test_absent(self):
        self.etat(None)
        r = self.core.Moniteur().releve()
        self.assertFalse(r["smokyd"]["present"])
        self.assertEqual(r["mode"], "")
        self.assertIn("smokyd : ne répond pas", self.core.texte(r))

    def test_texte(self):
        self.etat(dict(COMPLET, forced=True))
        t = self.core.texte(self.core.Moniteur().releve())
        self.assertIn("smokyd : SILENT · choisi dans Helper · processeur 12,4 W · PL1 35 W", t)
        self.assertIn("Avis : BEAST arrêté sur batterie", t)


class Fenetre(Base):
    """Carte « Pilotage · smokyd » : zéro défaut (rien de coupé, rien qui déborde) aux largeurs du Z13."""

    def ouvrir(self, largeur, police, capture=None, hauteur=760):
        shot = Path(capture or self.d / "m.png")
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=LIB, HOME=str(self.d),
                   SMOKY_MONITEUR_SCREENSHOT=str(shot), SMOKY_MONITEUR_DELAY="1500", SMOKY_MONITEUR_WIDTH=str(largeur),
                   SMOKY_MONITEUR_HEIGHT=str(hauteur), SMOKY_POLICE=police, **FONTS)
        qml = ROOT / "system/usr/lib/smoky-ui/qml"
        if qml.is_dir():
            env["SMOKY_QML_DIR"] = str(qml)
        r = subprocess.run([sys.executable, "-m", "smoky_moniteur.app"], env=env, capture_output=True, text=True, timeout=60)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        self.assertEqual([l for l in r.stderr.splitlines() if "main.qml" in l], [])
        return [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]

    def test_etat_complet_avec_avis(self):
        self.etat(dict(COMPLET, mode="SECTEUR", forced=True))      # « SECTEUR · choisi dans Helper » : le plus long
        for largeur in (MINI, 1180):
            for police in ("maquette", "classique"):
                with self.subTest(largeur=largeur, police=police):
                    capture = os.environ.get("SMOKY_MONITEUR_CAPTURE_SMOKYD") if (largeur, police) == (MINI, "maquette") else None
                    self.assertEqual(self.ouvrir(largeur, police, capture), [])
                    self.assertEqual(self.ouvrir(largeur, police, hauteur=560), [])     # avis + fenêtre basse

    def test_smokyd_absent(self):
        self.etat(None)
        self.assertEqual(self.ouvrir(MINI, "classique"), [])


if __name__ == "__main__":
    unittest.main()
