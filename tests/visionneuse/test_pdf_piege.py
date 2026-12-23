"""SMOKY VISIONNEUSE : page de PDF démesurée (v1.20). Une seule page de 10 × 14 400 points (fichier de 300 octets)
demandait une image de 1 600 × 2 304 000 pixels, 15 Go : le PC se figeait.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/visionneuse
"""
import os, sys, tempfile, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.environ.get("SMOKY_VISIONNEUSE_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-visionneuse")))
from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication
app = QGuiApplication.instance() or QGuiApplication([])
from smoky_visionneuse import app as visio


def pdf(dossier, w, h):
    objets = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
              f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 {w} {h}]>>".encode()]
    o, places = b"%PDF-1.4\n", []
    for i, x in enumerate(objets, 1):
        places.append(len(o))
        o += b"%d 0 obj" % i + x + b"endobj\n"
    table = b"".join(b"%010d 00000 n \n" % p for p in places)
    o += b"xref\n0 4\n0000000000 65535 f \n" + table + b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % len(o)
    f = Path(dossier) / "p.pdf"
    f.write_bytes(o)
    return visio.PdfFile(str(f))


class PageDemesuree(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name

    def test_memoire_bornee(self):
        for w, h in ((100, 3000), (0.001, 14400)):         # pas la page de 15 Go : elle emporterait la machine de test
            with self.subTest(page=(w, h)):
                p = pdf(self.d, w, h)
                self.assertTrue(p.ok)
                img = p.render(0, 1600)
                self.assertFalse(img.isNull())
                self.assertLessEqual(img.width() * img.height(), visio.PIXELS_MAX * 1.02)
                self.assertLessEqual(img.height(), visio.HAUTEUR_MAX * 1.02)
                self.assertLessEqual(max(b / a for a, b in p.sizes), 201)      # nombre de carreaux borné au zoom
                self.assertFalse(p.render(0, 10_000, QRect(0, 0, 1024, 1024)).isNull())

    def test_page_ordinaire_et_longue_page_inchangees(self):
        self.assertEqual(pdf(self.d, 595, 842).render(0, 1600).width(), 1600)
        self.assertEqual(pdf(self.d, 595, 5950).render(0, 1600).width(), 1600)      # page « infinie » de Notes


if __name__ == "__main__":
    unittest.main()
