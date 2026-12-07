"""Thème Plasma « smoky », thème d'icônes « Smoky » et thème global : fichiers lisibles et complets."""
import configparser, json, os, unittest
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
SHARE = Path(os.environ.get("SMOKY_SHARE", Path(__file__).resolve().parents[2] / "system/usr/share"))
from PySide6.QtGui import QGuiApplication
from PySide6.QtSvg import QSvgRenderer
app = QGuiApplication.instance() or QGuiApplication([])
PIECES = ["topleft", "top", "topright", "left", "center", "right", "bottomleft", "bottom", "bottomright"]


class Theme(unittest.TestCase):
    def test_cadres_9_tranches(self):
        base = SHARE / "plasma/desktoptheme/smoky"
        for rel in ("widgets/panel-background", "dialogs/background", "widgets/background", "widgets/tooltip"):
            r = QSvgRenderer(str(base / f"{rel}.svg"))
            self.assertTrue(r.isValid(), rel)
            for p in PIECES:
                self.assertTrue(r.elementExists(p) and r.elementExists("mask-" + p), (rel, p))
            # coins entiers : sinon Plasma dessine des raccords visibles
            b = r.boundsOnElement("topleft")
            self.assertEqual((b.width(), b.height()), (round(b.width()), round(b.height())), rel)
        self.assertEqual(json.loads((base / "metadata.json").read_text())["KPlugin"]["Id"], "smoky")

    def test_icones(self):
        base = SHARE / "icons/Smoky"
        cfg = configparser.ConfigParser(); cfg.read(base / "index.theme")
        self.assertIn("breeze-dark", cfg["Icon Theme"]["Inherits"])
        for d in cfg["Icon Theme"]["Directories"].split(","):
            self.assertTrue((base / d).is_dir(), d)
        for n in ("apps/scalable/org.kde.dolphin", "apps/scalable/utilities-terminal", "apps/scalable/systemsettings",
                  "apps/scalable/firefox", "places/scalable/start-here-kde", "apps/scalable/smoky-helper"):
            self.assertTrue(QSvgRenderer(str(base / f"{n}.svg")).isValid(), n)

    def test_theme_global(self):
        base = SHARE / "plasma/look-and-feel/org.smoky.desktop"
        meta = json.loads((base / "metadata.json").read_text())
        self.assertEqual(meta["KPackageStructure"], "Plasma/LookAndFeel")
        d = (base / "contents/defaults").read_text()
        for attendu in ("ColorScheme=SmokyDark", "Theme=Smoky", "name=smoky", "ButtonsOnLeft=XIA"):
            self.assertIn(attendu, d)
        self.assertTrue((SHARE / "color-schemes/SmokyDark.colors").is_file())


if __name__ == "__main__":
    unittest.main()
