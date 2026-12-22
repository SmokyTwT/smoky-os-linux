"""SMOKY FICHIERS : opérations (jamais d'écrasement, corbeille freedesktop), disques (NTFS en lecture seule), fenêtre.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/fichiers
"""
import json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path
LIB = os.environ.get("SMOKY_FICHIERS_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-fichiers"))
sys.path.insert(0, LIB)
from smoky_fichiers import core


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.home = self.d / "home"; self.home.mkdir()
        os.environ["XDG_DATA_HOME"] = str(self.home / ".local/share")
        (self.home / "Docs").mkdir()
        (self.home / "Docs/rapport.pdf").write_text("pdf")
        (self.home / "Docs/b.txt").write_text("b")
        (self.home / "Docs/.cache").write_text("caché")
        (self.home / "Docs/Cours").mkdir()


class Operations(Base):
    def test_liste_dossiers_dabord_et_caches(self):
        names = [e.name for e in core.list_dir(str(self.home / "Docs"))]
        self.assertEqual(names, ["Cours", "b.txt", "rapport.pdf"])
        self.assertIn(".cache", [e.name for e in core.list_dir(str(self.home / "Docs"), show_hidden=True)])

    def test_nom_visible(self):
        for nom, vu in (("cours.pdf", "cours.pdf"), ("Été d'œuvre 漢字 שלום.txt", "Été d'œuvre 漢字 שלום.txt"),
                        ("👩\u200d🎓.png", "👩\u200d🎓.png"), ("a\u202egpj.exe", "a‹U+202E›gpj.exe"), ("a\nb", "a⏎b"),
                        ("a\u200b\u2066\x07", "a‹U+200B›‹U+2066›‹U+0007›"), (os.fsdecode(b"\xe9t\xe9"), "‹octet E9›t‹octet E9›")):
            self.assertEqual(core.nom_visible(nom), vu)

    def test_noms_interdits(self):
        for bad in ("", "  ", ".", "..", "a/b"):
            with self.assertRaises(core.FileError):
                core.check_name(bad)

    def test_jamais_decrasement(self):
        dest = self.home / "Docs"
        out = core.transfer([str(dest / "rapport.pdf")], str(dest), move=False)
        self.assertEqual(Path(out[0]).name, "rapport (2).pdf")
        out = core.transfer([str(dest / "rapport.pdf")], str(dest), move=False)
        self.assertEqual(Path(out[0]).name, "rapport (3).pdf")
        self.assertEqual((dest / "rapport.pdf").read_text(), "pdf")

    def test_dossier_dans_lui_meme_refuse(self):
        with self.assertRaises(core.FileError):
            core.transfer([str(self.home / "Docs")], str(self.home / "Docs/Cours"), move=True)

    def test_deplacer_et_renommer(self):
        core.transfer([str(self.home / "Docs/b.txt")], str(self.home / "Docs/Cours"), move=True)
        self.assertTrue((self.home / "Docs/Cours/b.txt").exists())
        self.assertFalse((self.home / "Docs/b.txt").exists())
        core.rename(str(self.home / "Docs/Cours/b.txt"), "B.txt")       # changement de casse autorisé
        self.assertTrue((self.home / "Docs/Cours/B.txt").exists())
        with self.assertRaises(core.FileError):
            core.rename(str(self.home / "Docs/rapport.pdf"), "Cours")

    def test_renommer_n_ecrase_jamais_un_nom_a_la_casse_pres(self):
        d = self.home / "Docs"
        (d / "Bilan.txt").write_text("important")
        (d / "bilan.txt").write_text("autre")                     # deux fichiers distincts sur btrfs
        (d / "lien").symlink_to(d / "disparu")                    # nom pris par un lien cassé
        for nom in ("Bilan.txt", "lien"):
            with self.assertRaises(core.FileError):
                core.rename(str(d / "bilan.txt"), nom)
        self.assertEqual(((d / "Bilan.txt").read_text(), (d / "bilan.txt").read_text()), ("important", "autre"))
        self.assertTrue((d / "lien").is_symlink())

    def test_recherche(self):
        (self.home / "Docs/Cours/rapport-final.odt").write_text("x")
        names = {e.name for e in core.search(str(self.home), "RAPPORT")}
        self.assertEqual(names, {"rapport.pdf", "rapport-final.odt"})

    def test_tailles(self):
        self.assertEqual(core.human_size(512), "512 o")
        self.assertEqual(core.human_size(1536), "1,5 Ko")
        self.assertEqual(core.human_size(5 * 1024 ** 3), "5 Go")


