"""SMOKY VISIONNEUSE — photos et PDF (cours, sujets, polycopiés), au doigt.

Images : zoom à deux doigts / double toucher, glisser pour la suivante, rotation à l'affichage seulement (le
         fichier n'est jamais réécrit), diaporama, corbeille.
         Décodées en fond, orientées selon l'EXIF et réduites à ce que l'écran montre (v1.13) : une photo de
         50 Mpx n'occupe plus 200 Mo, un scan au-delà de la limite de Qt (256 Mo) ne donne plus un écran noir.
PDF    : pages rendues par QtPdf (sinon par pdftoppm de poppler), défilement vertical, zoom ancré sous les doigts,
         aller à une page. Au zoom, seuls les carreaux visibles sont dessinés à pleine résolution. Rouvert, un PDF
         revient où on en était (~/.local/state/smoky/visionneuse-positions.json, jamais dans le PDF).
         F5 ou « Présenter » : une page entière à la fois, ici ou sur un écran externe (Presentation.qml, v1.21).
"""
from __future__ import annotations

import importlib
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import Property, QObject, QRect, QSize, QTimer, QUrl, Signal, Slot, Qt
from PySide6.QtGui import (QFont, QFontDatabase, QGuiApplication, QIcon, QImage, QImageIOHandler,
                           QImageReader)
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickImageProvider

HERE = Path(__file__).resolve().parent
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".tif", ".tiff", ".avif", ".heic"}
PDF_EXT = {".pdf"}

# Photos (v1.13) : on ne garde en mémoire que les pixels que l'écran peut montrer.
COTE_MAX = 8192                # côté maximal d'une image décodée (limite de texture courante des GPU)
PIXELS_MAX = 36_000_000        # au zoom le plus fort : 36 Mpx au plus (≈ 144 Mo) au lieu de la photo entière
BUDGET_DECODAGE_MO = 1024      # PNG, TIFF, GIF… se décodent en entier avant réduction : au-delà, on refuse
HAUTEUR_MAX = 16_384           # page de PDF entière : au-delà, la carte graphique la réduirait de toute façon
RAPPORT_MAX = 200              # hauteur / largeur d'une page de PDF (72 × 14 400 points, le plus que le format prévoit)
VECTORIELS = {"svg", "svgz"}   # se dessinent nets à toute taille


def _qtpdf():
    """QtPdf (Qt WebEngine) : rendu natif et rapide. Chargé au premier PDF seulement, une photo n'en a pas besoin ;
    None s'il n'est pas installé (secours : poppler)."""
    try:
        from PySide6 import QtPdf
    except ImportError:                    # pragma: no cover - dépend de l'installation
        return None
    return QtPdf


def human_size(n: int) -> str:
    for unit in ("o", "Ko", "Mo", "Go"):
        if n < 1024 or unit == "Go":
            return (f"{n:.0f} {unit}" if unit == "o" else f"{n:.1f} {unit}").replace(".", ",")
        n /= 1024
    return ""


def _quart_de_tour(reader: QImageReader) -> bool:
    """L'EXIF demande-t-il un quart de tour (photo de téléphone tenu en portrait) ?"""
    return bool(reader.transformation() & QImageIOHandler.Transformation.TransformationRotate90)


def _suffixe(path: str) -> str:
    return Path(path).suffix.lower().lstrip(".")


def taille_orientee(path: str) -> tuple[int, int]:
    """Largeur et hauteur telles qu'affichées, orientation EXIF appliquée (lecture de l'en-tête seulement)."""
    r = QImageReader(path)
    s = r.size()
    if not s.isValid():
        return (0, 0)
    return (s.height(), s.width()) if _quart_de_tour(r) else (s.width(), s.height())


