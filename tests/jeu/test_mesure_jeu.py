"""mesure-jeu : ce qui limite un jeu, mesuré en lecture seule sur un faux /sys, un faux /proc et un faux nvidia-smi.
    python3 -m unittest discover -s tests/jeu
"""
import importlib.machinery, importlib.util, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.dont_write_bytecode = True
_R = Path(__file__).resolve().parents[2] / "system/usr/libexec/smoky/mesure-jeu"
SCRIPT = os.environ.get("SMOKY_MESURE_JEU") or (str(_R) if _R.exists() else "/usr/libexec/smoky/mesure-jeu")
SECRET = "-AUTH_PASSWORD=jeton-secret"


def xml(util=97, w=34.5, freins="clocks_event_reasons", actifs=("sw_power_cap",), mem=3000):
    pre = freins.replace("reasons", "reason")
    r = "".join(f"<{pre}_{n}>{'Active' if n in actifs else 'Not Active'}</{pre}_{n}>"
                for n in ("gpu_idle", "sw_power_cap", "hw_slowdown", "hw_thermal_slowdown", "sw_thermal_slowdown", "hw_power_brake_slowdown"))
    return f"""<?xml version="1.0"?><nvidia_smi_log><gpu id="00000000:01:00.0"><product_name>NVIDIA GeForce RTX 3050 Ti Laptop GPU</product_name>
<temperature><gpu_temp>78 C</gpu_temp></temperature><gpu_power_readings><instant_power_draw>{w} W</instant_power_draw>
<current_power_limit>35.00 W</current_power_limit></gpu_power_readings><clocks><graphics_clock>1500 MHz</graphics_clock></clocks>
<utilization><gpu_util>{util} %</gpu_util></utilization><fb_memory_usage><total>4096 MiB</total><used>{mem} MiB</used></fb_memory_usage>
<{freins}>{r}</{freins}><processes><process_info><pid>42</pid><process_name>Jeu.exe {SECRET}</process_name></process_info></processes></gpu></nvidia_smi_log>"""


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.t = Path(t.name)
        c = "sys/devices/system/cpu"
        for rel, v in {"sys/class/hwmon/hwmon3/name": "coretemp", "sys/class/hwmon/hwmon3/temp1_input": 86000,
                       "sys/class/hwmon/hwmon5/name": "asus", "sys/class/hwmon/hwmon5/fan1_input": 6100,
                       "sys/class/hwmon/hwmon5/fan1_label": "cpu_fan",
                       f"{c}/cpu0/cpufreq/scaling_cur_freq": 3200000, f"{c}/cpu1/cpufreq/scaling_cur_freq": 2200000,
                       f"{c}/cpu0/thermal_throttle/package_throttle_count": 7,
                       f"{c}/cpu0/thermal_throttle/package_throttle_total_time_ms": 1200,
                       "sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw": 35000000,
                       "sys/block/nvme0n1/queue/scheduler": "[none] mq-deadline kyber",
                       "sys/kernel/mm/transparent_hugepage/enabled": "always [madvise] never",
                       "sys/fs/cgroup/smokyfond.slice/cpu.idle": 1, "sys/fs/cgroup/cgroup.subtree_control": "cpu memory pids",
                       "proc/stat": "cpu  100 0 100 800 0 0 0 0 0 0\ncpu0 1 1 1 1",
                       "proc/meminfo": "MemTotal: 33554432 kB\nMemAvailable: 16777216 kB\nSwapTotal: 8388608 kB\nSwapFree: 8388608 kB",
                       "proc/pressure/cpu": "some avg10=0.00 avg60=0.00 avg300=0.00 total=1000",
                       "proc/sys/vm/max_map_count": 1048576, "proc/sys/kernel/split_lock_mitigate": 1,
                       "proc/42/stat": self.stat(500), "proc/42/task/42/stat": self.stat(400), "proc/42/task/43/stat": self.stat(100),
                       "proc/42/cmdline": SECRET, "proc/7/stat": self.stat(9000)}.items():
            self.ecrire(rel, v)
        (self.t / "ntsync").write_text("")
        self.carte("active"); self.smi(xml()); self.etat()
        self.faux("journalctl", "echo 'x86/split lock detection: #AC: Jeu.exe/42 took a split_lock trap at address: 0x1'")
        self.faux("kscreen-doctor", """echo '{"outputs":[{"enabled":true,"currentModeId":"2","modes":[{"id":"1","refreshRate":60},"""
                                    """{"id":"2","refreshRate":119.9}]}]}'""")

    @staticmethod
    def stat(tics):
        return f"42 (Jeu (x) y) R 1 1 1 0 -1 0 0 0 0 0 {tics} 0 0 0 20 0 9 0 1"

    def ecrire(self, rel, v):
        p = self.t / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(f"{v}\n")

    def faux(self, nom, corps):
        p = self.t / "bin" / nom; p.parent.mkdir(exist_ok=True)
        p.write_text(f"#!/bin/sh\n{corps}\n"); p.chmod(0o755)

    def carte(self, etat):
        for rel, v in {"vendor": "0x10de", "class": "0x030200", "power/runtime_status": etat}.items():
            self.ecrire(f"pci/0000:01:00.0/{rel}", v)

    def smi(self, texte):
        (self.t / "smi.xml").write_text(texte)
        self.faux("nvidia-smi", f"echo \"$*\" >> '{self.t}/appels'\ncat '{self.t}/smi.xml'")

    def etat(self, **k):
        self.ecrire("run/state.json", json.dumps({"mode": "SECTEUR", "on_ac": True, "cpu_watts": 33.8,
                                                  "game": {"active": True, "name": "Fortnite"}, **k}))

    def lancer(self, *args, code=0):
        t = str(self.t)
        env = {**os.environ, "SMOKY_SYSFS_ROOT": t, "SMOKY_PROC": f"{t}/proc", "SMOKY_PCI": f"{t}/pci", "SMOKY_RUN_DIR": f"{t}/run",
               "SMOKY_NVIDIA_SMI": f"{t}/bin/nvidia-smi", "SMOKY_KSCREEN_CMD": f"{t}/bin/kscreen-doctor", "SMOKY_NTSYNC": f"{t}/ntsync",
               "PATH": f"{t}/bin:{os.environ['PATH']}", "XDG_STATE_HOME": f"{t}/etat", "XDG_CACHE_HOME": f"{t}/cache",
               "SMOKY_MESURE_PAS": "0.05", "SMOKY_MESURE_MIN": "0", "__GL_SHADER_DISK_CACHE_SIZE": "10737418240"}
        r = subprocess.run([sys.executable, SCRIPT, *args], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, code, r.stderr)
        return r.stdout

    def mesure(self):
        return json.loads(self.lancer("--attendre", "0", "0.4", "--json"))


