"""Curseur SMOKY : fichiers Xcursor valides, alias, et application une seule fois par compte sans écraser
un curseur choisi par l'utilisateur.
    python3 -m unittest discover -s tests/curseurs
"""
import os, struct, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
THEME = Path(os.environ.get("SMOKY_CURSEURS", ROOT / "system/usr/share/icons/Smoky-cursors"))
SCRIPT = Path(os.environ.get("SMOKY_APPLIQUER_THEME", ROOT / "system/usr/libexec/smoky/appliquer-theme"))


def lire(f):
    d = f.read_bytes()
    magic, entete, version, n = struct.unpack_from("<4sIII", d)
    assert magic == b"Xcur" and n > 0
    images = []
    for i in range(n):
        typ, nominal, pos = struct.unpack_from("<3I", d, entete + 12 * i)
        _, t2, nom2, v, w, h, xh, yh, delai = struct.unpack_from("<9I", d, pos)
        assert t2 == 0xFFFD0002 and nom2 == nominal and pos + 36 + 4 * w * h <= len(d)
        assert 0 <= xh < w and 0 <= yh < h
        images.append((nominal, w, h, delai))
    return images


class Fichiers(unittest.TestCase):
    def test_curseurs_principaux(self):
        for nom in ("left_ptr", "default", "pointer", "hand2", "text", "xterm", "wait", "watch", "progress", "left_ptr_watch"):
            f = THEME / "cursors" / nom
            self.assertTrue(f.exists(), nom)
            imgs = lire(f)
            self.assertEqual({i[0] for i in imgs} >= {24, 30, 48}, True, nom)
        anim = [i for i in lire(THEME / "cursors/wait") if i[0] == 30]
        self.assertGreater(len(anim), 8)                     # attente animée
        self.assertTrue(all(i[3] > 0 for i in anim))

    def test_herite_de_breeze(self):
        self.assertIn("Inherits=breeze_cursors", (THEME / "index.theme").read_text())


@unittest.skipUnless(SCRIPT.exists(), "script absent")
class Application(unittest.TestCase):
    def lancer(self, actuel):
        d = Path(tempfile.mkdtemp())
        cfg = d / "cfg"; (cfg / "smoky").mkdir(parents=True)
        (cfg / "smoky/police").write_text("fumee")
        (cfg / "smoky/theme-v3").write_text("x")          # le reste du thème est déjà appliqué
        b = d / "bin"; b.mkdir()
        (b / "kreadconfig6").write_text(f"#!/bin/sh\necho '{actuel}'\n")
        (b / "plasma-apply-cursortheme").write_text(f'#!/bin/sh\necho "$1" >> {d}/appliques\n')
        for f in b.iterdir():
            f.chmod(0o755)
        env = dict(os.environ, XDG_CONFIG_HOME=str(cfg), HOME=str(d), PATH=f"{b}:{os.environ['PATH']}")
        for _ in range(2):                                   # 2e ouverture de session : rien de plus
            subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, timeout=30)
        a = d / "appliques"
        return a.read_text().split() if a.exists() else []

    def test_breeze_remplace_une_seule_fois(self):
        self.assertEqual(self.lancer("breeze_cursors"), ["Smoky-cursors"])

    def test_curseur_choisi_jamais_touche(self):
        self.assertEqual(self.lancer("Bibata-Modern-Ice"), [])


if __name__ == "__main__":
    unittest.main()
