"""SMOKY VISIONNEUSE (Rust, v1.28) : ce que l'atelier dessine, comparé à Qt, et les fichiers piégés. Les gestes, le clavier, le diaporama et la
présentation sont éprouvés sur la vraie fenêtre par « cargo test -p smoky-visionneuse ».

Programme : SMOKY_VISIONNEUSE, sinon celui qui vient d'être construit, sinon celui du système.
"""
import os, resource, shutil, struct, subprocess, sys, tempfile, time, unittest, zlib
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSize, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPageSize, QPainter, QPdfWriter  # noqa: E402

RACINE = Path(__file__).resolve().parents[2]
_construits = [RACINE / "target" / p / "smoky-visionneuse" for p in ("debug", "release")]
PROG = os.environ.get("SMOKY_VISIONNEUSE") or max((str(p) for p in _construits if p.is_file()), default=None, key=os.path.getmtime) \
    or shutil.which("smoky-visionneuse")
if not PROG:
    raise RuntimeError("smoky-visionneuse pas construit : cargo build -p smoky-visionneuse")
app = QGuiApplication.instance() or QGuiApplication([])


def objets(*o):
    """Un PDF, un objet par argument ; le premier est le catalogue"""
    r, places = b"%PDF-1.7\n", []
    for i, x in enumerate(o, 1):
        places.append(len(r))
        r += b"%d 0 obj\n" % i + (x if isinstance(x, bytes) else x.encode()) + b"\nendobj\n"
    t = len(r)
    r += b"xref\n0 %d\n0000000000 65535 f \n" % (len(o) + 1) + b"".join(b"%010d 00000 n \n" % p for p in places)
    return r + b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(o) + 1, t)


def flux(contenu, dico=""):
    c = contenu if isinstance(contenu, bytes) else contenu.encode()
    return f"<<{dico}/Length {len(c)}>>stream\n".encode() + c + b"\nendstream"


def page(l, h, contenu="", ressources="", *autres):
    return objets("<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[3 0 R]/Count 1>>",
                  f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 {l} {h}]/Contents 4 0 R/Resources<<{ressources}>>>>", flux(contenu), *autres)


class Dessiner(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)

    def fichier(self, nom, contenu):
        (self.d / nom).write_bytes(contenu)
        return self.d / nom

    def dessiner(self, f, largeur=900, page=0, attendu=0):
        """L'image, et ce que le programme en a dit"""
        sortie = self.d / "sortie.png"
        sortie.unlink(missing_ok=True)
        r = subprocess.run([PROG, "--page", str(f), str(page), str(largeur), str(sortie)], capture_output=True, text=True, timeout=90,
                           env={**os.environ, "HOME": str(self.d)})
        self.assertEqual(r.returncode, attendu, r.stderr)
        return QImage(str(sortie)).convertToFormat(QImage.Format_RGB888) if not attendu else None, r.stdout + r.stderr


