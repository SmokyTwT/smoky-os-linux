"""État de la barre du haut dans le diagnostic (/usr/libexec/smoky/barre-etat), lecture seule.
    python3 -m unittest discover -s tests/barre
"""
import importlib.machinery, importlib.util, os, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = os.environ.get("SMOKY_BARRE_ETAT", str(ROOT / "system/usr/libexec/smoky/barre-etat"))

APPLETSRC = """[Containments][1]
location=0
plugin=org.kde.plasma.folder

[Containments][2]
location=3
plugin=org.kde.panel

[Containments][2][Applets][5]
plugin=org.kde.plasma.systemtray

[Containments][2][Applets][5][Configuration]
SystrayContainmentId=9

[Containments][2][Applets][6]
plugin=org.kde.plasma.digitalclock

[Containments][2][Applets][7]
plugin=org.smoky.centre

[Containments][2][General]
AppletOrder=6;5

[Containments][9]
plugin=org.kde.plasma.private.systemtray

[Containments][9][General]
hiddenItems=org.kde.plasma.battery,org.kde.plasma.volume
shownItems=org.kde.plasma.networkmanagement
"""


class BarreEtat(unittest.TestCase):
    def setUp(self):
        loader = importlib.machinery.SourceFileLoader("barre_etat", SRC)
        spec = importlib.util.spec_from_loader("barre_etat", loader)
        self.m = importlib.util.module_from_spec(spec)
        loader.exec_module(self.m)
        self.d = Path(tempfile.mkdtemp())

    def test_ordre_manques_et_zone(self):
        (self.d / "plasma-org.kde.plasma.desktop-appletsrc").write_text(APPLETSRC)
        (self.d / "plasmashellrc").write_text("[Updates]\nperformed=/usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-fond.js,/x/autre.js\n")
        r = self.m.rapport(self.d)
        self.assertEqual(r[0], "barre n° 2 : bord haut · écran ?")
        self.assertEqual(r[1], "barre du haut (n° 2) : digitalclock · systemtray · centre")
        self.assertIn("  manque : logo", r)
        self.assertIn("  manque : mode", r)
        self.assertNotIn("  manque : centre", r)
        self.assertTrue(any("visibles forcées = org.kde.plasma.networkmanagement" in x for x in r))
        self.assertTrue(any("cachées = org.kde.plasma.battery,org.kde.plasma.volume" in x for x in r))
        self.assertEqual(r[-1], "scripts SMOKY déjà passés : smoky-fond.js")

    def test_zone_dans_la_barre_comme_sur_le_z13(self):
        (self.d / "plasma-org.kde.plasma.desktop-appletsrc").write_text("""[Containments][25]
location=3
plugin=org.kde.panel

[Containments][25][Applets][29]
plugin=org.smoky.mode

[Containments][25][Applets][30]
formfactor=0
location=0
plugin=org.kde.plasma.systemtray

[Containments][25][Applets][30][Applets][31]
plugin=org.kde.kdeconnect

[Containments][25][Applets][30][General]
hiddenItems=org.kde.kdeconnect
shownItems=org.kde.plasma.networkmanagement
""")
        r = self.m.rapport(self.d)
        self.assertIn("barre du haut (n° 25) : mode · systemtray", r)
        self.assertIn("  zone de notification (dans la barre, n° 30) : visibles forcées = org.kde.plasma.networkmanagement", r)
        self.assertFalse(any("introuvable" in x for x in r))

    def test_sans_session(self):
        self.assertIn("jamais démarré", self.m.rapport(self.d)[0])

    def test_sans_barre_du_haut(self):
        (self.d / "plasma-org.kde.plasma.desktop-appletsrc").write_text("[Containments][1]\nplugin=org.kde.panel\nlocation=4\n")
        self.assertEqual(self.m.rapport(self.d), ["barre n° 1 : bord bas · écran ?", "barre du haut : introuvable"])

    def test_deux_barres_et_zone_perdue(self):
        (self.d / "plasma-org.kde.plasma.desktop-appletsrc").write_text(
            APPLETSRC.replace("SystrayContainmentId=9", "SystrayContainmentId=40")
            + "\n[Containments][30]\nlastScreen=1\nlocation=3\nplugin=org.kde.panel\n")
        r = self.m.rapport(self.d)
        self.assertIn("barre n° 30 : bord haut · écran 1", r)
        self.assertTrue(any("conteneur introuvable (n° 40)" in x for x in r))
        self.assertIn("  conteneurs de zone existants : 9", r)


if __name__ == "__main__":
    unittest.main()
