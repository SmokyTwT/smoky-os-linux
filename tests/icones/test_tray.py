"""Icônes de la barre en chrome (tools/chrome-icones-tray.py).
    python3 -m unittest discover -s tests/icones
"""
import importlib.util, os, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("tray", os.environ.get("SMOKY_TRAY_OUTIL", ROOT / "tools/chrome-icones-tray.py"))
t = importlib.util.module_from_spec(spec); spec.loader.exec_module(t)

SVG = """<svg viewBox="0 0 22 22" xmlns="http://www.w3.org/2000/svg">
<style id="current-color-scheme">.ColorScheme-Text{color:#232629}</style>
<g id="audio-volume-muted"><g class="ColorScheme-Text" fill="currentColor"><path d="m3 8v6h2v-6z"/></g>
<path class="ColorScheme-NegativeText" fill="currentColor" d="m1 1h1v1z"/>
<path class="ColorScheme-NeutralText" style="fill:currentColor" d="m2 2h1v1z"/></g></svg>"""


class Chrome(unittest.TestCase):
    def test_couleurs_remplacees_ids_gardes(self):
        s = t.chromer(SVG)
        self.assertIn('id="audio-volume-muted"', s)
        self.assertIn('fill="url(#smoky-chrome)"', s)
        self.assertIn('fill="#FF6A45"', s)              # muet / erreur → braise
        self.assertIn("fill:#F0B46E", s)                # attention → ambre
        self.assertNotIn("currentColor", s)
        self.assertEqual(s.count('id="smoky-chrome"'), 1)

    def test_braise(self):
        self.assertIn("#C98A76", t.chromer(SVG, t.CUIVRE))

    def test_theme_icones(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d) / "breeze-dark", Path(d) / "Smoky"
            (src / "status/22").mkdir(parents=True); (src / "status/22@2x").mkdir()
            (src / "status/22/battery-080.svg").write_text(SVG)
            (src / "status/22/battery-080-symbolic.svg").symlink_to("battery-080.svg")
            (src / "status/22/weather-clear.svg").write_text(SVG)          # pas concerné
            (src / "status/22@2x/battery-080.svg").write_text(SVG)
            dst.mkdir()
            (dst / "index.theme").write_text("[Icon Theme]\nName=Smoky\nDirectories=apps/scalable\nScaledDirectories=apps/scalable\n")
            t.theme_icones(src, dst)
            t.theme_icones(src, dst)                                       # deux fois : pas de doublon
            self.assertIn("smoky-chrome", (dst / "status/22/battery-080.svg").read_text())
            self.assertTrue((dst / "status/22/battery-080-symbolic.svg").is_symlink())
            self.assertFalse((dst / "status/22/weather-clear.svg").exists())
            idx = (dst / "index.theme").read_text()
            self.assertIn("Directories=apps/scalable,status/22\n", idx)
            self.assertIn("ScaledDirectories=apps/scalable,status/22@2x\n", idx)
            self.assertEqual(idx.count("[status/22]"), 1)
            self.assertIn("[status/22@2x]\nSize=22\nScale=2", idx)


if __name__ == "__main__":
    unittest.main()
