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

    def test_beast_passe_en_liquide_beast(self):
        self.config("file:///usr/share/wallpapers/SmokyLiquide/", "file:///usr/share/wallpapers/SmokyLiquide/")
        self.assertTrue(self.m.sync_wallpaper("BEAST"))
        self.assertEqual(self.appels(), ["/usr/share/wallpapers/SmokyLiquideBeast"])

    def test_silent_revient_au_liquide(self):
        self.config("/usr/share/wallpapers/SmokyLiquideBeast/contents/images/2560x1600.jpg")
        self.assertTrue(self.m.sync_wallpaper("SILENT"))
        self.assertEqual(self.appels(), ["/usr/share/wallpapers/SmokyLiquide"])

    def test_anciens_fonds_retires_passent_au_liquide(self):
        for ancien, mode, voulu in (("Smoky", "SILENT", "SmokyLiquide"), ("SmokyBraise", "BEAST", "SmokyLiquideBeast"),
                                    ("SmokyChrome", "SECTEUR", "SmokyLiquide")):
            self.config(f"file:///usr/share/wallpapers/{ancien}/")
            self.assertTrue(self.m.sync_wallpaper(mode), ancien)
            self.assertEqual(self.appels()[-1], f"/usr/share/wallpapers/{voulu}")

    def test_deja_bon_rien_a_faire(self):
        self.config("file:///usr/share/wallpapers/SmokyLiquide/")
        self.assertFalse(self.m.sync_wallpaper("SILENT"))
        self.assertEqual(self.appels(), [])

    def test_echec_signale(self):
        (self.tmp / "bin/plasma-apply-wallpaperimage").write_text("#!/bin/sh\nexit 1\n")
        self.config("file:///usr/share/wallpapers/Smoky/")
        self.assertFalse(self.m.sync_wallpaper("SILENT"))

    def test_fond_personnel_jamais_touche(self):
        self.config("file:///home/smoky/Images/vacances.jpg", "file:///usr/share/wallpapers/SmokyLiquide/")
        self.assertFalse(self.m.sync_wallpaper("BEAST"))
        self.assertEqual(self.appels(), [])


FAKE_KSCREEN = r'''#!/usr/bin/env python3
import json, os, sys
st = os.environ["FAKE_KS"]
cur = open(st).read().strip() if os.path.exists(st) else "1"
if sys.argv[1] == "-j":
    print(json.dumps({"outputs": [{"name": "eDP-1", "connected": True, "enabled": True, "currentModeId": cur,
        "modes": [{"id": "1", "size": {"width": 1920, "height": 1200}, "refreshRate": 120.0},
                  {"id": "2", "size": {"width": 1920, "height": 1200}, "refreshRate": 60.0},
                  {"id": "11", "size": {"width": 1920, "height": 1080}, "refreshRate": 59.96}]}]}))
else:
    open(st, "w").write(sys.argv[1].rsplit(".", 1)[1])
    open(st + ".log", "a").write(sys.argv[1] + "\n")
'''


class Frequence(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "bin").mkdir()
        k = self.tmp / "bin/kscreen-doctor"
        k.write_text(FAKE_KSCREEN); k.chmod(k.stat().st_mode | stat.S_IEXEC)
        os.environ.update(XDG_CONFIG_HOME=str(self.tmp), FAKE_KS=str(self.tmp / "mode"),
                          SMOKY_KSCREEN_CMD=str(k), XDG_RUNTIME_DIR=str(self.tmp))
        spec = importlib.util.spec_from_file_location("smoky_notify", os.environ.get("SMOKY_NOTIFY", str(ROOT / "system/usr/libexec/smoky-helper/smoky_notify.py")))
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)

    def commandes(self):
        f = self.tmp / "mode.log"
        return f.read_text().split() if f.exists() else []

    def test_suit_le_branchement(self):
        self.assertEqual(self.m.sync_refresh("SILENT", False), 60)       # débranché
        self.assertEqual(self.m.sync_refresh("SECTEUR", True), 120)      # branché
        self.assertEqual(self.m.sync_refresh("SILENT", True), 120)       # SILENT forcé mais sur secteur
        self.assertEqual(self.m.sync_refresh("BEAST", True), 120)        # déjà à 120 : rien à refaire
        self.assertEqual(self.commandes(), ["output.eDP-1.mode.2", "output.eDP-1.mode.1"])

    def test_choix_a_la_main_respecte(self):
        (self.tmp / "smoky").mkdir()
        (self.tmp / "smoky/hz-auto").write_text("non\n")
        self.assertIsNone(self.m.sync_refresh("SILENT", False))
        self.assertEqual(self.commandes(), [])


