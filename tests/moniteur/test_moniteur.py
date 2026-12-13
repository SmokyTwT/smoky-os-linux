"""SMOKY Moniteur : relevés sur un faux Z13 (faux /proc et /sys), RTX jamais réveillée, fenêtre.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/moniteur
"""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_MONITEUR_LIB", str(ROOT / "system/usr/lib/smoky-moniteur"))


def ecrire(base: Path, chemin: str, texte):
    f = base / chemin.lstrip("/")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(str(texte) + "\n")
    return f


def faux_z13(base: Path, cpu_ticks=(1000, 500), rtx="suspended", decharge=True):
    """Arborescence minimale qui ressemble au GZ301ZE."""
    occ, rep = cpu_ticks
    lignes = [f"cpu  {occ} 0 0 {rep} 0 0 0 0 0 0"] + [f"cpu{i} {occ // 4} 0 0 {rep // 4} 0 0 0 0 0 0" for i in range(4)]
    ecrire(base, "/proc/stat", "\n".join(lignes + ["intr 0"]))
    ecrire(base, "/proc/meminfo", "MemTotal:       16000000 kB\nMemFree:  2000000 kB\nMemAvailable:    8000000 kB\nSwapTotal: 8000000 kB\nSwapFree: 7000000 kB")
    for i in range(4):
        ecrire(base, f"/sys/devices/system/cpu/cpu{i}/cpufreq/scaling_cur_freq", 2400000)
    b = "/sys/class/power_supply/BAT0/"
    for k, v in {"type": "Battery", "present": 1, "capacity": 58, "status": "Discharging" if decharge else "Charging",
                 "power_now": 6000000, "energy_now": 31000000, "energy_full": 52000000,
                 "energy_full_design": 56000000, "charge_control_end_threshold": 60}.items():
        ecrire(base, b + k, v)
    ecrire(base, "/sys/class/power_supply/AC0/type", "Mains")
    ecrire(base, "/sys/class/power_supply/AC0/online", 0 if decharge else 1)
    ecrire(base, "/sys/class/hwmon/hwmon0/name", "coretemp")
    ecrire(base, "/sys/class/hwmon/hwmon0/temp1_input", 52000)
    ecrire(base, "/sys/class/hwmon/hwmon0/temp2_input", 61000)
    ecrire(base, "/sys/class/hwmon/hwmon1/name", "nvme")
    ecrire(base, "/sys/class/hwmon/hwmon1/temp1_input", 38000)
    ecrire(base, "/sys/class/hwmon/hwmon2/name", "asus")
    ecrire(base, "/sys/class/hwmon/hwmon2/fan1_input", 2600)
    ecrire(base, "/sys/class/hwmon/hwmon2/fan1_label", "cpu_fan")
    n = "/sys/bus/pci/devices/0000:01:00.0/"
    ecrire(base, n + "class", "0x030200"); ecrire(base, n + "vendor", "0x10de")
    ecrire(base, n + "power/runtime_status", rtx)
    i = "/sys/bus/pci/devices/0000:00:02.0/"
    ecrire(base, i + "class", "0x030000"); ecrire(base, i + "vendor", "0x8086")
    ecrire(base, i + "drm/card1/gt_act_freq_mhz", 300)
    ecrire(base, "/run/smoky/state.json", '{"mode": "silent"}')
    for pid, nom, ticks in ((101, "plasmashell", 50), (202, "firefox", 400), (303, "smokyd", 5)):
        ecrire(base, f"/proc/{pid}/stat", f"{pid} ({nom}) S 1 1 1 0 -1 0 0 0 0 0 {ticks} 0 0 0 20 0 1 0 0 0 25000 0")
    (base / "var/home").mkdir(parents=True, exist_ok=True)


def avancer(base: Path):
    """Une seconde plus tard : le processeur a travaillé, firefox surtout."""
    lignes = ["cpu  1060 0 0 540 0 0 0 0 0 0"] + ["cpu%d 265 0 0 135 0 0 0 0 0 0" % i for i in range(4)]
    ecrire(base, "/proc/stat", "\n".join(lignes))
    ecrire(base, "/proc/202/stat", "202 (firefox) S 1 1 1 0 -1 0 0 0 0 0 440 0 0 0 20 0 1 0 0 0 25000 0")


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        faux_z13(self.d)
        os.environ["SMOKY_RACINE"] = str(self.d)
        for m in [m for m in sys.modules if m.startswith("smoky_moniteur")]:
            del sys.modules[m]
        sys.path.insert(0, LIB)
        from smoky_moniteur import core
        self.core = core


