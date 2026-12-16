"""Bouton Rotation du centre de contrôle : quart de tour à chaque appui (faux kscreen-doctor).
    python3 -m unittest discover -s tests/centre
"""
import json, os, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_REPO = ROOT / "system/usr/libexec/smoky/centre"
SCRIPT = os.environ.get("SMOKY_CENTRE_SCRIPT") or (str(_REPO) if _REPO.exists() else "/usr/libexec/smoky/centre")


def externe():
    return {"name": "DP-1", "enabled": True, "currentModeId": "7", "rotation": 1,
            "modes": [{"id": "7", "refreshRate": 119.98, "size": {"width": 1920, "height": 1080}}]}


def ecran(rotation, avec_externe=False):
    return {"outputs": ([externe()] if avec_externe else []) + [{"name": "eDP-1", "enabled": True, "currentModeId": "1", "rotation": rotation,
                         "modes": [{"id": "1", "refreshRate": 120.0, "size": {"width": 2560, "height": 1600}},
                                   {"id": "2", "refreshRate": 60.0, "size": {"width": 2560, "height": 1600}}]}]}


class Rotation(unittest.TestCase):
    def lancer(self, rotation, *args, avec_externe=False):
        d = Path(tempfile.mkdtemp())
        (d / "ecran.json").write_text(json.dumps(ecran(rotation, avec_externe)))
        k = d / "kscreen-doctor"
        k.write_text(f'#!/bin/sh\nif [ "$1" = -j ]; then cat {d}/ecran.json; else echo "$@" >> {d}/log; fi\n')
        k.chmod(0o755)
        r = subprocess.run(["python3", SCRIPT, *args], env=dict(os.environ, PATH=f"{d}:/usr/bin:/bin"),
                           capture_output=True, text=True, timeout=30)
        log = (d / "log").read_text().strip() if (d / "log").exists() else ""
        return r, log

    def test_quart_de_tour_a_chaque_appui(self):
        for actuelle, suivante in ((1, "left"), (2, "inverted"), (4, "right"), (8, "none")):
            r, log = self.lancer(actuelle, "tourner")
            self.assertEqual(r.stdout.strip(), "ok")
            self.assertEqual(log, f"output.eDP-1.rotation.{suivante}")

    def test_ecran_externe_branche_tourne_l_ecran_du_z13(self):
        r, log = self.lancer(1, "tourner", avec_externe=True)
        self.assertEqual(log, "output.eDP-1.rotation.left")
        r, _ = self.lancer(1, "etat", avec_externe=True)
        self.assertEqual(json.loads(r.stdout)["screen"]["output"], "eDP-1")

    def test_sens_explicite(self):
        r, log = self.lancer(2, "tourner", "paysage")
        self.assertEqual(log, "output.eDP-1.rotation.none")

    def test_sens_inconnu_refuse(self):
        r, log = self.lancer(1, "tourner", "n'importe")
        self.assertEqual(r.returncode, 64)
        self.assertEqual(log, "")

    def test_etat_donne_l_orientation(self):
        r, _ = self.lancer(2, "etat")
        sc = json.loads(r.stdout)["screen"]
        self.assertEqual((sc["rotation"], sc["orientation"], sc["hz"]), (2, "portrait", 120))


if __name__ == "__main__":
    unittest.main()
