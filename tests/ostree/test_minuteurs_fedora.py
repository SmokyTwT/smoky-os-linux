"""v1.04 : trois minuteurs de Fedora sans objet sur SMOKY, désactivés par une condition (drop-in), réversibles.
    python3 -m unittest discover -s tests/ostree
"""
import configparser, os, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UNITS = next((d for d in (ROOT / "system/usr/lib/systemd/system", Path("/usr/lib/systemd/system"))
              if (d / "rpm-ostree-countme.service.d/10-smoky.conf").is_file()), ROOT / "system/usr/lib/systemd/system")

ATTENDU = {
    "rpm-ostree-countme.service": "/etc/smoky/countme",            # réactivation volontaire seulement
    "rpm-ostreed-automatic.service": "/etc/smoky/maj-rpm-ostree",
    "dnf-makecache.service": "!/run/ostree-booted",                # actif seulement hors système à image
}


def lire(unite):
    c = configparser.ConfigParser(strict=False, interpolation=None)
    c.optionxform = str
    c.read(UNITS / f"{unite}.d/10-smoky.conf")
    return c


class Minuteurs(unittest.TestCase):
    def test_conditions(self):
        for unite, cond in ATTENDU.items():
            with self.subTest(unite=unite):
                c = lire(unite)
                self.assertEqual(c.sections(), ["Unit"])               # rien d'autre n'est changé
                self.assertEqual(dict(c["Unit"]), {"ConditionPathExists": cond})

    def test_retour_arriere_documente(self):
        for unite, cond in ATTENDU.items():
            texte = (UNITS / f"{unite}.d/10-smoky.conf").read_text()
            if not cond.startswith("!"):
                self.assertIn(f"créer {cond}", texte, unite)

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze absent")
    def test_systemd_analyze_verify(self):
        d = Path(tempfile.mkdtemp())
        for unite in ATTENDU:
            (d / unite).write_text("[Unit]\nDescription=faux\n[Service]\nType=oneshot\nExecStart=/bin/true\n")
            (d / f"{unite}.d").mkdir()
            shutil.copy(UNITS / f"{unite}.d/10-smoky.conf", d / f"{unite}.d/10-smoky.conf")
        r = subprocess.run(["systemd-analyze", "verify", *[str(d / u) for u in ATTENDU]],
                           capture_output=True, text=True, env=dict(os.environ, SYSTEMD_LOG_LEVEL="warning"))
        erreurs = [l for l in (r.stdout + r.stderr).splitlines() if "10-smoky.conf" in l]
        self.assertEqual(erreurs, [])


if __name__ == "__main__":
    unittest.main()