class Corbeille(Base):
    def test_corbeille_et_restauration(self):
        src = self.home / "Docs/rapport.pdf"
        t = core.move_to_trash(str(src))
        self.assertFalse(src.exists())
        info = (core.trash_dir().parent / "info/rapport.pdf.trashinfo").read_text()
        self.assertIn("[Trash Info]", info)
        self.assertIn("Path=" + str(src).replace(" ", "%20"), info)
        self.assertIn("DeletionDate=", info)
        # deux fichiers du même nom : pas de collision dans la corbeille
        src.write_text("v2")
        t2 = core.move_to_trash(str(src))
        self.assertNotEqual(t, t2)
        back = core.restore(t)
        self.assertEqual(back, str(src))
        self.assertEqual(Path(back).read_text(), "pdf")
        back2 = core.restore(t2)                          # place prise : restauré à côté, sans écraser
        self.assertEqual(Path(back2).name, "rapport (2).pdf")

    def test_dossier_a_la_corbeille(self):
        core.move_to_trash(str(self.home / "Docs/Cours"))
        self.assertTrue((core.trash_dir() / "Cours").is_dir())


LSBLK = {"blockdevices": [{"name": "nvme0n1", "path": "/dev/nvme0n1", "fstype": None, "type": "disk", "size": 1024209543168, "mountpoints": [None], "children": [
    {"name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "label": "SYSTEM", "fstype": "vfat", "type": "part", "size": 272629760, "mountpoints": ["/boot/efi"], "parttypename": "EFI System"},
    {"name": "nvme0n1p2", "path": "/dev/nvme0n1p2", "fstype": None, "type": "part", "size": 16777216, "mountpoints": [None], "parttypename": "Microsoft reserved"},
    {"name": "nvme0n1p3", "path": "/dev/nvme0n1p3", "label": "OS", "fstype": "ntfs", "type": "part", "size": 161061273600, "mountpoints": [None], "parttypename": "Microsoft basic data"},
    {"name": "nvme0n1p4", "path": "/dev/nvme0n1p4", "label": "WINRETOOLS", "fstype": "ntfs", "type": "part", "size": 1048576000, "mountpoints": [None], "parttypename": "Windows recovery environment"},
    {"name": "nvme0n1p5", "path": "/dev/nvme0n1p5", "fstype": "ext4", "type": "part", "size": 1073741824, "mountpoints": ["/boot"], "parttypename": "Linux filesystem"},
    {"name": "nvme0n1p6", "path": "/dev/nvme0n1p6", "label": "fedora", "fstype": "btrfs", "type": "part", "size": 850000000000, "mountpoints": ["/sysroot", "/var", "/etc"], "parttypename": "Linux filesystem"}]},
    {"name": "sda", "path": "/dev/sda", "fstype": None, "type": "disk", "size": 32000000000, "mountpoints": [None], "children": [
    {"name": "sda1", "path": "/dev/sda1", "label": "CLE", "fstype": "exfat", "type": "part", "size": 32000000000, "mountpoints": ["/run/media/smoky/CLE"], "parttypename": "Microsoft basic data"}]}]}


# Le Z13 tel qu'il est (v0.87) : /var = btrfs sur p6 + p4 (même UUID de système de fichiers, UUID_SUB différents) ;
# lsblk ne rattache les montages qu'à p6, p4 (≈ 803 Go) semble « non montée ». Plus une clé et un NTFS externe.
BTRFS = "7c0c6f4e-3b1a-4d55-9a8e-2f9e1c5b0a11"
Z13 = {"blockdevices": [
    {"name": "nvme0n1", "path": "/dev/nvme0n1", "type": "disk", "fstype": None, "size": 1024209543168, "rm": False,
     "hotplug": False, "tran": "nvme", "mountpoints": [None], "children": [
        {"name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "label": "SYSTEM", "fstype": "vfat", "uuid": "A1B2-C3D4",
         "type": "part", "size": 272629760, "mountpoints": ["/boot/efi"], "parttypename": "EFI System"},
        {"name": "nvme0n1p2", "path": "/dev/nvme0n1p2", "label": "boot", "fstype": "ext4", "uuid": "5e2d-boot",
         "type": "part", "size": 1073741824, "mountpoints": ["/boot"], "parttypename": "Linux filesystem"},
        {"name": "nvme0n1p3", "path": "/dev/nvme0n1p3", "fstype": "swap", "uuid": "swap-uuid", "type": "part",
         "size": 17179869184, "mountpoints": ["[SWAP]"], "parttypename": "Linux swap"},
        {"name": "nvme0n1p4", "path": "/dev/nvme0n1p4", "label": "fedora", "fstype": "btrfs", "uuid": BTRFS,
         "type": "part", "size": 862_000_000_000, "mountpoints": [None], "parttypename": "Linux filesystem"},
        {"name": "nvme0n1p6", "path": "/dev/nvme0n1p6", "label": "fedora", "fstype": "btrfs", "uuid": BTRFS,
         "type": "part", "size": 150_000_000_000, "mountpoints": ["/sysroot", "/var", "/etc", "/"],
         "parttypename": "Linux filesystem"}]},
    {"name": "sda", "path": "/dev/sda", "type": "disk", "fstype": None, "size": 32000000000, "rm": True, "hotplug": True,
     "tran": "usb", "mountpoints": [None], "children": [
        {"name": "sda1", "path": "/dev/sda1", "label": "CLE", "fstype": "exfat", "uuid": "1234-ABCD", "type": "part",
         "size": 32000000000, "mountpoints": ["/run/media/smoky/CLE"], "parttypename": "Microsoft basic data"}]},
    {"name": "sdb", "path": "/dev/sdb", "type": "disk", "fstype": None, "size": 2000398934016, "rm": False, "hotplug": True,
     "tran": "usb", "mountpoints": [None], "children": [
        {"name": "sdb1", "path": "/dev/sdb1", "label": "Sauvegardes", "fstype": "ntfs", "uuid": "01D9F0A1B2C3D4E5",
         "type": "part", "size": 2000397885440, "mountpoints": [None], "parttypename": "Microsoft basic data"},
        {"name": "sdb2", "path": "/dev/sdb2", "label": "Linux", "fstype": "ext4", "uuid": "9f1e-donnees", "type": "part",
         "size": 1_000_000_000, "mountpoints": [None], "parttypename": "Linux filesystem"}]}]}


class Disques(unittest.TestCase):
    def test_z13_second_membre_du_btrfs_systeme_exclu(self):
        d = core.drives_from_lsblk(Z13)
        devs = [x["dev"] for x in d]
        self.assertNotIn("/dev/nvme0n1p4", devs)          # ouvrir p4 remonterait /var une seconde fois
        self.assertEqual(devs, ["/dev/sda1", "/dev/sdb1", "/dev/sdb2"])   # ni EFI, ni /boot, ni swap, ni p6
        self.assertEqual(d[1]["mountpoint"], "")         # NTFS externe non monté : toujours proposé
        self.assertTrue(d[1]["readonly"])

    def test_btrfs_de_donnees_non_monte_garde(self):
        # même structure, mais rien de monté sur ce btrfs : c'est un disque de données, on le propose
        z = json.loads(json.dumps(Z13))
        z["blockdevices"][0]["children"][4]["mountpoints"] = [None]
        devs = [x["dev"] for x in core.drives_from_lsblk(z)]
        self.assertIn("/dev/nvme0n1p4", devs)
        # un ext4 de même UUID qu'un ext4 monté ailleurs (clone dd d'une clé) : seul le btrfs est concerné
        z = json.loads(json.dumps(Z13))
        z["blockdevices"][2]["children"][1]["uuid"] = "1234-ABCD"
        self.assertIn("/dev/sdb2", [x["dev"] for x in core.drives_from_lsblk(z)])

    def test_luks_raid_lvm_jamais_proposes(self):
        z = {"blockdevices": [{"name": "sdc", "path": "/dev/sdc", "type": "disk", "children": [
            {"name": f"sdc{i}", "path": f"/dev/sdc{i}", "fstype": fs, "uuid": f"u{i}", "type": "part",
             "size": 50_000_000_000, "mountpoints": [None]}
            for i, fs in enumerate(("crypto_LUKS", "linux_raid_member", "LVM2_member", "swap"), 1)]}]}
        self.assertEqual(core.drives_from_lsblk(z), [])

    def test_colonne_uuid_demandee(self):
        self.assertIn("UUID", core.LSBLK_COLONNES.split(","))


    def test_disques_proposes(self):
        d = core.drives_from_lsblk(LSBLK)
        labels = [x["label"] for x in d]
        self.assertEqual(labels, ["OS", "CLE"])          # ni EFI, ni réservée, ni récupération, ni système
        win = d[0]
        self.assertTrue(win["readonly"])
        self.assertEqual(win["mountpoint"], "")
        self.assertEqual(d[1]["mountpoint"], "/run/media/smoky/CLE")

    def test_ntfs_toujours_en_lecture_seule(self):
        win = core.drives_from_lsblk(LSBLK)[0]
        cmd = core.mount_command(win)
        self.assertEqual(cmd[-2:], ["-o", "ro"])
        self.assertNotIn("-o", core.mount_command(core.drives_from_lsblk(LSBLK)[1]))


# SSD USB externe, clé USB (support amovible), carte microSD du lecteur intégré et disque interne, tels que les
# donne « lsblk -o …,RM,HOTPLUG,TRAN » (RM en booléen JSON comme util-linux récent, ou en « 1 » comme les anciens).
AMOVIBLES = {"blockdevices": [
    {"name": "sdb", "path": "/dev/sdb", "type": "disk", "size": 64000000000, "rm": False, "hotplug": True, "tran": "usb",
     "fstype": None, "mountpoints": [None], "children": [
        {"name": "sdb1", "path": "/dev/sdb1", "label": "COURS", "fstype": "exfat", "type": "part", "size": 64000000000,
         "mountpoints": ["/run/media/smoky/COURS"], "parttypename": "Microsoft basic data", "rm": False, "hotplug": True, "tran": None}]},
    {"name": "sdc", "path": "/dev/sdc", "type": "disk", "size": 32000000000, "rm": "1", "hotplug": "1", "tran": "usb",
     "fstype": "vfat", "label": "CLE", "mountpoints": ["/run/media/smoky/CLE"]},
    {"name": "mmcblk0", "path": "/dev/mmcblk0", "type": "disk", "size": 128000000000, "rm": "0", "hotplug": "0", "tran": None,
     "fstype": None, "mountpoints": [None], "children": [
        {"name": "mmcblk0p1", "path": "/dev/mmcblk0p1", "label": "PHOTOS", "fstype": "exfat", "type": "part",
         "size": 128000000000, "mountpoints": ["/run/media/smoky/PHOTOS"], "parttypename": None, "rm": "0", "hotplug": "0"}]},
    {"name": "nvme0n1", "path": "/dev/nvme0n1", "type": "disk", "size": 1024209543168, "rm": False, "hotplug": False, "tran": "nvme",
     "fstype": None, "mountpoints": [None], "children": [
        {"name": "nvme0n1p3", "path": "/dev/nvme0n1p3", "label": "Archives", "fstype": "ext4", "type": "part",
         "size": 161061273600, "mountpoints": ["/run/media/smoky/Archives"], "parttypename": "Linux filesystem"}]}]}


class Faux:
    """Remplace subprocess.run pour core.eject : note chaque commande, répond selon `reponses`."""
    def __init__(self, *reponses):
        self.reponses, self.cmds = list(reponses), []

    def __call__(self, cmd):
        self.cmds.append(cmd)
        code, sortie = self.reponses.pop(0) if self.reponses else (0, "")
        return subprocess.CompletedProcess(cmd, code, "", sortie)


class Ejection(unittest.TestCase):
    def setUp(self):
        self.cle, self.cle_rm, self.sd, self.interne = core.drives_from_lsblk(AMOVIBLES)

    def test_origine_des_disques(self):
        self.assertEqual((self.cle["disk"], self.cle["removable"], self.cle["eteignable"]), ("/dev/sdb", True, True))
        # clé sans table de partitions (système de fichiers sur le disque entier), support amovible : pas éteinte
        self.assertEqual((self.cle_rm["disk"], self.cle_rm["removable"], self.cle_rm["usb"], self.cle_rm["eteignable"]),
                         ("/dev/sdc", True, True, False))
        self.assertEqual((self.sd["disk"], self.sd["removable"], self.sd["eteignable"]), ("/dev/mmcblk0", True, False))
        self.assertEqual((self.interne["removable"], self.interne["eteignable"]), (False, False))
        # anciens lsblk (sans RM/HOTPLUG/TRAN) : rien d'amovible, rien n'est éteint
        self.assertFalse(any(d["removable"] for d in core.drives_from_lsblk(LSBLK) if d["label"] == "OS"))

    def test_cle_usb_demontee_puis_eteinte(self):
        run = Faux((0, "Unmounted /dev/sdb1."), (0, ""))
        ok, msg = core.eject(self.cle, run=run)
        self.assertTrue(ok)
        self.assertEqual(run.cmds, [["udisksctl", "unmount", "--no-user-interaction", "-b", "/dev/sdb1"],
                                    ["udisksctl", "power-off", "--no-user-interaction", "-b", "/dev/sdb"]])
        self.assertEqual(msg, "« COURS » est éjecté : tu peux le retirer")

    def test_microsd_et_cle_seulement_demontees(self):
        # un lecteur de cartes éteint disparaîtrait jusqu'au redémarrage : démontage seul (tout est écrit)
        for disque, nom in ((self.sd, "PHOTOS"), (self.cle_rm, "CLE")):
            run = Faux((0, ""))
            ok, msg = core.eject(disque, run=run)
            self.assertTrue(ok)
            self.assertEqual([c[1] for c in run.cmds], ["unmount"])
            self.assertEqual(msg, f"« {nom} » est démonté : tu peux le retirer")

    def test_disque_interne_demonte_jamais_eteint(self):
        run = Faux((0, ""))
        self.assertEqual(core.eject(self.interne, run=run), (True, "« Archives » est démonté"))
        self.assertEqual(len(run.cmds), 1)

    def test_disque_occupe_jamais_force(self):
        run = Faux((1, "Error unmounting /dev/sdb1: GDBus.Error:org.freedesktop.UDisks2.Error.DeviceBusy: "
                       "Error unmounting /dev/sdb1: target is busy"))
        ok, msg = core.eject(self.cle, run=run)
        self.assertFalse(ok)
        self.assertIn("encore utilisé", msg)
        self.assertEqual(len(run.cmds), 1)                               # ni seconde tentative, ni extinction
        self.assertFalse(any("-f" in c or "--force" in c for c in run.cmds[0]))

    def test_autorisation_demandee_seulement_si_refusee(self):
        run = Faux((1, "GDBus.Error:org.freedesktop.UDisks2.Error.NotAuthorizedCanObtain: Not authorized"), (0, ""), (0, ""))
        ok, _ = core.eject(self.cle, run=run)
        self.assertTrue(ok)
        self.assertEqual(run.cmds[1], ["udisksctl", "unmount", "-b", "/dev/sdb1"])     # polkit peut demander
        self.assertEqual(run.cmds[2][1], "power-off")

    def test_deja_demonte_ailleurs(self):
        run = Faux((1, "GDBus.Error:org.freedesktop.UDisks2.Error.NotMounted: Device `/dev/sdb1' is not mounted"), (0, ""))
        self.assertTrue(core.eject(self.cle, run=run)[0])
        self.assertEqual(run.cmds[1][1], "power-off")

    def test_extinction_refusee_ou_autre_partition_montee(self):
        run = Faux((0, ""), (1, "Error powering off drive: not supported"))
        self.assertEqual(core.eject(self.cle, run=run), (True, "« COURS » est démonté : tu peux le retirer"))
        run = Faux((0, ""))
        self.assertTrue(core.eject(self.cle, eteindre=False, run=run)[0])
        self.assertEqual(len(run.cmds), 1)

    def test_autre_erreur_expliquee(self):
        run = Faux((1, "Error looking up object for device /dev/sdb1"))
        self.assertEqual(core.eject(self.cle, run=run),
                         (False, "Impossible d'éjecter « COURS » : Error looking up object for device /dev/sdb1"))


def _faux_outils(d: Path, montage: Path, attente=0.0) -> Path:
    """Faux lsblk (une clé USB montée sur `montage`, tant qu'elle n'est pas éteinte) et faux udisksctl (note ses
    arguments, attend `attente` s, puis « éteint » la clé). Jamais le vrai matériel de la machine qui teste."""
    b = d / "bin"
    b.mkdir(exist_ok=True)
    cle = {"blockdevices": [{"name": "sdb", "path": "/dev/sdb", "type": "disk", "size": 64000000000, "rm": False,
                             "hotplug": True, "tran": "usb", "fstype": None, "mountpoints": [None], "children": [
        {"name": "sdb1", "path": "/dev/sdb1", "label": "Clé USB de cours – semestre 3 (sauvegardes)", "fstype": "exfat",
         "type": "part", "size": 64000000000, "mountpoints": [str(montage)], "parttypename": "Microsoft basic data"}]}]}
    (b / "lsblk").write_text(f"#!/bin/sh\n[ -e '{d}/eteinte' ] && echo '{{\"blockdevices\": []}}' && exit 0\n"
                             f"cat <<'FIN'\n{json.dumps(cle)}\nFIN\n")
    (b / "udisksctl").write_text(f"#!/bin/sh\necho \"$*\" >> '{d}/udisksctl.log'\nsleep {attente}\n"
                                 f"[ \"$1\" = power-off ] && touch '{d}/eteinte'\nexit 0\n")
    for f in ("lsblk", "udisksctl"):
        (b / f).chmod(0o755)
    return b


class EjectionFenetre(unittest.TestCase):
    """Files.eject : on quitte le disque avant de le démonter, rien pendant une copie, la colonne suit."""
    def test_ejecter_depuis_le_disque_ouvert(self):
        from PySide6.QtCore import QCoreApplication, QElapsedTimer
        from smoky_fichiers.app import Files, maison
        qapp = QCoreApplication.instance() or QCoreApplication([])
        d = Path(tempfile.mkdtemp())
        home, montage = d / "home", d / "media/COURS"
        (montage / "TP").mkdir(parents=True)
        home.mkdir()
        b = _faux_outils(d, montage)
        anciens = {k: os.environ.get(k) for k in ("HOME", "PATH", "XDG_CONFIG_HOME")}
        os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), PATH=f"{b}:{anciens['PATH']}")
        try:
            f = Files(str(montage / "TP"))
            cle = f.drives[0]
            self.assertEqual(cle["mountpoint"], str(montage))
            f._busy = True                                   # une copie en cours : on n'éjecte pas
            f.eject(cle)
            self.assertIn("Attends la fin", f.message)
            self.assertFalse((d / "udisksctl.log").exists())
            f._busy = False
            f.eject(cle)
            self.assertEqual(f.path, str(maison()))          # on a quitté le disque avant de le démonter
            self.assertTrue(f.busy)
            self.assertEqual(f.busyText, "Éjection de « Clé USB de cours – semestre 3 (sauvegardes) »…")
            self.assertEqual(f.ejecting, "/dev/sdb1")
            t = QElapsedTimer(); t.start()
            while f.busy and t.elapsed() < 10000:
                qapp.processEvents()
            self.assertFalse(f.busy)
            self.assertEqual(f.ejecting, "")
            self.assertEqual(f.message, "« Clé USB de cours – semestre 3 (sauvegardes) » est éjecté : tu peux le retirer")
            self.assertEqual((d / "udisksctl.log").read_text().split("\n")[:2],
                             ["unmount --no-user-interaction -b /dev/sdb1", "power-off --no-user-interaction -b /dev/sdb"])
            self.assertEqual(f.drives, [])                   # la clé éteinte quitte la colonne
        finally:
            for k, v in anciens.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


