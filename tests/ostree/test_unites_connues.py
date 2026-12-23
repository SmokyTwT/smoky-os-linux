"""Hygiène ostree (priorité 4) : conditions de systemd-remount-fs et de bootloader-update, drop-ins systemd.
    python3 -m unittest discover -s tests/ostree

Règle vérifiée partout : une condition ne saute l'unité (code 1) que si TOUTES les preuves sont réunies ;
au moindre doute, code 0 = l'unité tourne comme dans Fedora.
"""
import os, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SYSTEM = Path(os.environ.get("SMOKY_RACINE_SYSTEME", ROOT / "system"))
SCRIPT = SYSTEM / "usr/libexec/smoky/unites-connues"
UNITS = SYSTEM / "usr/lib/systemd/system"
GUID_GLOBAL = "8be4df61-93ca-11d2-aa0d-00e098032b8c"
GUID_DB = "d719b2cb-3d3a-4596-a3bc-dad00e67656f"
CA2011 = b"Microsoft Corporation UEFI CA 2011"
CA2023 = b"Microsoft UEFI CA 2023"


def lancer(args, env):
    return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=30)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="ostreetest"))
        self.addCleanup(shutil.rmtree, self.d, True)
        (self.d / "efivars").mkdir()
        (self.d / "efi").mkdir()
        self.env = dict(os.environ, PATH="/usr/bin:/bin",
                        SMOKY_MOUNTS=str(self.d / "mounts"), SMOKY_FSTAB=str(self.d / "fstab"),
                        SMOKY_OSTREE_BOOTED=str(self.d / "ostree-booted"),
                        SMOKY_EFIVARS=str(self.d / "efivars"), SMOKY_EFI_IMAGE=str(self.d / "efi"))


