"""SMOKY VISIONNEUSE : photos voisines, rotation, PDF (pages, rendu), corbeille restaurable, fenêtre.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/visionneuse
"""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_VISIONNEUSE_LIB", str(ROOT / "system/usr/lib/smoky-visionneuse"))
sys.path.insert(0, LIB)
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QColor, QPdfWriter, QPageSize
from PySide6.QtCore import QRectF
app = QGuiApplication.instance() or QGuiApplication([])
from smoky_visionneuse.app import Viewer, PdfFile


def make_pdf(path, pages=3):
    w = QPdfWriter(str(path))
    w.setPageSize(QPageSize(QPageSize.A4))
    p = QPainter(w)
    for i in range(pages):
        if i:
            w.newPage()
        p.drawText(QRectF(200, 200, 4000, 400), f"Page {i + 1}")
    p.end()


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        os.environ["XDG_DATA_HOME"] = str(self.d / "data")
        for n, c in (("b.png", "#9FB8FF"), ("a.jpg", "#FF6A45"), ("c.webp", "#6FD3A0")):
            im = QImage(320, 200, QImage.Format_RGB32); im.fill(QColor(c)); im.save(str(self.d / n))
        (self.d / "notes.txt").write_text("pas une image")
        make_pdf(self.d / "cours.pdf")


class Demarrage(Base):
    def test_qtpdf_charge_au_premier_pdf_seulement(self):
        code = ("import sys\nfrom PySide6.QtGui import QGuiApplication\na = QGuiApplication([])\n"
                "from smoky_visionneuse.app import Viewer\nv = Viewer(sys.argv[1] + '/b.png')\n"
                "avant = 'PySide6.QtPdf' in sys.modules\nv.load(sys.argv[1] + '/cours.pdf')\n"
                "print(avant, v.pageCount, v.pdf.render(0, 300).width())")
        r = subprocess.run([sys.executable, "-c", code, str(self.d)], env=dict(os.environ, PYTHONPATH=LIB, HOME=str(self.d)),
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.split(), ["False", "3", "300"], r.stderr[-1500:])


class Photos(Base):
    def test_voisines_triees_et_navigation(self):
        v = Viewer(str(self.d / "b.png"))
        self.assertEqual((v.kind, v.index, v.total), ("image", 1, 4))   # a.jpg, b.png, c.webp, cours.pdf
        v.next(); self.assertEqual(v.name, "c.webp")
        v.prev(); v.prev(); self.assertEqual(v.name, "a.jpg")
        v.prev(); self.assertEqual(v.name, "cours.pdf")                  # boucle
        self.assertIn("320 × 200 px", Viewer(str(self.d / "a.jpg")).info)

    def test_rotation(self):
        v = Viewer(str(self.d / "a.jpg"))
        for exp in (90, 180, 270, 0):
            v.rotate(); self.assertEqual(v.rotation, exp)

    def test_format_refuse(self):
        v = Viewer(str(self.d / "notes.txt"))
        self.assertEqual(v.kind, "")
        self.assertIn("non pris en charge", v.message)

    def test_corbeille_restaurable_et_suivante(self):
        v = Viewer(str(self.d / "a.jpg"))
        v.trash()
        self.assertFalse((self.d / "a.jpg").exists())
        self.assertTrue((self.d / "data/Trash/info/a.jpg.trashinfo").exists())
        self.assertEqual(v.name, "b.png")


class Pdf(Base):
    def test_pages_et_rendu(self):
        v = Viewer(str(self.d / "cours.pdf"))
        self.assertEqual((v.kind, v.pageCount), ("pdf", 3))
        self.assertAlmostEqual(v.pageRatios[0], 297 / 210, places=2)        # A4 portrait
        img = v.pdf.render(1, 600)
        self.assertEqual(img.width(), 600)
        self.assertGreater(img.height(), 800)
        self.assertTrue(img.pixelColor(5, 5).lightness() > 240)             # fond blanc
        self.assertTrue(v.pdf.render(7, 600).isNull())                      # page inexistante

    def test_pdf_abime(self):
        (self.d / "abime.pdf").write_bytes(b"%PDF-1.4 n'importe quoi")
        v = Viewer(str(self.d / "abime.pdf"))
        self.assertEqual(v.pageCount, 0)
        self.assertIn("ne peut pas", v.message)


class Fenetre(Base):
    def capture(self, name):
        shot = os.environ.get("SMOKY_VISIONNEUSE_CAPTURE")
        shot = shot.replace(".png", f"-{Path(name).stem}.png") if shot else str(self.d / f"{name}.png")
        env = {**os.environ, "SMOKY_VISIONNEUSE_SCREENSHOT": shot, "PYTHONPATH": LIB, "HOME": str(self.d)}
        r = subprocess.run([sys.executable, "-m", "smoky_visionneuse.app", str(self.d / name)], env=env,
                           capture_output=True, text=True, timeout=90)
        log = "\n".join(l for l in (r.stdout + r.stderr).splitlines() if "propagateSizeHints" not in l)
        self.assertEqual(r.returncode, 0, log)
        self.assertNotRegex(log, r"(qml|QML).*(rror|Unable|nexpected|Cannot)|TypeError|ReferenceError|Traceback", log)
        self.assertGreater(Path(shot).stat().st_size, 5000)

    def test_photo(self):
        self.capture("a.jpg")

    def test_pdf(self):
        self.capture("cours.pdf")


if __name__ == "__main__":
    unittest.main()
