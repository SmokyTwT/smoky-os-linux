"""Réglages réseau du noyau : appliqués par le vrai systemd-sysctl dans un espace réseau isolé (root), sinon relus.
    sudo python3 -m unittest discover -s tests/securite -p test_reseau.py
"""
import os
import subprocess
import unittest
from pathlib import Path

CONF = Path(__file__).resolve().parents[2] / "system/usr/lib/sysctl.d/60-smoky-reseau.conf"
OUTIL = Path("/usr/lib/systemd/systemd-sysctl")


class Redirections(unittest.TestCase):
    def test_seulement_les_redirections(self):
        # rien ici ne doit toucher au routage, au pare-feu, à ptrace (Wine, anti-triche) ni aux espaces de noms (Steam)
        cles = [l.split("=")[0].strip() for l in CONF.read_text().splitlines() if l and not l.startswith("#")]
        self.assertEqual(len(cles), 6)
        for c in cles:
            self.assertRegex(c, r"^-net\.ipv[46]\.conf\.(all|default|\*)\.accept_redirects$")

    @unittest.skipIf(os.geteuid() or not OUTIL.exists(), "il faut root et systemd")
    def test_applique_par_systemd(self):
        lire = "cat /proc/sys/net/ipv4/conf/{all,default,lo}/accept_redirects | tr -d '\\n'; echo"
        r = subprocess.run(["unshare", "-n", "bash", "-c", f"{lire}; {OUTIL} {CONF}; echo code $?; {lire}"],
                           capture_output=True, text=True)
        avant = r.stdout.split("\n", 1)[0]
        if "1" not in avant:
            self.skipTest("espace réseau isolé indisponible : " + r.stderr)
        self.assertEqual(r.stdout.splitlines()[1:], ["code 0", "000"], r.stderr)


if __name__ == "__main__":
    unittest.main()
