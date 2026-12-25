"""v1.13 : mesure de chaque veille (/usr/lib/systemd/system-sleep/smoky-veille) sur un faux /sys.
Cas réels du Z13 (21-22 déc.) : veille en BEAST de 37 772 s à 7 %, veille en SILENT de 2 552 s à 100 %.
    python3 -m unittest discover -s tests/veille
"""
import os, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOK = os.environ.get("SMOKY_VEILLE_HOOK", str(ROOT / "system/usr/lib/systemd/system-sleep/smoky-veille"))


class Veille(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.stats = self.t / "sys/power/suspend_stats"
        self.stats.mkdir(parents=True)
        self.horloge = self.t / "horloge"
        self.etat = self.t / "state.json"
        b = self.t / "bin"; b.mkdir()
        (b / "systemd-cat").write_text("#!/bin/sh\nexit 1\n")   # pas de journal : la ligne va sur la sortie
        (b / "systemd-cat").chmod(0o755)
        self.env = dict(PATH=f"{b}:/usr/bin:/bin", SMOKY_SYS=str(self.t / "sys"), SMOKY_VEILLE_NOTE=str(self.t / "run/veille"),
                        SMOKY_ETAT=str(self.etat), SMOKY_HORLOGE=str(self.horloge))

    def regler(self, secondes, compteur_us):
        self.horloge.write_text(f"{secondes}\n")
        (self.stats / "total_hw_sleep").write_text(f"{compteur_us}\n")

    def hook(self, phase, quoi="suspend"):
        return subprocess.run(["sh", HOOK, phase, quoi], env=self.env, capture_output=True, text=True, timeout=30)

    def veille(self, mode, on_ac, duree, hw_us, depart=1797868000, avant=4920015666):
        self.etat.write_text('{"version":1,"mode":"%s","forced":true,"on_ac":%s}' % (mode, "true" if on_ac else "false"))
        self.regler(depart, avant)
        self.assertEqual(self.hook("pre").returncode, 0)
        self.regler(depart + duree, avant + hw_us)
        r = self.hook("post")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_reglages_au_coucher(self):
        # v1.28 : la preuve que BEAST a bien rendu ses réglages avant de dormir
        for rel, v in (("firmware/acpi/platform_profile", "balanced"), ("devices/system/cpu/cpu0/cpufreq/scaling_governor", "powersave")):
            f = self.t / "sys" / rel; f.parent.mkdir(parents=True); f.write_text(v + "\n")
        ligne = self.veille("BEAST", True, 3600, 3500 * 10**6)
        self.assertTrue(ligne.endswith("mode BEAST, sur secteur : 97 % en veille matérielle (S0ix, 3500 s) · réglages au coucher : balanced/powersave"), ligne)

    def test_unite_avant_la_veille(self):
        d = next(p for p in (ROOT / "system/usr/lib/systemd/system", Path("/usr/lib/systemd/system")) if (p / "smoky-veille-calme.service").is_file())
        l = (d / "smoky-veille-calme.service").read_text().splitlines()
        for x in ("Before=sleep.target", "WantedBy=sleep.target", "StopWhenUnneeded=yes", "RemainAfterExit=yes",
                  "ExecStart=-/usr/bin/smokyctl veille avant", "ExecStop=-/usr/bin/smokyctl veille apres"):
            self.assertIn(x, l)

    def test_beast_de_la_nuit_signale_faible(self):
        ligne = self.veille("BEAST", False, 37772, 2551636954)
        self.assertIn("mode BEAST, sur batterie", ligne)
        self.assertIn(": 6 % en veille matérielle", ligne)
        self.assertIn("FAIBLE", ligne)

    def test_silent_complete(self):
        ligne = self.veille("SILENT", False, 2552, 2551636954)
        self.assertIn("veille de 42 min (2552 s), mode SILENT, sur batterie : 99 %", ligne)
        self.assertNotIn("FAIBLE", ligne)

    def test_courte_veille_jamais_alarmante(self):
        self.assertNotIn("FAIBLE", self.veille("SECTEUR", True, 120, 0))

    def test_compteur_absent_le_dit(self):
        self.etat.write_text('{"mode":"SILENT","on_ac":false}')
        self.horloge.write_text("100\n")
        self.hook("pre")
        self.horloge.write_text("800\n")
        self.assertIn("veille matérielle illisible", self.hook("post").stdout)

    def test_hibernation_ignoree_et_reveil_sans_note_dit(self):
        self.assertEqual(self.hook("pre", "hibernate").stdout, "")
        self.assertFalse((self.t / "run/veille").exists())
        r = self.hook("post")
        self.assertEqual(r.returncode, 0)
        self.assertIn("veille non mesurée : la note d'avant la veille manque", r.stdout)
        self.assertEqual(self.hook("post", "hibernate").stdout, "")

    def test_note_effacee_au_reveil(self):
        self.veille("SILENT", False, 900, 900_000_000)
        self.assertFalse((self.t / "run/veille").exists())


if __name__ == "__main__":
    unittest.main()
