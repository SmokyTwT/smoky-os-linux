"""SMOKY CAMPUS — lien entre Moodle (moodle.py, store.py) et la fenêtre (main.qml)."""

from __future__ import annotations

import json
import os
import secrets
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtQml import QQmlApplicationEngine

from . import echeances, store
from .moodle import AuthError, Moodle, MoodleError

HERE = Path(__file__).resolve().parent
LOGO = Path(os.environ.get("SMOKY_LOGO", "/usr/share/plymouth/themes/smoky/logo.png"))
PLANNER_LIB = os.environ.get("SMOKY_PLANNER_LIB", "/usr/lib/smoky-planner")
JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
TYPES = {"resource": "Fichier", "folder": "Dossier", "url": "Lien", "page": "Page", "assign": "Devoir",
         "quiz": "Test", "forum": "Forum", "label": "", "book": "Livre", "lesson": "Leçon", "h5pactivity": "Activité"}


def human_size(n):
    for unit in ("o", "Ko", "Mo", "Go"):
        if n < 1024 or unit == "Go":
            return f"{n:.0f} {unit}" if unit == "o" else f"{n:.1f} {unit}".replace(".", ",")
        n /= 1024


def fmt_max(v):
    """Barème : 20 → « 20 », 12.5 → « 12,5 », absent → « »."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return ""
    return str(int(f)) if f == int(f) else f"{f:g}".replace(".", ",")


def due_label(ts):
    if not ts:
        return "sans date limite"
    d = datetime.fromtimestamp(ts)
    days = (d.date() - datetime.now().date()).days
    when = f"{d:%H:%M}"
    if days < 0:
        return f"en retard ({d.day} {MOIS[d.month - 1]})"
    if days == 0:
        return f"aujourd'hui à {when}"
    if days == 1:
        return f"demain à {when}"
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]} à {when}"


class Backend(QObject):
    changed = Signal()
    messageChanged = Signal()
    _finished = Signal(object, object)          # (fonction à appeler, résultat) depuis un fil de travail

    def __init__(self):
        super().__init__()
        self.cache = store.Cache()
        self.keyring = store.Keyring()
        self.ech = echeances.Echeances()        # états des devoirs : fichier à part (retour arrière sans risque)
        self.token = None
        self._page = "login"
        self._busy = ""
        self._message = ""
        self._course = None
        self._login_mode = "password"
        self._finished.connect(lambda fn, res: fn(res))
        if self.cache.site:
            self.token = self.keyring.lookup(self.cache.site)
            self._page = "main"
            courses = self.cache.data.get("courses", [])
            self._course = courses[0]["id"] if courses else None
            if self.token and os.environ.get("SMOKY_CAMPUS_NO_SYNC") is None:
                QTimer.singleShot(300, self.refresh)

    # ------------------------------------------------------------ outils
    def _run(self, label, work, done):
        """Lance `work()` dans un fil de travail, puis `done(résultat ou exception)` dans la fenêtre."""
        self._busy = label
        self.changed.emit()

        def target():
            try:
                res = work()
            except Exception as e:      # remonté tel quel à `done`
                res = e
            self._finished.emit(lambda r: (self._end_busy(), done(r)), res)

        threading.Thread(target=target, daemon=True).start()

    def _end_busy(self):
        self._busy = ""
        self.changed.emit()

    def say(self, text):
        self._message = text
        self.messageChanged.emit()

    def _moodle(self):
        return Moodle(self.cache.site, self.token)

    # ------------------------------------------------------------ propriétés
    @Property(str, notify=messageChanged)
    def message(self):
        return self._message

    @Property(str, notify=changed)
    def page(self):
        return self._page

    @Property(str, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def loginMode(self):
        return self._login_mode

    @Property(str, notify=changed)
    def site(self):
        return self.cache.site

    @Property(str, notify=changed)
    def user(self):
        return self.cache.data.get("user", "")

    @Property(bool, notify=changed)
    def online(self):
        return bool(self.token)

    @Property(bool, notify=changed)
    def keyringAvailable(self):
        return self.keyring.available

    @Property(str, notify=changed)
    def fetched(self):
        t = self.cache.data.get("fetched")
        if not t:
            return ""
        d = datetime.fromtimestamp(t)
        return f"mis à jour le {d.day} {MOIS[d.month - 1]} à {d:%H:%M}"

    @Property("QVariantList", notify=changed)
    def courses(self):
        return [{"id": c["id"], "name": c.get("fullname", ""), "short": c.get("shortname", ""),
                 "current": c["id"] == self._course} for c in self.cache.data.get("courses", [])]

    def _course_name(self, cid):
        return next((c.get("fullname", "") for c in self.cache.data.get("courses", []) if c["id"] == cid), "")

    @Property(str, notify=changed)
    def courseName(self):
        return self._course_name(self._course)

    @Property("QVariantList", notify=changed)
    def sections(self):
        if self._course is None:
            return []
        cname = self._course_name(self._course)
        out = []
        for sec in self.cache.data.get("contents", {}).get(str(self._course), []):
            items = []
            for mod in sec.get("modules", []):
                kind = mod.get("modname", "")
                if kind == "label":
                    continue
                files = [f for f in mod.get("contents", []) if f.get("type") == "file"]
                url = next((f.get("fileurl") for f in mod.get("contents", []) if f.get("type") == "url"), "")
                item = {"id": mod.get("id"), "name": mod.get("name", ""), "type": TYPES.get(kind, kind.capitalize()),
                        "kind": kind, "url": url or mod.get("url", ""), "files": []}
                for f in files:
                    local = store.local_path(cname, f.get("filename", "fichier"))
                    item["files"].append({"name": f.get("filename", ""), "size": human_size(int(f.get("filesize") or 0)),
                                          "url": f.get("fileurl", ""), "local": local.exists(), "path": str(local)})
                items.append(item)
            if items or sec.get("summary"):
                out.append({"name": sec.get("name", ""), "items": items})
        return out

    @Property("QVariantList", notify=changed)
    def assignments(self):
        now = time.time()
        planned = set(self._planner_titles())
        out = []
        for a in self.cache.data.get("assignments", []):
            due = a.get("due") or 0
            if due and due < now - 7 * 86400:
                continue            # vieux devoirs : masqués
            out.append({"id": a["id"], "name": a["name"], "course": a.get("course", ""), "due": due_label(due),
                        "late": bool(due and due < now), "soon": bool(due and now <= due < now + 3 * 86400),
                        "planned": a["name"] in planned})
        return out

    def _echeances(self):
        return echeances.liste(self.cache.data.get("assignments", []), self.ech.pour(self.cache.site),
                               self.cache.site, set(self._planner_titles()))

    @Property("QVariantList", notify=changed)
    def echeances(self):
        """Colonne « Échéances » : devoirs (rendu, brouillon, à rendre…) et activités datées, par groupe de date."""
        return self._echeances()

    @Property(int, notify=changed)
    def aFaire(self):
        return echeances.a_faire(self._echeances())

    @Property("QVariantList", notify=changed)
    def grades(self):
        out = []
        for ug in self.cache.data.get("grades", {}).get(str(self._course), []):
            for g in ug.get("gradeitems", []):
                name = g.get("itemname") or ("Moyenne du cours" if g.get("itemtype") == "course" else "")
                if not name:
                    continue
                grade = g.get("gradeformatted") or "–"
                out.append({"name": name, "grade": grade, "max": fmt_max(g.get("grademax")),
                            "total": g.get("itemtype") == "course"})
        return out

    # ------------------------------------------------------------ connexion
    @Slot(str)
    def checkSite(self, site):
        def work():
            return Moodle(site).public_config()

        def done(res):
            if isinstance(res, Exception):
                self._login_mode = "password"
                self.say(str(res))
            else:
                self._login_mode = "sso" if int(res.get("typeoflogin", 1)) in (2, 3) else "password"
                self.say(f"{res.get('sitename', 'Moodle')} : " +
                         ("connexion par la page de l'université" if self._login_mode == "sso" else "connexion par identifiant"))
            self.changed.emit()
        self._run("Vérification de la Moodle…", work, done)

    @Slot(str, str, str)
    def login(self, site, username, password):
        def work():
            m = Moodle(site)
            m.login(username.strip(), password)
            return m
        self._run("Connexion…", work, self._after_login)

    def _after_login(self, res):
        if isinstance(res, Exception):
            self.say(str(res))
            return
        m = res
        self.token = m.token
        self.cache.data["site"] = m.site
        if not self.keyring.store(m.site, m.token):
            self.say("Trousseau indisponible : il faudra te reconnecter au prochain démarrage")
        self._page = "main"
        self.changed.emit()
        self.refresh()

    @Slot(str)
    def ssoStart(self, site):
        try:
            m = Moodle(site)
        except MoodleError as e:
            self.say(str(e))
            return
        passport = secrets.token_hex(8)
        f = store.data_dir() / "sso.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"site": m.site, "passport": passport, "time": time.time()}))
        os.chmod(f, 0o600)
        QDesktopServices.openUrl(QUrl(m.sso_url(passport)))
        self.say("Connecte-toi dans le navigateur : SMOKY CAMPUS reprendra la main tout seul")

    @Slot(str)
    def handleUrl(self, url):
        """Retour de la connexion par l'université : smokycampus://token=…"""
        f = store.data_dir() / "sso.json"
        try:
            pending = json.loads(f.read_text())
            if time.time() - pending.get("time", 0) > 900:
                raise AuthError("retour de connexion trop ancien, recommence")
            token = Moodle.parse_sso(url, pending["site"], pending["passport"])
        except (OSError, ValueError, KeyError):
            self.say("Aucune connexion en attente")
            return
        except AuthError as e:
            self.say(str(e))
            return
        finally:
            f.unlink(missing_ok=True)
        m = Moodle(pending["site"], token)
        self._after_login(m)

    @Slot()
    def logout(self):
        if self.cache.site:
            self.keyring.clear(self.cache.site)
        self.token = None
        self.cache.clear()
        self.ech.clear()
        self._course = None
        self._page = "login"
        self.changed.emit()
        self.say("Déconnecté. Les fichiers téléchargés restent dans Documents/SMOKY Campus.")

    # ------------------------------------------------------------ données
    @Slot()
    def refresh(self):
        if not self.token:
            self.say("Hors ligne : reconnecte-toi pour mettre à jour")
            return
        m = self._moodle()

        def work():
            store.sync(m, self.cache)               # cours, contenus, notes, devoirs (lève AuthError si refusé)
            return echeances.synchroniser(m, self.cache, self.ech)    # ne lève rien : garde la copie précédente

        def done(res):
            if isinstance(res, AuthError):
                self.token = None
                self.keyring.clear(self.cache.site)
                self.say(str(res))
            elif isinstance(res, Exception):
                self.say(f"Hors ligne : {res}")
            else:
                courses = self.cache.data.get("courses", [])
                if self._course not in [c["id"] for c in courses]:
                    self._course = courses[0]["id"] if courses else None
                manque = res["erreurs"] + (0 if res["calendrier"] else 1)
                self.say("Cours à jour" if not manque else
                         "Cours à jour, mais certaines échéances n'ont pas pu être relues : copie précédente affichée")
            self.changed.emit()
        self._run("Mise à jour des cours…", work, done)

    @Slot(int)
    def openCourse(self, cid):
        self._course = cid
        self.changed.emit()

    @Slot(str, str)
    def openFile(self, url, name):
        """Ouvre un fichier : la copie locale s'il y en a une, sinon téléchargement puis ouverture."""
        dest = store.local_path(self.courseName, name)
        if dest.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(dest)))
            return
        if not self.token:
            self.say("Hors ligne : ce fichier n'a pas encore été téléchargé")
            return
        m = self._moodle()

        def done(res):
            if isinstance(res, Exception):
                self.say(str(res))
            else:
                self.say(f"Téléchargé : {res.name}")
                if os.environ.get("SMOKY_CAMPUS_NO_OPEN") is None:
                    QDesktopServices.openUrl(QUrl.fromLocalFile(str(res)))
            self.changed.emit()
        self._run(f"Téléchargement de {name}…", lambda: m.download(url, dest), done)

    @Slot(str)
    def openLink(self, url):
        if url:
            QDesktopServices.openUrl(QUrl(url))

    # ------------------------------------------------------------ SMOKY PLANNER
    def _planner(self):
        if PLANNER_LIB not in sys.path:
            sys.path.insert(0, PLANNER_LIB)
        from smoky_planner import model as pm     # noqa: E402
        return pm

    def _planner_titles(self):
        try:
            pm = self._planner()
            return [h.title for h in pm.Planner().homework]
        except Exception:
            return []

    @Slot(int)
    def addToPlanner(self, aid):
        a = next((x for x in self.cache.data.get("assignments", []) if x["id"] == aid), None)
        if a is None:
            return
        try:
            pm = self._planner()
            p = pm.Planner()
            due = datetime.fromtimestamp(a["due"]).strftime("%Y-%m-%dT%H:%M") if a.get("due") else ""
            if not any(h.title == a["name"] for h in p.homework):
                p.add_homework(a["name"], a.get("course", ""), due)
                p.save()
            self.say(f"« {a['name']} » ajouté aux devoirs de SMOKY PLANNER")
        except Exception as e:
            self.say(f"SMOKY PLANNER indisponible : {e}")
        self.changed.emit()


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
    app.setApplicationName("SMOKY CAMPUS")
    app.setDesktopFileName("smoky-campus")
    app.setWindowIcon(QIcon.fromTheme("smoky-campus"))
    url_arg = next((a for a in sys.argv[1:] if a.startswith("smokycampus:")), None)

    # Une seule fenêtre : le retour de connexion (nouveau lancement avec l'adresse) est transmis à la première.
    name = f"smoky-campus-{os.getuid()}"
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):
        sock.write((url_arg or "show").encode())
        sock.waitForBytesWritten(1000)
        sock.disconnectFromServer()
        return 0
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.listen(name)

    backend = Backend()
    engine = QQmlApplicationEngine()
    # Système de design SMOKY partagé (module QML « Smoky » : jetons + composants)
    for _d in (os.environ.get("SMOKY_QML_DIR"), "/usr/lib/smoky-ui/qml",
               str(Path(__file__).resolve().parents[2] / "smoky-ui/qml"),
               str(Path(__file__).resolve().parents[2] / "lib/smoky-ui/qml")):
        if _d and Path(_d, "Smoky/qmldir").exists():
            engine.addImportPath(_d)
            break
    engine.rootContext().setContextProperty("campus", backend)
    engine.rootContext().setContextProperty("logoUrl", QUrl.fromLocalFile(str(LOGO)) if LOGO.exists() else "")
    engine.load(QUrl.fromLocalFile(str(HERE / "main.qml")))
    if not engine.rootObjects():
        return 1
    def incoming():
        c = server.nextPendingConnection()
        c.waitForReadyRead(1000)
        msg = bytes(c.readAll()).decode(errors="replace")
        if msg.startswith("smokycampus:"):
            backend.handleUrl(msg)
        engine.rootObjects()[0].requestActivate()
    server.newConnection.connect(incoming)
    if url_arg:
        QTimer.singleShot(200, lambda: backend.handleUrl(url_arg))

    shot = os.environ.get("SMOKY_CAMPUS_SCREENSHOT")
    if shot:
        capture_ui = _smoky_ui()
        capture_ui.tailles(engine.rootObjects()[0], "CAMPUS")
        if os.environ.get("SMOKY_CAMPUS_PANEL"):          # fenêtre étroite : colonne « À rendre » ouverte
            engine.rootObjects()[0].setProperty("asgOpen", True)

        def capture():
            try:
                capture_ui.capturer(engine.rootObjects()[0], shot)   # défauts puis image
            finally:
                app.quit()
        QTimer.singleShot(int(os.environ.get("SMOKY_CAMPUS_SHOT_DELAY", "900")), capture)
    code = app.exec()
    del engine
    return code


if __name__ == "__main__":
    sys.exit(main())