def taille_cible(w: int, h: int, cote: float, zoom: float = 1.0, vectoriel: bool = False) -> tuple[int, int]:
    """Taille (orientée) à décoder pour montrer une image w × h dans un carré de « cote » pixels physiques,
    agrandie « zoom » fois. Le carré suit le grand côté de l'écran : pivoter la tablette ne recharge rien.
    Jamais plus grand que l'original (sauf dessin vectoriel), ni que COTE_MAX ou PIXELS_MAX."""
    if w <= 0 or h <= 0 or cote <= 0:
        return (0, 0)
    f = cote * max(1.0, zoom) / max(w, h)
    if not vectoriel:
        f = min(f, 1.0)
    f = min(f, COTE_MAX / max(w, h), math.sqrt(PIXELS_MAX / (w * h)))
    return (max(1, min(round(w * f), COTE_MAX)), max(1, min(round(h * f), COTE_MAX)))


def _octets_du_decodage(reader: QImageReader, w: int, h: int) -> int:
    """Mémoire d'un décodage complet w × h dans le format natif du fichier (4 octets par pixel si inconnu)."""
    fmt = reader.imageFormat()
    bits = QImage(1, 1, fmt).depth() if fmt != QImage.Format_Invalid else 32
    return w * h * max(8, bits) // 8


def probleme_photo(path: str) -> str:
    """Pourquoi cette image ne pourra pas s'afficher (texte pour l'utilisateur), ou "" si tout va bien."""
    r = QImageReader(path)
    if not r.canRead() or not r.size().isValid():
        ext = _suffixe(path)
        connus = {bytes(f).decode() for f in QImageReader.supportedImageFormats()}
        if ext and ext not in connus and not (ext in {"jpg", "jpeg"} and "jpeg" in connus):
            return f"Format {ext.upper()} non pris en charge par Qt sur ce système"
        return "Image illisible (fichier abîmé ou incomplet)"
    s = r.size()
    if (not r.supportsOption(QImageIOHandler.ImageOption.ScaledSize)
            and _octets_du_decodage(r, s.width(), s.height()) > BUDGET_DECODAGE_MO * 2**20):
        mpx = s.width() * s.height() / 1e6
        return (f"Image trop grande : {mpx:.0f} Mpx en {_suffixe(path).upper()} à décoder d'un bloc "
                f"(plus de {BUDGET_DECODAGE_MO // 1024} Go)")
    return ""


def charger_photo(path: str, w: int, h: int) -> QImage:
    """Décode la photo orientée selon l'EXIF, à w × h (taille orientée) au plus. JPEG et WebP se décodent
    directement réduits (peu de mémoire) ; les autres formats en entier puis réduits, dans BUDGET_DECODAGE_MO."""
    if probleme_photo(path):
        return QImage()
    if QImageReader.allocationLimit() < BUDGET_DECODAGE_MO:
        QImageReader.setAllocationLimit(BUDGET_DECODAGE_MO)      # Qt refuse en silence au-delà de 256 Mo
    r = QImageReader(path)
    r.setAutoTransform(True)
    s = r.size()
    vectoriel = _suffixe(path) in VECTORIELS
    ow, oh = (s.height(), s.width()) if _quart_de_tour(r) else (s.width(), s.height())
    w, h = min(max(1, w), COTE_MAX), min(max(1, h), COTE_MAX)
    f = min(w / ow, h / oh)
    if not vectoriel:
        f = min(f, 1.0)
    f = min(f, math.sqrt(PIXELS_MAX / (ow * oh)))
    if abs(f - 1.0) > 1e-6:
        # la taille demandée au lecteur est celle du fichier, avant le quart de tour de l'EXIF
        tw, th = max(1, round(s.width() * f)), max(1, round(s.height() * f))
        r.setScaledSize(QSize(tw, th))
    return r.read()


