"""Écran de verrouillage : SMOKY garde celui de KDE et ne change que son fond.
    python3 -m unittest discover -s tests/plasma

D'après les sources de Plasma 6.8.2 : kscreenlocker_greet charge « lockscreen/LockScreen.qml » du paquet « shell »
(org.kde.plasma.desktop), jamais du thème global, et retombe sur son écran intégré en cas d'erreur ; le clavier tactile
est celui de la session ([Wayland] InputMethod de kwinrc), réglé par Fedora (kde-settings, d'après le rapport KDE 526570).
"""
import configparser, os, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHARE = Path(os.environ.get("SMOKY_SHARE", ROOT / "system/usr/share"))
XDG = Path("/etc/xdg") if "SMOKY_SHARE" in os.environ else ROOT / "system/etc/xdg"


def lire(fichier):
    c = configparser.RawConfigParser(strict=False); c.optionxform = str
    # groupes imbriqués de KDE « [a][b] » : configparser coupe au premier « ] », on les réécrit « [a/b] »
    c.read_string("\n".join(l.replace("][", "/") if l.startswith("[") else l for l in fichier.read_text().splitlines()))
    return c


class Verrouillage(unittest.TestCase):
    def test_seul_le_fond_est_regle(self):
        # aucune clé [Daemon] : verrouillage à 5 min, mot de passe exigé et verrouillage avant la veille restent ceux de KDE
        c = lire(XDG / "kscreenlockerrc")
        self.assertEqual({s: dict(c[s]) for s in c.sections()},
                         {"Greeter/Wallpaper/org.kde.image/General": {"Image": "file:///usr/share/wallpapers/SmokyLiquide/"}})
        self.assertTrue((SHARE / "wallpapers/SmokyLiquide/contents/images").is_dir())

    def test_pas_d_ecran_maison(self):
        # dans un thème global il serait ignoré ; dans le paquet « shell » il remplacerait celui de KDE
        self.assertFalse((SHARE / "plasma/look-and-feel/org.smoky.desktop/contents/lockscreen").exists())
        if "SMOKY_SHARE" not in os.environ:
            self.assertFalse((SHARE / "plasma/shells/org.kde.plasma.desktop/contents/lockscreen").exists())

    def test_clavier_tactile_pas_force_pour_tout_le_systeme(self):
        # /etc/xdg/kwinrc est lu aussi par le KWin de l'écran de connexion : y nommer un clavier en ouvrirait un second
        # sur celui du thème SDDM (deux claviers superposés, Z13, 14 déc.)
        c = lire(XDG / "kwinrc")
        self.assertFalse(c.has_section("Wayland"), "[Wayland] dans /etc/xdg/kwinrc toucherait l'écran de connexion")


if __name__ == "__main__":
    unittest.main()
