"""Barre et dock qui suivent le mode (smoky_notify.sync_theme) sans toucher un thème personnel.
    python3 -m unittest discover -s tests/notify
"""
import importlib.util, os, stat, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
THEMES = Path(os.environ.get("SMOKY_DESKTOPTHEMES", ROOT / "system/usr/share/plasma/desktoptheme"))


class Theme(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.log = self.tmp / "appels"
        f = self.tmp / "appliquer"
        f.write_text(f'#!/bin/sh\necho "$1" >> {self.log}\n')
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
        os.environ["XDG_CONFIG_HOME"] = str(self.tmp)
        os.environ["SMOKY_APPLY_THEME"] = str(f)
        spec = importlib.util.spec_from_file_location("smoky_notify", os.environ.get("SMOKY_NOTIFY", str(ROOT / "system/usr/libexec/smoky-helper/smoky_notify.py")))
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)

    def actif(self, nom):
        (self.tmp / "plasmarc").write_text(f"[Theme]\nname={nom}\n")

    def appels(self):
        return self.log.read_text().split() if self.log.exists() else []

    def test_beast_passe_en_braise_par_defaut(self):
        self.assertEqual(self.m.sync_theme("BEAST"), "smoky-braise")   # pas de plasmarc : thème par défaut smoky
        self.assertEqual(self.appels(), ["smoky-braise"])

    def test_silent_revient_au_chrome(self):
        self.actif("smoky-braise")
        self.assertEqual(self.m.sync_theme("SILENT"), "smoky")
        self.assertEqual(self.appels(), ["smoky"])

    def test_deja_bon_rien(self):
        self.actif("smoky")
        self.assertIsNone(self.m.sync_theme("SECTEUR"))
        self.assertEqual(self.appels(), [])

    def test_theme_personnel_jamais_touche(self):
        self.actif("breeze-dark")
        self.assertIsNone(self.m.sync_theme("BEAST"))
        self.assertEqual(self.appels(), [])


class Verrouillage(Theme):
    def setUp(self):
        super().setUp()
        k = self.tmp / "kw"
        k.write_text(f'#!/bin/sh\necho "$@" >> {self.tmp}/kw.log\n'); k.chmod(0o755)
        os.environ["SMOKY_KWRITECONFIG"] = str(k)
        spec = importlib.util.spec_from_file_location("smoky_notify", os.environ.get("SMOKY_NOTIFY", str(ROOT / "system/usr/libexec/smoky-helper/smoky_notify.py")))
        self.m = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.m)

    def ecrits(self):
        f = self.tmp / "kw.log"
        return f.read_text().strip().split("\n") if f.exists() else []

    def verrou(self, nom):
        (self.tmp / "kscreenlockerrc").write_text(f"[Greeter][Wallpaper][org.kde.image][General]\nImage=file:///usr/share/wallpapers/{nom}/\n")

    def test_defaut_systeme_beast_liquide(self):
        self.assertEqual(self.m.sync_lockscreen("BEAST"), "SmokyLiquideBeast")
        self.assertTrue(self.ecrits()[0].endswith("--key Image file:///usr/share/wallpapers/SmokyLiquideBeast/"))

    def test_silent_rien_si_deja_liquide(self):
        self.assertIsNone(self.m.sync_lockscreen("SILENT"))
        self.assertEqual(self.ecrits(), [])

    def test_ancienne_fumee_migree(self):
        self.verrou("Smoky")
        self.assertEqual(self.m.sync_lockscreen("SILENT"), "SmokyLiquide")

    def test_migration_du_bureau_n_empeche_pas_celle_du_verrou(self):
        (self.tmp / "smoky").mkdir(exist_ok=True)
        (self.tmp / "smoky/fond-liquide-v1").write_text("ok\n")
        self.verrou("SmokyBraise")
        self.assertEqual(self.m.sync_lockscreen("SECTEUR"), "SmokyLiquide")

    def test_fumee_rechoisie_respectee(self):
        (self.tmp / "smoky").mkdir(exist_ok=True)
        (self.tmp / "smoky/fond-liquide-verrou-v1").write_text("ok\n")
        self.verrou("Smoky")
        self.assertEqual(self.m.sync_lockscreen("BEAST"), "SmokyBraise")

    def test_fond_personnel_garde(self):
        (self.tmp / "kscreenlockerrc").write_text("[Greeter][Wallpaper][org.kde.image][General]\nImage=file:///home/x/chat.jpg\n")
        self.assertIsNone(self.m.sync_lockscreen("BEAST"))
        self.assertEqual(self.ecrits(), [])


class Fichiers(unittest.TestCase):
    def test_theme_braise_complet(self):
        a, b = THEMES / "smoky", THEMES / "smoky-braise"
        fa = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
        fb = sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
        self.assertEqual(fa, fb, "la variante braise doit contenir les mêmes fichiers que le thème SMOKY")
        self.assertIn('"Id": "smoky-braise"', (b / "metadata.json").read_text())
        self.assertIn("#FF8A6B", (b / "widgets/panel-background.svg").read_text())   # liseré braise de la maquette
        self.assertNotIn("#FFAE90", (a / "widgets/panel-background.svg").read_text())


if __name__ == "__main__":
    unittest.main()
