"""Fichiers au repos : lsblk n'est lancé que si quelque chose a changé (disque, montage, étiquette).

Avant : un « lsblk » toutes les 4 s tant que Fichiers était ouvert, même réduit ou derrière un jeu (mesuré dans le
conteneur : ≈ 1 réveil/s pour Fichiers, plus un processus de 3 ms à chaque fois).
    QT_QPA_PLATFORM=offscreen python3 tests/lancer.py discover -s tests/fichiers
"""
import os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.environ.get("SMOKY_FICHIERS_LIB", str(ROOT / "system/usr/lib/smoky-fichiers")))
from PySide6.QtGui import QGuiApplication  # noqa: E402
from smoky_fichiers import app as A  # noqa: E402

CLE = {"dev": "/dev/sda1", "label": "CLE", "mountpoint": ""}


class LsblkSeulementSiChangement(unittest.TestCase):
    def setUp(self):
        self.app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        (self.d / "proc/self").mkdir(parents=True)
        (self.d / "udev").mkdir()
        (self.d / "proc/partitions").write_text("259 0 1000 nvme0n1\n")
        (self.d / "proc/self/mountinfo").write_text("22 1 0:20 / / ro\n")
        self.lances, self.disques = [], []

        def scan(files):
            self.lances.append(files)            # les fenêtres des autres essais vivent encore : comptées à part
            return [dict(x) for x in self.disques]
        for p in (mock.patch.object(A.Files, "_scan_drives", scan),
                  mock.patch.object(A, "TEMOINS", (self.d / "proc/partitions", self.d / "proc/self/mountinfo")),
                  mock.patch.object(A, "UDEV", self.d / "udev"),
                  mock.patch.dict(os.environ, HOME=str(self.d), XDG_CONFIG_HOME=str(self.d / "cfg"),
                                  XDG_DATA_HOME=str(self.d / "data"))):
            p.start()
            self.addCleanup(p.stop)
        self.f = A.Files(str(self.d))
        self.addCleanup(self.f._drive_timer.stop)
        self.f._drive_timer.setInterval(20)
        self.vus = []
        self.f.placesChanged.connect(lambda: self.vus.append(1))

    def tours(self):
        """Plusieurs passages du vrai minuteur ; rend combien de fois lsblk a été lancé."""
        self.lances.clear()
        fin = time.monotonic() + 0.4
        while time.monotonic() < fin:
            self.app.processEvents()
            time.sleep(0.005)
        return sum(f is self.f for f in self.lances)

    def test_rien_ne_change_aucun_lsblk(self):
        self.assertEqual(self.tours(), 0)

    def test_cle_branchee_montee_puis_retiree(self):
        self.disques = [CLE]
        (self.d / "proc/partitions").write_text("259 0 1000 nvme0n1\n8 1 500 sda1\n")
        self.assertEqual(self.tours(), 1)
        self.assertEqual([x["label"] for x in self.f.drives], ["CLE"])
        self.disques = [{**CLE, "mountpoint": "/run/media/s/CLE"}]
        (self.d / "proc/self/mountinfo").write_text("22 1 0:20 / / ro\n90 22 8:1 / /run/media/s/CLE rw\n")
        self.assertEqual(self.tours(), 1)
        self.assertEqual(self.f.drives[0]["mountpoint"], "/run/media/s/CLE")
        self.disques = []
        (self.d / "proc/partitions").write_text("259 0 1000 nvme0n1\n")
        self.assertEqual(self.tours(), 1)
        self.assertEqual(self.f.drives, [])
        self.assertEqual(len(self.vus), 3)

    def test_etiquette_connue_apres_coup(self):
        """udev lit l'étiquette un peu après l'arrivée du disque, et la relit après un formatage."""
        self.disques = [CLE]
        (self.d / "udev/b8:1").write_text("E:ID_FS_LABEL=CLE\n")
        self.assertEqual(self.tours(), 1)
        self.assertEqual(len(self.f.drives), 1)

    def test_temoins_illisibles_comme_avant(self):
        """Sans /proc/partitions ni mountinfo, on ne sait pas : lsblk à chaque passage."""
        (self.d / "proc/partitions").unlink()
        self.tours()
        self.assertGreater(self.tours(), 2)


class LsblkEnEchec(unittest.TestCase):
    def test_nouvel_essai_au_passage_suivant(self):
        app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
        self.assertIsNotNone(app)
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, HOME=d, XDG_CONFIG_HOME=d, XDG_DATA_HOME=d), \
                mock.patch("subprocess.run", side_effect=OSError("occupé")) as run:
            f = A.Files(d)
            self.addCleanup(f._drive_timer.stop)
            n = run.call_count
            f._veiller_disques()
            self.assertGreater(run.call_count, n)


if __name__ == "__main__":
    unittest.main()
