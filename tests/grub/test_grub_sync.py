"""grub-sync (smoky-grub.service) : installe le menu et le thème SMOKY dans /boot/grub2, d'un coup, sans reste.
Le menu de démarrage est le seul chemin de retour arrière : il ne doit jamais être laissé à moitié écrit.
    python3 -m unittest discover -s tests/grub
"""
import os, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = Path(os.environ.get("SMOKY_GRUB_SYNC", ROOT / "system/usr/libexec/smoky/grub-sync"))
SRC = next((d for d in (ROOT / "system/usr/share/smoky/grub", Path("/usr/share/smoky/grub")) if d.is_dir()),
           ROOT / "system/usr/share/smoky/grub")


class GrubSync(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d)
        self.dst = self.d / "grub2"
        self.dst.mkdir()

    def lancer(self, **env):
        return subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "SMOKY_GRUB_SRC": str(SRC), "SMOKY_GRUB_DIR": str(self.dst), **env})

    def test_installe_puis_deja_a_jour(self):
        r = self.lancer()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("installé", r.stdout)
        self.assertEqual((self.dst / "custom.cfg").read_text(), (SRC / "custom.cfg").read_text())
        self.assertTrue((self.dst / "themes/smoky/theme.txt").is_file())
        r = self.lancer()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("déjà à jour", r.stdout)

    def test_aucun_reste_de_copie(self):
        (self.dst / "themes/smoky.nouveau").mkdir(parents=True)     # reste d'une coupure de courant
        (self.dst / "themes/smoky").mkdir()
        (self.dst / "themes/smoky/ancien.png").write_bytes(b"x")
        self.assertEqual(self.lancer().returncode, 0)
        noms = sorted(p.name for p in (self.dst / "themes").iterdir())
        self.assertEqual(noms, ["smoky"])
        self.assertFalse((self.dst / "themes/smoky/ancien.png").exists())
        self.assertFalse((self.dst / "custom.cfg.nouveau").exists())

    def test_ancien_bloc_windows_retire(self):
        src = self.d / "src"
        shutil.copytree(SRC, src)
        cfg = src / "custom.cfg"
        cfg.write_text(cfg.read_text() + "# >>> windows\nmenuentry 'Windows' { chainloader /x }\n# <<< windows\n")
        r = self.lancer(SMOKY_GRUB_SRC=str(src))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("Windows", (self.dst / "custom.cfg").read_text())

    def test_sans_dossier_grub_rien_a_faire(self):
        r = self.lancer(SMOKY_GRUB_DIR=str(self.d / "absent"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("rien à faire", r.stdout)


if __name__ == "__main__":
    unittest.main()
