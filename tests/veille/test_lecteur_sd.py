"""Lecteur microSD au réveil (/usr/lib/systemd/system-sleep/smoky-lecteur-sd) sur un faux /sys.
    python3 -m unittest discover -s tests/veille
"""
import os, stat, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOK = os.environ.get("SMOKY_SD_HOOK", str(ROOT / "system/usr/lib/systemd/system-sleep/smoky-lecteur-sd"))


class LecteurSD(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.sys = self.t / "sys"
        self.dev = self.sys / "bus/pci/devices/0000:31:00.0"
        self.dev.mkdir(parents=True)
        (self.dev / "vendor").write_text("0x10ec\n")
        (self.dev / "class").write_text("0xff0000\n")
        (self.dev / "remove").write_text("")
        (self.sys / "bus/pci/rescan").write_text("")
        b = self.t / "bin"; b.mkdir()
        for n in ("modprobe", "sleep", "systemd-cat"):
            f = b / n; f.write_text("#!/bin/sh\ncat >/dev/null 2>&1 || true\n" if n == "systemd-cat" else "#!/bin/sh\nexit 0\n")
            f.chmod(f.stat().st_mode | stat.S_IEXEC)
        (b / "systemd-cat").write_text("#!/bin/sh\nexit 1\n")   # pas de journal : le message va sur la sortie
        self.env = dict(PATH=f"{b}:/usr/bin:/bin", SMOKY_SYS=str(self.sys),
                        SMOKY_SD_NOTE=str(self.t / "note"), SMOKY_SD_ATTENTE="1")

    def run_hook(self, phase):
        return subprocess.run(["sh", HOOK, phase, "suspend"], env=self.env, capture_output=True, text=True, timeout=30)

    def test_lecteur_qui_repond_on_ne_touche_a_rien(self):
        (self.dev / "driver").mkdir()
        r = self.run_hook("post")
        self.assertIn("prêt", r.stdout)
        self.assertEqual((self.dev / "remove").read_text(), "")

    def test_lecteur_muet_remis_a_zero_deux_fois(self):
        r = self.run_hook("post")
        self.assertEqual(r.stdout.count("remise à zéro"), 2)
        self.assertEqual((self.dev / "remove").read_text().strip(), "1")
        self.assertEqual((self.sys / "bus/pci/rescan").read_text().strip(), "1")
        self.assertIn("reviendra au redémarrage", r.stdout)

    def test_lecteur_disparu_du_bus_recherche(self):
        # avant la veille il était là ; au réveil il a disparu : on relance la recherche, sans erreur
        self.run_hook("pre")
        import shutil
        shutil.rmtree(self.dev)
        r = self.run_hook("post")
        self.assertIn("absent du bus", r.stdout)
        self.assertEqual((self.sys / "bus/pci/rescan").read_text().strip(), "1")
        self.assertEqual(r.stderr, "")

    def test_pas_de_message_derreur_shell(self):
        r = self.run_hook("post")
        self.assertEqual(r.stderr, "")

    def test_autre_carte_realtek_ignoree(self):
        (self.dev / "class").write_text("0x020000\n")   # carte réseau Realtek, pas un lecteur de cartes
        r = self.run_hook("post")
        self.assertNotIn("remise à zéro", r.stdout)


if __name__ == "__main__":
    unittest.main()
