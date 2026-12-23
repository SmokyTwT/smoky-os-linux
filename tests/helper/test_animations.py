"""Option « moins d'animations » : script et carte de Helper.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/helper
"""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = Path(os.environ.get("SMOKY_ANIMATIONS_CMD", ROOT / "system/usr/libexec/smoky/animations"))


class Script(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        b = self.d / "bin"; b.mkdir()
        k = b / "kwriteconfig6"
        k.write_text(f'#!/bin/sh\necho "$@" >> {self.d}/kw\n'); k.chmod(0o755)
        self.env = dict(os.environ, XDG_CONFIG_HOME=str(self.d / "cfg"), PATH=f"{b}:{os.environ['PATH']}")

    def run_(self, *a):
        return subprocess.run(["bash", str(SCRIPT), *a], env=self.env, capture_output=True, text=True, timeout=20)

    def test_par_defaut_normales(self):
        self.assertEqual(self.run_("etat").stdout.strip(), "normales")

    def test_reduites_puis_normales(self):
        self.assertEqual(self.run_("reduites").stdout.strip(), "reduites")
        self.assertEqual(self.run_("etat").stdout.strip(), "reduites")
        self.run_("normales")
        kw = (self.d / "kw").read_text().splitlines()
        self.assertEqual(kw[0], "--file kdeglobals --group KDE --key AnimationDurationFactor 0")
        self.assertEqual(kw[1], "--file kdeglobals --group KDE --key AnimationDurationFactor --delete")
        self.assertEqual(self.run_("etat").stdout.strip(), "normales")

    def test_choix_inconnu_refuse(self):
        self.assertEqual(self.run_("rapides").returncode, 64)


class SansFin(unittest.TestCase):
    @unittest.skipUnless((ROOT / "system").is_dir(), "dépôt absent (test lancé dans l'image)")
    def test_aucune_animation_sans_fin(self):
        """Une animation sans fin redessine la fenêtre en continu : processeur et puce graphique ne dorment plus."""
        fautifs = [str(f.relative_to(ROOT)) for f in (ROOT / "system").rglob("*.qml") if "Animation.Infinite" in f.read_text()]
        self.assertEqual(fautifs, [])


if __name__ == "__main__":
    unittest.main()
