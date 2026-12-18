"""Retrait de Bazzite (/usr/libexec/smoky/retirer-bazzite) sur un faux disque calqué sur le Z13 :
p1 EFI 512 Mo, p2 /boot/efi, p3 /boot, p4 /boot Bazzite, p5 btrfs Bazzite 801 Go, p6 btrfs SMOKY 147 Go.
Les commandes (lsblk, findmnt, efibootmgr, sgdisk, btrfs…) sont des faux qui notent leurs appels.
    python3 -m unittest discover -s tests/retrait
"""
import json, os, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_R = ROOT / "system/usr/libexec/smoky/retirer-bazzite"
SCRIPT = os.environ.get("SMOKY_RETRAIT_SCRIPT") or (str(_R) if _R.exists() else "/usr/libexec/smoky/retirer-bazzite")

GO = 1000 ** 3
PARTS = [  # nom, n°, fs, taille, montages, partuuid, début (secteurs), secteurs
    ("nvme0n1p1", 1, "vfat", 512 * 10**6, [], "aaaa-1111", 2048, 1048576),
    ("nvme0n1p2", 2, "vfat", 1 * GO, ["/boot/efi"], "bbbb-2222", 1050624, 2097152),
    ("nvme0n1p3", 3, "ext4", 2 * GO, ["/boot"], "cccc-3333", 3147776, 4194304),
    ("nvme0n1p4", 4, "ext4", 2 * GO, [], "dddd-4444", 7342080, 4194304),
    ("nvme0n1p5", 5, "btrfs", 801 * GO, [], "eeee-5555", 11536384, 1564453125),
    ("nvme0n1p6", 6, "btrfs", 147 * GO, ["/var", "/sysroot"], "ffff-6666", 1575989509, 287109375),
]


