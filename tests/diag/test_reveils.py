"""/usr/libexec/smoky/reveils : réglages d'économie et réveils par processus, lus dans un faux /proc et /sys.
    python3 -m unittest discover -s tests/diag
"""
import importlib.machinery, importlib.util, os, subprocess, sys, tempfile, types, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Dans l'image, verifier-image.sh donne SMOKY_DIAG_SCRIPT=/usr/libexec/smoky/diag : reveils est à côté.
SCRIPT = Path(os.environ.get("SMOKY_DIAG_SCRIPT", str(ROOT / "system/usr/libexec/smoky/diag"))).with_name("reveils")


def charger():
    loader = importlib.machinery.SourceFileLoader("reveils", str(SCRIPT))
    spec = importlib.util.spec_from_loader("reveils", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


def put(base: Path, rel: str, txt: str):
    p = base / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(txt)


INTERRUPTS = """           CPU0       CPU1
  0:         10          0  IR-IO-APIC    2-edge      timer
142:        100        200  IR-PCI-MSI-0000:00:14.3    0-edge      iwlwifi
LOC:       1000       3000   Local timer interrupts
NMI:          1          1   Non-maskable interrupts
"""


class Reveils(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="reveils"))
        self.proc, self.sys = self.base / "proc", self.base / "sys"
        put(self.proc, "stat", "cpu  1 2 3\nctxt 5000\nbtime 1\n")
        put(self.proc, "interrupts", INTERRUPTS)
        put(self.proc, "sys/kernel/nmi_watchdog", "0\n")
        put(self.proc, "sys/vm/dirty_writeback_centisecs", "1500\n")
        self.tache("100", "100", "smokyd", 10, 2)
        self.tache("100", "101", "smokyd", 5, 0)            # second fil du même processus
        self.tache("200", "200", "plasmashell", 40, 1)
        cpu = "devices/system/cpu"
        put(self.sys, f"{cpu}/cpu0/cpufreq/scaling_driver", "intel_pstate\n")
        put(self.sys, f"{cpu}/cpu0/cpufreq/scaling_governor", "powersave\n")
        put(self.sys, f"{cpu}/cpu0/cpufreq/energy_performance_preference", "power\n")
        put(self.sys, f"{cpu}/intel_pstate/status", "active\n")
        put(self.sys, f"{cpu}/intel_pstate/no_turbo", "0\n")
        put(self.sys, "module/pcie_aspm/parameters/policy", "default performance [powersupersave] powersave\n")
        for nom, ctl, st in (("0000:00:02.0", "auto", "active"), ("0000:01:00.0", "auto", "suspended"),
                             ("0000:00:14.3", "on", "active")):
            put(self.sys, f"bus/pci/devices/{nom}/power/control", ctl)
            put(self.sys, f"bus/pci/devices/{nom}/power/runtime_status", st)
            put(self.sys, f"bus/pci/devices/{nom}/class", "0x028000")
            put(self.sys, f"bus/pci/devices/{nom}/vendor", "0x8086")
        put(self.sys, "bus/usb/devices/1-1/power/control", "auto")
        put(self.sys, "bus/usb/devices/1-2/power/control", "on")
        put(self.sys, "module/usbcore/parameters/autosuspend", "2\n")
        put(self.sys, "module/snd_hda_intel/parameters/power_save", "1\n")
        os.environ["SMOKY_PROC"], os.environ["SMOKY_SYS"] = str(self.proc), str(self.sys)
        os.environ["XDG_CONFIG_HOME"] = str(self.base / "vide")
        self.m = charger()

    def tearDown(self):
        os.environ.pop("SMOKY_PROC", None)
        os.environ.pop("SMOKY_SYS", None)
        os.environ.pop("XDG_CONFIG_HOME", None)

    def tache(self, pid, tid, nom, vol, nonvol):
        put(self.proc, f"{pid}/task/{tid}/status",
            f"Name:\t{nom}\nState:\tS (sleeping)\nvoluntary_ctxt_switches:\t{vol}\nnonvoluntary_ctxt_switches:\t{nonvol}\n")

    def test_reglages(self):
        txt = "\n".join(self.m.reglages())
        self.assertIn("pilote intel_pstate (active) · gouverneur powersave · EPP power · turbo actif", txt)
        self.assertIn("PCIe ASPM : powersupersave", txt)
        self.assertIn("PCI : 2/3 appareils en gestion automatique, 1 endormis", txt)
        self.assertIn("jamais mis en veille : 0000:00:14.3", txt)
        self.assertIn("USB : mise en veille après 2 s, 1/2 appareils en gestion automatique", txt)
        self.assertIn("audio (HDA) : veille après 1 s", txt)
        self.assertIn("écriture différée : 1500 cs", txt)
        self.assertIn("KDE (PowerDevil) change aussi le profil d'énergie : non", txt)

    def test_powerdevil_qui_impose_un_profil(self):
        conf = self.base / "config"
        put(conf, "powermanagementprofilesrc",
            "[AC][Performance]\nPowerProfile=performance\n\n[Battery][Performance]\nPowerProfile=power-saver\n"
            "[Battery][Display]\nPowerProfile=autre\n")
        os.environ["XDG_CONFIG_HOME"] = str(conf)
        try:
            self.assertEqual(self.m.powerdevil(), "secteur → performance, batterie → power-saver")
        finally:
            os.environ.pop("XDG_CONFIG_HOME")

    def test_compteurs(self):
        self.assertEqual(self.m.taches(), {"100": ("smokyd", 17), "200": ("plasmashell", 41)})
        irq = self.m.interruptions()
        self.assertEqual(irq["142 iwlwifi"], 300)
        self.assertEqual(irq["LOC (Local timer interrupts)"], 4000)
        self.assertEqual(self.m.ctxt(), 5000)

    def test_mesure_par_processus(self):
        def pendant(_):                                      # ce qui se passe pendant la mesure
            self.tache("100", "100", "smokyd", 20, 2)          # +10 réveils
            self.tache("200", "200", "plasmashell", 41, 1)     # +1
            put(self.proc, "stat", "ctxt 5300\n")
            put(self.proc, "interrupts", INTERRUPTS.replace("1000       3000", "1100       3100"))
        mono = iter([0.0, 2.0])
        self.m.time = types.SimpleNamespace(sleep=pendant, monotonic=lambda: next(mono))   # sans toucher au vrai module
        txt = "\n".join(self.m.mesure(2))
        self.assertIn("sur 2 s : 150 changements de contexte/s, 100 interruptions/s", txt)
        lignes = txt.splitlines()
        i = lignes.index("-- processus qui réveillent le plus le processeur (réveils/s) --")
        self.assertEqual(lignes[i + 1].split(), ["5.0", "smokyd"])
        self.assertEqual(lignes[i + 2].split(), ["0.5", "plasmashell"])
        self.assertIn("100.0  LOC (Local timer interrupts)", txt)

    def test_script_lecture_seule_sans_droits(self):
        env = dict(os.environ, SMOKY_PROC=str(self.proc), SMOKY_SYS=str(self.sys))
        avant = {p: p.read_text() for p in self.base.rglob("*") if p.is_file()}
        r = subprocess.run([sys.executable, str(SCRIPT), "1"], env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-- réglages d'économie d'énergie --", r.stdout)
        self.assertIn("sur 1 s", r.stdout)
        self.assertEqual(avant, {p: p.read_text() for p in self.base.rglob("*") if p.is_file()}, "rien ne doit changer")
        self.assertEqual(subprocess.run([sys.executable, str(SCRIPT), "abc"], env=env, capture_output=True).returncode, 2)
        self.assertTrue(os.access(SCRIPT, os.X_OK))

    def test_appele_par_le_diag(self):
        diag = SCRIPT.with_name("diag").read_text()
        self.assertIn("cmd 15 /usr/libexec/smoky/reveils 5", diag)
        build = ROOT / "build/build.sh"          # absent dans l'image : le script y est déjà exécutable (test au-dessus)
        if build.is_file():
            self.assertIn("/usr/libexec/smoky/reveils", build.read_text())


if __name__ == "__main__":
    unittest.main()
