#!/usr/bin/python3
"""Fenêtre « XG Mobile détecté » (lancée par le service de session quand le XG Mobile est branché sans être activé).

« Passer en BEAST » envoie « gpu xg » à smokyd (comme Helper), puis propose de redémarrer.
Code de sortie : 0 = la fenêtre s'est affichée (quel que soit le choix) ; autre = pas d'affichage,
le service retombe alors sur la notification classique.

Tests : SMOKY_XG_SCREENSHOT=fichier.png capture la fenêtre et liste les défauts d'ergonomie (smoky_ui.capture) ;
SMOKY_XG_WIDTH / _HEIGHT imposent sa taille ; SMOKY_XG_ETAPE force l'étape affichée ; SMOKY_XG_CLIC=beast|plus-tard simule le clic ; SMOKY_XG_REBOOT remplace « systemctl reboot ».
"""

import os
import shlex
import socket
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Property, QObject, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

RUN_DIR = Path(os.environ.get("SMOKY_RUN_DIR", "/run/smoky"))


def send(command):
    """Une commande de smokyd ; sa réponse, ou « err … »."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(5)
            s.connect(str(RUN_DIR / "control.sock"))
            s.sendall((command + "\n").encode())
            return s.makefile().readline().strip()
    except OSError as e:
        return f"err {e}"


class _Envoi(QThread):
    fini = Signal(str)

    def run(self):
        self.fini.emit(send("gpu xg"))


class Xg(QObject):
    etapeChanged = Signal()

    def __init__(self, app):
        super().__init__()
        self._app = app
        self._etape = os.environ.get("SMOKY_XG_ETAPE", "question")
        self._erreur = os.environ.get("SMOKY_XG_ERREUR", "")
        self.choix = "plus-tard"
        self._envoi = None

    def _set(self, etape):
        self._etape = etape
        self.etapeChanged.emit()

    etape = Property(str, lambda self: self._etape, notify=etapeChanged)
    erreur = Property(str, lambda self: self._erreur, notify=etapeChanged)

    @Slot()
    def beast(self):
        if self._etape != "question":
            return
        self.choix = "beast"
        self._set("travail")
        self._envoi = _Envoi()
        self._envoi.fini.connect(self._reponse)
        self._envoi.start()

    def _reponse(self, reply):
        if reply.startswith("ok"):
            self._set("pret")
        else:
            self._erreur = reply.removeprefix("err ").strip() or "smokyd ne répond pas."
            self._set("erreur")

    @Slot()
    def redemarrer(self):
        self.choix = "reboot"
        cmd = shlex.split(os.environ.get("SMOKY_XG_REBOOT", "systemctl reboot"))
        try:
            subprocess.Popen(cmd)
        except OSError:
            pass
        self._app.quit()

    @Slot()
    def fermer(self):
        self._app.quit()


def _police(app):
    for f in sorted(Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(f))
    choix = os.environ.get("SMOKY_POLICE") or ((lambda f: f.read_text().strip() if f.is_file() else "")(
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky/police"))
    font = QFont({"classique": "Nunito"}.get(choix, "Inter"))
    font.setPointSizeF(max(10.0, app.font().pointSizeF()))
    app.setFont(font)


def main():
    app = QGuiApplication(sys.argv)
    app.setApplicationName("SMOKY OS")
    app.setDesktopFileName("smoky-helper")
    app.setWindowIcon(QIcon.fromTheme("smoky-helper"))
    _police(app)
    xg = Xg(app)
    engine = QQmlApplicationEngine()
    for d in (os.environ.get("SMOKY_QML_DIR"), "/usr/lib/smoky-ui/qml",
              str(HERE.parents[1] / "lib/smoky-ui/qml")):
        if d and Path(d, "Smoky/qmldir").exists():
            engine.addImportPath(d)
            break
    engine.rootContext().setContextProperty("xg", xg)
    engine.load(QUrl.fromLocalFile(str(HERE / "xg.qml")))
    if not engine.rootObjects():
        return 2

    clic = os.environ.get("SMOKY_XG_CLIC")
    if clic:
        QTimer.singleShot(300, xg.beast if clic == "beast" else xg.fermer)
    shot = os.environ.get("SMOKY_XG_SCREENSHOT")
    if shot:
        sys.path.insert(0, os.environ.get("SMOKY_UI_DIR") or str(HERE.parents[1] / "lib/smoky-ui"))
        from smoky_ui import capture as capture_ui
        capture_ui.tailles(engine.rootObjects()[0], "XG")

        def capture():
            try:
                capture_ui.capturer(engine.rootObjects()[0], shot)
            finally:
                app.quit()
        QTimer.singleShot(1500 if clic else 800, capture)
    app.exec()
    print(xg.choix)
    return 0


if __name__ == "__main__":
    sys.exit(main())