class Retrait(unittest.TestCase):
    def monter(self, parts=PARTS, efi_courante="0001", initrd_ok=True, systeme_bazzite=True, ajout_echoue=False):
        d = Path(tempfile.mkdtemp())
        b, sysfs, m = d / "bin", d / "sys", d / "montages"
        b.mkdir()
        arbre = {"blockdevices": [{"name": "nvme0n1", "children": [
            {"name": n, "fstype": fs, "label": None, "size": str(o), "mountpoints": mp or [None], "partuuid": pu}
            for n, _, fs, o, mp, pu, _, _ in parts]}]}
        (d / "lsblk.json").write_text(json.dumps(arbre))
        for n, num, *_rest, debut, sect in parts:
            for k, v in (("start", debut), ("size", sect), ("partition", num)):
                f = sysfs / "sys/class/block" / n / k; f.parent.mkdir(parents=True, exist_ok=True); f.write_text(f"{v}\n")
        efi = (f"BootCurrent: {efi_courante}\nBootOrder: 0001,0002\n"
               "Boot0001* SMOKY OS\tHD(2,GPT,bbbb-2222,0x100800,0x200000)/File(\\EFI\\fedora\\shimx64.efi)\n"
               "Boot0002* Bazzite\tHD(1,GPT,aaaa-1111,0x800,0x100000)/File(\\EFI\\fedora\\shimx64.efi)\n")
        (d / "efi.txt").write_text(efi)
        faux = {
            "findmnt": 'echo "/dev/nvme0n1p6[/root00/ostree/deploy/default/var]"',
            "lsblk": f'case "$*" in *PKNAME*) echo nvme0n1;; *) cat {d}/lsblk.json;; esac',
            "efibootmgr": f'echo "efibootmgr $*" >> {d}/log; [ "$1" = -v ] && cat {d}/efi.txt; exit 0',
            "btrfs": f'echo "btrfs $*" >> {d}/log; [ "$2" = add ] && exit {1 if ajout_echoue else 0}; exit 0',
        }
        for c in ("wipefs", "sgdisk", "partx", "udevadm", "mount", "umount"):
            faux[c] = f'echo "{c} $*" >> {d}/log'
        for nom, corps in faux.items():
            (b / nom).write_text("#!/bin/sh\n" + corps + "\n"); (b / nom).chmod(0o755)
        (m / "nvme0n1p1/EFI/fedora").mkdir(parents=True)
        (m / "nvme0n1p1/EFI/fedora/shimx64.efi").write_bytes(b"MZ")
        (m / "nvme0n1p4/loader.1/entries").mkdir(parents=True)
        (m / "nvme0n1p4/loader.1/entries/ostree-1.conf").write_text("title Bazzite 44 (ostree:0)\n")
        # disposition réelle : sous-volume « root », état « default », os-release à 7 niveaux de profondeur,
        # et un dépôt ostree plein d'objets qui faisait abandonner l'ancien parcours
        dep = m / "nvme0n1p5/root/ostree/deploy/default/deploy/abc123.0/usr/lib"
        dep.mkdir(parents=True)
        (dep / "os-release").write_text('NAME="Bazzite"\nPRETTY_NAME="Bazzite 44 (FROM Fedora Kinoite)"\n'
                                        if systeme_bazzite else 'NAME="Fedora Linux"\nPRETTY_NAME="Fedora Linux 44"\n')
        objets = m / "nvme0n1p5/root/ostree/repo/objects/00"
        objets.mkdir(parents=True)
        for i in range(25000):
            (objets / f"{i:064x}.file").touch()
        self.d = d
        self.env = dict(os.environ, PATH=f"{b}:/usr/bin:/bin", SMOKY_SYSFS_ROOT=str(sysfs), SMOKY_RETRAIT_TEST="1",
                        SMOKY_RETRAIT_FAUX_MONTAGES=str(m), SMOKY_RETRAIT_INITRD_OK="1" if initrd_ok else "0")
        return d

    def lancer(self, *args, saisie=""):
        return subprocess.run(["python3", SCRIPT, *args], env=self.env, input=saisie, capture_output=True, text=True, timeout=30)

    def journal(self):
        p = self.d / "log"
        return p.read_text() if p.exists() else ""

    def test_simulation_ne_change_rien(self):
        self.monter()
        r = self.lancer()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("SIMULATION : rien n'a été changé", r.stdout)
        self.assertIn("Bazzite système : /dev/nvme0n1p5 (801 Go", r.stdout)
        self.assertIn("SMOKY : /dev/nvme0n1p6 (147 Go, btrfs) — pas touché", r.stdout)
        self.assertNotIn("sgdisk", self.journal())                     # seule la lecture efibootmgr -v
        self.assertNotIn("wipefs", self.journal())

    def test_pour_de_vrai_plan_complet_dans_l_ordre(self):
        self.monter()
        r = self.lancer("--pour-de-vrai", saisie="SUPPRIMER BAZZITE\n")
        self.assertEqual(r.returncode, 0, r.stdout)
        log = [l for l in self.journal().splitlines() if l != "efibootmgr -v"]
        self.assertEqual(log, [
            "efibootmgr -b 0002 -B",
            "wipefs -a /dev/nvme0n1p1", "wipefs -a /dev/nvme0n1p4", "wipefs -a /dev/nvme0n1p5",
            "sgdisk --delete=1 --delete=4 --delete=5 /dev/nvme0n1",
            f"sgdisk --new=4:7342080:{11536384 + 1564453125 - 1} --typecode=4:8300 --change-name=4:smoky-donnees /dev/nvme0n1",
            # le noyau oublie les trois anciennes et apprend la nouvelle (partx -u ne l'ajoutait pas : Z13, 18 déc.)
            "partx -d --nr 1 /dev/nvme0n1", "partx -d --nr 4 /dev/nvme0n1", "partx -d --nr 5 /dev/nvme0n1",
            "partx -a --nr 4 /dev/nvme0n1", "udevadm settle", "wipefs -a /dev/nvme0n1p4",
            "btrfs device add -f /dev/nvme0n1p4 /var", "btrfs filesystem show /var"])
        for interdit in ("nvme0n1p2", "nvme0n1p3", "nvme0n1p6"):               # SMOKY jamais touché
            self.assertNotIn(interdit, "\n".join(log))
        self.assertNotIn("Boot0001", self.journal())
        self.assertIn("(803 Go) ajoutée à SMOKY → environ 950 Go au total", r.stdout)

    def test_mauvaise_phrase_annule(self):
        self.monter()
        r = self.lancer("--pour-de-vrai", saisie="oui\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Annulé", r.stdout)
        self.assertNotIn("wipefs", self.journal())

    def test_refus_si_pas_bazzite(self):
        self.monter(systeme_bazzite=False)
        r = self.lancer("--pour-de-vrai", saisie="SUPPRIMER BAZZITE\n")
        self.assertEqual(r.returncode, 2)
        self.assertIn("ne contient pas Bazzite — trouvé : Fedora Linux 44 (root/ostree/deploy/default/deploy/abc123.0/usr/lib/os-release)", r.stdout)
        self.assertNotIn("wipefs", self.journal())

    def test_refus_si_demarrage_en_cours_par_l_efi_de_bazzite(self):
        self.monter(efi_courante="0002")
        r = self.lancer()
        self.assertEqual(r.returncode, 2)
        self.assertIn("démarrage en cours passe par la partition EFI de Bazzite", r.stdout)

    def test_refus_si_initrd_ne_sait_pas_reunir(self):
        self.monter(initrd_ok=False)
        r = self.lancer()
        self.assertEqual(r.returncode, 2)
        self.assertIn("mets SMOKY à jour d'abord", r.stdout)

    def test_refus_si_partition_inconnue(self):
        parts = PARTS + [("nvme0n1p7", 7, "ntfs", 50 * GO, [], "7777", 1863098884, 1000000)]
        self.monter(parts=parts)
        r = self.lancer()
        self.assertEqual(r.returncode, 2)
        self.assertIn("partitions inconnues non montées : nvme0n1p7 (ntfs)", r.stdout)

    def test_refus_si_pas_contigues(self):
        parts = list(PARTS)
        parts.insert(4, ("nvme0n1p7", 7, "btrfs", 1 * GO, ["/mnt/x"], "7777", 11536300, 80))
        self.monter(parts=parts)
        r = self.lancer()
        self.assertEqual(r.returncode, 2)
        self.assertIn("ne se suivent pas", r.stdout)

    def test_arret_net_si_une_etape_echoue(self):
        self.monter(ajout_echoue=True)
        r = self.lancer("--pour-de-vrai", saisie="SUPPRIMER BAZZITE\n")
        self.assertEqual(r.returncode, 3)
        self.assertIn("ARRÊT", r.stdout)
        self.assertNotIn("filesystem show", self.journal())


if __name__ == "__main__":
    unittest.main()