class RechercheParcours(Base):
    """core.search_iter : en largeur, interruptible, sans liens, sans /proc /sys /dev ni autres montages."""
    def test_les_plus_proches_dabord(self):
        (self.home / "Docs/Cours/TD/2026").mkdir(parents=True)
        (self.home / "Docs/Cours/TD/2026/rapport-profond.txt").write_text("x")
        (self.home / "rapport-racine.txt").write_text("x")
        noms = [e.name for e in core.search_iter(str(self.home), "rapport", montages=())]
        self.assertEqual(noms[0], "rapport-racine.txt")
        self.assertEqual(noms[-1], "rapport-profond.txt")

    def test_montages_et_liens_pas_traverses(self):
        (self.home / "Docs/Cle").mkdir()
        (self.home / "Docs/Cle/rapport-sur-la-cle.pdf").write_text("x")
        (self.home / "Docs/boucle").symlink_to(self.home)            # lien vers un parent : pas de boucle
        noms = {e.name for e in core.search_iter(str(self.home), "rapport", montages={str(self.home / "Docs/Cle")})}
        self.assertEqual(noms, {"rapport.pdf"})

    def test_ni_proc_ni_sys(self):
        fin = time.monotonic() + 1.5                                  # un vrai « / », arrêté au bout de 1,5 s
        vus = [e.path for e in core.search_iter("/", "cpuinfo", montages=(), stop=lambda: time.monotonic() > fin)]
        self.assertFalse([v for v in vus if v.startswith(("/proc/", "/sys/", "/dev/"))], vus)

    def test_arret_immediat(self):
        for i in range(50):
            (self.home / f"rapport-{i}.txt").write_text("x")
        vus = []
        for e in core.search_iter(str(self.home), "rapport", montages=(), stop=lambda: len(vus) >= 3):
            vus.append(e)
        self.assertEqual(len(vus), 3)

    def test_points_de_montage(self):
        f = self.d / "mountinfo"
        f.write_text("22 1 0:21 / /proc rw - proc proc rw\n"
                     "90 30 8:17 / /run/media/smoky/CLE\\040USB rw,nosuid - exfat /dev/sdb1 rw\n")
        self.assertEqual(core.points_de_montage(str(f)), {"/proc", "/run/media/smoky/CLE USB"})
        self.assertEqual(core.points_de_montage(str(self.d / "absent")), set())


