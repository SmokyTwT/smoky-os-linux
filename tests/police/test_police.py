"""Interrupteur de police système (/usr/libexec/smoky/police) : maquette ↔ classique, sans rien casser.
    python3 -m unittest discover -s tests/police
"""
import os, stat, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = os.environ.get("SMOKY_POLICE_SCRIPT", str(ROOT / "system/usr/libexec/smoky/police"))


class Police(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.bin = self.home / "bin"; self.bin.mkdir()
        self.log = self.home / "kwrite.log"
        # faux kwriteconfig6 : note chaque réglage (fichier, groupe, clé, valeur)
        k = self.bin / "kwriteconfig6"
        k.write_text(f'#!/bin/sh\necho "$@" >> {self.log}\n')
        k.chmod(k.stat().st_mode | stat.S_IEXEC)
        self.env = dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"),
                        PATH=f"{self.bin}:/usr/bin:/bin")

    def run_police(self, *args):
        return subprocess.run(["bash", SCRIPT, *args], env=self.env, capture_output=True, text=True, timeout=30)

    def reglages(self):
        return self.log.read_text() if self.log.exists() else ""

    def test_par_defaut_classique_tant_que_rien_n_est_choisi(self):
        self.assertEqual(self.run_police("etat").stdout.strip(), "classique")

    def test_maquette_partout_sauf_chasse_fixe(self):
        r = self.run_police("maquette")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.run_police("etat").stdout.strip(), "maquette")
        k = self.reglages()
        for cle in ("font", "menuFont", "toolBarFont", "smallestReadableFont"):
            self.assertIn(f"--key {cle} Inter,", k)
        self.assertIn("--key activeFont Unbounded,", k)
        self.assertNotIn("fixed", k, "la police à chasse fixe (Terminal) ne doit jamais changer")
        fc = (self.home / ".config/fontconfig/conf.d/60-smoky-police.conf").read_text()
        self.assertIn("<family>sans-serif</family><prefer><family>Inter</family>", fc)
        self.assertNotIn("monospace", fc)

    def test_anciennes_polices_retirees_donnent_la_maquette(self):
        for ancienne in ("liquide", "fumee"):
            (self.home / ".config/smoky").mkdir(parents=True, exist_ok=True)
            (self.home / ".config/smoky/police").write_text(ancienne + "\n")
            self.assertEqual(self.run_police("etat").stdout.strip(), "maquette", ancienne)
            self.assertEqual(self.run_police(ancienne).returncode, 0)
            self.assertEqual((self.home / ".config/smoky/police").read_text().strip(), "maquette")
        self.assertNotIn("Smoky", self.reglages())

    def test_classique_revient_en_arriere(self):
        self.run_police("maquette")
        r = self.run_police("classique")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.run_police("etat").stdout.strip(), "classique")
        self.assertFalse((self.home / ".config/fontconfig/conf.d/60-smoky-police.conf").exists())
        dernier = self.reglages().strip().splitlines()[-5:]
        self.assertTrue(all("Nunito" in l for l in dernier), dernier)

    def test_choix_inconnu_refuse(self):
        r = self.run_police("comic-sans")
        self.assertEqual(r.returncode, 2)
        self.assertFalse((self.home / ".config/smoky/police").exists())


if __name__ == "__main__":
    unittest.main()