class PdfFile:
    """Un PDF ouvert : nombre de pages, proportions, rendu d'une page à une largeur donnée.

    Les pages se dessinent dans le fil d'images de Qt. « fermer » (fil principal) y détruit le document : sans cela, un
    PDF changé pendant un dessin l'était par ce fil-là (19 fois sur 100, mesuré), ce que Qt interdit à un QObject."""

    def __init__(self, path: str):
        self._verrou = threading.Lock()            # tenu le temps d'un dessin
        self.path = path
        self.doc = None
        self.sizes: list[tuple[float, float]] = []
        self._tmp = None
        self._qtpdf = _qtpdf()
        if self._qtpdf is not None:
            self.doc = self._qtpdf.QPdfDocument()
            self.doc.load(path)
            if self.doc.status() == self._qtpdf.QPdfDocument.Status.Ready:
                self.sizes = [self._bornee(self.doc.pagePointSize(i).width(), self.doc.pagePointSize(i).height())
                              for i in range(self.doc.pageCount())]
                return
            self.doc = None
        # secours : poppler
        if shutil.which("pdfinfo"):
            out = subprocess.run(["pdfinfo", "-l", "9999", path], capture_output=True, text=True).stdout
            for line in out.splitlines():
                if line.startswith("Page") and "size:" in line:
                    parts = line.split("size:")[1].split()
                    self.sizes.append(self._bornee(float(parts[0]), float(parts[2])))
            self._tmp = tempfile.mkdtemp(prefix="smoky-pdf-")

    @staticmethod
    def _bornee(w: float, h: float) -> tuple[float, float]:
        """Taille d'une page, sans largeur nulle ni page démesurément haute (PDF piégé ou abîmé)."""
        w = max(w, 0.01)
        return w, min(h, RAPPORT_MAX * w)

    @property
    def ok(self) -> bool:
        return bool(self.sizes)

    def fermer(self) -> bool:
        """Détruit le document ici, dans le fil qui appelle. Faux, sans attendre, si une page se dessine."""
        if not self._verrou.acquire(blocking=False):
            return False
        self.doc = None
        self._verrou.release()
        return True

    def render(self, page: int, width: int, zone: QRect | None = None) -> QImage:
        """La page dessinée à « width » pixels de large, ou seulement « zone » (en pixels de cette page-là)."""
        if not (0 <= page < len(self.sizes)):
            return QImage()
        w, h = self.sizes[page]
        if zone is None:
            # page entière : mémoire bornée. Une page de 10 × 14 400 points demandait 15 Go et figeait le PC.
            haut = width * h / w
            width = max(1, round(width * min(1.0, HAUTEUR_MAX / max(haut, 1), math.sqrt(PIXELS_MAX / max(width * haut, 1)))))
        size = QSize(width, max(1, round(width * h / w)))
        if zone is not None:
            zone = zone.intersected(QRect(0, 0, size.width(), size.height()))
            if zone.isEmpty():
                return QImage()
        with self._verrou:                         # pas de variable locale pour self.doc : elle survivrait au verrou
            if self.doc is None:
                img = QImage()
            elif zone is None:
                img = self.doc.render(page, size)
            else:
                options = self._qtpdf.QPdfDocumentRenderOptions()
                options.setScaledSize(size)
                # Qt mesure ce cadre de sa première à sa dernière colonne : sans ce pixel de plus, l'échelle est fausse
                # de 1/largeur et le carreau se décale (4 px au bord d'une page à 400 %, plus pour un carreau étroit)
                options.setScaledClipRect(zone.adjusted(0, 0, 1, 1))
                img = self.doc.render(page, zone.size(), options)
        if not img.isNull():
            bg = QImage(img.size(), QImage.Format_RGB32)
            bg.fill(Qt.white)                            # pages transparentes → fond blanc
            from PySide6.QtGui import QPainter
            p = QPainter(bg); p.drawImage(0, 0, img); p.end()
            return bg
        if self._tmp and shutil.which("pdftoppm"):
            z = zone or QRect(0, 0, size.width(), size.height())
            out = Path(self._tmp, f"p{page}-{width}-{z.x()}-{z.y()}")
            subprocess.run(["pdftoppm", "-f", str(page + 1), "-l", str(page + 1), "-png", "-singlefile",
                            "-scale-to-x", str(size.width()), "-scale-to-y", str(size.height()),
                            "-x", str(z.x()), "-y", str(z.y()), "-W", str(z.width()), "-H", str(z.height()),
                            self.path, str(out)], capture_output=True)
            img = QImage(str(out.with_suffix(".png")))
            out.with_suffix(".png").unlink(missing_ok=True)      # /tmp est en mémoire : rien ne s'y accumule
            return img
        return QImage()


