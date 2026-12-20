"""v1.07 : nvidia-powerd (Dynamic Boost, refusé par le BIOS du Z13) ne démarre plus, sauf demande explicite.
    python3 -m unittest discover -s tests/gpu
"""
import configparser, os, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UNITS = next((d for d in (ROOT / "system/usr/lib/systemd/system", Path("/usr/lib/systemd/system"))
              if (d / "nvidia-powerd.service.d/10-smoky.conf").is_file()), ROOT / "system/usr/lib/systemd/system")
CONF = UNITS / "nvidia-powerd.service.d/10-smoky.conf"


class Powerd(unittest.TestCase):
    def test_seulement_sur_demande(self):
        c = configparser.ConfigParser(strict=False, interpolation=None)
        c.optionxform = str
        c.read(CONF)
        self.assertEqual(c.sections(), ["Unit"])                        # rien d'autre n'est changé
        self.assertEqual(dict(c["Unit"]), {"ConditionPathExists": "/etc/smoky/nvidia-powerd"})

    def test_retour_arriere_et_preuve_documentes(self):
        texte = CONF.read_text()
        self.assertIn("créer /etc/smoky/nvidia-powerd", texte)
        self.assertIn("disable Dynamic Boost DC controller", texte)     # la mesure qui justifie l'arrêt

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze absent")
    def test_systemd_analyze_verify(self):
        d = Path(tempfile.mkdtemp())
        (d / "nvidia-powerd.service").write_text("[Unit]\nDescription=faux\n[Service]\nType=simple\nExecStart=/bin/true\n")
        (d / "nvidia-powerd.service.d").mkdir()
        shutil.copy(CONF, d / "nvidia-powerd.service.d/10-smoky.conf")
        r = subprocess.run(["systemd-analyze", "verify", str(d / "nvidia-powerd.service")], capture_output=True,
                           text=True, env=dict(os.environ, SYSTEMD_LOG_LEVEL="warning"))
        self.assertEqual([l for l in (r.stdout + r.stderr).splitlines() if "10-smoky.conf" in l], [])


if __name__ == "__main__":
    unittest.main()
