"""Mesure thermique en lecture seule (/usr/libexec/smoky/thermique) sur un faux /sys.
    python3 -m unittest discover -s tests/thermique
"""
import json, os, re, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_R = ROOT / "system/usr/libexec/smoky/thermique"
SCRIPT = os.environ.get("SMOKY_THERMIQUE_SCRIPT") or (str(_R) if _R.exists() else "/usr/libexec/smoky/thermique")


def ecrire(base, rel, val):
    p = base / rel.lstrip("/"); p.parent.mkdir(parents=True, exist_ok=True); p.write_text(f"{val}\n")


class Thermique(unittest.TestCase):
    def faux_sys(self, temp=97000, freq=1200000):
        s = Path(tempfile.mkdtemp())
        ecrire(s, "/sys/class/hwmon/hwmon3/name", "coretemp")
        ecrire(s, "/sys/class/hwmon/hwmon3/temp1_input", temp)
        ecrire(s, "/sys/class/hwmon/hwmon3/temp2_input", temp - 2000)
        ecrire(s, "/sys/class/hwmon/hwmon3/temp1_crit", 100000)
        ecrire(s, "/sys/class/hwmon/hwmon5/name", "asus")
        ecrire(s, "/sys/class/hwmon/hwmon5/fan1_input", 4200)
        ecrire(s, "/sys/class/hwmon/hwmon5/fan1_label", "cpu_fan")
        for c in range(4):
            ecrire(s, f"/sys/devices/system/cpu/cpu{c}/cpufreq/scaling_cur_freq", freq)
            ecrire(s, f"/sys/devices/system/cpu/cpu{c}/thermal_throttle/core_throttle_count", 10)
        ecrire(s, "/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq", 4700000)
        ecrire(s, "/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", "powersave")
        ecrire(s, "/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference", "balance_performance")
        ecrire(s, "/sys/devices/system/cpu/cpu0/thermal_throttle/package_throttle_count", 5)
        ecrire(s, "/sys/devices/system/cpu/intel_pstate/no_turbo", 0)
        ecrire(s, "/sys/devices/system/cpu/intel_pstate/max_perf_pct", 100)
        ecrire(s, "/sys/firmware/acpi/platform_profile", "balanced")
        ecrire(s, "/sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw", 35000000)
        ecrire(s, "/sys/class/powercap/intel-rapl:0/constraint_1_power_limit_uw", 65000000)
        ecrire(s, "/sys/class/firmware-attributes/asus-armoury/attributes/ppt_pl1_spl/current_value", 35)
        ecrire(s, "/sys/class/firmware-attributes/asus-armoury/attributes/ppt_pl2_sppt/current_value", 65)
        ecrire(s, "/sys/class/powercap/intel-rapl:0/constraint_0_time_window_us", 28000000)
        ecrire(s, "/sys/class/powercap/intel-rapl:0/enabled", 1)
        ecrire(s, "/sys/class/powercap/intel-rapl-mmio:0/constraint_0_power_limit_uw", 45000000)
        for k, v in (("min_value", 15), ("default_value", 35), ("max_value", 50)):
            ecrire(s, f"/sys/class/firmware-attributes/asus-armoury/attributes/ppt_pl1_spl/{k}", v)
        return s

    def lancer(self, s, *args, run=None, histo=None):
        env = dict(os.environ, SMOKY_SYSFS_ROOT=str(s), SMOKY_RUN_DIR=str(run or tempfile.mkdtemp()),
                   SMOKY_THERMIQUE_DIR=str(histo or tempfile.mkdtemp()))
        return subprocess.run(["python3", SCRIPT, *args], env=env, capture_output=True, text=True, timeout=60)

    def test_releve_json(self):
        m = json.loads(self.lancer(self.faux_sys(), "--json", "0.6").stdout)
        self.assertEqual((m["temperature"]["paquet_moy"], m["temperature"]["max"], m["temperature"]["critique"]), (97.0, 97.0, 100.0))
        self.assertEqual((m["frequence_mhz"]["moy"], m["frequence_mhz"]["plafond"]), (1200, 4700))
        self.assertEqual((m["gouverneur"], m["profil_plateforme"], m["turbo_coupe"]), ("powersave", "balanced", False))
        li = m["limites_w"]
        self.assertEqual((li["rapl_long"], li["rapl_court"], li["asus_pl1"], li["asus_pl2"]), (35, 65, 35, 65))
        self.assertEqual(li["asus_pl1_plage"], [15, 35, 50])
        self.assertEqual(m["bridages"], {"paquet": 0, "coeurs": 0})
        self.assertEqual(m["ventilateurs_tr_min"], {"cpu_fan": 4200})
        self.assertIsNone(m["puissance_w"])                   # energy_uj illisible (root seulement sur Fedora)

    def test_pilotage_et_ventilateurs_a_zero(self):
        s = self.faux_sys()
        ecrire(s, "/sys/class/hwmon/hwmon5/fan1_input", 0)
        ecrire(s, "/sys/class/hwmon/hwmon5/pwm1_enable", 2)
        ecrire(s, "/sys/class/hwmon/hwmon6/name", "asus_custom_fan_curve")
        ecrire(s, "/sys/class/hwmon/hwmon6/pwm1_enable", 2)
        ecrire(s, "/sys/class/hwmon/hwmon6/pwm2_enable", 1)
        m = json.loads(self.lancer(s, "--json", "0").stdout)
        self.assertEqual(m["ventilateurs_pilotage"], {"asus pwm1": "auto", "courbe pwm1": "usine", "courbe pwm2": "personnalisée"})
        out = self.lancer(s, "0").stdout
        self.assertIn("pilotage : asus pwm1 auto, courbe pwm1 usine", out)
        # 24 déc. : pwm2_enable à 0 (jamais écrit par le pilote) annoncé « pleine vitesse », courbe SMOKY pourtant en place
        for n in (1, 2):
            ecrire(s, f"/sys/class/hwmon/hwmon5/pwm{n}_enable", 0)
        p = json.loads(self.lancer(s, "--json", "0").stdout)["ventilateurs_pilotage"]
        self.assertEqual(p["asus pwm1"], "pleine vitesse"); self.assertTrue(p["asus pwm2"].startswith("non réglé"), p)
        self.assertIn("0 tr/min malgré la chaleur", out)
        self.assertNotIn("0 tr/min malgré", self.lancer(self.faux_sys(), "0").stdout)   # 4200 tr/min : rien à dire

    def test_constat_bridage(self):
        out = self.lancer(self.faux_sys(), "0").stdout
        self.assertIn("très chaud à fréquence basse", out)
        out = self.lancer(self.faux_sys(temp=60000, freq=3000000), "0").stdout
        self.assertNotIn("très chaud", out)

    def test_puissance_rapl_si_lisible(self):
        s = self.faux_sys()
        p = s / "sys/class/powercap/intel-rapl:0/energy_uj"
        p.write_text("1000000\n")
        # un processus fait monter le compteur de 12 J/s pendant la mesure
        sh = subprocess.Popen(["python3", "-c", f"import time\nfor i in range(1,9):\n time.sleep(0.25); open('{p}','w').write(str(1000000+i*3000000))"])
        m = json.loads(self.lancer(s, "--json", "1.6").stdout)
        sh.wait()
        # 12 W en théorie ; l'écrivain peut prendre du retard sur une machine chargée : on vérifie la source
        self.assertEqual(m["source_puissance"], "rapl")
        self.assertGreater(m["puissance_w"], 0)
        self.assertLess(m["puissance_w"], 40)

    def test_puissance_publiee_par_smokyd(self):
        run = Path(tempfile.mkdtemp())
        (run / "state.json").write_text(json.dumps({"mode": "SECTEUR", "cpu_watts": 41.5}))
        m = json.loads(self.lancer(self.faux_sys(), "--json", "0.6", run=run).stdout)
        self.assertEqual((m["puissance_w"], m["source_puissance"], m["mode"]), (41.5, "smokyd", "SECTEUR"))
        out = self.lancer(self.faux_sys(), "0", run=run).stdout
        self.assertIn("41.5 W (relevée par smokyd)", out)

    @unittest.skipIf(os.geteuid() == 0, "root lit tout")
    def test_limite_asus_illisible_donne_la_raison(self):
        s = self.faux_sys()
        (s / "sys/class/firmware-attributes/asus-armoury/attributes/ppt_pl1_spl/current_value").chmod(0)
        m = json.loads(self.lancer(s, "--json", "0").stdout)
        self.assertEqual(m["limites_w"]["asus_pl1"], "accès refusé")
        self.assertIn("PL1 (accès refusé)", self.lancer(s, "0").stdout)

    def test_essai_normalise_garde_et_historique(self):
        histo = Path(tempfile.mkdtemp())
        run = Path(tempfile.mkdtemp()); (run / "state.json").write_text(json.dumps({"mode": "BEAST"}))
        r = self.lancer(self.faux_sys(), "--charge", "3", run=run, histo=histo)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("cœurs à fond pendant 3 s", r.stdout)
        gardes = list(histo.glob("*-beast.json"))
        self.assertEqual(len(gardes), 1)
        m = json.loads(gardes[0].read_text())
        self.assertEqual((m["essai"], m["coeurs_charges"]), ("charge", os.cpu_count()))
        self.assertLessEqual(m["duree_s"], 2.0)                        # régime établi : le dernier tiers
        h = self.lancer(self.faux_sys(), "--historique", histo=histo).stdout
        self.assertIn("BEAST · 3 s · 97.0 °C au plus chaud", h)
        # plus aucun processus de charge après l'essai
        ps = subprocess.run(["pgrep", "-f", "thermique --charge"], capture_output=True, text=True).stdout.split()
        self.assertEqual(ps, [])

    def test_fenetre_pl1_et_avertissement_essai_trop_court(self):
        s = self.faux_sys()
        m = json.loads(self.lancer(s, "--json", "0").stdout)
        self.assertEqual(m["rapl"], {"fenetre_longue_s": 28.0, "active": True, "mmio_longue_w": 45, "mmio_fenetre_s": None})
        r = self.lancer(s, "--charge", "3")
        self.assertIn("fenêtre de la limite longue : 28.0 s", r.stdout)
        self.assertIn("refais « smoky-chaleur 84 »", r.stdout)            # 3 s < 2 × 28 s

    def test_chronologie_seconde_par_seconde(self):
        # v0.90 : le pic à 96 °C arrive pendant les premières secondes ; on veut voir si les ventilateurs suivent
        s = self.faux_sys(temp=60000)
        ecrire(s, "/sys/class/hwmon/hwmon5/fan2_input", 1000)
        ecrire(s, "/sys/class/hwmon/hwmon5/fan2_label", "gpu_fan")
        hw = s / "sys/class/hwmon"
        # la chaleur monte en 1 s, les ventilateurs suivent avec 2 s de retard, bridage à partir de 2 s
        script = (f"import time\ntime.sleep(1.2)\nfor i in range(1,9):\n time.sleep(0.5)\n"
                  f" t=min(96000,60000+i*20000); open('{hw}/hwmon3/temp1_input','w').write(str(t)); open('{hw}/hwmon3/temp2_input','w').write(str(t))\n"
                  f" f=1000 if i<5 else 5200; open('{hw}/hwmon5/fan1_input','w').write(str(f)); open('{hw}/hwmon5/fan2_input','w').write(str(f-500))\n"
                  f" open('{s}/sys/devices/system/cpu/cpu0/thermal_throttle/package_throttle_count','w').write(str(5 if i<4 else 9))\n")
        histo = Path(tempfile.mkdtemp())
        ecrivain = subprocess.Popen(["python3", "-c", script])
        try:
            r = self.lancer(s, "--charge", "7", histo=histo)
        finally:
            ecrivain.wait(10)
        self.assertEqual(r.returncode, 0, r.stderr)
        m = json.loads(next(histo.glob("*.json")).read_text())
        chrono = m["chronologie"]
        self.assertEqual([l["s"] for l in chrono], list(range(len(chrono))))      # une ligne par seconde
        self.assertGreaterEqual(len(chrono), 5)
        self.assertEqual(chrono[0]["max"], 60.0)
        self.assertEqual(set(chrono[-1]["ventilos"]), {"cpu_fan", "gpu_fan"})
        self.assertEqual(chrono[-1]["ventilos"]["cpu_fan"], 5200)
        self.assertEqual(chrono[-1]["bride_p"], 4)
        # 90 °C atteint avec les ventilateurs encore lents, qui n'arrivent à plein régime qu'après
        rea = re.search(r"réaction : 90 °C à (\d+) s \(cpu_fan 1000, gpu_fan 500 tr/min\).*pic 96.0 °C.*"
                        r"premier bridage à (\d+) s.*ventilateurs à 90 % de leur maximum : cpu_fan à (\d+) s, gpu_fan à (\d+) s", r.stdout)
        self.assertIsNotNone(rea, r.stdout)
        chaud, bride, ventilo, _ = map(int, rea.groups())
        self.assertGreaterEqual(chaud, 1)
        self.assertGreater(ventilo, chaud)
        # le rapport de diagnostic lit la chronologie du dernier essai
        c = self.lancer(s, "--chronologie", histo=histo).stdout
        self.assertIn("cpu_fan   gpu_fan  bridages", c)
        self.assertRegex(c, r"\n  0 +60.0 +60.0 ")
        self.assertIn(f"réaction : 90 °C à {chaud} s", c)
        self.assertIn("    réaction : ", self.lancer(s, "--historique", histo=histo).stdout)

    def test_chronologie_sans_essai(self):
        self.assertIn("aucun essai normalisé", self.lancer(self.faux_sys(), "--chronologie").stdout)

    def test_historique_vide(self):
        self.assertIn("aucun essai normalisé", self.lancer(self.faux_sys(), "--historique").stdout)

    def test_sys_vide_ne_plante_pas(self):
        r = self.lancer(Path(tempfile.mkdtemp()), "0")
        self.assertEqual(r.returncode, 0)
        self.assertIn("température : paquet ?", r.stdout)


if __name__ == "__main__":
    unittest.main()