class PdfProvider(QQuickImageProvider):
    """image://pdf/<page>/<largeur>[/<x>,<y>,<l>,<h>]?<n° de document> : une page entière, ou un carreau de cette page."""
    LARGEUR_MAX = 10_000           # page à 400 % sur un écran à 200 % ; un carreau ne dépasse jamais COTE_CARREAU
    COTE_CARREAU = 2048

    def __init__(self, viewer):
        super().__init__(QQuickImageProvider.Image)
        self.viewer = viewer

    def requestImage(self, ident, size, requested):
        try:
            page, width, *carreau = ident.split("?")[0].split("/")
            zone = None
            if carreau:
                x, y, w, h = (int(n) for n in carreau[0].split(","))
                zone = QRect(x, y, min(w, self.COTE_CARREAU), min(h, self.COTE_CARREAU))
            width = max(64, min(self.LARGEUR_MAX if zone else 4000, int(float(width))))
            img = self.viewer.pdf.render(int(page), width, zone) if self.viewer.pdf else QImage()
        except (ValueError, AttributeError):
            img = QImage()
        return img


class PhotoProvider(QQuickImageProvider):
    """image://photo/<n° de document>/<largeur>x<hauteur> : la photo réduite à cette taille au plus.
    Appelé dans un fil de fond par Qt Quick (Image.asynchronous) : l'interface ne fige pas pendant le décodage."""

    def __init__(self, viewer):
        super().__init__(QQuickImageProvider.Image)
        self.viewer = viewer

    def requestImage(self, ident, size, requested):
        try:
            doc, taille = ident.split("?")[0].split("/")[:2]
            w, h = (int(x) for x in taille.split("x"))
            path = self.viewer.chemin_du_document(int(doc))
        except (ValueError, AttributeError):
            return QImage()
        return charger_photo(path, w, h) if path else QImage()


class EcranEveille:
    """Empêche l'extinction et le verrouillage de l'écran tant que « tenir » n'est pas suivi de « lacher ».

    org.freedesktop.ScreenSaver.Inhibit (Plasma le relaie à PowerDevil), sur une connexion D-Bus ouverte exprès :
    la fermer rend la main, comme le ferait un plantage de l'appli. Aucun cookie à rendre, rien ne peut rester actif.
    QtDBus n'est chargé qu'au premier diaporama ou PDF en plein écran."""
    CONNEXION = "smoky-visionneuse-diaporama"

    def __init__(self):
        self.actif = False

    def tenir(self, raison="Diaporama en cours"):
        if self.actif:
            return
        try:
            from PySide6.QtDBus import QDBusConnection, QDBusMessage
        except ImportError:                    # le diaporama marche quand même, l'écran suit ses réglages
            print("SMOKY VISIONNEUSE : QtDBus absent, écran non gardé éveillé", file=sys.stderr)
            return
        bus = QDBusConnection.connectToBus(QDBusConnection.BusType.SessionBus, self.CONNEXION)
        self.actif = True
        if not bus.isConnected():
            print("SMOKY VISIONNEUSE : bus de session absent, écran non gardé éveillé", file=sys.stderr)
            return
        m = QDBusMessage.createMethodCall("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver",
                                          "org.freedesktop.ScreenSaver", "Inhibit")
        m.setArguments(["SMOKY VISIONNEUSE", raison])
        bus.send(m)                            # sans attendre la réponse : l'interface ne fige pas

    def lacher(self):
        if not self.actif:
            return
        from PySide6.QtDBus import QDBusConnection
        QDBusConnection.disconnectFromBus(self.CONNEXION)
        self.actif = False