def differents(a, b, bloc=12):
    """Part des blocs de 12 px dont la couleur moyenne s'écarte de plus de 32 sur 255 : l'anticrénelage ne compte pas"""
    t = QSize(a.width() // bloc, a.height() // bloc)
    a, b = (i.scaled(t, Qt.IgnoreAspectRatio, Qt.SmoothTransformation) for i in (a, b))
    n = sum(max(abs(x - y) for x, y in zip(QColor(a.pixel(i, j)).getRgb(), QColor(b.pixel(i, j)).getRgb())) > 32
            for i in range(t.width()) for j in range(t.height()))
    return 100 * n / (t.width() * t.height())


class Fidelite(Dessiner):
    def test_comme_qt(self):
        """Texte à polices incorporées, dégradé, traits, transparence, image : une page de cours faite par Qt."""
        try:
            from PySide6.QtPdf import QPdfDocument
        except ImportError:
            self.skipTest("QtPdf absent")
        f = self.d / "cours.pdf"
        w = QPdfWriter(str(f))
        w.setPageSize(QPageSize(QPageSize.A4))
        w.setPageMargins(QMarginsF(0, 0, 0, 0))
        w.setResolution(72)
        p = QPainter(w)
        p.setFont(QFont("DejaVu Sans", 20))
        p.drawText(60, 80, "Séries entières : rayon de convergence")
        p.setFont(QFont("DejaVu Sans", 10))
        for i in range(20):
            p.drawText(60, 120 + 16 * i, f"{i + 1}. Si |z| < R, la série converge absolument ; ∑ aₙzⁿ ≤ ε")
        g = QLinearGradient(60, 0, 400, 0)
        g.setColorAt(0, QColor("#203080"))
        g.setColorAt(1, QColor("#ff6a45"))
        p.fillRect(QRectF(60, 460, 340, 80), g)
        p.setBrush(QColor(30, 160, 90, 110))
        p.drawEllipse(QPointF(300, 540), 90, 60)
        im = QImage(64, 64, QImage.Format_RGB32)
        im.fill(QColor("#8040c0"))
        p.drawImage(QRectF(420, 460, 100, 100), im)
        p.end()
        d = QPdfDocument()
        d.load(str(f))
        nous, _ = self.dessiner(f)
        qt = QImage(nous.size(), QImage.Format_RGB888)
        qt.fill(Qt.white)
        p = QPainter(qt)
        p.drawImage(0, 0, d.render(0, nous.size()))
        p.end()
        self.assertLess(differents(nous, qt), 1)

    def test_surligneur_laisse_lire_le_texte(self):
        """Fusion « Multiply » dans un groupe de transparence, comme l'écrivent les surligneurs : hayro la peindrait par-dessus le texte.
        La page passe à poppler."""
        contenu = "0 0 0 rg 60 60 80 30 re f /X Do"
        f = self.fichier("s.pdf", page(200, 150, contenu, "/XObject<</X 5 0 R>>",
                                       flux("/G gs 1 0.9 0.2 rg 40 40 120 70 re f", "/Type/XObject/Subtype/Form/BBox[0 0 200 150]/Group<</S/Transparency>>"
                                            "/Resources<</ExtGState<</G<</BM/Multiply>>>>>>")))
        i, _ = self.dessiner(f, 400)
        self.assertLess(QColor(i.pixel(200, 150)).lightness(), 40, "le texte est caché par le surligneur")
        self.assertGreater(QColor(i.pixel(100, 100)).red(), 200)

    def test_page_tournee_et_zone_recadree(self):
        o = objets("<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[3 0 R]/Count 1>>",
                   "<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 400]/CropBox[100 100 300 200]/Rotate 90/Contents 4 0 R/Resources<<>>>>",
                   flux("1 0 0 rg 100 100 100 100 re f"))
        i, _ = self.dessiner(self.fichier("r.pdf", o), 300)
        self.assertEqual((i.width(), i.height()), (300, 600))
        self.assertEqual(QColor(i.pixel(150, 100)).getRgb()[:3], (255, 0, 0))
        self.assertEqual(QColor(i.pixel(150, 500)).getRgb()[:3], (255, 255, 255))


class Pieges(Dessiner):
    def test_page_demesuree(self):
        """300 octets demandaient une image de 15 Go (v1.20)."""
        for l, h in ((10, 14400), (0.001, 14400), (100, 3000)):
            with self.subTest(page=(l, h)):
                i, _ = self.dessiner(self.fichier("p.pdf", page(l, h)), 1600)
                self.assertLessEqual(i.width() * i.height(), 36_000_000 * 1.02)
                self.assertLessEqual(i.height(), 16384 * 1.02)
        self.assertEqual(self.dessiner(self.fichier("p.pdf", page(595, 5950)), 1600)[0].width(), 1600)     # page « infinie » de Notes

    def test_boucles_et_bombes(self):
        """Un dessin qui s'appelle lui-même, 2 Go de zéros compressés, des octets au hasard : une réponse, vite, sans rien emporter."""
        bombe = zlib.compress(b"\0" * (64 << 20), 9)
        for nom, contenu in (
                ("boucle", page(200, 200, "/X Do", "/XObject<</X 5 0 R>>",
                                flux("/X Do /X Do", "/Type/XObject/Subtype/Form/BBox[0 0 9 9]/Resources<</XObject<</X 5 0 R>>>>"))),
                ("bombe", page(200, 200, "/I Do", "/XObject<</I 5 0 R>>",
                               flux(bombe, "/Type/XObject/Subtype/Image/Width 60000/Height 60000/ColorSpace/DeviceRGB/BitsPerComponent 8/Filter/FlateDecode"))),
                ("coupe", page(200, 200, "0 0 100 100 re f")[:-120])):
            with self.subTest(fichier=nom):
                t = time.monotonic()
                r = subprocess.run([PROG, "--page", str(self.fichier(nom + ".pdf", contenu)), "0", "400", str(self.d / "x.png")],
                                   capture_output=True, text=True, timeout=90)
                self.assertIn(r.returncode, (0, 1), r.stderr)
                self.assertLess(time.monotonic() - t, 60)
                self.assertLess(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss, 3_200_000)

    def test_refus_expliques(self):
        for nom, contenu, message in (("a.pdf", b"%PDF-1.4 rien", "Ce PDF ne peut pas être affiché (protégé ou abîmé)"),
                                      ("a.jpg", b"\xff\xd8\xff\xe0 pas une photo", "Image illisible (fichier abîmé ou incomplet)"),
                                      ("a.png", b"", "Image illisible (fichier abîmé ou incomplet)"),
                                      ("a.svg", b"<svg", "Image illisible (fichier abîmé ou incomplet)")):
            with self.subTest(fichier=nom):
                self.assertIn(message, self.dessiner(self.fichier(nom, contenu), attendu=1)[1])

    def test_image_trop_grande(self):
        """Un PNG de 60 000 × 60 000 annoncé dans quelques octets : refusé avant d'être décodé."""
        bloc = lambda t, c: struct.pack(">I", len(c)) + t + c + struct.pack(">I", zlib.crc32(t + c))  # noqa: E731
        png = b"\x89PNG\r\n\x1a\n" + bloc(b"IHDR", struct.pack(">IIBBBBB", 60000, 60000, 8, 6, 0, 0, 0)) + bloc(b"IDAT", b"x") + bloc(b"IEND", b"")
        self.assertIn("Image trop grande : 3600 Mpx en PNG", self.dessiner(self.fichier("g.png", png), attendu=1)[1])

    def test_dessin_svg_ne_lit_aucun_fichier(self):
        secret = QImage(20, 20, QImage.Format_RGB32)
        secret.fill(QColor("red"))
        secret.save(str(self.d / "secret.png"))
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="100" height="100">'
               f'<image xlink:href="{self.d}/secret.png" width="100" height="100"/><image href="secret.png" width="100" height="100"/></svg>')
        i, _ = self.dessiner(self.fichier("d.svg", svg.encode()), 200)
        self.assertNotEqual(QColor(i.pixel(100, 100)).getRgb()[:3], (255, 0, 0))

    def test_rien_pris_dans_le_dossier_courant(self):
        """pdftoppm, pdfinfo, heif-dec viennent du système, pas du zip où se trouve le PDF."""
        (self.d / "pdfinfo").write_text("#!/bin/sh\ntouch pris\n")
        (self.d / "pdfinfo").chmod(0o755)
        f = self.fichier("-rien.pdf", b"%PDF-1.4 rien")
        subprocess.run([PROG, "--page", f.name, "0", "400", "x.png"], cwd=self.d, capture_output=True, timeout=90)
        self.assertFalse((self.d / "pris").exists())


