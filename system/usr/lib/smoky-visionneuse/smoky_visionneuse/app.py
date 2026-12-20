"""SMOKY VISIONNEUSE — photos et PDF (cours, sujets, polycopiés), au doigt.

Images : zoom à deux doigts / double toucher, glisser pour la suivante, rotation, corbeille.
PDF    : pages rendues par QtPdf (sinon par pdftoppm de poppler), défilement vertical, zoom, aller à une page.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import Property, QObject, QSize, QTimer, QUrl, Signal, Slot, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QIcon, QImage, QImageReader
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickImageProvider

HERE = Path(__file__).resolve().parent
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".tif", ".tiff", ".avif", ".heic"}
PDF_EXT = {".pdf"}

try:                                   # QtPdf (Qt WebEngine) : rendu natif et rapide
    from PySide6.QtPdf import QPdfDocument
except ImportError:                    # pragma: no cover - dépend de l'installation
    QPdfDocument = None


def human_size(n: int) -> str:
    for unit in ("o", "Ko", "Mo", "Go"):
        if n < 1024 or unit == "Go":
            return (f"{n:.0f} {unit}" if unit == "o" else f"{n:.1f} {unit}").replace(".", ",")
        n /= 1024
    return ""


class PdfFile:
    """Un PDF ouvert : nombre de pages, proportions, rendu d'une page à une largeur donnée."""

    def __init__(self, path: str):
        self.path = path
        self.doc = None
        self.sizes: list[tuple[float, float]] = []
        self._tmp = None
        if QPdfDocument is not None:
            self.doc = QPdfDocument()
            self.doc.load(path)
            if self.doc.status() == QPdfDocument.Status.Ready:
                self.sizes = [(self.doc.pagePointSize(i).width(), self.doc.pagePointSize(i).height())
                              for i in range(self.doc.pageCount())]
                return
            self.doc = None
        # secours : poppler
        if shutil.which("pdfinfo"):
            out = subprocess.run(["pdfinfo", "-l", "9999", path], capture_output=True, text=True).stdout
            for line in out.splitlines():
                if line.startswith("Page") and "size:" in line:
                    parts = line.split("size:")[1].split()
                    self.sizes.append((float(parts[0]), float(parts[2])))
            self._tmp = tempfile.mkdtemp(prefix="smoky-pdf-")

    @property
    def ok(self) -> bool:
        return bool(self.sizes)

    def render(self, page: int, width: int) -> QImage:
        if not (0 <= page < len(self.sizes)):
            return QImage()
        w, h = self.sizes[page]
        size = QSize(width, max(1, int(width * h / w)))
        if self.doc is not None:
            img = self.doc.render(page, size)
            if not img.isNull():
                bg = QImage(img.size(), QImage.Format_RGB32)
                bg.fill(Qt.white)                        # pages transparentes → fond blanc
                from PySide6.QtGui import QPainter
                p = QPainter(bg); p.drawImage(0, 0, img); p.end()
                return bg
        if self._tmp and shutil.which("pdftoppm"):
            out = Path(self._tmp, f"p{page}-{width}")
            if not out.with_suffix(".png").exists():
                subprocess.run(["pdftoppm", "-f", str(page + 1), "-l", str(page + 1), "-png", "-singlefile",
                                "-scale-to-x", str(width), "-scale-to-y", "-1", self.path, str(out)], capture_output=True)
            return QImage(str(out.with_suffix(".png")))
        return QImage()


class PdfProvider(QQuickImageProvider):
    """image://pdf/<page>/<largeur>?<n° de document> : rendu d'une page."""

    def __init__(self, viewer):
        super().__init__(QQuickImageProvider.Image)
        self.viewer = viewer

    def requestImage(self, ident, size, requested):
        try:
            page, width = ident.split("?")[0].split("/")[:2]
            img = self.viewer.pdf.render(int(page), max(64, min(4000, int(float(width))))) if self.viewer.pdf else QImage()
        except (ValueError, AttributeError):
            img = QImage()
        return img


class Viewer(QObject):
    changed = Signal()
    messageChanged = Signal()

    def __init__(self, path: str | None):
        super().__init__()
        self._path = ""
        self._siblings: list[str] = []
        self._rotation = 0
        self._message = ""
        self._doc_id = 0
        self.pdf: PdfFile | None = None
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
        self._path = str(p)
        self._rotation = 0
        self._siblings = sorted((str(x) for x in p.parent.iterdir() if x.is_file() and self.kind_of(str(x))),
                                key=lambda s: Path(s).name.casefold())
        self.pdf = None
        if self.kind == "pdf":
            self.pdf = PdfFile(self._path)
            if not self.pdf.ok:
                self.say("Ce PDF ne peut pas être affiché (protégé ou abîmé)")
        self._doc_id += 1
        self.changed.emit()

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
    def rotation(self):
        return self._rotation

    @Property(int, notify=changed)
    def docId(self):
        return self._doc_id

    @Property(int, notify=changed)
    def pageCount(self):
        return len(self.pdf.sizes) if self.pdf else 0

    @Property("QVariantList", notify=changed)
    def pageRatios(self):
        return [h / w for w, h in self.pdf.sizes] if self.pdf else []

    @Property(str, notify=changed)
    def info(self):
        if not self._path:
            return ""
        size = human_size(os.path.getsize(self._path))
        if self.kind == "image":
            r = QImageReader(self._path)
            s = r.size()
            return f"{s.width()} × {s.height()} px · {size}" if s.isValid() else size
        return f"{self.pageCount} page{'s' if self.pageCount > 1 else ''} · {size}"

    @Property(str, notify=messageChanged)
    def message(self):
        return self._message

    # ------------------------------------------------------------------ actions
    @Slot()
    def next(self):
        if self.total > 1:
            self.load(self._siblings[(self.index + 1) % self.total])

    @Slot()
    def prev(self):
        if self.total > 1:
            self.load(self._siblings[(self.index - 1) % self.total])

    @Slot()
    def rotate(self):
        self._rotation = (self._rotation + 90) % 360
        self.changed.emit()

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


def _smoky_ui():
    """Module partagé smoky_ui.capture (mode capture des tests) : dossier smoky-ui voisin, comme le module QML."""
    ici = Path(__file__).resolve().parents[2]
    for d in (os.environ.get("SMOKY_UI_DIR"), ici / "smoky-ui", ici / "lib/smoky-ui", "/usr/lib/smoky-ui"):
        if d and Path(d, "smoky_ui/capture.py").is_file():
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))
            break
    from smoky_ui import capture
    return capture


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
    engine = QQmlApplicationEngine()
    for _d in (os.environ.get("SMOKY_QML_DIR"), "/usr/lib/smoky-ui/qml", str(HERE.parents[1] / "smoky-ui/qml")):
        if _d and Path(_d, "Smoky/qmldir").exists():
            engine.addImportPath(_d)
            break
    engine.addImageProvider("pdf", PdfProvider(viewer))
    engine.rootContext().setContextProperty("viewer", viewer)
    engine.load(QUrl.fromLocalFile(str(HERE / "main.qml")))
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
