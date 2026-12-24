"""smokyd.service : ce que l'unité ferme, et la preuve que rien d'utile n'est fermé.

Le vrai binaire smokyd est lancé par un vrai systemd (PID 1, espaces de noms isolés), avec l'unité du dépôt SANS
modification, sur un faux /sys posé à la place du vrai. Les outils que ce PC n'a pas (nvidia-smi, bootc, ostree…) sont
remplacés par des faux qui font les mêmes appels au noyau et notent s'ils ont été refusés.

    cd smokyd && cargo build --release && cd .. && sudo python3 -m unittest discover -s tests/securite -p test_smokyd_confine.py

Sans root, sans systemd ou sans smokyd compilé, la partie « banc » est sautée ; la lecture de l'unité reste.
Non couvert ici : le vrai pilote NVIDIA, SELinux et le micrologiciel ASUS, à voir sur le Z13. ProtectKernelTunables et
ProtectClock n'ont pas leur effet habituel sur ce faux /sys et sans horloge RTC : la lecture de l'unité les interdit.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

DEPOT = Path(__file__).resolve().parents[2]
UNITES = DEPOT / "system/usr/lib/systemd/system"
UTILISATEUR = DEPOT / "system/usr/lib/systemd/user"
UNITE = UNITES / "smokyd.service"
SMOKYD = next((p for p in (Path(os.environ.get("SMOKYD_BIN", "/nulle-part")), DEPOT / "smokyd/target/release/smokyd",
                           DEPOT / "smokyd/target/debug/smokyd") if p.is_file()), None)
MANQUE = ("il faut root" if os.geteuid() else "smokyd pas compilé" if SMOKYD is None else
          "systemd absent" if not Path("/usr/lib/systemd/systemd").exists() else
          "outil absent" if not all(map(shutil.which, ("unshare", "nsenter", "dbus-daemon", "busctl"))) else "")


def directives(unite: Path) -> dict:
    d = {}
    for l in unite.read_text().splitlines():
        if "=" in l and not l.startswith("#"):
            k, v = l.split("=", 1)
            d.setdefault(k, []).append(v)
    return d


class Unite(unittest.TestCase):
    def setUp(self):
        self.d = directives(UNITE)

    def test_jamais_les_options_qui_cassent_le_materiel(self):
        # chacune coupe /sys, /dev/nvidia*, ou « sante » (voir les commentaires de l'unité)
        for k in ("ProtectKernelTunables", "PrivateDevices", "ProtectClock", "DevicePolicy", "DeviceAllow", "ProtectSystem",
                  "RestrictNamespaces", "RestrictSUIDSGID", "MemoryDenyWriteExecute", "PrivateNetwork", "User", "DynamicUser"):
            self.assertNotIn(k, self.d, k)
        retirees = " ".join(self.d["CapabilityBoundingSet"])
        for cap in ("CAP_SYS_ADMIN", "CAP_SYS_NICE", "CAP_SYS_PTRACE", "CAP_MKNOD", "CAP_DAC_OVERRIDE", "CAP_CHOWN"):
            self.assertNotIn(cap, retirees)
        self.assertTrue(all(v.startswith("~") for v in self.d["CapabilityBoundingSet"]))      # liste de retraits
        self.assertNotIn("@mount", self.d["SystemCallFilter"][0])
        self.assertEqual(self.d["SystemCallErrorNumber"], ["EPERM"])     # un appel refusé échoue, il ne tue pas smokyd

    def test_unites_critiques_laissees_entieres(self):
        # Mise à jour, retour arrière, menu de démarrage, carte graphique : une option de trop bloquerait une mise à
        # jour ou un démarrage, pour un gain nul (aucune entrée extérieure, quelques secondes par démarrage).
        for u in ("smoky-maj", "smoky-maj-auto", "smoky-sante", "smoky-grub", "smoky-boot", "smoky-applis"):
            for k in directives(UNITES / f"{u}.service"):
                self.assertNotRegex(k, r"^(Protect|Private|Restrict|SystemCall|Capability|NoNew|ReadOnly|Inaccessible)", u)

    def test_unites_de_la_session(self):
        # Seulement celles qui n'ouvrent aucune fenêtre : une appli lancée par smoky-notify ou la recherche hériterait des
        # restrictions (sudo, montage AppImage, réseau).
        reseau = {"smoky-planner-actualiser": "AF_UNIX AF_INET AF_INET6 AF_NETLINK",
                  "smoky-campus-echeances": "AF_UNIX AF_INET AF_INET6 AF_NETLINK", "smoky-sauvegarde": "AF_UNIX",
                  "smoky-nas-sync": "AF_UNIX AF_INET AF_INET6 AF_NETLINK"}
        for u in sorted(UTILISATEUR.glob("smoky-*.service")):
            with self.subTest(unite=u.name):
                d = directives(u)
                self.assertEqual(d.get("RestrictAddressFamilies", [None])[-1], reseau.get(u.stem))
                self.assertEqual("NoNewPrivileges" in d, u.stem in reseau)
                # un espace de montage dans le gestionnaire utilisateur demande un espace utilisateur : jamais prouvé ici
                self.assertFalse([k for k in d if re.match("Protect|Private|ReadOnly|Inaccessible", k)])

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze absent")
    def test_verify_et_note(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            f = t / "smokyd.service"
            f.write_text(UNITE.read_text().replace("/usr/bin/smokyd", "/bin/true"))
            r = subprocess.run(["systemd-analyze", "verify", "--man=no", str(f)], capture_output=True, text=True)
            self.assertEqual([l for l in (r.stdout + r.stderr).splitlines() if "smokyd.service" in l], [])
            # « tr » : la note va de 0 (fermé) à 10 (ouvert) ; elle était de 8,5 avant la v1.18
            r = subprocess.run(["systemd-analyze", "security", "--offline=true", "--no-pager", "--threshold=60", str(f)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout[-300:] + r.stderr)


OUTIL = '''#!/usr/bin/python3
# faux « {nom} » : fait les appels au noyau du vrai, note ce qui est refusé
import ctypes, errno, json, os, socket, subprocess, sys
NOM, args = "{nom}", sys.argv[1:]
def essai(f):
    try:
        f(); return "ok"
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))
def cmd(*c):
    return subprocess.run(c, capture_output=True, text=True).returncode == 0
statut = dict(l.split(":\\t", 1) for l in open("/proc/self/status").read().splitlines() if ":\\t" in l)
note = {{"nom": NOM, "args": args, "CapEff": statut["CapEff"], "NoNewPrivs": statut["NoNewPrivs"], "PATH": os.environ.get("PATH")}}
sortie = ""
if NOM == "nvidia-smi":
    note["/dev/nvidiactl"] = essai(lambda: os.close(os.open("/dev/nvidiactl", os.O_RDWR)))
    note["mknod"] = essai(lambda: (os.mknod("/dev/shm/banc-nvidia", 0o20600, os.makedev(195, 254)), os.unlink("/dev/shm/banc-nvidia")))
    note["AF_INET"] = essai(lambda: socket.socket(socket.AF_INET).close())
    note["efivars"] = essai(lambda: open("/sys/firmware/efi/efivars/Boot0000", "w").close())
    note["cgroup"] = essai(lambda: os.mkdir("/sys/fs/cgroup/intrus"))
    libc = ctypes.CDLL(None, use_errno=True)
    note["reboot"] = errno.errorcode.get(ctypes.get_errno(), "ok") if libc.reboot(0) else "ok"   # commande invalide : EINVAL si permis
    sortie = "35.00, 40.00, 35.00" if "-pl" not in args else "Changing power management limit is not supported"
elif NOM == "powerprofilesctl":
    note["dbus"] = cmd("busctl", "call", "org.freedesktop.DBus", "/", "org.freedesktop.DBus", "GetId")
elif NOM == "bootc":
    note["ns_pid1"] = essai(lambda: os.readlink("/proc/1/ns/mnt"))
    note["unshare"] = cmd("unshare", "-m", "true")
    e = lambda d, s: {{"image": {{"imageDigest": d}}, "ostree": {{"checksum": s, "deploySerial": 0}}}}
    sortie = json.dumps({{"status": {{"booted": e("sha256:bon", "aaa"), "rollback": e("sha256:rate", "bbb")}}}})
elif NOM == "ostree":
    if args == ["admin", "status"]:
        sortie = "* default aaa.0\\n    Version: 1\\n  default bbb.0 (rollback)"
    else:
        note["remontage"] = cmd("unshare", "-m", "sh", "-c", "mount -o remount,rw /boot && touch /boot/essai && rm /boot/essai")
elif NOM == "grub2-editenv":
    if args[1] != "list":
        note["ecriture /boot"] = essai(lambda: open(args[0], "a").close())
with open("/var/lib/smoky/banc.jsonl", "a") as f:
    f.write(json.dumps(note) + "\\n")
print(sortie)
'''


@unittest.skipIf(MANQUE, MANQUE)
class Banc(unittest.TestCase):
    """Un seul démarrage du banc pour toute la classe (≈ 10 s)."""

    @classmethod
    def setUpClass(cls):
        cls.t = Path(tempfile.mkdtemp(prefix="banc-smokyd-"))
        cls.addClassCleanup(shutil.rmtree, cls.t, True)
        s = cls.t / "sys"

        def pose(rel, val):
            p = s / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"{val}\n")
        asus = "devices/platform/asus-nb-wmi"
        for rel, val in {
            "class/power_supply/AC0/type": "Mains", "class/power_supply/AC0/online": "1",
            "class/power_supply/BAT0/type": "Battery", "class/power_supply/BAT0/status": "Not charging",
            "class/power_supply/BAT0/capacity": "60", "class/power_supply/BAT0/charge_control_end_threshold": "100",
            f"{asus}/egpu_connected": "0", f"{asus}/egpu_enable": "0", f"{asus}/dgpu_disable": "0", f"{asus}/gpu_mux_mode": "1",
            "class/powercap/intel-rapl:0/constraint_0_power_limit_uw": "60000000",
            "class/powercap/intel-rapl:0/energy_uj": "1000", "class/powercap/intel-rapl:0/max_energy_range_uj": "9999999",
            "class/leds/asus::kbd_backlight/brightness": "0", "class/leds/asus::kbd_backlight/max_brightness": "3",
            "class/hwmon/hwmon5/name": "asus_custom_fan_curve",
            "class/hwmon/hwmon5/pwm1_enable": "2", "class/hwmon/hwmon5/pwm2_enable": "2",
            "class/thermal/thermal_zone0/type": "x86_pkg_temp", "class/thermal/thermal_zone0/temp": "50000",
            "bus/pci/devices/0000:01:00.0/vendor": "0x10de", "bus/pci/devices/0000:01:00.0/device": "0x25a0",
            "bus/pci/devices/0000:01:00.0/power/runtime_status": "active",
            "firmware/efi/efivars/Boot0000": "x", "fs/cgroup/.garder": "", "bus/pci/drivers/nvidia/x": "",
        }.items():
            pose(rel, val)
        (s / "bus/pci/devices/0000:01:00.0/driver").symlink_to("../../drivers/nvidia")
        for n in "12":
            for i in range(1, 9):
                pose(f"class/hwmon/hwmon5/pwm{n}_auto_point{i}_temp", 0)
                pose(f"class/hwmon/hwmon5/pwm{n}_auto_point{i}_pwm", 0)
        b = cls.t / "faux-usr/bin"
        b.mkdir(parents=True)
        for nom in ("nvidia-smi", "powerprofilesctl", "bootc", "ostree", "grub2-editenv"):
            (b / nom).write_text(OUTIL.format(nom=nom))
            (b / nom).chmod(0o755)
        e = cls.t / "faux-etc/smoky"
        e.mkdir(parents=True)
        (e / "helper.conf").write_text("profile=auto\ngpu=\ncharge=60\nfans=auto\nclavier=2\n")
        groupes = Path("/etc/group").read_text()
        (cls.t / "faux-etc/group").write_text(groupes + ("" if "\nwheel:" in groupes else "wheel:x:977:\n"))
        racine = next((l.split()[1] for l in Path("/proc/mounts").read_text().splitlines() if l.split()[2] == "cgroup2"), None)
        if racine is None:
            raise unittest.SkipTest("pas de cgroup v2 ici")
        cls.cg = Path(racine) / f"banc-smokyd-{os.getpid()}"
        cls.cg.mkdir()
        cls.addClassCleanup(cls.vider_cgroup)
        cls.journal = open(cls.t / "pid1.log", "w")
        cls.addClassCleanup(cls.journal.close)
        cls.banc = subprocess.Popen([str(DEPOT / "tests/securite/banc_systemd.sh"), str(cls.t), str(DEPOT), str(SMOKYD)],
                                    stdin=subprocess.DEVNULL, stdout=cls.journal, stderr=subprocess.STDOUT,
                                    env=dict(os.environ, SMOKY_BANC_CGROUP=str(cls.cg)))
        cls.addClassCleanup(lambda: (cls.banc.kill(), cls.banc.wait()))
        cls.pid1 = None
        if not cls.jusqu_a(lambda: cls.dans("busctl", "call", "org.freedesktop.DBus", "/", "org.freedesktop.DBus", "GetId")[0] == 0, 30):
            raise unittest.SkipTest("systemd ne démarre pas ici : " + (cls.t / "pid1.log").read_text()[-400:])
        cls.dans("mkdir", "-p", "/var/lib/smoky")
        # carte NVIDIA sans pilote : l'ouverture répond ENXIO si /dev est permis, EPERM s'il est fermé à smokyd
        if not os.path.exists("/dev/nvidiactl"):
            os.mknod("/dev/nvidiactl", 0o20666, os.makedev(195, 255))
            cls.addClassCleanup(os.unlink, "/dev/nvidiactl")
        cls.demarrage = cls.dans("systemctl", "start", "smokyd.service")

    @classmethod
    def vider_cgroup(cls):
        cls.jusqu_a(lambda: "populated 0" in (cls.cg / "cgroup.events").read_text(), 5)
        for d, _, _ in os.walk(cls.cg, topdown=False):
            os.rmdir(d)

    @staticmethod
    def jusqu_a(f, secondes=15):
        fin = time.monotonic() + secondes
        while time.monotonic() < fin:
            if f():
                return True
            time.sleep(0.2)
        return False

    @classmethod
    def dans(cls, *cmd):
        if cls.pid1 is None:
            enfants = Path(f"/proc/{cls.banc.pid}/task/{cls.banc.pid}/children").read_text().split()
            if not enfants or Path(f"/proc/{enfants[0]}/comm").read_text().strip() != "systemd":
                return 1, ""
            cls.pid1 = enfants[0]
        r = subprocess.run(["nsenter", "-t", cls.pid1, "-m", "-p", "-C", "-i", "-u", "env", "-i", "PATH=/usr/bin:/usr/sbin",
                            "LC_ALL=C.UTF-8", *cmd], capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout + r.stderr

    def commande(self, texte):
        """Même échange que SMOKY Helper, par le vrai socket."""
        code = ("import socket,sys;s=socket.socket(socket.AF_UNIX);s.settimeout(20);s.connect('/run/smoky/control.sock');"
                "s.sendall((sys.argv[1]+'\\n').encode());print(s.makefile().readline().strip())")
        return self.dans("python3", "-c", code, texte)[1].strip()

    def lu(self, rel):
        return (self.t / "sys" / rel).read_text().strip()

    def outils(self, nom):
        f = self.t / "haut/var/lib/smoky/banc.jsonl"
        return [n for n in map(json.loads, f.read_text().splitlines()) if n["nom"] == nom] if f.exists() else []

    def test_1_materiel_regle_au_demarrage(self):
        self.assertEqual(self.demarrage[0], 0, self.demarrage[1])
        self.assertTrue(self.jusqu_a(lambda: self.lu("class/powercap/intel-rapl:0/constraint_0_power_limit_uw") == "35000000"),
                        self.dans("journalctl", "-u", "smokyd", "--no-pager")[1][-1500:])
        self.assertEqual(self.lu("class/power_supply/BAT0/charge_control_end_threshold"), "60")
        self.assertEqual(self.lu("class/leds/asus::kbd_backlight/brightness"), "2")
        self.assertEqual((self.lu("class/hwmon/hwmon5/pwm1_enable"), self.lu("class/hwmon/hwmon5/pwm2_enable")), ("1", "1"))
        self.assertEqual(self.lu("class/hwmon/hwmon5/pwm1_auto_point8_temp"), "90")
        etat = json.loads(self.dans("cat", "/run/smoky/state.json")[1])
        self.assertEqual((etat["mode"], etat["cpu_pl1_w"] in (35, 60)), ("SECTEUR", True))
        p = self.outils("powerprofilesctl")[0]
        self.assertEqual((p["args"], p["dbus"]), (["set", "balanced"], True))        # D-Bus joignable

    def test_2_commandes_de_helper(self):
        self.assertEqual(self.commande("charge 80"), "ok charge 80")
        self.assertEqual(self.commande("ventilos perf"), "ok ventilos perf")
        self.assertEqual(self.commande("clavier 1"), "ok clavier 1")
        self.assertEqual(self.commande("gpu eco"), "ok gpu eco au prochain redémarrage")
        self.assertEqual(self.lu("class/power_supply/BAT0/charge_control_end_threshold"), "80")
        self.assertEqual(self.lu("class/leds/asus::kbd_backlight/brightness"), "1")
        conf = self.dans("cat", "/etc/smoky/helper.conf")[1]                         # choix enregistrés dans /etc
        for l in ("charge=80", "fans=perf", "clavier=1", "gpu=eco"):
            self.assertIn(l, conf)

    def test_3_nvidia_smi_garde_ce_que_le_pilote_exige(self):
        self.assertEqual(self.commande("profil beast"), "ok profil beast")
        self.assertTrue(self.jusqu_a(lambda: any("-pl" in n["args"] for n in self.outils("nvidia-smi"))), "nvidia-smi jamais lancé")
        n = self.outils("nvidia-smi")[0]
        caps = int(n["CapEff"], 16)
        for nom, bit in (("CAP_SYS_ADMIN", 21), ("CAP_SYS_NICE", 23), ("CAP_MKNOD", 27), ("CAP_SYS_PTRACE", 19)):
            self.assertTrue(caps >> bit & 1, nom)
        self.assertEqual((n["/dev/nvidiactl"], n["mknod"]), ("ENXIO", "ok"))          # /dev/nvidia* reste ouvert
        # et ce qui est fermé l'est vraiment, pour smokyd comme pour les programmes qu'il lance
        for nom, bit in (("CAP_NET_ADMIN", 12), ("CAP_SYS_MODULE", 16), ("CAP_SYS_BOOT", 22), ("CAP_SYS_TIME", 25), ("CAP_BPF", 39)):
            self.assertFalse(caps >> bit & 1, nom)
        self.assertEqual((n["AF_INET"], n["efivars"], n["cgroup"], n["reboot"]), ("EAFNOSUPPORT", "EROFS", "EROFS", "EPERM"))
        self.assertEqual((n["NoNewPrivs"], n["PATH"]), ("1", "/usr/bin:/usr/sbin"))

    def test_4_retour_arriere_depuis_helper(self):
        """« sante garder » lancé par smokyd : /boot rouvert, compteur GRUB effacé, version ratée retirée."""
        self.dans("sh", "-c", 'echo \'{"retour": {"rate": "sha256:rate"}}\' > /var/lib/smoky/sante.json')
        self.assertTrue(self.commande("sante garder").startswith("ok sante : ok"), self.outils("ostree"))
        self.assertEqual(self.outils("grub2-editenv")[-1]["ecriture /boot"], "ok")
        self.assertEqual([(n["args"], n["remontage"]) for n in self.outils("ostree") if "undeploy" in n["args"]],
                         [(["admin", "undeploy", "1"], True)])
        b = self.outils("bootc")[-1]
        self.assertEqual((b["ns_pid1"], b["unshare"]), ("ok", True))
        self.assertNotEqual(self.dans("test", "-w", "/boot")[0], 0)                   # refermé ensuite

    def test_5_mise_a_jour_lancee_depuis_helper(self):
        self.assertEqual(self.commande("maj"), "ok recherche de mise à jour lancée")
        self.assertTrue(self.jusqu_a(lambda: any(n["args"][:1] == ["upgrade"] for n in self.outils("bootc"))))
        n = next(n for n in self.outils("bootc") if n["args"][:1] == ["upgrade"])
        self.assertEqual(n["NoNewPrivs"], "0")                # smoky-maj tourne hors du confinement de smokyd
        self.assertTrue(int(n["CapEff"], 16) >> 12 & 1)

    def test_6_smokyd_toujours_vivant(self):
        self.assertEqual(self.dans("systemctl", "is-active", "smokyd.service")[1].strip(), "active")
        self.assertEqual(self.dans("systemctl", "show", "-P", "NRestarts", "smokyd.service")[1].strip(), "0")
        journal = self.dans("journalctl", "-u", "smokyd", "--no-pager", "-o", "cat")[1]
        self.assertNotRegex(journal, r"(?i)impossible|permission|operation not permitted|panicked")
        self.assertEqual(re.findall(r"^660 root:wheel$", self.dans("stat", "-c", "%a %U:%G", "/run/smoky/control.sock")[1], re.M),
                         ["660 root:wheel"])


if __name__ == "__main__":
    unittest.main()
