"""Applis tierces au 1er démarrage : Heroic et Epic Flatpak retirés, Steam Flathub seulement sans Steam RPM.
flatpak est remplacé par un faux qui note ses appels.
    python3 -m unittest discover -s tests/applis
"""
import os, stat, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = os.environ.get("SMOKY_APPLIS_SCRIPT", str(ROOT / "system/usr/libexec/smoky/applis"))
FAKE = '''#!/bin/sh
echo "$@" >> "$FAKE_LOG"
case "$1" in
  info) for a in $FAKE_INSTALLED; do [ "$a" = "$3" ] && exit 0; done; exit 1 ;;
  install|remote-add) [ -n "$FAKE_OFFLINE" ] && exit 1; exit 0 ;;
  remotes) [ -n "$FAKE_HAS_FLATHUB" ] && echo flathub; exit 0 ;;
esac
exit 0
'''


class Applis(unittest.TestCase):
    def run_it(self, installed="", steam=False, offline=False):
        d = Path(tempfile.mkdtemp()); b = d / "bin"; b.mkdir()
        f = b / "flatpak"; f.write_text(FAKE); f.chmod(f.stat().st_mode | stat.S_IEXEC)
        if steam:
            s = b / "steam"; s.write_text("#!/bin/sh\n"); s.chmod(0o755)
        log = d / "log"
        # le vrai Steam de l'image ne doit pas compter : le test choisit s'il y a un Steam
        env = dict(PATH=f"{b}:/usr/bin:/bin", FAKE_LOG=str(log), FAKE_INSTALLED=installed,
                   FAKE_HAS_FLATHUB=os.environ.get("FAKE_HAS_FLATHUB", ""),
                   SMOKY_STEAM_CMD=str(b / "steam") if steam else str(b / "pas-de-steam"),
                   FAKE_OFFLINE="1" if offline else "", SMOKY_APPLIS_MARQUE=str(d / "marque"))
        r = subprocess.run(["bash", SCRIPT], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return (log.read_text() if log.exists() else ""), (d / "marque").exists()

    def test_heroic_et_epic_flatpak_retires(self):
        log, fait = self.run_it(installed="com.heroicgameslauncher.hgl com.epicgames.launcher", steam=True)
        self.assertIn("uninstall --system -y --noninteractive com.heroicgameslauncher.hgl", log)
        self.assertIn("uninstall --system -y --noninteractive com.epicgames.launcher", log)
        self.assertNotIn("--delete-data", log)                   # ton compte Epic et tes jeux restent
        self.assertNotIn("install --system -y --noninteractive flathub com.epicgames.launcher", log)
        self.assertNotIn("com.valvesoftware.Steam", log)          # Steam RPM présent : pas de Flatpak
        self.assertTrue(fait)

    def test_sans_heroic_rien_a_retirer(self):
        log, _ = self.run_it(steam=True)
        self.assertNotIn("uninstall --system -y --noninteractive com.heroic", log)

    def test_steam_flathub_si_pas_de_rpm(self):
        log, _ = self.run_it(steam=False)
        self.assertIn("flathub com.valvesoftware.Steam", log)

    def test_flathub_deja_la_pas_de_reseau_pour_l_ajouter(self):
        os.environ["FAKE_HAS_FLATHUB"] = "1"
        try:
            log, _ = self.run_it(steam=True)
        finally:
            os.environ.pop("FAKE_HAS_FLATHUB")
        self.assertNotIn("remote-add", log)

    def test_hors_ligne_reessaiera(self):
        _, fait = self.run_it(steam=True, offline=True)
        self.assertFalse(fait)


if __name__ == "__main__":
    unittest.main()
