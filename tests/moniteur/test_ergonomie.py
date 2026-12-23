"""SMOKY Moniteur sur un faux Z13 (sur batterie, processus aux noms longs) : rien de coupé, rien qui déborde,
cibles ≥ 44 px, aux largeurs du Z13 et aux deux polices (v0.97, détecteur partagé smoky_ui.capture).
Audit v0.97 : « ÉNERGIE · BATTERIE » sortait de sa tuile, les trois titres en capitales du tableau des programmes
se chevauchaient, largeur minimale de 820 px (impossible en demi-écran : 768 px).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/moniteur
"""
import os, re, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_MONITEUR_LIB", str(ROOT / "system/usr/lib/smoky-moniteur"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))
from smoky_ui.capture import DEFAUTS  # noqa: E402
from test_moniteur import ecrire, faux_z13  # noqa: E402

_FONTS = ROOT / "system/usr/share/fonts/smoky"
FONTS = {"SMOKY_FONTS_DIR": str(_FONTS)} if _FONTS.is_dir() else {}
MINI = int(re.search(r"minimumWidth:\s*(\d+)", (Path(LIB) / "smoky_moniteur/main.qml").read_text()).group(1))


class Ergonomie(unittest.TestCase):
    def ouvrir(self, largeur, police, hauteur=760):
        d = Path(tempfile.mkdtemp())
        faux_z13(d)
        ecrire(d, "/proc/404/stat", "404 (WebKitWebProcess-epic-games-launcher) S 1 1 1 0 -1 0 0 0 0 0 900 0 0 0 20 0 1 0 0 0 25000 0")
        shot = d / "m.png"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=LIB, SMOKY_RACINE=str(d), HOME=str(d),
                   SMOKY_MONITEUR_SCREENSHOT=str(shot), SMOKY_MONITEUR_DELAY="1500", SMOKY_MONITEUR_WIDTH=str(largeur),
                   SMOKY_MONITEUR_HEIGHT=str(hauteur), SMOKY_POLICE=police, **FONTS)
        r = subprocess.run([sys.executable, "-m", "smoky_moniteur.app"], env=env, capture_output=True, text=True, timeout=60)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        return [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]

    def test_sans_defaut(self):
        for largeur in (MINI, 770, 960, 1180):
            for police in ("maquette", "classique"):
                with self.subTest(largeur=largeur, police=police):
                    self.assertEqual(self.ouvrir(largeur, police), [])

    def test_fenetre_basse_sans_defaut(self):
        """Hauteur minimale, puis plus bas encore (clavier tactile ouvert) : la page défile. Avant, le disque et la santé de
        la batterie sortaient de « Capteurs » et la liste des programmes n'avait plus de hauteur."""
        for hauteur in (560, 420):
            for largeur in (MINI, 770, 960, 1180):
                for police in ("maquette", "classique"):
                    with self.subTest(hauteur=hauteur, largeur=largeur, police=police):
                        self.assertEqual(self.ouvrir(largeur, police, hauteur), [])

    def test_largeur_minimale_tient_dans_le_demi_ecran(self):
        self.assertLessEqual(MINI, 768)


if __name__ == "__main__":
    unittest.main()