class Effets(unittest.TestCase):
    """SILENT sur batterie : flou et contraste de KWin coupés ; remis sur secteur et en BEAST."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        q = self.tmp / "qdbus6"
        q.write_text("#!/bin/sh\necho \"$3 $4\" >> \"$FAKE_QDBUS_LOG\"\n")
        q.chmod(0o755)
        os.environ.update(XDG_CONFIG_HOME=str(self.tmp), SMOKY_QDBUS_CMD=str(q), FAKE_QDBUS_LOG=str(self.tmp / "log"),
                          XDG_RUNTIME_DIR=str(self.tmp))
        spec = importlib.util.spec_from_file_location("smoky_notify", os.environ.get("SMOKY_NOTIFY", str(ROOT / "system/usr/libexec/smoky-helper/smoky_notify.py")))
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)

    def appels(self):
        f = self.tmp / "log"
        return f.read_text().splitlines() if f.exists() else []

    def test_batterie_allege_secteur_retablit(self):
        self.assertEqual(self.m.sync_effets("SILENT", False), "allégés")
        self.assertEqual(self.m.sync_effets("SECTEUR", True), "complets")
        self.assertEqual(self.m.sync_effets("BEAST", True), "complets")
        a = self.appels()
        self.assertEqual(a[:2], ["org.kde.kwin.Effects.unloadEffect blur", "org.kde.kwin.Effects.unloadEffect contrast"])
        self.assertEqual(a[2:4], ["org.kde.kwin.Effects.loadEffect blur", "org.kde.kwin.Effects.loadEffect contrast"])

    def test_desactivable(self):
        (self.tmp / "smoky").mkdir()
        (self.tmp / "smoky/effets-auto").write_text("non\n")
        self.assertIsNone(self.m.sync_effets("SILENT", False))
        self.assertEqual(self.appels(), [])


    def test_qdbus_sous_son_nom_fedora(self):
        # Z13 en v0.90 : seul /usr/bin/qdbus-qt6 existe ; smoky-notify cherchait « qdbus6 » et disait
        # « KWin injoignable » à chaque démarrage alors que KWin répondait.
        bin_ = self.tmp / "bin"; bin_.mkdir()
        q = bin_ / "qdbus-qt6"
        q.write_text("#!/bin/sh\necho \"$3 $4\" >> \"$FAKE_QDBUS_LOG\"\n")
        q.chmod(0o755)
        os.environ.pop("SMOKY_QDBUS_CMD")
        ancien = os.environ["PATH"]
        os.environ["PATH"] = str(bin_)
        try:
            self.assertEqual(self.m.sync_effets("SECTEUR", True), "complets")
        finally:
            os.environ["PATH"] = ancien
        self.assertEqual(self.appels(), ["org.kde.kwin.Effects.loadEffect blur", "org.kde.kwin.Effects.loadEffect contrast"])

    def test_sans_aucun_qdbus_le_dit(self):
        os.environ.pop("SMOKY_QDBUS_CMD")
        ancien = os.environ["PATH"]
        os.environ["PATH"] = str(self.tmp / "vide")
        try:
            self.assertIsNone(self.m.sync_effets("SECTEUR", True))
        finally:
            os.environ["PATH"] = ancien


class Indexation(unittest.TestCase):
    def setUp(self):
        import importlib.util, stat
        self.d = Path(tempfile.mkdtemp())
        self.log = self.d / "log"
        self.faux = self.d / "balooctl6"
        os.environ["SMOKY_BALOOCTL"] = str(self.faux)
        spec = importlib.util.spec_from_file_location("sn", os.environ.get("SMOKY_NOTIFY", str(ROOT / "system/usr/libexec/smoky-helper/smoky_notify.py")))
        self.m = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.m)

    def baloo(self, statut):
        self.faux.write_text(f'#!/bin/sh\necho "$1" >> {self.log}\n[ "$1" = status ] && echo "{statut}"\nexit 0\n')
        self.faux.chmod(0o755)

    def test_pause_sur_batterie_reprise_sur_secteur(self):
        self.baloo("Baloo File Indexer is running")
        self.assertEqual(self.m.sync_indexation(False), "pause")
        self.assertEqual(self.m.sync_indexation(True), "reprise")
        self.assertEqual(self.log.read_text().split(), ["status", "suspend", "status", "resume"])

    def test_baloo_desactive_rien(self):
        self.baloo("Baloo is currently disabled. To enable, please run balooctl6 enable")
        self.assertIsNone(self.m.sync_indexation(False))
        self.assertEqual(self.log.read_text().split(), ["status"])


if __name__ == "__main__":
    unittest.main()
