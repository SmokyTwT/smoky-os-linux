"""SMOKY VISIONNEUSE (v1.13) : photos décodées en fond, orientées selon l'EXIF, réduites à ce que l'écran montre.

Avant : l'Image QML décodait la photo entière (50 Mpx → 286 Mo de pointe, mesuré) et Qt refusait en silence tout
décodage de plus de 256 Mo (scan de 9000 × 7500 en PNG → écran noir, sans message). Les images d'essai sont
fabriquées à la volée dans un dossier temporaire (aucun fichier lourd dans le dépôt).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/visionneuse
"""
import os, struct, subprocess, sys, tempfile, time, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_VISIONNEUSE_LIB", str(ROOT / "system/usr/lib/smoky-visionneuse"))
sys.path.insert(0, LIB)
from PySide6.QtCore import QBuffer, QByteArray, QIODevice  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QImageReader, QPainter  # noqa: E402

app = QGuiApplication.instance() or QGuiApplication([])
from smoky_visionneuse import app as visio  # noqa: E402
from doigts import attente, executer, regler  # noqa: E402
from smoky_visionneuse.app import Viewer, charger_photo, probleme_photo, taille_cible, taille_orientee  # noqa: E402

ROUGE, BLEU = QColor("#FF0000"), QColor("#0000FF")


def jpeg_tourne(path, orientation=6):
    """JPEG 400 × 200 (moitié gauche rouge, droite bleue) marqué « Orientation = 6 » dans l'EXIF, comme une photo
    de téléphone tenu en portrait : une fois orienté, il fait 200 × 400, rouge en haut, bleu en bas."""
    im = QImage(400, 200, QImage.Format_RGB32)
    im.fill(ROUGE)
    p = QPainter(im); p.fillRect(200, 0, 200, 200, BLEU); p.end()
    ba = QByteArray(); buf = QBuffer(ba); buf.open(QIODevice.WriteOnly); im.save(buf, "JPG", 95)
    data = bytes(ba)
    tiff = b"MM\x00*" + struct.pack(">IH", 8, 1) + struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0) + b"\0" * 4
    app1 = b"Exif\x00\x00" + tiff
    Path(path).write_bytes(data[:2] + b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + data[2:])


def image_unie(path, w, h, couleur="#336699", fmt="JPG"):
    im = QImage(w, h, QImage.Format_RGB888)
    im.fill(QColor(couleur))
    assert im.save(str(path), fmt, 80)


def proche(c1, c2, tol=40):
    return all(abs(a - b) <= tol for a, b in zip(c1.getRgb()[:3], c2.getRgb()[:3]))


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp())
        os.environ["XDG_DATA_HOME"] = str(cls.d / "data")
        jpeg_tourne(cls.d / "portrait.jpg")
        image_unie(cls.d / "grande.jpg", 6000, 4500)                      # 27 Mpx : 108 Mo décodée en entier
        image_unie(cls.d / "capture.png", 3000, 2000, "#6FD3A0", "PNG")   # PNG : pas de décodage réduit
        image_unie(cls.d / "petite.png", 320, 200, "#9FB8FF", "PNG")


class TailleCible(unittest.TestCase):
    def test_reduite_a_l_ecran_puis_au_zoom(self):
        # photo de 50 Mpx, Z13 (grand côté 1920 px physiques)
        self.assertEqual(taille_cible(8160, 6120, 1920), (1920, 1440))
        self.assertEqual(taille_cible(8160, 6120, 1920, 2), (3840, 2880))
        w, h = taille_cible(8160, 6120, 1920, 8)                          # bornée : 36 Mpx, côté ≤ 8192
        self.assertLessEqual(w * h, visio.PIXELS_MAX)
        self.assertLessEqual(max(w, h), visio.COTE_MAX)
        self.assertAlmostEqual(w / h, 8160 / 6120, places=2)

    def test_jamais_plus_grande_que_l_original_sauf_vectoriel(self):
        self.assertEqual(taille_cible(320, 200, 1920, 8), (320, 200))
        self.assertEqual(taille_cible(100, 50, 1920, 1, vectoriel=True), (1920, 960))

    def test_meme_taille_quelle_que_soit_l_orientation_de_l_ecran(self):
        # le carré suit le grand côté : la tablette pivotée (1200 × 1920) demande la même image (1920 × 1200)
        cote = lambda w, h: max(w, h)                                     # noqa: E731 (comme coteEcran du QML)
        self.assertEqual(taille_cible(4000, 3000, cote(1920, 1200)), taille_cible(4000, 3000, cote(1200, 1920)))

    def test_rien_a_montrer(self):
        self.assertEqual(taille_cible(0, 0, 1920), (0, 0))