class Viewer(QObject):
    changed = Signal()
    avantChangement = Signal()                     # un autre fichier va s'ouvrir : la page lue est encore à l'écran
    messageChanged = Signal()

    def __init__(self, path: str | None):
        super().__init__()
        self._path = ""
        self._siblings: list[str] = []
        self._rotation = 0
        self._rotations: dict[str, int] = {}       # photos pivotées depuis l'ouverture de l'appli (jamais le fichier)
        self._ecran = EcranEveille()
        self._message = ""
        self._doc_id = 0
        self._documents: dict[int, str] = {}       # n° de document → chemin (lu par le fil de décodage)
        self._taille = (0, 0)                      # taille orientée de la photo
        self.pdf: PdfFile | None = None
        self._anciens: list[PdfFile] = []          # PDF quittés dont une page se dessinait encore
        positions = _smoky_ui("positions")
        self._positions = positions.Positions(positions.dossier_etat() / "visionneuse-positions.json")
        if path:
            self.load(path)

    @Slot(str)
    def say(self, t):
        self._message = t
        self.messageChanged.emit()

    @staticmethod
    def kind_of(path: str) -> str:
        ext = Path(path).suffix.lower()
        return "pdf" if ext in PDF_EXT else ("image" if ext in IMAGE_EXT else "")

    @Slot(str)
    def load(self, path):
        path = QUrl(path).toLocalFile() if path.startswith("file:") else path
        p = Path(path).expanduser().resolve()
        if not p.is_file() or not self.kind_of(str(p)):
            self.say("Fichier introuvable ou format non pris en charge")
            return
        self.avantChangement.emit()
        self._path = str(p)
        self._rotation = self._rotations.get(self._path, 0)
        self._siblings = sorted((str(x) for x in p.parent.iterdir() if x.is_file() and self.kind_of(str(x))),
                                key=lambda s: Path(s).name.casefold())
        if self.pdf:
            self._anciens.append(self.pdf)
            self.pdf = None
            self._fermer_anciens()
        self._taille = (0, 0)
        if self.kind == "pdf":
            self.pdf = PdfFile(self._path)
            if not self.pdf.ok:
                self.say("Ce PDF ne peut pas être affiché (protégé ou abîmé)")
        else:
            probleme = probleme_photo(self._path)
            if probleme:
                self.say(probleme)
            else:
                self._taille = taille_orientee(self._path)
        self._doc_id += 1
        self._documents[self._doc_id] = self._path
        for vieux in [d for d in self._documents if d <= self._doc_id - 8]:
            del self._documents[vieux]
        self.changed.emit()

    def _fermer_anciens(self):
        self._anciens = [p for p in self._anciens if not p.fermer()]
        if self._anciens:                          # le temps de finir la page en cours
            QTimer.singleShot(100, self._fermer_anciens)

    def chemin_du_document(self, doc_id: int) -> str:
        return self._documents.get(doc_id, "")

    # ------------------------------------------------------------------ reprise d'un PDF
    @Slot(result="QVariantList")
    def positionPdf(self):
        """[page (depuis 0), hauteur dans la page] où ce PDF avait été laissé, ou [] : début. PDF remplacé par un plus
        court : le haut de sa dernière page."""
        d = self._positions.lire(self._path) or {}
        page, y = d.get("page"), d.get("y")
        if type(page) is not int or page < 0 or type(y) not in (int, float) or not -1 <= y <= 1 or not self.pageCount:
            return []
        return [page, float(y)] if page < self.pageCount else [self.pageCount - 1, 0.0]

    @Slot(int, float)
    def noterPositionPdf(self, page, y):
        """En mémoire. Un PDF seulement ouvert, resté au début, n'est pas retenu."""
        if page > 0 or y > 0.01 or self._positions.lire(self._path):
            self._positions.noter(self._path, {"page": page, "y": round(max(-1.0, min(1.0, y)), 4)})

    @Slot()
    def enregistrerPositions(self):
        self._positions.enregistrer()

    @Slot(float, float, result=str)
    def sourcePhoto(self, cote, zoom):
        """Adresse de la photo décodée pour un écran dont le grand côté fait « cote » pixels physiques, au zoom
        donné ("" si rien à montrer). Même adresse = même image : Qt Quick ne la décode pas deux fois."""
        if self.kind != "image" or not self._taille[0]:
            return ""
        w, h = taille_cible(*self._taille, cote, zoom, _suffixe(self._path) in VECTORIELS)
        return f"image://photo/{self._doc_id}/{w}x{h}"

    @Slot()
    def photoIllisible(self):
        """Le décodage a échoué alors que l'en-tête semblait bon (fichier tronqué) : on le dit."""
        self.say(probleme_photo(self._path) or "Image illisible (fichier abîmé ou incomplet)")

    # ------------------------------------------------------------------ propriétés
    @Property(str, notify=changed)
    def path(self):
        return self._path

    @Property(str, notify=changed)
    def url(self):
        return QUrl.fromLocalFile(self._path).toString() if self._path else ""

    @Property(str, notify=changed)
    def name(self):
        return Path(self._path).name if self._path else ""

    @Property(str, notify=changed)
    def kind(self):
        return self.kind_of(self._path) if self._path else ""

    @Property(int, notify=changed)
    def index(self):
        return self._siblings.index(self._path) if self._path in self._siblings else -1

    @Property(int, notify=changed)
    def total(self):
        return len(self._siblings)

    @Property(int, notify=changed)
    def photoCount(self):
        """Nombre de photos du dossier (les PDF ne passent pas dans le diaporama)."""
        return sum(self.kind_of(s) == "image" for s in self._siblings)

    @Property(int, notify=changed)
    def rotation(self):
        return self._rotation

    @Property(int, notify=changed)
    def docId(self):
        return self._doc_id

    @Property(int, notify=changed)
    def pageCount(self):
        return len(self.pdf.sizes) if self.pdf else 0

    @Property(int, notify=changed)
    def photoWidth(self):
        return self._taille[0]

    @Property(int, notify=changed)
    def photoHeight(self):
        return self._taille[1]

    @Property("QVariantList", notify=changed)
    def pageRatios(self):
        return [h / w for w, h in self.pdf.sizes] if self.pdf else []

    @Property(str, notify=changed)
    def info(self):
        if not self._path:
            return ""
        size = human_size(os.path.getsize(self._path))
        if self.kind == "image":
            w, h = taille_orientee(self._path)             # photo de téléphone en portrait : 3000 × 4000
            return f"{w} × {h} px · {size}" if w else size
        return f"{self.pageCount} page{'s' if self.pageCount > 1 else ''} · {size}"

    @Property(str, notify=messageChanged)
    def message(self):
        return self._message

    # ------------------------------------------------------------------ actions
    def _voisin(self, pas: int, accepte=lambda s: True) -> str:
        """Fichier voisin dans le sens « pas », en boucle, sans ceux supprimés entre-temps ; "" si aucun."""
        for i in range(1, self.total):
            s = self._siblings[(self.index + pas * i) % self.total]
            if os.path.isfile(s) and accepte(s):
                return s
        return ""

    @Slot()
    def next(self):
        s = self._voisin(1)
        if s:
            self.load(s)

    @Slot()
    def prev(self):
        s = self._voisin(-1)
        if s:
            self.load(s)

    @Slot(result=bool)
    def nextPhoto(self):
        """Photo suivante du diaporama : ni PDF, ni image illisible. Faux s'il n'y en a pas d'autre."""
        s = self._voisin(1, lambda f: self.kind_of(f) == "image" and not probleme_photo(f))
        if s:
            self.load(s)
        return bool(s)

    @Slot(int)
    def rotateBy(self, quarts):
        """Pivote l'affichage (quarts de tour, sens horaire) ; retenu par photo jusqu'à la fermeture de l'appli."""
        self._rotation = (self._rotation + 90 * quarts) % 360
        self._rotations[self._path] = self._rotation
        self.changed.emit()

    @Slot()
    def rotate(self):
        self.rotateBy(1)

    @Slot(bool)
    def garderEcranEveille(self, oui):
        if not oui:
            self._ecran.lacher()
        elif self.kind == "pdf":
            self._ecran.tenir("PDF en plein écran")
        else:
            self._ecran.tenir()

    @Slot()
    def showInFolder(self):
        subprocess.Popen(["smoky-fichiers", str(Path(self._path).parent)], start_new_session=True)

    @Slot()
    def trash(self):
        """Corbeille freedesktop (même code que SMOKY FICHIERS : restaurable)."""
        for d in ("/usr/lib/smoky-fichiers", str(HERE.parents[1] / "smoky-fichiers")):
            if d not in sys.path and Path(d).is_dir():
                sys.path.insert(0, d)
        try:
            from smoky_fichiers import core
        except ImportError:
            self.say("Corbeille indisponible")
            return
        victim = self._path
        nxt = None
        if self.total > 1:
            nxt = self._siblings[(self.index + 1) % self.total]
        try:
            core.move_to_trash(victim)
        except (core.FileError, OSError) as e:
            self.say(f"Impossible : {e}")
            return
        self.say(f"« {Path(victim).name} » mis à la corbeille")
        if nxt and nxt != victim:
            self.load(nxt)
        else:
            QGuiApplication.quit()