class Releves(Base):
    def test_processeur_memoire(self):
        m = self.core.Moniteur()
        avancer(self.d)
        r = m.releve()
        self.assertEqual(r["cpu"]["total"], 60)               # 60 occupés sur 100 ticks
        self.assertEqual(len(r["cpu"]["coeurs"]), 4)
        self.assertEqual(r["cpu"]["mhz"], 2400)
        self.assertEqual(r["memoire"]["pourcent"], 50)
        self.assertEqual(r["mode"], "SILENT")

    def test_batterie_autonomie_et_limite(self):
        r = self.core.Moniteur().releve()
        b = r["batterie"]
        self.assertFalse(r["secteur"])
        self.assertEqual((b["pourcent"], b["limite"], b["sante"]), (58, 60, 93))
        self.assertAlmostEqual(b["watts"], 6.0)
        self.assertEqual(b["reste"], "5 h 10")                  # 31 Wh / 6 W

    def test_charge_jusqua_la_limite(self):
        faux_z13(self.d, decharge=False)
        r = self.core.Moniteur().releve()
        self.assertTrue(r["secteur"])
        self.assertEqual(r["batterie"]["reste"], "2 min")      # 60 % de 52 Wh = 31,2 Wh ; il manque 0,2 Wh à 6 W

    def test_capteurs(self):
        r = self.core.Moniteur().releve()
        temps = {t["nom"]: t["degres"] for t in r["capteurs"]["temperatures"]}
        self.assertEqual(temps, {"Processeur": 61, "SSD": 38})
        self.assertEqual(r["chaleur"], 61)
        self.assertEqual(r["capteurs"]["ventilateurs"], [{"nom": "Ventilateur processeur", "trmin": 2600}])

    def test_rtx_endormie_jamais_reveillee(self):
        r = self.core.Moniteur().releve()
        rtx = [c for c in r["cartes"] if "RTX" in c["nom"]][0]
        self.assertFalse(rtx["eveillee"])
        self.assertNotIn("charge", rtx)                         # aucune question posée à la carte
        self.assertEqual((self.d / "sys/bus/pci/devices/0000:01:00.0/power/runtime_status").read_text().strip(), "suspended")
        self.assertIn("Intel", " ".join(c["nom"] for c in r["cartes"]))

    def test_programmes_les_plus_actifs(self):
        m = self.core.Moniteur()
        avancer(self.d)
        top = m.releve()["processus"]
        self.assertEqual(top[0]["nom"], "firefox")
        self.assertGreater(top[0]["cpu"], 0)

    def test_historique_borne(self):
        m = self.core.Moniteur()
        for _ in range(130):
            r = m.releve()
        self.assertEqual(len(r["histo"]["cpu"]), 120)

    def test_texte(self):
        t = self.core.texte(self.core.Moniteur().releve())
        self.assertIn("Batterie : 58 %", t)
        self.assertIn("RTX (NVIDIA) : endormie", t)


class Fenetre(Base):
    def test_fenetre_saffiche(self):
        shot = self.d / "moniteur.png"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SMOKY_MONITEUR_SCREENSHOT=str(shot),
                   SMOKY_MONITEUR_DELAY="1500", PYTHONPATH=LIB, SMOKY_POLICE="classique")
        qml = ROOT / "system/usr/lib/smoky-ui/qml"
        if qml.is_dir():
            env["SMOKY_QML_DIR"] = str(qml)
            env["SMOKY_FONTS_DIR"] = str(ROOT / "system/usr/share/fonts/smoky")
        r = subprocess.run([sys.executable, "-m", "smoky_moniteur.app"], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(shot.is_file() and shot.stat().st_size > 10000, r.stderr)
        erreurs = [l for l in r.stderr.splitlines() if "main.qml" in l]
        self.assertEqual(erreurs, [], "\n".join(erreurs))


if __name__ == "__main__":
    unittest.main()
