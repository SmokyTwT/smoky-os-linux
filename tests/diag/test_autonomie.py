"""/usr/libexec/smoky/autonomie : consommation, repos profond et programmes actifs, lus dans un faux /proc et /sys.
    python3 -m unittest discover -s tests/diag
"""
import json, os, re, shutil, subprocess, tempfile, threading, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIAG = os.environ.get("SMOKY_DIAG_SCRIPT", str(ROOT / "system/usr/libexec/smoky/diag"))
SCRIPT = str(Path(DIAG).with_name("autonomie"))


class Autonomie(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="autonomie"))
        self.addCleanup(shutil.rmtree, self.d, True)
        # Faux compteurs en mémoire : sur un disque chargé (CI du 25 déc.), le fil qui les fait avancer restait bloqué pendant la mesure.
        self.m = Path(tempfile.mkdtemp(prefix="autonomie", dir="/dev/shm" if os.access("/dev/shm", os.W_OK) else None))
        self.addCleanup(shutil.rmtree, self.m, True)
        for nom, v in dict(type="Battery", status="Discharging", capacity=78, power_now=6000000, energy_now=30000000,
                           energy_full=54000000, voltage_now=15000000).items():
            self.sys(f"class/power_supply/BAT0/{nom}", v)
        self.sys("class/power_supply/hid-souris/type", "Battery"); self.sys("class/power_supply/hid-souris/scope", "Device")
        self.sys("class/backlight/intel_backlight/brightness", 120); self.sys("class/backlight/intel_backlight/max_brightness", 400)
        self.sys("class/drm/card1-eDP-1/dpms", "On")
        self.sys("class/net/wlo1/phy80211/name", "phy0"); self.sys("class/net/wlo1/operstate", "up")
        self.sys("class/rfkill/rfkill0/type", "bluetooth"); self.sys("class/rfkill/rfkill0/state", 1)
        for nom, v in dict(vendor="0x10de", **{"class": "0x030200"}).items():
            self.sys(f"bus/pci/devices/0000:01:00.0/{nom}", v)
        self.sys("bus/pci/devices/0000:01:00.0/power/runtime_status", "suspended")
        self.compteurs(0)
        (self.d / "run").mkdir()
        (self.d / "run/state.json").write_text(json.dumps({"mode": "SILENT"}))
        b = self.d / "bin"; b.mkdir()
        # aucun appel à nvidia-smi : il réveillerait la carte ; toute exécution est notée
        for nom, corps in (("nvidia-smi", ""), ("iw", 'echo "Power save: on"'),
                           ("kscreen-doctor", '''echo '{"outputs":[{"enabled":true,"currentModeId":"2","modes":[{"id":"2","refreshRate":59.99}]}]}' ''')):
            (b / nom).write_text(f"#!/bin/sh\necho {nom} >> {self.d}/lances\n{corps}\n"); (b / nom).chmod(0o755)
        self.env = dict(os.environ, SMOKY_PROC=str(self.m / "proc"), SMOKY_SYS=str(self.m / "sys"), SMOKY_RUN_DIR=str(self.d / "run"),
                        XDG_STATE_HOME=str(self.d / "etat"), SMOKY_AUTONOMIE_PAS="0.2", PATH=f"{b}:/usr/bin:/bin")

    def ecrire(self, f, v):
        f.parent.mkdir(parents=True, exist_ok=True)
        t = f.with_suffix(".ecrit"); t.write_text(f"{v}\n"); os.replace(t, f)      # jamais de fichier vide à lire

    def sys(self, rel, v):
        self.ecrire(self.m / "sys" / rel, v)

    def compteurs(self, s):
        """État des compteurs après s secondes : C10 30 % du temps, cœurs au repos 80 %, RTX endormie."""
        us = int(s * 1e6)
        self.sys("devices/system/cpu/cpuidle/low_power_idle_cpu_residency_us", us * 3 // 10)
        self.sys("devices/system/cpu/cpuidle/low_power_idle_system_residency_us", 0)
        for c in (0, 1):
            for i, (nom, p) in enumerate((("C1E", 1), ("C10", 7))):
                self.sys(f"devices/system/cpu/cpu{c}/cpuidle/state{i}/name", nom)
                self.sys(f"devices/system/cpu/cpu{c}/cpuidle/state{i}/time", us * p // 10)
                self.sys(f"devices/system/cpu/cpu{c}/cpuidle/state{i}/usage", int(s * 50))
        self.sys("bus/pci/devices/0000:01:00.0/power/runtime_active_time", 5000)
        self.sys("bus/pci/devices/0000:01:00.0/power/runtime_suspended_time", int(s * 1000))
        self.sys("class/net/wlo1/statistics/rx_bytes", int(s * 1e6)); self.sys("class/net/wlo1/statistics/tx_bytes", 0)
        p = self.m / "proc"
        self.ecrire(p / "stat", f"cpu 1 2\nctxt {int(s * 400)}\nprocesses {int(s * 2)}")
        self.ecrire(p / "interrupts", f"     CPU0\n  LOC: {int(s * 300)}  Local timer interrupts")
        hz = os.sysconf("SC_CLK_TCK")
        for pid, nom, tics, rev in ((10, "plasmashell", .1, 30), (11, "firefox", .5, 90), (12, "kworker/0:1", .0, 5), (13, "kworker/1:2-events", .0, 7),
                                    *((20 + i, f"petit{i:02d}", .001, 1) for i in range(12))):
            self.ecrire(p / f"{pid}/stat", f"{pid} ({nom}) S 1 1 1 0 -1 0 0 0 0 0 {int(s * tics * hz)} 0 0 0 20 0 1 0")
            self.ecrire(p / f"{pid}/task/{pid}/status", f"Name:\t{nom}\nvoluntary_ctxt_switches:\t{int(s * rev)}\nnonvoluntary_ctxt_switches:\t0")

    def lancer(self, *args, vie=True):
        fini = threading.Event()
        def vivre():
            t0 = time.monotonic()
            while not fini.wait(0.02):
                self.compteurs(time.monotonic() - t0)
        fil = threading.Thread(target=vivre)
        if vie:
            fil.start()
        try:
            return subprocess.run(["python3", SCRIPT, *args], env=self.env, capture_output=True, text=True, timeout=60)
        finally:
            fini.set()
            if vie:
                fil.join()

    def test_rapport(self):
        r = self.lancer("0.05")
        out = r.stdout
        self.assertEqual((r.returncode, "Traceback" in r.stderr), (0, False), r.stderr)
        self.assertIn("mode SILENT", out)
        self.assertIn("consommation : 6,0 W en moyenne", out)
        self.assertIn("batterie pleine : ≈ 9 h 00 à ce rythme", out)
        self.assertNotIn("ATTENTION", out)
        c10 = float(re.search(r"\(C10\) : ([\d,]+) %", out)[1].replace(",", "."))
        self.assertAlmostEqual(c10, 30, delta=6)
        coeur = float(re.search(r"cœur : C1E [\d,]+ % · C10 ([\d,]+) %", out)[1].replace(",", "."))
        self.assertAlmostEqual(coeur, 70, delta=12)
        self.assertIn("écran : 60 Hz, luminosité 30 %", out)
        self.assertIn("Wi-Fi : up, économie active", out)
        self.assertIn("Bluetooth : allumé", out)
        self.assertIn("carte NVIDIA : endormie (0 % du temps éveillée)", out)
        prog = out.split("10 programmes")[1].split("-- interruptions")[0].splitlines()[1:]
        self.assertEqual(len(prog), 10)
        self.assertTrue(prog[0].endswith("firefox") and prog[1].endswith("plasmashell"), prog)
        self.assertAlmostEqual(float(prog[0].split()[0].replace(",", ".")), 50, delta=12)
        self.assertNotIn("wlo1", out)                                       # ni interface, ni réseau
        self.assertEqual((self.d / "etat/smoky/autonomie.txt").read_text(), out)

    def test_etats_du_plus_leger_au_plus_profond(self):
        """glob rend les dossiers dans l'ordre du disque : C10 passait parfois avant C1E (vu dans la CI)."""
        for n in (10, 2, 9):                                                  # créés dans le désordre
            self.sys(f"devices/system/cpu/cpu0/cpuidle/state{n}/name", f"E{n}")
        out = subprocess.run(["python3", "-c", "import importlib.machinery as m, importlib.util as u, pathlib, sys\n"
                              "vrai = pathlib.Path.glob\n"
                              "pathlib.Path.glob = lambda p, *a: iter(sorted(vrai(p, *a), reverse=True))\n"
                              "l = m.SourceFileLoader('a', sys.argv[1]); x = u.module_from_spec(u.spec_from_loader('a', l)); l.exec_module(x)\n"
                              "print(*x.repos_coeurs()[0])", SCRIPT], env=self.env, capture_output=True, text=True)
        self.assertEqual(out.stdout.split(), ["C1E", "C10", "E2", "E9", "E10"], out.stderr)

    def test_ne_reveille_pas_la_carte_et_ne_change_rien(self):
        avant = {f: f.read_bytes() for f in (self.m / "sys").rglob("*") if f.is_file()}
        self.assertEqual(self.lancer("0.02", vie=False).returncode, 0)
        self.assertEqual({f: f.read_bytes() for f in (self.m / "sys").rglob("*") if f.is_file()}, avant)
        self.assertEqual(sorted((self.d / "lances").read_text().split()), ["iw", "kscreen-doctor"])

    def test_cout_de_la_mesure(self):
        """La fenêtre ne contient que les petites lectures : une quinzaine de tours, moins de 40 ms de processeur."""
        out = self.lancer("0.05", vie=False).stdout
        self.assertLess(int(re.search(r"coût de cette mesure pendant la fenêtre : (\d+) ms", out)[1]), 40, out)

    def test_branche_ou_sans_compteurs(self):
        self.sys("class/power_supply/BAT0/status", "Charging")
        shutil.rmtree(self.m / "sys/devices/system/cpu/cpuidle")
        shutil.rmtree(self.m / "sys/bus")
        out = self.lancer("0.02", vie=False).stdout
        self.assertIn("ATTENTION : batterie « Charging »", out)
        self.assertNotIn("W en moyenne", out)
        self.assertIn("(C10) : compteur absent", out)
        self.assertIn("carte NVIDIA : absente du bus", out)

    def test_resume_et_diagnostic(self):
        r = self.lancer("--resume", vie=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("depuis le démarrage", r.stdout)
        self.assertIn("aucun rapport d'autonomie", r.stdout)
        self.lancer("0.02", vie=False)
        self.assertIn("-- dernier rapport d'autonomie --\nSMOKY OS · autonomie", self.lancer("--resume", vie=False).stdout)
        self.assertIn('autonomie" --resume', Path(DIAG).read_text())

    def test_mauvais_argument(self):
        for a in ("abc", "0", "-3", "999", "nan"):
            r = self.lancer(a, vie=False)
            self.assertEqual(r.returncode, 2, a)
            self.assertIn("usage", r.stderr)


if __name__ == "__main__":
    unittest.main()
