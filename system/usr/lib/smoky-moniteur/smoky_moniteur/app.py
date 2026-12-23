"""SMOKY Moniteur : fenêtre (Qt Quick, style SMOKY) et résumé texte.

    smoky-moniteur            ouvre l'appli
    smoky-moniteur --texte    affiche un relevé dans le terminal (2 relevés à 1 s d'écart)
"""
from __future__ import annotations

import importlib
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from smoky_moniteur import core  # noqa: E402


def build_backend():
    from PySide6.QtCore import Property, QEvent, QObject, QTimer, Signal
    from PySide6.QtGui import QWindow

    class Moniteur(QObject):
        """Relevés pour la fenêtre. Aucun relevé tant que la fenêtre n'est pas vue (cachée, réduite, ou non exposée :
        sous Wayland, autre bureau virtuel ou fenêtre suspendue par KWin) : le Moniteur ne coûte alors rien,
        conformément à « jamais de perte d'autonomie pour un simple effet visuel »."""
        changed = Signal()
        actifChanged = Signal()
        processusVusChanged = Signal()
        TOURS_VUE = 2              # liste des programmes montrée : relue toutes les 2 s (v1.21 ; 85 % d'un relevé à elle seule)
        TOURS_PROCESSUS = 3        # … cachée : une période sur 3 (v1.16)

        def __init__(self, periode_ms=1000, coeur=None):
            super().__init__()
            self._m = coeur if coeur is not None else core.Moniteur()
            self._d = self._m.releve()
            self._vus = True           # la fenêtre montre-t-elle au moins une ligne de la liste des programmes ?
            self._tour = 0
            self._actif = True
            self._fenetre = None
            self._pause = 0.0
            self._timer = QTimer(self)
            self._timer.timeout.connect(self.actualiser)
            self._timer.start(periode_ms)

        def actualiser(self):
            self._tour += 1
            if self._tour >= (self.TOURS_VUE if self._vus else self.TOURS_PROCESSUS):
                self._tour = 0
                self._d = self._m.releve()
            else:
                self._d = self._m.releve(processus=False)
            self.changed.emit()

        def _get_vus(self):
            return self._vus

        def _set_vus(self, vus):
            if bool(vus) != self._vus:
                self._vus = bool(vus)
                self.processusVusChanged.emit()

        def suivre(self, fenetre):
            """Relever seulement quand `fenetre` est vue : visibilité (cachée, réduite) et exposition (Expose)."""
            self._fenetre = fenetre
            fenetre.visibilityChanged.connect(self._revoir)
            fenetre.installEventFilter(self)
            self._revoir()

        def eventFilter(self, objet, evenement):
            if evenement.type() == QEvent.Type.Expose:   # filtre posé sur la fenêtre suivie seule
                self._revoir()             # Qt a déjà mis à jour isExposed() avant de livrer l'événement
            return False

        def _revoir(self, *_):
            f = self._fenetre
            vue = f.isExposed() and f.visibility() not in (QWindow.Visibility.Hidden, QWindow.Visibility.Minimized)
            if vue == self._actif:
                return
            self._actif = vue
            if vue:
                # vraie pause (plus d'une période) : écarts et courbes repartent de maintenant, pas d'avant la pause ;
                # pas pour la fenêtre qui s'affiche au lancement (exposée quelques millisecondes après suivre())
                if time.monotonic() - self._pause > self._timer.interval() / 1000:
                    self._m.repartir()
                self._timer.start()        # premier relevé une période plus tard (écarts sur une vraie seconde)
            else:
                self._pause = time.monotonic()
                self._timer.stop()
            self.actifChanged.emit()

        def _get(self):
            return self._d

        def _get_actif(self):
            return self._actif

        donnees = Property("QVariantMap", _get, notify=changed)
        actif = Property(bool, _get_actif, notify=actifChanged)
        processusVus = Property(bool, _get_vus, _set_vus, notify=processusVusChanged)

    return Moniteur


def _smoky_ui(module="capture"):
    """Module partagé smoky_ui.<module> (capture : tests ; assistant : Claude) : dossier smoky-ui voisin, comme le module QML."""
    ici = Path(__file__).resolve().parents[2]
    for d in (os.environ.get("SMOKY_UI_DIR"), ici / "smoky-ui", ici / "lib/smoky-ui", "/usr/lib/smoky-ui"):
        if d and Path(d, "smoky_ui/capture.py").is_file():
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))
            break
    return importlib.import_module("smoky_ui." + module)


def gui() -> int:
    from PySide6.QtCore import QTimer, QUrl
    from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QIcon
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickWindow  # noqa: F401  (fenêtre racine enveloppée en QQuickWindow dès le départ)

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
    _smoky_ui("assistant").brancher(engine, "Moniteur")
    engine.load(QUrl.fromLocalFile(str(HERE / "main.qml")))
    if not engine.rootObjects():
        return 1
    mon.suivre(engine.rootObjects()[0])    # pas de relevé quand la fenêtre est cachée ou réduite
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