class Mesure(Base):
    def test_carte_a_fond(self):
        m = self.mesure()
        self.assertEqual((m["jeu"], m["mode"], m["secteur"], m["ecran_hz"]), ("Fortnite", "SECTEUR", True, 120))
        c, p = m["carte"], m["processeur"]
        self.assertEqual((c["nom"], c["util"], c["w"], c["limite_w"], c["temp_max"], c["puissance_pct"], c["chaleur_pct"]),
                         ("RTX 3050 Ti Laptop GPU", 97, 34.5, 35.0, 78.0, 100, 0))
        self.assertEqual((p["temp_max"], p["w"], p["pl1"], p["mhz"], p["mhz_max"], p["bride_pct"], p["bridages"]),
                         (86.0, 33.8, 35, 2700, 3200, 0, 0))
        self.assertEqual((m["memoire"]["totale_go"], m["memoire"]["libre_go"], m["ventilateurs"]), (32.0, 16.0, {"cpu_fan": 6100}))
        self.assertEqual(m["verdict"]["limite"], "carte")
        self.assertIn("limite de puissance 100 % du temps", m["verdict"]["phrase"])

    def test_memoire_relue(self):
        # v1.28 : ce que la partie a relu, pas le total depuis le démarrage ; sans /proc/vmstat, rien d'inventé
        self.assertIsNone(self.mesure()["relu"])
        lu = "nr_free_pages 9\npswpin {}\nworkingset_refault_file {}\nallocstall_dma32 1\nallocstall_normal {}\n"
        self.ecrire("proc/vmstat", lu.format(1000, 1000, 5))
        neuf = lu.format(501000, 251000, 12).replace("\n", "\\n")
        self.faux("nvidia-smi", f"printf '{neuf}' > '{self.t}/proc/vmstat'\ncat '{self.t}/smi.xml'")
        self.ecrire("proc/sys/vm/swappiness", 100)
        self.assertEqual(self.mesure()["relu"], {"zram_mo": 2048, "fichiers_mo": 1024, "directes": 7})
        t = self.lancer("--dernier")
        self.assertIn("2048 Mo du zram (applis), 1024 Mo du disque (fichiers évincés trop tôt) · 7 récupérations directes", t)
        self.assertIn("swappiness 100", t)

    def test_mesure_d_une_ancienne_version(self):
        self.mesure()
        f = next((self.t / "etat/smoky/jeu").iterdir()); m = json.loads(f.read_text())
        del m["relu"], m["systeme"]["swappiness"], m["systeme"]["gouverneur"]
        f.write_text(json.dumps(m))
        self.assertIn("limite : carte", self.lancer("--historique"))

    def test_anciens_noms_du_pilote(self):
        self.smi(xml(freins="clocks_throttle_reasons", actifs=("sw_thermal_slowdown",)).replace("instant_power_draw", "power_draw"))
        m = self.mesure()
        self.assertEqual((m["carte"]["w"], m["carte"]["chaleur_pct"], m["verdict"]["limite"]), (34.5, 100, "chaleur"))

    def test_carte_endormie_jamais_reveillee(self):
        self.carte("suspended")
        m = self.mesure()
        self.assertFalse((self.t / "appels").exists(), "nvidia-smi lancé sur une carte endormie")
        self.assertEqual((m["carte"], m["carte_dort_pct"], m["verdict"]["limite"]), (None, 100, "puce Intel"))
        self.assertIn("endormie", self.lancer("--dernier"))

    def test_rien_de_prive(self):
        self.lancer("--attendre", "0", "0.4")
        tout = "".join(f.read_text() for f in (self.t / "etat/smoky/jeu").iterdir()) + self.lancer("--dernier") + self.lancer("--historique")
        for mot in ("jeton-secret", "AUTH", "Jeu.exe", "Jeu (x)"):
            self.assertNotIn(mot, tout)
        self.assertEqual((self.t / "etat/smoky/jeu").stat().st_mode & 0o777, 0o700)

    def test_seulement_lu(self):
        avant = {f: f.read_bytes() for d in ("sys", "proc", "pci", "run") for f in (self.t / d).rglob("*") if f.is_file()}
        self.mesure()
        self.assertEqual(avant, {f: f.read_bytes() for d in ("sys", "proc", "pci", "run") for f in (self.t / d).rglob("*") if f.is_file()})

    def test_rien_de_lisible(self):
        import shutil
        for d in ("sys", "proc", "pci", "run"):
            shutil.rmtree(self.t / d); (self.t / d).mkdir()
        for nom in ("nvidia-smi", "journalctl", "kscreen-doctor"):
            self.faux(nom, "exit 1")
        self.assertIn("aucun reconnu par smokyd", self.lancer("--attendre", "0", "0.2"))

    def test_historique_borne_et_fichier_abime(self):
        d = self.t / "etat/smoky/jeu"; d.mkdir(parents=True)
        for i in range(25):
            (d / f"2020-01-{i + 1:02d}T00-00-00.json").write_text("{}")
        self.mesure()
        self.assertEqual(len(list(d.iterdir())), 20)
        self.assertEqual(self.lancer("--historique").count("\n"), 1)
        self.assertIn("limite : carte", self.lancer("--historique"))

    def test_systeme(self):
        s = json.loads(self.lancer("--systeme", "--json"))
        self.assertEqual((s["ntsync"], s["max_map_count"], s["split_lock_mitigate"], s["split_locks"], s["hugepages"], s["disque"]),
                         (True, "1048576", "1", 1, "madvise", {"nvme0n1": "none"}))
        t = self.lancer("--systeme")
        self.assertIn("ntsync : prêt", t); self.assertIn("maximum : 10 Gio", t); self.assertIn("derrière les jeux", t)
        self.faux("journalctl", "echo 'Hint: You are currently not seeing messages from other users and the system.' >&2; exit 1")
        self.assertIsNone(json.loads(self.lancer("--systeme", "--json"))["split_locks"])        # inconnu n'est pas zéro

    def test_mauvais_arguments(self):
        for a in (["abc"], ["--attendre"], ["nan"], ["60", "60"]):
            self.assertEqual(self.lancer(*a, code=64), "")


