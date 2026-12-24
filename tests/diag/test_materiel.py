"""v1.25 : rapport : BIOS, certificats Microsoft, usure de la batterie, limites de puissance MSR et MMIO, qui les pose, contrôle du
disque. Faux /sys, rien de privé.
    python3 -m unittest discover -s tests/diag
"""
import json, shutil, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_diag import une_rubrique


class Materiel(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        (self.d / "bin").mkdir()
        for nom, corps in (("top", ""), ("journalctl", ""), ("upower", ""), ("lsblk", ""),
                           ("systemctl", 'case "$1 $*" in *Timestamp*thermald*) echo "Thu 2026-12-24 08:00:00 CET";; '
                                         'is-enabled*thermald) echo enabled;; is-active*thermald) echo active;; '
                                         'is-active*) echo inactive; exit 3;; *) exit 1;; esac'),
                           ("kreadconfig6", 'case "$*" in *LowLevel) echo 10;; *CriticalLevel) echo 5;; *CriticalAction) echo 8;; esac')):
            (self.d / "bin" / nom).write_text(f"#!/bin/sh\n{corps}\n"); (self.d / "bin" / nom).chmod(0o755)

    def poser(self, base, **valeurs):
        p = self.d / base
        p.mkdir(parents=True, exist_ok=True)
        for f, v in valeurs.items():
            (p / f).write_text(f"{v}\n")

    def test_bios(self):
        self.poser("dmi", bios_version="GZ301ZE.311", bios_date="05/02/2024", product_name="ROG Flow Z13 GZ301ZE", product_serial="N0SERIE")
        out, err = une_rubrique(self.d, "Système", SMOKY_DMI=str(self.d / "dmi"))
        self.assertIn("BIOS : GZ301ZE.311 du 05/02/2024", out)
        self.assertNotIn("N0SERIE", out)

    def test_certificats(self):
        self.poser("efi", **{"db-d719b2cb-3d3a-4596-a3bc-dad00e67656f": "\x00\x01Microsoft Corporation UEFI CA 2011\x02Microsoft Windows Production PCA 2011"})
        out, _ = une_rubrique(self.d, "Sécurité", SMOKY_EFIVARS=str(self.d / "efi"))
        self.assertIn("Microsoft Corporation UEFI CA 2011 : présent", out)
        self.assertIn("  Microsoft UEFI CA 2023 : absent", out)
        self.assertIn("(illisible)", une_rubrique(self.d, "Sécurité", SMOKY_EFIVARS=str(self.d / "rien"))[0])

    def test_puissance_et_usure(self):
        self.poser("pc/intel-rapl:0", name="package-0", enabled=1, constraint_0_name="long_term", constraint_0_power_limit_uw=60000000,
                   constraint_0_time_window_us=27983872, constraint_0_max_power_uw=45000000, constraint_1_name="short_term",
                   constraint_1_power_limit_uw=115000000, constraint_1_time_window_us=2440, constraint_1_max_power_uw=0)
        self.poser("pc/intel-rapl-mmio:0", name="package-0", enabled=1, constraint_0_name="long_term",
                   constraint_0_power_limit_uw=35000000, constraint_0_time_window_us=55967744)
        self.poser("alim/BAT0", energy_full=48000000, energy_full_design=56000000, cycle_count=212)
        out, err = une_rubrique(self.d, "Énergie", SMOKY_POWERCAP=str(self.d / "pc"), SMOKY_ALIM=str(self.d / "alim"))
        for l in ("intel-rapl:0 (package-0) long_term : 60 W sur 28 s, au plus 45 W", "intel-rapl:0 (package-0) short_term : 115 W sur 0.002 s\n",
                  "intel-rapl-mmio:0 (package-0) long_term : 35 W sur 56 s", "usure de la batterie : 48.0 Wh sur 56.0 neuve, soit 86 % · 212 cycles",
                  "thermald : enabled / active · lancé Thu 2026-12-24", "intel_lpmd : absent / inactive", "tuned-ppd : absent",
                  "basse à 10 %, critique à 5 % : action 8"):
            self.assertIn(l, out)
        self.assertEqual(err, "")
        self.assertIn("(aucune limite lisible)", une_rubrique(self.d, "Énergie", SMOKY_POWERCAP=str(self.d / "x"), SMOKY_ALIM=str(self.d / "x"))[0])

    def test_profil_et_liaisons(self):
        # v1.28 : gouverneur et bornes posés par tuned, repos des liaisons PCIe (jamais celle d'une carte NVIDIA), Wi-Fi, écran
        cpu = "sys/devices/system/cpu"
        self.poser(f"{cpu}/cpu0/cpufreq", scaling_governor="performance")
        self.poser(f"{cpu}/intel_pstate", min_perf_pct=100, max_perf_pct=100, no_turbo=0)
        for a, v, l1 in (("0000:01:00.0", "0x10de", 0), ("0000:02:00.0", "0x144d", 1)):
            self.poser(f"pci/{a}", vendor=v, **{"class": "0x010802"}); self.poser(f"pci/{a}/link", l1_aspm=l1, l1_2_aspm=0)
        (self.d / "net/wlp1s0/phy80211").mkdir(parents=True)
        for nom, corps in (("iw", "echo 'Power save: on'"), ("kscreen-doctor", "printf '\\tScale: 1.25\\n\\t\\033[01;33mVrr: \\033[0;0mincapable\\n'")):
            (self.d / "bin" / nom).write_text(f"#!/bin/sh\n{corps}\n"); (self.d / "bin" / nom).chmod(0o755)
        out, err = une_rubrique(self.d, "Énergie", SMOKY_SYS=str(self.d / "sys"), SMOKY_PCI=str(self.d / "pci"), SMOKY_NET=str(self.d / "net"),
                                SMOKY_TUNED=str(self.d / "rien"))
        self.assertIn("gouverneur performance, entre 100 et 100 % de sa fréquence maximale, turbo permis · tuned", out)
        self.assertIn("0000:02:00.0 classe 0x010802 : L1 1 · L1.2 0\n", out)
        self.assertNotIn("0000:01:00.0", out)
        self.assertIn("Wi-Fi, économie d'énergie : on", out)
        self.assertEqual(err, "")
        self.assertIn("fréquence variable (VRR) : incapable\n", une_rubrique(self.d, "Écran")[0])

    def test_qui_tient_la_carte_nvidia(self):
        # v1.28 : RTX éveillée 97 % du temps (24 déc.) : prise vidéo câblée dessus, son audio, ou un programme ? Jamais nvidia-smi ici
        self.poser("pci/0000:01:00.0", vendor="0x10de", power_state="D0", **{"class": "0x030000"})
        self.poser("pci/0000:01:00.0/power", runtime_status="resuming", control="auto", runtime_active_time=870000, runtime_suspended_time=61000)
        self.poser("pci/0000:01:00.1", **{"class": "0x040300"}); self.poser("pci/0000:01:00.1/power", runtime_status="active", control="on")
        for carte, v, prise, etat in (("card0", "0x10de", "DP-1", "connected"), ("card1", "0x8086", "eDP-1", "connected")):
            self.poser(f"drm/{carte}/device", vendor=v); self.poser(f"drm/{carte}-{prise}", status=etat, enabled="enabled")
        self.poser("drm/renderD128/device", vendor="0x10de")
        self.poser("typec/port0", orientation="normal"); self.poser("typec/port1"); self.poser("typec/port0-partner/port0-partner.0", svid="ff01")
        for pid, nom, liens in ((10, "kwin_wayland", ["/dev/dri/card0", "/dev/nvidia0", "/dev/nvidia0"]), (11, "firefox", ["/dev/dri/card1", "/tmp/a"])):
            self.poser(f"proc/{pid}", comm=nom); (self.d / f"proc/{pid}/fd").mkdir()
            for i, l in enumerate(liens):
                (self.d / f"proc/{pid}/fd/{i}").symlink_to(l)
        (self.d / "bin/nvidia-smi").write_text(f"#!/bin/sh\ntouch {self.d}/reveillee\n"); (self.d / "bin/nvidia-smi").chmod(0o755)
        out, err = une_rubrique(self.d, "Cartes graphiques", SMOKY_PCI=str(self.d / "pci"), SMOKY_DRM=str(self.d / "drm"), SMOKY_TYPEC=str(self.d / "typec"), SMOKY_PROC=str(self.d / "proc"))
        for l in ("éveillée 14 min, endormie 1 min", "0000:01:00.1 classe 0x040300 : runtime=active gestion=on", "DP-1 : NVIDIA (card0) · connected · enabled",
                  "eDP-1 : Intel (card1)", "USB-C port0 : occupé · image (DisplayPort) : oui", "USB-C port1 : libre", "kwin_wayland  /dev/dri/card0 ×1", "kwin_wayland  /dev/nvidia0 ×2"):
            self.assertIn(l, out)
        self.assertNotIn("firefox", out); self.assertEqual(err, "")
        self.assertFalse((self.d / "reveillee").exists())

    def test_controle_du_disque(self):
        (self.d / "scrub.json").write_text(json.dumps({"fini": {"quand": "2026-12-24T10:00:00+01:00", "octets": 302e9, "erreurs": 0, "perdus": 0}}))
        self.poser("btrfs/u/allocation/data/single", total_bytes=1); self.poser("btrfs/u/allocation/metadata/dup", total_bytes=1)
        self.poser("btrfs/u/devices", a="", b=""); self.poser("btrfs/u/devinfo/1", error_stats="write_errs 0\nread_errs 0")
        out, _ = une_rubrique(self.d, "Mémoire et disque", SMOKY_BTRFS=str(self.d / "btrfs"), SMOKY_SCRUB_ETAT=str(self.d / "scrub.json"))
        self.assertIn("302 Go relus, aucune erreur", out)
        self.assertIn("data=single metadata=dup", out)
        self.assertIn("2 partition(s)", out)
        self.assertIn("erreurs notées, partition 1 : write_errs 0 read_errs 0", out)


if __name__ == "__main__":
    unittest.main()