class Exif(Base):
    def test_photo_de_telephone_droite(self):
        p = str(self.d / "portrait.jpg")
        self.assertEqual(QImageReader(p).size().width(), 400)            # fichier en paysage…
        self.assertEqual(taille_orientee(p), (200, 400))                  # … affiché en portrait
        im = charger_photo(p, 100, 200)
        self.assertEqual((im.width(), im.height()), (100, 200))
        self.assertTrue(proche(im.pixelColor(50, 20), ROUGE), im.pixelColor(50, 20).name())
        self.assertTrue(proche(im.pixelColor(50, 180), BLEU), im.pixelColor(50, 180).name())

    def test_infos_dans_le_sens_de_la_photo(self):
        v = Viewer(str(self.d / "portrait.jpg"))
        self.assertEqual((v.photoWidth, v.photoHeight), (200, 400))
        self.assertIn("200 × 400 px", v.info)


class Memoire(Base):
    def mesurer(self, code):
        """Pointe de mémoire (Mo) d'un décodage, dans un processus neuf pour ne pas compter le reste des tests."""
        script = (f"import resource, sys; sys.path.insert(0, {LIB!r})\n"
                  "from smoky_visionneuse import app as A\nfrom PySide6.QtGui import QImageReader\n"
                  "avant = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n" + code +
                  "\nprint(im.width(), im.height(), (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - avant) // 1024)")
        r = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        w, h, mo = (int(x) for x in r.stdout.split()[-3:])
        return w, h, mo

    def test_jpeg_decode_reduit_sans_la_photo_entiere(self):
        t = time.monotonic()
        w, h, mo = self.mesurer(f"im = A.charger_photo({str(self.d / 'grande.jpg')!r}, 1920, 1920)")
        self.assertEqual((w, h), (1920, 1440))
        self.assertLess(mo, 6000 * 4500 * 4 / 2**20 / 2, "pointe ≥ moitié du décodage complet (108 Mo)")
        self.assertLess(time.monotonic() - t, 20)

    def test_au_dela_de_la_limite_de_qt_on_affiche_quand_meme(self):
        # limite de Qt ramenée à 16 Mo (au lieu de 256) pour simuler un scan géant avec un petit fichier
        p = str(self.d / "capture.png")
        w, h, _ = self.mesurer(f"QImageReader.setAllocationLimit(16)\nim = QImageReader({p!r}).read()")
        self.assertEqual((w, h), (0, 0))                                  # l'ancienne lecture : rien
        w, h, _ = self.mesurer(f"QImageReader.setAllocationLimit(16)\nim = A.charger_photo({p!r}, 1920, 1920)")
        self.assertEqual((w, h), (1920, 1280))

    def test_budget_depasse_refuse_avec_un_message(self):
        ancien = visio.BUDGET_DECODAGE_MO
        visio.BUDGET_DECODAGE_MO = 16                                     # le PNG de 24 Mo ne rentre plus
        try:
            self.assertIn("trop grande", probleme_photo(str(self.d / "capture.png")))
            self.assertTrue(charger_photo(str(self.d / "capture.png"), 1920, 1920).isNull())
            v = Viewer(str(self.d / "capture.png"))
            self.assertIn("trop grande", v.message)
            self.assertEqual(v.sourcePhoto(1920, 1), "")
            # le JPEG se décode directement réduit : le budget ne le concerne pas
            self.assertEqual(probleme_photo(str(self.d / "grande.jpg")), "")
            self.assertFalse(charger_photo(str(self.d / "grande.jpg"), 1920, 1920).isNull())
        finally:
            visio.BUDGET_DECODAGE_MO = ancien


