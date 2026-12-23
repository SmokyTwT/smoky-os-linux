"""Allègement (v1.18) : services sans objet sautés par une condition, journal et plantages bornés. Tout est réversible.
    python3 -m unittest discover -s tests/allegement
Dans l'image (sans system/ à côté), les fichiers installés dans /usr/lib/systemd sont lus.
"""
import configparser
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

DEPOT = Path(__file__).resolve().parents[2]
SYSTEMD = next((d for d in (DEPOT / "system/usr/lib/systemd", Path("/usr/lib/systemd"))
                if (d / "journald.conf.d/50-smoky.conf").is_file()), DEPOT / "system/usr/lib/systemd")
BUILD = DEPOT / "build/build.sh"
GENERATEUR = Path("/usr/lib/systemd/user-generators/systemd-xdg-autostart-generator")
PONT = "app-org.kde.xwaylandvideobridge@autostart.service"

CONDITIONS = {      # drop-in → (condition, ce que le commentaire doit dire pour revenir en arrière)
    "system/ModemManager.service": ({"ConditionPathExists": "/etc/smoky/modem"}, "créer /etc/smoky/modem"),
    f"user/{PONT}": ({"ConditionPathExists": "%E/smoky/pont-video-x11"}, "créer ~/.config/smoky/pont-video-x11"),
    "user/flatpak-user-update.service": ({"ConditionACPower": "true", "ConditionPathExists": "!%t/smoky-notify/pause"}, "Sur secteur, rien ne change"),
}


def lire(f):
    c = configparser.ConfigParser(strict=True, interpolation=None)
    c.optionxform = str
    c.read_string(Path(f).read_text())
    return c


class Services(unittest.TestCase):
    def test_conditions_seules(self):
        for unite, (cond, retour) in CONDITIONS.items():
            with self.subTest(unite=unite):
                f = SYSTEMD / f"{unite}.d/10-smoky.conf"
                c = lire(f)
                self.assertEqual(c.sections(), ["Unit"])               # une condition, jamais un « mask » ni un autre réglage
                self.assertEqual(dict(c["Unit"]), cond)
                self.assertIn(retour, f.read_text())

    @unittest.skipUnless(GENERATEUR.exists(), "générateur d'autostart absent")
    def test_nom_de_l_unite_du_pont_video(self):
        # Le drop-in ne sert que si son dossier porte exactement le nom que systemd donne à l'autostart.
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "xdg/autostart").mkdir(parents=True)
            sorties = [t / n for n in ("normal", "early", "late")]
            for s in sorties:
                s.mkdir()
            (t / "xdg/autostart/org.kde.xwaylandvideobridge.desktop").write_text(
                "[Desktop Entry]\nType=Application\nName=Pont\nExec=/bin/sh\n")
            env = dict(os.environ, XDG_CONFIG_DIRS=str(t / "xdg"), XDG_CONFIG_HOME=str(t / "vide"), HOME=str(t),
                       SYSTEMD_SCOPE="user")
            subprocess.run([str(GENERATEUR), *map(str, sorties)], env=env, capture_output=True, timeout=20)
            self.assertEqual([p.name for p in sorties[2].glob("app-*.service")], [PONT])


class Bornes(unittest.TestCase):
    def test_valeurs(self):
        self.assertEqual(dict(lire(SYSTEMD / "journald.conf.d/50-smoky.conf")["Journal"]), {"SystemMaxUse": "1G"})
        self.assertEqual(dict(lire(SYSTEMD / "coredump.conf.d/50-smoky.conf")["Coredump"]),
                         {"ProcessSizeMax": "2G", "ExternalSizeMax": "2G", "MaxUse": "1G"})
        # le plantage reste noté dans le journal (coredumpctl, diagnostic) : on borne, on ne coupe pas
        self.assertNotIn("Storage", lire(SYSTEMD / "coredump.conf.d/50-smoky.conf")["Coredump"])

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze absent")
    def test_vues_par_systemd(self):
        with tempfile.TemporaryDirectory() as t:
            for n in ("journald", "coredump"):
                d = Path(t) / f"usr/lib/systemd/{n}.conf.d"
                d.mkdir(parents=True)
                shutil.copy(SYSTEMD / f"{n}.conf.d/50-smoky.conf", d)
                r = subprocess.run(["systemd-analyze", f"--root={t}", "cat-config", f"systemd/{n}.conf"],
                                   capture_output=True, text=True, timeout=20)
                self.assertIn("MaxUse=1G", r.stdout, r.stderr)


@unittest.skipUnless(BUILD.is_file(), "build/build.sh absent (image)")
class Construction(unittest.TestCase):
    def test_pas_de_maliit(self):
        # KWin lance plasma-keyboard ; maliit amenait environ 85 paquets Qt5/KF5 (≈ 186 Mio) dans la couche SMOKY
        for l in BUILD.read_text().splitlines():
            if not l.lstrip().startswith("#"):
                self.assertNotIn("maliit", l)

    def test_langues_installees_avant_le_menage(self):
        s = BUILD.read_text()
        self.assertLess(s.index("install glibc-langpack-fr glibc-langpack-en"), s.index("python3 /tmp/apps.py"))


if __name__ == "__main__":
    unittest.main()
