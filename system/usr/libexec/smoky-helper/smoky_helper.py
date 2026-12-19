#!/usr/bin/python3
"""SMOKY Helper — l'équivalent de G-Helper pour SMOKY OS.

La fenêtre (main.qml) affiche l'état publié par smokyd (/run/smoky/state.json) et lui envoie
les choix de l'utilisateur par son socket (/run/smoky/control.sock). Rien ici n'a besoin des
droits root : c'est smokyd qui touche au matériel.

La fréquence de l'écran (60/120 Hz) se règle côté utilisateur avec kscreen-doctor (KDE).
"""

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine

sys.path.insert(0, str(Path(__file__).resolve().parent))
import essais  # noqa: E402  (parcours « À essayer »)

RUN_DIR = Path(os.environ.get("SMOKY_RUN_DIR", "/run/smoky"))
HERE = Path(__file__).resolve().parent
LOGO = Path(os.environ.get("SMOKY_LOGO", "/usr/share/plymouth/themes/smoky/logo.png"))
NOUVEAUTES = Path(os.environ.get("SMOKY_NOUVEAUTES", "/usr/share/smoky/nouveautes.json"))


def _numero(texte):
    """« SMOKY OS 0.48 (Fedora 44) » ou « 0.48 » → (0, 48) ; None si illisible."""
    import re
    m = re.search(r"(\d+(?:\.\d+)+)", texte or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def _vues_path():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky/nouveautes-vues"


def lire_nouveautes(version_os):
    """Ce qui a changé depuis la dernière version lue (3 versions au plus ; la dernière seule la 1re fois).
    {"visible": bool, "versions": [{"version", "points"}]}"""
    actuelle = _numero(version_os)
    try:
        tout = json.loads(NOUVEAUTES.read_text())
    except (OSError, ValueError):
        tout = []
    try:
        vue = _numero(_vues_path().read_text())
    except OSError:
        vue = None
    nouvelles = [e for e in tout if _numero(e.get("version")) and actuelle
                 and _numero(e["version"]) <= actuelle and (vue is None or _numero(e["version"]) > vue)]
    nouvelles.sort(key=lambda e: _numero(e["version"]), reverse=True)
    nouvelles = nouvelles[:1] if vue is None else nouvelles[:3]
    return {"visible": bool(nouvelles), "versions": [{"version": e["version"], "points": list(e.get("points", []))}
                                                      for e in nouvelles]}


class Helper(QObject):
    stateChanged = Signal()
    messageChanged = Signal()
    displayChanged = Signal()
    updateChanged = Signal()
    santeChanged = Signal()
    policeChanged = Signal()
    animationsChanged = Signal()
    nouveautesChanged = Signal()
    essaisChanged = Signal()
    _diagDone = Signal(str)             # rapport fini (fil de travail → fil de l'interface)

    def __init__(self):
        super().__init__()
        self._state = {}
        self._message = ""
        self._display = {"output": "", "current": 0, "rates": [], "auto": True}
        self._update = {}
        self._sante = {}
        self._version = self._os_version()
        self._police = self._read_police()
        self._animations = self._read_animations()
        self._nouveautes = lire_nouveautes(self._version)
        self._essais = essais.liste(self._version)
        self._diag_busy = False
        self._diagDone.connect(self._diag_finished)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(2000)
        self.refresh()
        self.refreshDisplay()

    # ---------------------------------------------------------------- état de smokyd
    @Slot()
    def refresh(self):
        try:
            data = json.loads((RUN_DIR / "state.json").read_text())
        except (OSError, ValueError):
            data = {}
        if data != self._state:
            self._state = data
            self.stateChanged.emit()
        try:
            up = json.loads((RUN_DIR / "update.json").read_text())
        except (OSError, ValueError):
            up = {}
        if up != self._update:
            self._update = up
            self.updateChanged.emit()
        try:
            sa = json.loads((RUN_DIR / "sante.json").read_text())
        except (OSError, ValueError):
            sa = {}
        if sa != self._sante:
            self._sante = sa
            self.santeChanged.emit()

    # ---------------------------------------------------------------- mises à jour
    @staticmethod
    def _os_version():
        try:
            for line in Path(os.environ.get("SMOKY_OS_RELEASE", "/etc/os-release")).read_text().splitlines():
                if line.startswith("PRETTY_NAME="):
                    return line.split("=", 1)[1].strip().strip('"')
        except OSError:
            pass
        return "SMOKY OS"

    def _get_nouveautes(self):
        return self._nouveautes

    nouveautes = Property("QVariantMap", _get_nouveautes, notify=nouveautesChanged)

    def _get_essais(self):
        return self._essais

    essais = Property("QVariantList", _get_essais, notify=essaisChanged)

    @Slot(str, str)
    def marquerEssai(self, ident, etat):
        """« OK » / « Problème » sur un essai du parcours ; le même bouton une 2e fois efface."""
        actuel = next((e["etat"] for e in self._essais if e["id"] == ident), "")
        nouvel = "" if etat == actuel else etat
        if essais.marquer(ident, nouvel, self._version):
            # l'ordre ne bouge pas pendant qu'on coche : il sera trié au prochain lancement
            for e in self._essais:
                if e["id"] == ident:
                    e["etat"] = nouvel
            self._essais = [dict(e) for e in self._essais]
            self.essaisChanged.emit()
            if nouvel == "probleme":
                self._set_message("noté : décris le problème dans ton prochain rapport")

    @Slot()
    def nouveautesLues(self):
        """« Compris » : on retient la version, la carte ne revient qu'à la prochaine mise à jour."""
        n = _numero(self._version)
        if n:
            p = _vues_path()
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(".".join(map(str, n)) + "\n")
            except OSError:
                pass
        self._nouveautes = {"visible": False, "versions": []}
        self.nouveautesChanged.emit()

    def _get_update(self):
        return self._update

    update = Property("QVariantMap", _get_update, notify=updateChanged)

    def _get_sante(self):
        return self._sante

    sante = Property("QVariantMap", _get_sante, notify=santeChanged)

    def _get_version(self):
        return self._version

    version = Property(str, _get_version, constant=True)

    def _get_state(self):
        return self._state

    state = Property("QVariantMap", _get_state, notify=stateChanged)

    def _get_message(self):
        return self._message

    message = Property(str, _get_message, notify=messageChanged)

    def _set_message(self, text):
        self._message = text
        self.messageChanged.emit()

    @Slot(str, result=str)
    def send(self, command):
        """Envoie une commande à smokyd ; la réponse s'affiche en bas de la fenêtre."""
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(5)
                s.connect(str(RUN_DIR / "control.sock"))
                s.sendall((command + "\n").encode())
                reply = s.makefile().readline().strip()
        except PermissionError:
            reply = "err ton compte doit être administrateur (groupe wheel)"
        except OSError:
            reply = "err smokyd ne répond pas (systemctl status smokyd)"
        if reply.startswith("ok "):
            self._set_message(reply[3:])
        else:
            self._set_message(reply.removeprefix("err ") or "pas de réponse")
        self.refresh()
        QTimer.singleShot(700, self.refresh)
        return reply

    @Slot()
    def reboot(self):
        subprocess.Popen(["systemctl", "reboot"])

    # ---------------------------------------------------------------- écran (KDE)
    def _get_display(self):
        return self._display

    display = Property("QVariantMap", _get_display, notify=displayChanged)

    def _kscreen(self):
        out = subprocess.run(["kscreen-doctor", "-j"], capture_output=True, text=True, timeout=5)
        outputs = json.loads(out.stdout).get("outputs", [])
        internal = [o for o in outputs if o.get("connected") and o.get("enabled")
                    and str(o.get("name", "")).startswith(("eDP", "LVDS", "DSI"))]
        return internal[0] if internal else None

    @Slot()
    def refreshDisplay(self):
        try:
            o = self._kscreen()
        except (OSError, ValueError, subprocess.SubprocessError):
            o = None
        try:
            auto = self._hz_auto_file().read_text().strip().lower() != "non"
        except OSError:
            auto = True
        if not o:
            self._display = {"output": "", "current": 0, "rates": [], "auto": auto}
        else:
            modes = o.get("modes", [])
            cur = next((m for m in modes if str(m.get("id")) == str(o.get("currentModeId"))), None)
            size = cur.get("size") if cur else None
            rates = sorted({round(m.get("refreshRate", 0)) for m in modes if m.get("size") == size})
            self._display = {
                "output": o.get("name", ""),
                "current": round(cur.get("refreshRate", 0)) if cur else 0,
                "rates": [r for r in rates if r >= 48],
                "auto": auto,
            }
        self.displayChanged.emit()

    @Slot(int)
    def setRefresh(self, hz):
        self._write_hz_auto(False)          # un choix à la main garde l'écran à cette fréquence
        self._apply_refresh(hz)

    @staticmethod
    def _hz_auto_file():
        return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky/hz-auto"

    def _write_hz_auto(self, on):
        f = self._hz_auto_file()
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("oui\n" if on else "non\n")
        except OSError:
            pass

    @Slot()
    def setRefreshAuto(self):
        """Auto : 60 Hz sur batterie, 120 Hz sur secteur (appliqué tout de suite puis par smoky-notify)."""
        self._write_hz_auto(True)
        on_ac = bool(self._state.get("on_ac"))
        self._apply_refresh(60 if (self._state.get("mode") == "SILENT" and not on_ac) else 120)
        self._set_message("écran automatique : 60 Hz sur batterie, 120 Hz sur secteur")

    def _apply_refresh(self, hz):
        try:
            o = self._kscreen()
            modes = o.get("modes", [])
            cur = next(m for m in modes if str(m.get("id")) == str(o.get("currentModeId")))
            target = min((m for m in modes if m.get("size") == cur.get("size")),
                         key=lambda m: abs(m.get("refreshRate", 0) - hz))
            subprocess.run(["kscreen-doctor", f"output.{o['name']}.mode.{target['id']}"],
                           check=True, capture_output=True, timeout=10)
            self._set_message(f"écran à {round(target.get('refreshRate', hz))} Hz")
        except Exception:  # écran introuvable, kscreen-doctor absent…
            self._set_message("fréquence d'écran non modifiable ici")
        self.refreshDisplay()

    # ---------------------------------------------------------------- rapport de diagnostic
    @Slot()
    def diagnostic(self):
        """Écrit le rapport /usr/libexec/smoky/diag dans Documents (lecture seule, sans droits admin)."""
        if self._diag_busy:
            return
        self._diag_busy = True
        self._set_message("rapport de diagnostic en cours (une minute au plus)…")
        import threading

        def work():
            try:
                r = subprocess.run([DIAG_CMD], capture_output=True, text=True, timeout=180)
                out = r.stdout.strip().splitlines()[-1] if r.returncode == 0 and r.stdout.strip() else ""
            except (OSError, subprocess.SubprocessError):
                out = ""
            self._diagDone.emit(out)
        threading.Thread(target=work, daemon=True).start()

    def _diag_finished(self, path):
        self._diag_busy = False
        if path:
            self._set_message("rapport enregistré : " + path.replace(str(Path.home()), "~") + " · envoie-le tel quel")
            try:
                subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
        else:
            self._set_message("le rapport de diagnostic n'a pas pu être créé")

    # ---------------------------------------------------------------- police du système
    @staticmethod
    def _read_police():
        try:
            out = subprocess.run([POLICE_CMD, "etat"], capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            out = ""
        return out if out in ("maquette", "fumee", "liquide", "classique") else "classique"

    def _get_police(self):
        return self._police

    police = Property(str, _get_police, notify=policeChanged)

    @Slot(str)
    def setPolice(self, choix):
        """Change la police de tout le système pour ce compte (script /usr/libexec/smoky/police)."""
        if choix not in ("maquette", "fumee", "liquide", "classique") or choix == self._police:
            return
        try:
            ok = subprocess.run([POLICE_CMD, choix], capture_output=True, text=True, timeout=30).returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        if ok:
            self._police = choix
            self.policeChanged.emit()
            self._set_message("police " + choix + " : déconnecte-toi puis reconnecte-toi pour tout redessiner")
        else:
            self._set_message("police non modifiée (outil police introuvable)")

    # ---------------------------------------------------------------- animations
    @staticmethod
    def _read_animations():
        try:
            out = subprocess.run([ANIMATIONS_CMD, "etat"], capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            out = ""
        return out if out in ("normales", "reduites") else "normales"

    def _get_animations(self):
        return self._animations

    animations = Property(str, _get_animations, notify=animationsChanged)

    @Slot(str)
    def setAnimations(self, choix):
        if choix not in ("normales", "reduites") or choix == self._animations:
            return
        try:
            ok = subprocess.run([ANIMATIONS_CMD, choix], capture_output=True, text=True, timeout=15).returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        if ok:
            self._animations = choix
            self.animationsChanged.emit()
            self._set_message("animations réduites" if choix == "reduites" else "animations normales")
        else:
            self._set_message("réglage des animations impossible (outil introuvable)")





POLICE_CMD = os.environ.get("SMOKY_POLICE_CMD", "/usr/libexec/smoky/police")
ANIMATIONS_CMD = os.environ.get("SMOKY_ANIMATIONS_CMD", "/usr/libexec/smoky/animations")
DIAG_CMD = os.environ.get("SMOKY_DIAG_CMD", "/usr/libexec/smoky/diag")


def single_instance(key):
    """Une seule fenêtre par appli : si elle tourne déjà, on la réveille et on s'arrête.
    Renvoie le serveur local (à brancher sur la fenêtre) ou None si une autre instance a répondu."""
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    if os.environ.get("SMOKY_MULTI_INSTANCE"):      # tests : plusieurs fenêtres autorisées
        return False
    name = f"{key}-{os.getuid()}"
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):
        sock.write(b"show")
        sock.waitForBytesWritten(500)
        sock.disconnectFromServer()
        return None
    QLocalServer.removeServer(name)                 # socket orphelin d'un plantage
    server = QLocalServer()
    server.listen(name)
    return server


def wake_on(server, window):
    """Ramène la fenêtre au premier plan quand une autre instance frappe à la porte."""
    if not server:
        return
    def incoming():
        c = server.nextPendingConnection()
        if c:
            c.waitForReadyRead(300)
            c.close()
        w = window() if callable(window) else window   # fenêtre cherchée au dernier moment
        w.show()
        w.raise_()
        w.requestActivate() if hasattr(w, "requestActivate") else w.activateWindow()
    server.newConnection.connect(incoming)

def main():
    app = QGuiApplication(sys.argv)
    if "--taux" in sys.argv:   # « smoky-helper --taux 120 » : fréquence de l'écran sans ouvrir la fenêtre (widget Énergie)
        h = Helper()
        h.setRefresh(int(sys.argv[sys.argv.index("--taux") + 1]))
        print(h._message)
        return 0
    _server = single_instance("smoky-helper")
    if _server is None:
        return 0
    # Typo SMOKY : Inter (texte) et Unbounded (titres), comme la maquette ; Nunito en « classique »
    from PySide6.QtGui import QFont, QFontDatabase
    for _f in sorted(Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(_f))
    # police système choisie dans Helper (« maquette » ou « classique », ~/.config/smoky/police)
    _choix = os.environ.get("SMOKY_POLICE") or ((lambda f: f.read_text().strip() if f.is_file() else "")(
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky/police"))
    _font = QFont({"classique": "Nunito"}.get(_choix, "Inter"))
    _font.setPointSizeF(max(10.0, app.font().pointSizeF()))
    app.setFont(_font)
    app.setApplicationName("SMOKY Helper")
    app.setDesktopFileName("smoky-helper")
    app.setWindowIcon(QIcon.fromTheme("smoky-helper"))
    helper = Helper()
    engine = QQmlApplicationEngine()
    # Système de design SMOKY partagé (module QML « Smoky » : jetons + composants)
    for _d in (os.environ.get("SMOKY_QML_DIR"), "/usr/lib/smoky-ui/qml",
               str(Path(__file__).resolve().parents[2] / "smoky-ui/qml"),
               str(Path(__file__).resolve().parents[2] / "lib/smoky-ui/qml")):
        if _d and Path(_d, "Smoky/qmldir").exists():
            engine.addImportPath(_d)
            break
    engine.rootContext().setContextProperty("helper", helper)
    engine.rootContext().setContextProperty("logoUrl", QUrl.fromLocalFile(str(LOGO)) if LOGO.exists() else "")
    engine.load(QUrl.fromLocalFile(str(HERE / "main.qml")))
    if not engine.rootObjects():
        return 1
    wake_on(_server, lambda: engine.rootObjects()[0])
    shot = os.environ.get("SMOKY_HELPER_SCREENSHOT")
    if shot:  # pour les tests : capture de la fenêtre puis sortie
        from PySide6.QtQuick import QQuickWindow
        from shiboken6 import Shiboken

        root0 = engine.rootObjects()[0]
        for var, prop in (("SMOKY_HELPER_WIDTH", "width"), ("SMOKY_HELPER_HEIGHT", "height")):
            if os.environ.get(var):
                root0.setProperty(prop, int(os.environ[var]))

        def defauts(qw):
            """Sur stderr (tests v0.93) : « tronqué : » (texte élidé), « déborde : » (texte qui sort de son
            bouton ou le touche à moins de 4 px), « cible < 44 : » (bouton trop petit pour un doigt)."""
            from PySide6.QtCore import QRectF

            def tous(item):
                for c in item.childItems():
                    yield c
                    yield from tous(c)
            for it in tous(qw.contentItem()):
                if not it.isVisible() or it.width() <= 0:
                    continue
                mo = it.metaObject()
                if mo.indexOfProperty("truncated") >= 0 and mo.indexOfProperty("contentWidth") >= 0:
                    t = it.property("text") or ""
                    if not t.strip():
                        continue
                    if it.property("truncated"):
                        print("tronqué :", t, file=sys.stderr)
                    p = it.parentItem()
                    while p is not None and p.metaObject().indexOfProperty("availableWidth") < 0:
                        p = p.parentItem()
                    if p is not None and p.width() > 0:
                        cw = it.property("contentWidth")
                        r = it.mapRectToItem(p, QRectF(0, 0, it.width(), it.height()))
                        if cw > it.width() + 0.5:                      # le texte dépasse sa propre boîte
                            print("déborde :", t, file=sys.stderr)
                        elif it.width() - cw < 1 and (r.left() < 4 or r.right() > p.width() - 4):
                            print("déborde :", t, file=sys.stderr)     # boîte à la taille du texte, collée au bord
                elif (mo.indexOfProperty("pressed") >= 0 and mo.indexOfProperty("availableWidth") >= 0
                      and "ScrollBar" not in mo.className()          # barre de défilement : pas une cible
                      and it.isEnabled() and min(it.width(), it.height()) < 44):
                    print("cible < 44 :", it.property("text") or "", f"{it.width():.0f}×{it.height():.0f}",
                          file=sys.stderr)

        def capture():
            try:
                root = engine.rootObjects()[0]
                qw = Shiboken.wrapInstance(Shiboken.getCppPointer(root)[0], QQuickWindow)
                defauts(qw)
                qw.grabWindow().save(shot)
            finally:
                app.quit()

        QTimer.singleShot(int(os.environ.get("SMOKY_HELPER_DELAY", "800")), capture)
    code = app.exec()
    del engine  # la fenêtre disparaît avant l'objet helper qu'elle utilise
    return code


if __name__ == "__main__":
    sys.exit(main())
