"""SMOKY Moniteur : fenêtre (Qt Quick, style SMOKY) et résumé texte.

    smoky-moniteur            ouvre l'appli
    smoky-moniteur --texte    affiche un relevé dans le terminal (2 relevés à 1 s d'écart)
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from smoky_moniteur import core  # noqa: E402


def build_backend():
    from PySide6.QtCore import Property, QObject, QTimer, Signal

    class Moniteur(QObject):
        changed = Signal()

        def __init__(self, periode_ms=1000):
            super().__init__()
            self._m = core.Moniteur()
            self._d = self._m.releve()
            self._timer = QTimer(self)
            self._timer.timeout.connect(self.actualiser)
            self._timer.start(periode_ms)

        def actualiser(self):
            self._d = self._m.releve()
            self.changed.emit()

        def _get(self):
            return self._d

        donnees = Property("QVariantMap", _get, notify=changed)

    return Moniteur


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


def gui() -> int:
    from PySide6.QtCore import QTimer, QUrl
    from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QIcon
    from PySide6.QtQml import QQmlApplicationEngine

    app = QGuiApplication(sys.argv)
    for f in sorted(Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(f))
    # police système choisie dans Helper (« maquette » ou « classique », ~/.config/smoky/police)
    _choix = os.environ.get("SMOKY_POLICE") or ((lambda f: f.read_text().strip() if f.is_file() else "")(
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky/police"))
    font = QFont({"classique": "Nunito"}.get(_choix, "Inter"))
    font.setPointSizeF(max(10.0, app.font().pointSizeF()))
    app.setFont(font)
    app.setApplicationName("SMOKY Moniteur")
    app.setDesktopFileName("smoky-moniteur")
    app.setWindowIcon(QIcon.fromTheme("smoky-moniteur"))
    mon = build_backend()(int(os.environ.get("SMOKY_MONITEUR_PERIODE", "1000")))
    engine = QQmlApplicationEngine()
    for d in (os.environ.get("SMOKY_QML_DIR"), "/usr/lib/smoky-ui/qml", str(HERE.parents[1] / "smoky-ui/qml")):
        if d and Path(d, "Smoky/qmldir").exists():
            engine.addImportPath(d)
            break
    logo = os.environ.get("SMOKY_LOGO", "/usr/share/plymouth/themes/smoky/logo.png")
    engine.rootContext().setContextProperty("logoUrl", QUrl.fromLocalFile(logo).toString() if Path(logo).exists() else "")
    engine.rootContext().setContextProperty("moniteur", mon)
    engine.load(QUrl.fromLocalFile(str(HERE / "main.qml")))
    if not engine.rootObjects():
        return 1
    shot = os.environ.get("SMOKY_MONITEUR_SCREENSHOT")
    if shot:
        capture_ui = _smoky_ui()
        capture_ui.tailles(engine.rootObjects()[0], "MONITEUR")

        def capture():
            try:
                capture_ui.capturer(engine.rootObjects()[0], shot)   # défauts puis image
            finally:
                app.quit()
        QTimer.singleShot(int(os.environ.get("SMOKY_MONITEUR_DELAY", "2500")), capture)
    code = app.exec()
    del engine
    return code


def main() -> int:
    if "--texte" in sys.argv[1:]:
        m = core.Moniteur()
        time.sleep(1)
        print(core.texte(m.releve()))
        return 0
    return gui()


if __name__ == "__main__":
    sys.exit(main())