def _smoky_ui(module="capture"):
    """Module partagé de smoky_ui (« capture » des tests, « positions ») : dossier smoky-ui voisin, comme le module QML."""
    ici = Path(__file__).resolve().parents[2]
    for d in (os.environ.get("SMOKY_UI_DIR"), ici / "smoky-ui", ici / "lib/smoky-ui", "/usr/lib/smoky-ui"):
        if d and Path(d, "smoky_ui/capture.py").is_file():
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))
            break
    return importlib.import_module(f"smoky_ui.{module}")


def moteur(viewer: Viewer) -> QQmlApplicationEngine:
    """Charge la fenêtre QML avec ses deux sources d'images (pages de PDF, photos) ; sert aussi aux tests."""
    engine = QQmlApplicationEngine()
    for _d in (os.environ.get("SMOKY_QML_DIR"), "/usr/lib/smoky-ui/qml", str(HERE.parents[1] / "smoky-ui/qml")):
        if _d and Path(_d, "Smoky/qmldir").exists():
            engine.addImportPath(_d)
            break
    engine.addImageProvider("pdf", PdfProvider(viewer))
    engine.addImageProvider("photo", PhotoProvider(viewer))
    engine.rootContext().setContextProperty("viewer", viewer)
    _smoky_ui("assistant").brancher(engine, "Visionneuse")
    engine.load(QUrl.fromLocalFile(str(HERE / "main.qml")))
    return engine


