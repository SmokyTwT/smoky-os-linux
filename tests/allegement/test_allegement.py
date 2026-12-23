"""Allègement (v1.18) : services sans objet sautés par une condition, journal et plantages bornés. Tout est réversible.
    python3 -m unittest discover -s tests/allegement
Dans l'image (sans system/ à côté), les fichiers installés dans /usr/lib/systemd sont lus.
"""
import configparser
import importlib.util
import os
import py_compile
import shutil
import subprocess
import sys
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

    def precompiles(self, *dossiers):
        """Le morceau de build.sh lui-même (entre <<'PYC' et PYC), lancé sur un faux /usr."""
        code = BUILD.read_text().split("<<'PYC'\n")[1].split("\nPYC\n")[0]
        r = subprocess.run([sys.executable, "-I", "-", *map(str, dossiers)], input=code, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    @staticmethod
    def refuses(racine, module):
        """Le .pyc est-il refusé au lancement ? (python3 -v dit « bytecode is stale »)"""
        r = subprocess.run([sys.executable, "-v", "-B", "-c", f"import {module}"], capture_output=True, text=True, timeout=30,
                           env=dict(os.environ, PYTHONPATH=str(racine)))
        assert r.returncode == 0, r.stderr[-800:]
        return f"bytecode is stale for '{module}'" in r.stderr

    def test_bibliotheques_precompilees_malgre_ostree(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            for n in ("paquet", "base", "change", "reecrit", "ostree"):
                (t / f"{n}.py").write_text(f"NOM = '{n}'\n")
                os.utime(t / f"{n}.py", (1_700_000_000,) * 2)
                py_compile.compile(str(t / f"{n}.py"), invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
            def pyc(n):
                return Path(importlib.util.cache_from_source(str(t / f"{n}.py")))
            b = bytearray(pyc("base").read_bytes()); b[8:12] = bytes(4); pyc("base").write_bytes(b)   # base d'origine : date zéro
            (t / "change.py").write_text("NOM = 'autre chose'\n")                                    # .pyc d'une autre source
            (t / "reecrit.py").write_text("NOM = 'REECRIT'\n")
            os.utime(t / "reecrit.py", (1_700_000_500,) * 2)                                         # même taille, autre date
            os.utime(t / "ostree.py", (0, 0))                                                        # déjà passé par ostree
            avant = {n: pyc(n).read_bytes() for n in ("base", "change", "reecrit")}
            zero = lambda: [os.utime(f, (0, 0)) for f in t.glob("*.py")]
            sortie = self.precompiles(t)
            self.assertIn("2 convertis, 1 déjà bons, 2 périmés", sortie)
            self.assertEqual({n: pyc(n).read_bytes() for n in avant}, avant)
            self.assertIn("0 convertis, 3 déjà bons", self.precompiles(t))        # relancé : plus rien à faire
            self.assertFalse(self.refuses(t, "paquet"))                           # dans l'image, dates intactes
            zero()                                                                # sur le Z13, après ostree
            self.assertEqual([n for n in ("paquet", "base", "ostree") if self.refuses(t, n)], [])
            self.assertTrue(self.refuses(t, "change"))                            # jamais un .pyc d'une autre source

    def test_sans_la_conversion_ostree_fait_tout_recompiler(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "paquet.py"
            f.write_text("NOM = 1\n")
            py_compile.compile(str(f), invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
            os.utime(f, (0, 0))
            self.assertTrue(self.refuses(t, "paquet"))


if __name__ == "__main__":
    unittest.main()
