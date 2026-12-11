"""Fond d'écran qui suit le mode (smoky_notify.sync_wallpaper) sans toucher un fond personnel.
    python3 -m unittest discover -s tests/notify
"""
import importlib.util, os, stat, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class Fond(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "bin").mkdir()
        self.log = self.tmp / "appels"
        f = self.tmp / "bin/plasma-apply-wallpaperimage"
        f.write_text(f'#!/bin/sh\necho "$1" >> {self.log}\n')
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
        os.environ["PATH"] = f"{self.tmp / 'bin'}:{os.environ['PATH']}"
        os.environ["XDG_CONFIG_HOME"] = str(self.tmp)
        os.environ["SMOKY_WALLPAPERS"] = "/usr/share/wallpapers"
        spec = importlib.util.spec_from_file_location("smoky_notify", os.environ.get("SMOKY_NOTIFY", str(ROOT / "system/usr/libexec/smoky-helper/smoky_notify.py")))
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)

    def config(self, *images):
        txt = ""
        for i, im in enumerate(images, 1):
            txt += f"[Containments][{i}][Wallpaper][org.kde.image][General]\nImage={im}\nFillMode=2\n\n"
        (self.tmp / "plasma-org.kde.plasma.desktop-appletsrc").write_text(txt)

    def appels(self):
        return self.log.read_text().split() if self.log.exists() else []

    def test_beast_passe_en_braise(self):
        self.config("file:///usr/share/wallpapers/Smoky/", "file:///usr/share/wallpapers/Smoky/")
        self.assertTrue(self.m.sync_wallpaper("BEAST"))
        self.assertEqual(self.appels(), ["/usr/share/wallpapers/SmokyBraise"])

    def test_silent_revient_au_chrome(self):
        self.config("/usr/share/wallpapers/SmokyBraise/contents/images/2560x1600.jpg")
        self.assertTrue(self.m.sync_wallpaper("SILENT"))
        self.assertEqual(self.appels(), ["/usr/share/wallpapers/Smoky"])

    def test_deja_bon_rien_a_faire(self):
        self.config("file:///usr/share/wallpapers/Smoky/")
        self.assertFalse(self.m.sync_wallpaper("SILENT"))
        self.assertEqual(self.appels(), [])

    def test_fond_personnel_jamais_touche(self):
        self.config("file:///home/smoky/Images/vacances.jpg", "file:///usr/share/wallpapers/Smoky/")
        self.assertFalse(self.m.sync_wallpaper("BEAST"))
        self.config("file:///usr/share/wallpapers/SmokyFumee/")
        self.assertFalse(self.m.sync_wallpaper("BEAST"))
        self.assertEqual(self.appels(), [])


class Frequence(Fond):
    def setUp(self):
        super().setUp()
        h = self.tmp / "bin/smoky-helper"
        h.write_text(f'#!/bin/sh\necho "$@" >> {self.tmp / "hz"}\n')
        h.chmod(h.stat().st_mode | stat.S_IEXEC)
        self.m.HZ_CMD = str(h)

    def hz(self):
        f = self.tmp / "hz"
        return f.read_text().split() if f.exists() else []

    def test_60_hz_sur_batterie_120_sinon(self):
        self.assertEqual(self.m.sync_refresh("SILENT", False), 60)
        self.assertEqual(self.m.sync_refresh("SILENT", True), 120)
        self.assertEqual(self.m.sync_refresh("BEAST", True), 120)
        self.assertEqual(self.hz(), ["--taux", "60", "--taux", "120", "--taux", "120"])

    def test_desactivable(self):
        (self.tmp / "smoky").mkdir()
        (self.tmp / "smoky/hz-auto").write_text("non\n")
        self.assertIsNone(self.m.sync_refresh("SILENT", False))
        self.assertEqual(self.hz(), [])


if __name__ == "__main__":
    unittest.main()