class Illisibles(Base):
    def test_fichier_abime(self):
        (self.d / "abime.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 40)
        v = Viewer(str(self.d / "abime.png"))
        self.assertIn("illisible", v.message)
        self.assertEqual(v.sourcePhoto(1920, 1), "")

    def test_format_sans_greffon_ou_abime_toujours_explique(self):
        (self.d / "iphone.heic").write_bytes(b"\0\0\0\x18ftypheic" + b"\0" * 64)
        v = Viewer(str(self.d / "iphone.heic"))
        self.assertEqual(v.kind, "image")
        self.assertRegex(v.message, r"HEIC non pris en charge|illisible")


class Sources(Base):
    def test_detail_seulement_si_plus_fin(self):
        v = Viewer(str(self.d / "petite.png"))
        self.assertEqual(v.sourcePhoto(1920, 1), v.sourcePhoto(1920, 8))  # déjà entière : pas de second décodage
        v = Viewer(str(self.d / "grande.jpg"))
        base, detail = v.sourcePhoto(1920, 1), v.sourcePhoto(1920, 4)
        self.assertTrue(base.endswith("/1920x1440"), base)
        self.assertTrue(detail.endswith("/6000x4500"), detail)
        self.assertEqual(visio.PhotoProvider(v).requestImage(base.split("photo/")[1], None, None).width(), 1920)


class Fenetre(Base):
    """La fenêtre QML elle-même (dans ce processus) : orientation visible, étage « détail » chargé puis libéré."""

    def attendre(self, cond, delai=15):
        fin = time.monotonic() + delai
        while time.monotonic() < fin:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        return cond()

    @staticmethod
    def pret(image):
        """Image.status === Image.Ready (PySide ne sait pas convertir l'énumération : on la lit en QML)."""
        from PySide6.QtQml import QQmlEngine, QQmlExpression
        return QQmlExpression(QQmlEngine.contextForObject(image), image, "status === Image.Ready").evaluate()[0]

    def ouvrir(self, nom):
        v = Viewer(str(self.d / nom))
        engine = visio.moteur(v)
        root = engine.rootObjects()[0]

        def fermer():                                      # la fenêtre et le moteur partent avant le Viewer
            executer(root, "o.close()"); attente()
            engine.deleteLater(); attente()                 # jamais shiboken6.delete() (voir doigts.py)
        self.addCleanup(fermer)
        self.viewer = v
        return root

    def test_photo_de_telephone_affichee_droite(self):
        root = self.ouvrir("portrait.jpg")
        base = root.findChild(object, "photoBase")
        self.assertTrue(self.attendre(lambda: self.pret(base)), "photo jamais chargée")
        photo = root.findChild(object, "photo")
        self.assertGreater(photo.property("height"), photo.property("width"))   # portrait
        self.attendre(lambda: False, 0.3)                                       # une image rendue
        shot = visio._smoky_ui().fenetre(root).grabWindow()             # même capture que le mode capture
        x, y, w, h = (photo.property(n) for n in ("x", "y", "width", "height"))
        cx, haut, bas = int(x + w / 2), int(y + h * 0.3), int(y + h * 0.85)  # sous la barre du haut
        self.assertTrue(proche(shot.pixelColor(cx, haut), ROUGE), shot.pixelColor(cx, haut).name())
        self.assertTrue(proche(shot.pixelColor(cx, bas), BLEU), shot.pixelColor(cx, bas).name())

    def test_zoom_charge_le_detail_puis_le_libere(self):
        root = self.ouvrir("grande.jpg")
        vue, base, detail = (root.findChild(object, n) for n in ("vuePhoto", "photoBase", "photoDetail"))
        self.assertTrue(self.attendre(lambda: self.pret(base)))
        self.assertEqual(detail.property("source").toString(), "")             # vue entière : un seul étage
        largeur_base = base.property("sourceSize").width()
        self.assertLess(largeur_base, 6000)
        regler(vue, "scaleF", 4.0)
        self.assertTrue(self.attendre(lambda: self.pret(detail)), "détail jamais chargé")
        self.assertGreater(detail.property("sourceSize").width(), largeur_base)
        self.assertTrue(detail.property("visible"))
        regler(vue, "scaleF", 1.0)
        self.assertTrue(self.attendre(lambda: detail.property("source").toString() == ""), "détail gardé en mémoire")


if __name__ == "__main__":
    unittest.main()
