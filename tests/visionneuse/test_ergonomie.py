"""SMOKY VISIONNEUSE : photo et PDF aux noms longs, de la largeur minimale (560 px) à 1180 px, deux polices
(v0.97, détecteur partagé smoky_ui.capture). Audit v0.97 : à 560 px « Plein écran » sortait de la fenêtre (PDF) et
« 1 / 4 · 1600 × 1000 px · … » était coupé ; à 770 px, infos du PDF coupées. Barre sur deux lignes si étroite.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/visionneuse
"""
import os, re, subprocess, sys, tempfile, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_VISIONNEUSE_LIB", str(ROOT / "system/usr/lib/smoky-visionneuse"))
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))
from smoky_ui.capture import DEFAUTS  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPageSize, QPainter, QPdfWriter  # noqa: E402
from PySide6.QtCore import QRectF  # noqa: E402

app = QGuiApplication.instance() or QGuiApplication([])
_FONTS = ROOT / "system/usr/share/fonts/smoky"
FONTS = {"SMOKY_FONTS_DIR": str(_FONTS)} if _FONTS.is_dir() else {}
MINI = int(re.search(r"minimumWidth:\s*(\d+)", (Path(LIB) / "smoky_visionneuse/main.qml").read_text()).group(1))
PHOTO = "Capture d'écran du tableau – cours d'analyse numérique du 15 décembre 2026 (2).png"
PDF = "Polycopié d'analyse numérique – chapitre 4 (version corrigée).pdf"


class Ergonomie(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp())
        im = QImage(1600, 1000, QImage.Format_RGB32); im.fill(QColor("#334455"))
        for n in (PHOTO, "photo1.png", "photo2.png", "photo3.png"):
            im.save(str(cls.d / n))
        w = QPdfWriter(str(cls.d / PDF)); w.setPageSize(QPageSize(QPageSize.A4))
        p = QPainter(w)
        for i in range(3):
            if i:
                w.newPage()
            p.drawText(QRectF(200, 200, 4000, 400), f"Page {i + 1}")
        p.end()

    def ouvrir(self, fichier, largeur, police):
        shot = self.d / f"v-{largeur}-{police}.png"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=LIB, HOME=str(self.d),
                   XDG_DATA_HOME=str(self.d / "data"), SMOKY_VISIONNEUSE_SCREENSHOT=str(shot),
                   SMOKY_VISIONNEUSE_WIDTH=str(largeur), SMOKY_POLICE=police, **FONTS)
        r = subprocess.run([sys.executable, "-m", "smoky_visionneuse.app", str(self.d / fichier)], env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        shot.unlink()
        return [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]

    def test_photo_et_pdf_sans_defaut(self):
        for fichier in (PHOTO, PDF):
            for largeur in (MINI, 760, 770, 1180):     # 760 / 770 : demi-écran du Z13 (v1.13)
                for police in ("maquette", "classique"):
                    with self.subTest(fichier=fichier[-4:], largeur=largeur, police=police):
                        self.assertEqual(self.ouvrir(fichier, largeur, police), [])


if __name__ == "__main__":
    unittest.main()