class Photos(Dessiner):
    def photo(self, nom, l, h, orientation=1):
        """Gauche rouge, droite bleue ; orientation EXIF pour un JPEG"""
        i = QImage(l, h, QImage.Format_RGB32)
        i.fill(QColor("blue"))
        p = QPainter(i)
        p.fillRect(0, 0, l // 2, h, QColor("red"))
        p.end()
        f = self.d / nom
        self.assertTrue(i.save(str(f), quality=95), nom)
        if orientation > 1:
            exif = b"Exif\0\0MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01" + struct.pack(">HH", orientation, 0) + b"\0\0\0\0"
            o = f.read_bytes()
            f.write_bytes(o[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + o[2:])
        return f

    def test_formats(self):
        for ext in ("png", "jpg", "webp", "bmp", "tiff"):
            with self.subTest(format=ext):
                try:
                    f = self.photo("p." + ext, 600, 400)
                except AssertionError:
                    self.skipTest(f"ce Qt n'écrit pas {ext}")
                i, dit = self.dessiner(f, 300)
                self.assertIn("photo 600 400", dit)
                self.assertEqual((i.width(), i.height()), (300, 200))
                self.assertGreater(QColor(i.pixel(20, 100)).red(), 240)
                self.assertGreater(QColor(i.pixel(280, 100)).blue(), 240)
        i, _ = self.dessiner(self.photo("p.png", 600, 400), 5000)
        self.assertEqual((i.width(), i.height()), (600, 400), "jamais plus grande que l'original")

    def test_photo_de_telephone_droite(self):
        """Les huit orientations EXIF, comme Qt les affiche."""
        from PySide6.QtGui import QImageReader
        for o in range(1, 9):
            with self.subTest(orientation=o):
                f = self.photo("t.jpg", 600, 400, o)
                r = QImageReader(str(f))
                r.setAutoTransform(True)
                qt = r.read()
                nous, dit = self.dessiner(f, 5000)
                self.assertEqual(nous.size(), qt.size())
                self.assertIn(f"photo {qt.width()} {qt.height()}", dit)
                self.assertLess(differents(nous, qt.convertToFormat(QImage.Format_RGB888)), 1)

    def test_heic_par_libheif(self):
        enc = shutil.which("heif-enc")
        if not enc or not shutil.which("heif-dec"):
            self.skipTest("outils de libheif absents")
        f = self.d / "p.avif"
        if subprocess.run([enc, "-A", str(self.photo("p.png", 600, 400)), "-o", str(f)], capture_output=True).returncode:
            self.skipTest("ce libheif n'écrit pas l'AVIF")
        i, _ = self.dessiner(f, 300)
        self.assertEqual((i.width(), i.height()), (300, 200))
        self.assertGreater(QColor(i.pixel(20, 100)).red(), 230)


SERVICE = """
import subprocess, sys, time
from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QTimer, Slot
from PySide6.QtDBus import QDBusConnection
app = QCoreApplication([])
class Verrou(QObject):
    recus = []
    @Slot(str, str, result="uint")
    def Inhibit(self, appli, raison):
        self.recus.append((appli, raison)); return 7
v = Verrou(); bus = QDBusConnection.sessionBus()
assert bus.registerObject("/org/freedesktop/ScreenSaver", "org.freedesktop.ScreenSaver", v, QDBusConnection.ExportAllSlots)
assert bus.registerService("org.freedesktop.ScreenSaver")
def clients():
    b = QEventLoop(); QTimer.singleShot(100, b.quit); b.exec()
    return {n for n in bus.interface().call("ListNames").arguments()[0] if n.startswith(":")}
def attendre(f):
    fin = time.monotonic() + 10
    while not f() and time.monotonic() < fin: pass
    assert f(), (v.recus, clients())
avant = clients()
p = subprocess.Popen([sys.argv[1], "--eveil"], stdin=subprocess.PIPE)
attendre(lambda: clients() and v.recus == [("SMOKY VISIONNEUSE", "Diaporama en cours")])
for _ in range(5): assert len(clients() - avant) == 1, "la connexion doit vivre autant que la lecture"
p.stdin.write(b"\\n"); p.stdin.flush()
attendre(lambda: clients() == avant)
assert p.poll() is None
p.stdin.close(); p.wait(10)
assert len(v.recus) == 1
print("BUS-OK")
"""


class Ecran(unittest.TestCase):
    @unittest.skipUnless(shutil.which("dbus-run-session"), "dbus-run-session absent")
    def test_sur_un_vrai_bus_la_connexion_ne_vit_que_pendant_la_lecture(self):
        """KDE (kscreenlocker) et PowerDevil oublient la demande dès que la connexion qui l'a faite disparaît."""
        r = subprocess.run(["dbus-run-session", "--", sys.executable, "-c", SERVICE, PROG], capture_output=True, text=True, timeout=90)
        self.assertIn("BUS-OK", r.stdout, r.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
