"""Réglages de l'image pour les jeux (v1.18) : ntsync, cache de shaders, tâches de fond derrière le jeu.
    python3 -m unittest discover -s tests/jeu
"""
import os, re, subprocess, tempfile, unittest
from pathlib import Path

_R = Path(__file__).resolve().parents[2] / "system/usr"
USR = Path(os.environ.get("SMOKY_USR") or (_R if _R.exists() else "/usr"))
GENERATEUR = Path("/usr/lib/systemd/user-environment-generators/30-systemd-environment-d-generator")


def lignes(rel):
    return [l.strip() for l in (USR / rel).read_text().splitlines() if l.strip() and not l.startswith("#")]


class Reglages(unittest.TestCase):
    def test_ntsync(self):
        self.assertEqual(lignes("lib/modules-load.d/ntsync.conf"), ["ntsync"])

    def test_cache_de_shaders(self):
        self.assertEqual(lignes("lib/environment.d/60-smoky-jeu.conf"), [f"__GL_SHADER_DISK_CACHE_SIZE={10 * 2 ** 30}"])
        if not GENERATEUR.exists():
            self.skipTest("générateur de systemd absent")
        # lu par le vrai générateur de systemd, et remplaçable par le compte
        with tempfile.TemporaryDirectory() as t:
            d = Path(t, "environment.d"); d.mkdir()
            env = {"XDG_CONFIG_HOME": t, "HOME": t, "PATH": "/usr/bin"}
            (d / "50-image.conf").write_text((USR / "lib/environment.d/60-smoky-jeu.conf").read_text())
            lu = lambda: subprocess.run([str(GENERATEUR)], env=env, capture_output=True, text=True).stdout
            self.assertIn("__GL_SHADER_DISK_CACHE_SIZE=10737418240\n", lu())
            (d / "60-smoky-jeu.conf").write_text("__GL_SHADER_DISK_CACHE_SIZE=1073741824\n")
            self.assertIn("__GL_SHADER_DISK_CACHE_SIZE=1073741824\n", lu())

    def test_taches_de_fond_hors_de_system_slice(self):
        # un tiret rangerait la tranche dans une autre ; « idle » ne joue que face aux groupes d'à côté (user.slice)
        self.assertIn("CPUWeight=idle", lignes("lib/systemd/system/smokyfond.slice"))
        for u in ("smoky-maj-auto.service", "smoky-maj.service", "smoky-applis.service", "flatpak-system-update.service.d/10-smoky.conf"):
            l = lignes(f"lib/systemd/system/{u}")
            self.assertGreater(l.index("Slice=smokyfond.slice"), l.index("[Service]"), u)

    def test_noyau_jamais_affaibli(self):
        # Easy Anti-Cheat vérifie le noyau ; split_lock_mitigate reste au choix du noyau tant qu'aucun jeu n'en souffre
        for k in ("lockdown=integrity", "iommu.passthrough=0", "intel_iommu=on", "sysctl.kernel.kexec_load_disabled=1"):
            self.assertIn(f'"{k}"', "".join(lignes("lib/bootc/kargs.d/20-smoky-anticheat.toml")))
        for d in ("lib/sysctl.d", "lib/bootc/kargs.d", "lib/modprobe.d"):
            for f in (USR / d).glob("*smoky*"):
                texte = "\n".join(lignes(f.relative_to(USR)))
                self.assertIsNone(re.search(r"mitigat|nopti|nospectre|split_lock|lockdown=none|iommu=off|sig_enforce", texte), f.name)


if __name__ == "__main__":
    unittest.main()