def main():
    app = QGuiApplication(sys.argv)
    for _f in sorted(Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(_f))
    # police système choisie dans Helper (« maquette » ou « classique », ~/.config/smoky/police)
    _choix = os.environ.get("SMOKY_POLICE") or ((lambda f: f.read_text().strip() if f.is_file() else "")(
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky/police"))
    font = QFont({"classique": "Nunito"}.get(_choix, "Inter"))
    font.setPointSizeF(max(10.0, app.font().pointSizeF()))
    app.setFont(font)
    app.setApplicationName("SMOKY VISIONNEUSE")
    app.setDesktopFileName("smoky-visionneuse")
    app.setWindowIcon(QIcon.fromTheme("smoky-visionneuse"))
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    viewer = Viewer(args[0] if args else None)
    engine = moteur(viewer)
    if not engine.rootObjects():
        return 1
    shot = os.environ.get("SMOKY_VISIONNEUSE_SCREENSHOT")
    if shot:
        capture_ui = _smoky_ui()
        capture_ui.tailles(engine.rootObjects()[0], "VISIONNEUSE")

        def capture():
            try:
                capture_ui.capturer(engine.rootObjects()[0], shot)   # défauts puis image
            except Exception as e:  # noqa: BLE001
                print("capture impossible :", e, file=sys.stderr)
            app.quit()

        QTimer.singleShot(int(os.environ.get("SMOKY_VISIONNEUSE_DELAY", "1500")), capture)
    code = app.exec()
    del engine
    return code


if __name__ == "__main__":
    sys.exit(main())
