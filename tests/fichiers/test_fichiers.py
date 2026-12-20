"""SMOKY FICHIERS : opérations (jamais d'écrasement, corbeille freedesktop), disques (NTFS en lecture seule), fenêtre.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/fichiers
"""
import json, os, subprocess, sys, tempfile, unittest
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


class Disques(unittest.TestCase):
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