class RemountFs(Base):
    """systemd-remount-fs : sauté seulement sur ostree + racine composefs + rien d'autre à remonter."""

    def z13(self, fstab="UUID=abc / btrfs subvol=root,compress=zstd:1,x-systemd.device-timeout=0 0 0\n"
                        "UUID=def /boot ext4 defaults 1 2\nUUID=ABCD /boot/efi vfat umask=0077,shortname=winnt 0 2\n"
                        "UUID=abc /var btrfs subvol=var,compress=zstd:1 0 0\n"):
        (self.d / "ostree-booted").touch()
        (self.d / "mounts").write_text("/dev/nvme0n1p6 /sysroot btrfs ro,relatime 0 0\n"
                                       "composefs / overlay ro,relatime,lowerdir+=/run/ostree 0 0\n"
                                       "/dev/nvme0n1p6 /var btrfs rw,relatime 0 0\n")
        (self.d / "fstab").write_text("# /etc/fstab écrit par Anaconda\n\n" + fstab)

    def test_z13_saute(self):
        self.z13()
        r = lancer(["remount-fs"], self.env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("composefs", r.stdout)

    def test_systemes_du_noyau_dans_fstab_lance(self):
        for ligne in ("tmpfs /dev/shm tmpfs defaults,noexec 0 0\n", "proc /proc proc hidepid=2 0 0\n",
                      "tmpfs /run/x tmpfs defaults 0 0\n", "none /sys/fs/bpf bpf defaults 0 0\n"):
            with self.subTest(ligne=ligne):
                self.z13("UUID=abc / btrfs subvol=root 0 0\n" + ligne)
                r = lancer(["remount-fs"], self.env)
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertIn("lancé normalement", r.stdout)

    def test_pas_ostree_lance(self):
        self.z13(); (self.d / "ostree-booted").unlink()
        self.assertEqual(lancer(["remount-fs"], self.env).returncode, 0)

    def test_racine_pas_composefs_lance(self):
        self.z13()
        (self.d / "mounts").write_text("/dev/nvme0n1p6 / btrfs rw,relatime 0 0\n")
        self.assertEqual(lancer(["remount-fs"], self.env).returncode, 0)

    def test_derniere_racine_montee_compte(self):
        self.z13()
        (self.d / "mounts").write_text("composefs / overlay ro 0 0\n/dev/sda1 / ext4 rw 0 0\n")
        self.assertEqual(lancer(["remount-fs"], self.env).returncode, 0)   # racine recouverte par ext4

    def test_montages_illisibles_lance(self):
        self.z13(); (self.d / "mounts").unlink()
        self.assertEqual(lancer(["remount-fs"], self.env).returncode, 0)

    def test_commentaires_et_usr(self):
        self.z13("#tmpfs /dev/shm tmpfs defaults 0 0\nUUID=abc / btrfs subvol=root 0 0\nUUID=abc /usr btrfs ro 0 0\n")
        self.assertEqual(lancer(["remount-fs"], self.env).returncode, 1)

    def test_motif_dans_fstab_pas_developpe(self):
        self.z13("UUID=abc / btrfs subvol=root 0 0\n")
        (self.d / "fstab").write_text("UUID=abc / btrfs x 0 0\nUUID=x /* btrfs x 0 0\n")
        self.assertEqual(lancer(["remount-fs"], self.env).returncode, 1)   # « /* » n'est pas une liste de fichiers


class Chargeur(Base):
    """bootloader-update : sauté seulement si Secure Boot + db sans l'autorité 2023 + shim signé avec elle (règle de bootupd)."""

    def efivar(self, nom, guid, contenu: bytes):
        (self.d / "efivars" / f"{nom}-{guid}").write_bytes(b"\x07\x00\x00\x00" + contenu)

    def shim(self, rel, *signataires):
        p = self.d / "efi" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"MZ\x90\x00" + b"\x00" * 64 + b"".join(b"0\x82" + s + b"\x00" for s in signataires))

    def z13(self, db=(CA2011, b"Microsoft Windows Production PCA 2011")):
        self.efivar("SecureBoot", GUID_GLOBAL, b"\x01")
        self.efivar("db", GUID_DB, b"\xa1\x59\xc0\xa5" + b"\x00" * 80 + b"".join(b"0\x82" + c for c in db))
        self.shim("shim/16.1/EFI/fedora/shimx64.efi", CA2023)

    def test_z13_saute(self):
        self.z13()
        r = lancer(["chargeur"], self.env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Secure Boot intact", r.stdout)

    def test_micrologiciel_a_jour_lance(self):
        self.z13(db=(CA2011, CA2023, b"Windows UEFI CA 2023"))
        self.assertEqual(lancer(["chargeur"], self.env).returncode, 0)

    def test_windows_ca_2023_ne_suffit_pas(self):
        # « Windows UEFI CA 2023 » (chargeur de Windows) n'est pas l'autorité tierce qui signe shim
        self.z13(db=(CA2011, b"Windows UEFI CA 2023"))
        self.assertEqual(lancer(["chargeur"], self.env).returncode, 1)

    def test_secure_boot_inactif_ou_inconnu_lance(self):
        self.z13(); self.efivar("SecureBoot", GUID_GLOBAL, b"\x00")
        self.assertEqual(lancer(["chargeur"], self.env).returncode, 0)
        (self.d / "efivars" / f"SecureBoot-{GUID_GLOBAL}").unlink()
        self.assertEqual(lancer(["chargeur"], self.env).returncode, 0)

    def test_db_absente_vide_ou_sans_microsoft_lance(self):
        self.z13(); (self.d / "efivars" / f"db-{GUID_DB}").unlink()
        self.assertEqual(lancer(["chargeur"], self.env).returncode, 0)
        self.efivar("db", GUID_DB, b"")
        self.assertEqual(lancer(["chargeur"], self.env).returncode, 0)
        self.efivar("db", GUID_DB, b"\x00" * 200 + b"Mes propres cles")
        self.assertEqual(lancer(["chargeur"], self.env).returncode, 0)

    def test_shim_double_signe_saute(self):
        # mesuré sur le Z13 (20 déc.) : bootupd refuse le shim 16.1 double signé 2011+2023 quand la db n'a pas 2023
        self.z13(); self.shim("shim/16.1/EFI/fedora/shimx64.efi", CA2011, CA2023)
        r = lancer(["chargeur"], self.env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("bootupd le refuserait", r.stdout)

    def test_shim_2011_seul_ou_non_signe_lance(self):
        for sig in ((CA2011,), ()):
            with self.subTest(sig=sig):
                self.z13(); self.shim("shim/16.1/EFI/fedora/shimx64.efi", *sig)
                self.assertEqual(lancer(["chargeur"], self.env).returncode, 0)

    @unittest.skipIf(os.geteuid() == 0 and not shutil.which("setpriv"), "setpriv absent")
    def test_shim_illisible_dit_illisible(self):
        """Rapport du Z13 du 23 déc., en compte normal : « signé par aucun … lancé normalement », alors que le service le saute."""
        self.z13()
        shutil.copy(SCRIPT, self.d / "uc")
        self.d.chmod(0o755)
        (self.d / "efi/shim/16.1/EFI/fedora/shimx64.efi").chmod(0)
        compte = ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups"] if os.geteuid() == 0 else []
        r = subprocess.run([*compte, "bash", str(self.d / "uc"), "etat"], env=self.env, capture_output=True, text=True, timeout=30)
        chargeur = r.stdout.split("-- bootloader-update.service", 1)[1]
        self.assertIn("shimx64.efi : signature illisible sans droits administrateur", chargeur)
        self.assertIn("condition SMOKY : shim de l'image illisible sans droits administrateur : pas de verdict ici", chargeur)
        self.assertNotIn("aucun", chargeur)
        self.assertNotIn("lancé normalement", chargeur)

    def test_un_seul_shim_2011_suffit_a_lancer(self):
        self.z13(); self.shim("bootupd/EFI/fedora/shimx64.efi", CA2011)
        self.assertEqual(lancer(["chargeur"], self.env).returncode, 0)

    def test_aucun_shim_lance(self):
        self.z13(); shutil.rmtree(self.d / "efi" / "shim")
        self.assertEqual(lancer(["chargeur"], self.env).returncode, 0)

    def test_deux_dispositions_de_bootupd(self):
        self.z13()
        ancien = self.d / "updates"; (ancien / "EFI/fedora").mkdir(parents=True)
        (ancien / "EFI/fedora/SHIMX64.EFI").write_bytes(b"MZ" + CA2023)
        self.env["SMOKY_EFI_IMAGE"] = f"{ancien} {self.d / 'efi'} {self.d / 'absent'}"
        r = lancer(["etat"], self.env)
        self.assertEqual(r.stdout.count("signé par 2023"), 2, r.stdout)
        self.assertEqual(lancer(["chargeur"], self.env).returncode, 1)


class Rapport(Base):
    def test_connu(self):
        for u in ("systemd-remount-fs.service", "bootloader-update.service", "systemd-tmpfiles-setup.service"):
            r = lancer(["connu", u], self.env)
            self.assertEqual(r.returncode, 0); self.assertTrue(r.stdout.startswith("connu, sans effet"))
        r = lancer(["connu", "smokyd.service"], self.env)
        self.assertEqual(r.returncode, 1); self.assertEqual(r.stdout, "")

    def test_appel_inconnu_lance_l_unite(self):
        for args in ([], ["autre"], ["remount"]):
            self.assertEqual(lancer(args, self.env).returncode, 0)

    def test_etat_lisible_sans_rien(self):
        b = self.d / "bin"; b.mkdir()
        (b / "systemctl").write_text('#!/bin/sh\ncase "$*" in *Result*remount*) echo exec-condition ;;'
                                     ' *Result*bootloader*) echo exit-code ;; *ActiveState*) echo inactive ;; esac\n')
        (b / "systemctl").chmod(0o755)
        self.env["PATH"] = f"{b}:/usr/bin:/bin"
        r = lancer(["etat"], self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        for t in ("-- systemd-remount-fs.service --", "-- bootloader-update.service (bootupd) --",
                  "condition SMOKY : pas un système ostree", "sauté par la condition SMOKY (inactive)",
                  "ÉCHEC : exit-code (inactive)", "certificat Microsoft UEFI CA 2023 dans le micrologiciel : illisible"):
            self.assertIn(t, r.stdout)
        self.assertEqual(r.stderr, "")

    def test_lecture_seule_et_syntaxe(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))
        self.assertEqual(subprocess.run(["bash", "-n", str(SCRIPT)]).returncode, 0)
        texte = SCRIPT.read_text()
        for interdit in ("mount -o", "rm ", "efibootmgr", "bootupctl update", "> /", ">/sys", "mokutil --import", "tee "):
            self.assertNotIn(interdit, texte)
        self.assertNotIn("< <(", texte)          # pas de /dev/fd si tôt au démarrage


class DropIns(unittest.TestCase):
    CAS = {"systemd-remount-fs.service": "remount-fs", "bootloader-update.service": "chargeur"}

    def test_contenu(self):
        for unite, arg in self.CAS.items():
            with self.subTest(unite=unite):
                f = UNITS / f"{unite}.d/10-smoky.conf"
                lignes = [l.strip() for l in f.read_text().splitlines() if l.strip() and not l.startswith("#")]
                # une seule chose : une condition. Jamais masquer, désactiver ni remplacer la commande de Fedora.
                self.assertEqual(lignes, ["[Service]", self.ligne(arg)])
        self.assertFalse((SYSTEM / "etc/systemd/system/bootloader-update.service").exists())
        self.assertFalse((SYSTEM / "etc/systemd/system/systemd-remount-fs.service").exists())

    @staticmethod
    def ligne(arg):
        s = "/usr/libexec/smoky/unites-connues"
        return f"ExecCondition=/bin/sh -c 'test -x {s} || exit 0; exec {s} {arg}'"

    def lancer_condition(self, unite, script):
        """Exécute la commande ExecCondition du drop-in, le script remplacé par `script`."""
        import shlex
        f = UNITS / f"{unite}.d/10-smoky.conf"
        cmd = next(l.split("=", 1)[1] for l in f.read_text().splitlines() if l.startswith("ExecCondition="))
        argv = [a.replace("/usr/libexec/smoky/unites-connues", str(script)) for a in shlex.split(cmd)]
        return subprocess.run(argv, capture_output=True, text=True, timeout=10).returncode

    def test_script_absent_l_unite_tourne(self):
        # systemd saute l'unité pour tout code 1–254, y compris 203 (programme introuvable) : sans le garde-fou,
        # un script absent ou non exécutable sauterait bootupd pour toujours, même après la mise à jour du BIOS
        d = Path(tempfile.mkdtemp())
        sauter = d / "sauter"
        sauter.write_text("#!/bin/sh\necho \"$@\"\nexit 1\n")
        sauter.chmod(0o755)
        non_exec = d / "non-exec"
        non_exec.write_text("#!/bin/sh\nexit 1\n")
        for unite in self.CAS:
            with self.subTest(unite=unite):
                self.assertEqual(self.lancer_condition(unite, d / "absent"), 0)
                self.assertEqual(self.lancer_condition(unite, non_exec), 0)
                self.assertEqual(self.lancer_condition(unite, sauter), 1)

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze absent")
    def test_systemd_analyze_verify(self):
        """Les drop-ins sont lus par systemd : sans le script, verify signale la commande ; avec, rien à redire."""
        for unite, arg in self.CAS.items():
            with self.subTest(unite=unite):
                r = Path(tempfile.mkdtemp(prefix="ostreeverify")); self.addCleanup(shutil.rmtree, r, True)
                u = r / "usr/lib/systemd/system"; u.mkdir(parents=True)
                (r / "etc").mkdir()
                (u / unite).write_text("[Unit]\nDescription=essai\nDefaultDependencies=no\n"
                                       "[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/usr/bin/true\n")
                # seulement NOTRE drop-in : dans l'image, le dossier .d contient aussi ceux de la base Fedora
                # (bootupd : migrate-static-grub-config.conf), qui appellent des programmes absents de cette racine
                (u / f"{unite}.d").mkdir()
                shutil.copy(UNITS / f"{unite}.d/10-smoky.conf", u / f"{unite}.d/10-smoky.conf")
                (r / "usr/bin").mkdir(); shutil.copy("/bin/true", r / "usr/bin/true")
                v = subprocess.run(["systemd-analyze", "verify", "--man=no", f"--root={r}", unite],
                                   capture_output=True, text=True, timeout=60)
                self.assertIn("/bin/sh", v.stdout + v.stderr)             # la condition est bien vue…
                (r / "bin").mkdir(); shutil.copy(os.path.realpath("/bin/sh"), r / "bin/sh")
                s = r / "usr/libexec/smoky"; s.mkdir(parents=True); shutil.copy(SCRIPT, s / "unites-connues")
                v = subprocess.run(["systemd-analyze", "verify", "--man=no", f"--root={r}", unite],
                                   capture_output=True, text=True, timeout=60)
                self.assertEqual(v.returncode, 0, v.stdout + v.stderr)    # …et valide
                self.assertNotIn("10-smoky.conf", v.stdout + v.stderr)    # aucune clé inconnue


if __name__ == "__main__":
    unittest.main()