class Verdict(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ch = importlib.machinery.SourceFileLoader("mesure_jeu", SCRIPT)
        cls.m = importlib.util.module_from_spec(importlib.util.spec_from_loader("mesure_jeu", ch))
        ch.exec_module(cls.m)

    def v(self, proc=None, carte=None, **k):
        m = {"processeur": {"temp_max": 80.0, "w": 25.0, "pl1": 35, "charge": 40, "fil": 50, "bride_pct": 0, **(proc or {})},
             "carte": {"nom": "RTX", "util": 60, "temp_max": 70.0, "puissance_pct": 0, "chaleur_pct": 0, **(carte or {})},
             "cartes_nvidia": 1, "carte_dort_pct": 0, "ecran_hz": 120, **k}
        r = self.m.verdict(m)
        return r["limite"], r["phrase"], r["pl1"]

    def test_processeur_un_fil(self):
        l, p, pl1 = self.v({"fil": 97})
        self.assertEqual(l, "processeur"); self.assertIn("97 % d'un cœur", p); self.assertIn("n'y change rien", pl1)

    def test_processeur_a_sa_limite(self):
        self.assertIn("5 W de plus", self.v({"fil": 97, "w": 34.8})[2])
        self.assertIn("garde pl1_jeu", self.v({"fil": 97, "w": 34.8, "temp_max": 93.0})[2])

    def test_chaleur_processeur(self):
        l, p, pl1 = self.v({"fil": 97, "bride_pct": 22.5, "temp_max": 96.0})
        self.assertEqual(l, "chaleur"); self.assertIn("22.5 % du temps", p); self.assertIn("ne monte pas", pl1)

    def test_carte_a_fond_et_processeur_bride(self):
        l, _, pl1 = self.v({"bride_pct": 10}, {"util": 98})
        self.assertEqual(l, "carte"); self.assertIn("plus basse", pl1)

    def test_shaders_en_preparation(self):
        self.assertEqual(self.v({"charge": 98}, {"util": 1})[0], "processeur")

    def test_carte_inutilisee_ou_coupee(self):
        self.assertEqual(self.v(carte={"util": 1})[0], "puce Intel")
        self.assertIn("Éco", self.v(cartes_nvidia=0)[1])

    def test_rien(self):
        l, p, _ = self.v()
        self.assertEqual(l, "rien"); self.assertIn("120 Hz", p)


if __name__ == "__main__":
    unittest.main()