class _Appli(Base):
    """Files dans un dossier personnel temporaire (jamais le vrai HOME), boucle d'événements à la main."""
    def setUp(self):
        super().setUp()
        from PySide6.QtCore import QCoreApplication
        self.qapp = QCoreApplication.instance() or QCoreApplication([])
        self._env = {k: os.environ.get(k) for k in ("HOME", "XDG_CONFIG_HOME")}
        os.environ.update(HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"))
        self._vraie = core.search_iter
        self._max = core.RECHERCHE_MAX

    def tearDown(self):
        core.search_iter, core.RECHERCHE_MAX = self._vraie, self._max
        for k, v in self._env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def files(self, start=None):
        from smoky_fichiers.app import Files
        return Files(str(start or self.home / "Docs"))

    def attendre(self, cond, delai=8.0):
        fin = time.monotonic() + delai
        while not cond() and time.monotonic() < fin:
            self.qapp.processEvents()
            time.sleep(0.005)
        self.assertTrue(cond(), "délai dépassé")

    def lente(self, n=20, pas=0.04, journal=None):
        """Recherche simulée lente (gros disque) : un résultat toutes les `pas` s ; note si on l'a arrêtée."""
        def gen(root, text, show_hidden=False, stop=None, montages=None):
            for i in range(n):
                if stop and stop():
                    if journal is not None:
                        journal.append(("arrêtée", text))
                    return
                time.sleep(pas)
                yield core.Entry(f"{text}-{i}.txt", f"{root}/{text}-{i}.txt", False, 1, 0.0, False, False)
        return gen


class RechercheAppli(_Appli):
    def test_non_bloquante_et_par_lots(self):
        from PySide6.QtCore import QTimer
        core.search_iter = self.lente(n=20, pas=0.04)
        f = self.files()
        tics = []
        t = QTimer(interval=10, timeout=lambda: tics.append(1)); t.start()
        debut = time.monotonic()
        f.search("res")
        self.assertLess(time.monotonic() - debut, 0.2)                  # la main revient tout de suite
        self.assertTrue(f.searching)
        self.assertEqual(f.busyText, "Recherche…")
        self.assertFalse(f.busy)                                       # coller, éjecter restent possibles
        self.assertEqual(f.count, 0)
        lots = []
        f.changed.connect(lambda: lots.append(f.count))
        self.attendre(lambda: not f.searching)
        t.stop()
        self.assertEqual(f.count, 20)
        self.assertEqual(f.message, "20 résultats")
        self.assertEqual(f.busyText, "")
        self.assertGreater(len(tics), 20)                              # l'interface a tourné pendant ≈ 0,8 s
        self.assertGreater(len([c for c in lots if 0 < c < 20]), 1)     # résultats arrivés en plusieurs lots
        self.assertEqual(f.title, "Recherche « res »")

    def test_vraie_recherche_dans_un_fil(self):
        (self.home / "Docs/Cours/rapport-final.odt").write_text("x")
        f = self.files(self.home)
        f.search("RAPPORT")
        self.attendre(lambda: not f.searching)
        self.assertEqual({e["name"] for e in f.entries}, {"rapport.pdf", "rapport-final.odt"})
        self.assertEqual(f.message, "2 résultats")

    def test_nouvelle_frappe_et_changement_de_dossier_arretent(self):
        journal = []
        core.search_iter = self.lente(n=200, pas=0.02, journal=journal)
        f = self.files()
        f.search("ancienne")
        self.attendre(lambda: f.count > 0)
        f.search("nouvelle")                                           # nouvelle frappe
        self.attendre(lambda: ("arrêtée", "ancienne") in journal)
        self.attendre(lambda: f.count >= 3)
        self.assertTrue(all(e["name"].startswith("nouvelle") for e in f.entries))
        f.go(str(self.home / "Docs/Cours"))                            # changement de dossier
        self.assertFalse(f.searching)
        self.assertEqual(f.busyText, "")
        self.attendre(lambda: ("arrêtée", "nouvelle") in journal)
        for _ in range(20):                                            # rien d'une recherche arrêtée n'arrive après
            self.qapp.processEvents(); time.sleep(0.01)
        self.assertEqual(f.count, 0)
        self.assertEqual(f.title, "Cours")

    def test_limite_annoncee(self):
        core.RECHERCHE_MAX = 5
        core.search_iter = self.lente(n=50, pas=0.001)
        f = self.files()
        f.search("x")
        self.attendre(lambda: not f.searching)
        self.assertEqual(f.count, 5)
        self.assertEqual(f.message, "5 premiers résultats : précise ta recherche")


class AnnulerCorbeille(_Appli):
    def test_annuler_remet_exactement_ce_qui_vient_detre_jete(self):
        docs = self.home / "Docs"
        f = self.files()
        f.trash([str(docs / "b.txt")])                                 # une ancienne mise à la corbeille
        f.trash([str(docs / "rapport.pdf"), str(docs / "Cours")])
        self.assertEqual((f.undoCount, f.undoText), (2, "2 éléments mis à la corbeille"))
        self.assertFalse((docs / "rapport.pdf").exists())
        (docs / "rapport.pdf").write_text("nouveau")                   # la place a été reprise entre-temps
        f.undoTrash()
        self.assertEqual(f.undoCount, 0)
        self.assertTrue((docs / "Cours").is_dir())
        self.assertEqual((docs / "rapport.pdf").read_text(), "nouveau")           # jamais écrasé
        self.assertEqual((docs / "rapport (2).pdf").read_text(), "pdf")           # « garder les deux »
        self.assertFalse((docs / "b.txt").exists())                    # l'ancienne reste à la corbeille
        self.assertTrue((core.trash_dir() / "b.txt").exists())
        self.assertEqual(f.message, "2 éléments remis en place")
        f.undoTrash()                                                  # rien à refaire
        self.assertFalse((docs / "rapport (3).pdf").exists())

    def test_jeter_depuis_les_resultats_garde_annuler(self):
        # la recherche relancée après la mise à la corbeille ne dit rien : la pilule « Annuler » reste
        f = self.files(self.home)
        f.search("rapport")
        self.attendre(lambda: not f.searching)
        self.assertEqual(f.message, "1 résultat")
        messages = []
        f.messageChanged.connect(lambda: messages.append(f.message))
        f.trash([f.entries[0]["path"]])
        self.assertEqual(f.undoCount, 1)
        self.attendre(lambda: not f.searching)
        self.assertEqual((messages, f.count), ([], 0))
        f.undoTrash()
        self.attendre(lambda: not f.searching)
        self.assertEqual(f.count, 1)

    def test_echec_partiel_et_corbeille_videe(self):
        docs = self.home / "Docs"
        f = self.files()
        f.trash([str(docs / "b.txt"), str(docs / "absent.txt")])
        self.assertEqual(f.undoText, "1 élément mis à la corbeille (1 impossible)")
        f.emptyTrash()
        self.assertEqual(f.undoCount, 0)                               # plus rien à remettre en place
        f.trash([str(docs / "absent.txt")])
        self.assertEqual((f.undoCount, f.message), (0, "1 élément n'a pas pu aller à la corbeille"))


class Accueil(unittest.TestCase):
    # Sur SMOKY, /home est un lien vers /var/home : HOME=/home/smoky mais le chemin réel est /var/home/smoky.
    # v0.88 affichait alors « Système / var / home / smoky » au lieu de « Accueil ».
    def test_accueil_reconnu_derriere_un_lien(self):
        from PySide6.QtCore import QCoreApplication
        from smoky_fichiers.app import Files
        QCoreApplication.instance() or QCoreApplication([])
        d = Path(tempfile.mkdtemp())
        (d / "var/home/smoky/Documents").mkdir(parents=True)
        (d / "home").symlink_to(d / "var/home")
        ancien = os.environ.get("HOME")
        os.environ["HOME"] = str(d / "home/smoky")
        try:
            f = Files()
            self.assertEqual(f.title, "Accueil")
            self.assertEqual([c["name"] for c in f.crumbs], ["Accueil"])
            f.open(str(d / "home/smoky/Documents"))
            self.assertEqual([c["name"] for c in f.crumbs], ["Accueil", "Documents"])
        finally:
            os.environ["HOME"] = ancien


class Fenetre(Base):
    def test_capture(self):
        shot = os.environ.get("SMOKY_FICHIERS_CAPTURE") or str(self.d / "f.png")
        env = {**os.environ, "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / ".config"),
               "SMOKY_FICHIERS_SCREENSHOT": shot, "SMOKY_MULTI_INSTANCE": "1", "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": LIB}
        r = subprocess.run([sys.executable, "-m", "smoky_fichiers.app", str(self.home / "Docs")], env=env,
                           capture_output=True, text=True, timeout=90)
        log = "\n".join(l for l in (r.stdout + r.stderr).splitlines() if "propagateSizeHints" not in l)
        self.assertEqual(r.returncode, 0, log)
        self.assertNotRegex(log, r"(qml|QML).*(rror|Unable|nexpected)|TypeError|ReferenceError|Traceback", log)
        self.assertGreater(Path(shot).stat().st_size, 10000)
        # v1.02 : pas de pied de fenêtre vide : le panneau des emplacements descend jusqu'à la marge du bas (16 px)
        from PySide6.QtGui import QImage
        img = QImage(shot)
        h = img.height()
        self.assertEqual(img.pixelColor(130, h - 22).name(), img.pixelColor(130, h // 2).name(), "bande vide en bas")


if __name__ == "__main__":
    unittest.main()
