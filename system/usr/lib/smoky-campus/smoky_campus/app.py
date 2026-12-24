"""SMOKY CAMPUS — lien entre Moodle (moodle.py, store.py) et la fenêtre (main.qml)."""

from __future__ import annotations

import importlib
import json
import os
import queue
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

from . import echeances, horsligne, store
from .moodle import AuthError, Moodle, MoodleError

HERE = Path(__file__).resolve().parent
LOGO = Path(os.environ.get("SMOKY_LOGO", "/usr/share/plymouth/themes/smoky/logo.png"))
PLANNER_LIB = os.environ.get("SMOKY_PLANNER_LIB", "/usr/lib/smoky-planner")
JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
MARGE_DISQUE = 200 * 1024 * 1024        # « Tout télécharger » laisse toujours 200 Mo libres
PARALLELE = 2                           # fichiers téléchargés en même temps (ménage la Moodle et le Wi-Fi)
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
    montrerEcheance = Signal(int, str)          # --ouvrir : (rang dans la colonne, « genre numéro »)
    montrerCours = Signal()
    _finished = Signal(object, object)          # (fonction à appeler, résultat) depuis un fil de travail

    def __init__(self):
        super().__init__()
        self.cache = store.Cache()
        self.keyring = store.Keyring()
        self.ech = echeances.Echeances()        # états des devoirs : fichier à part (retour arrière sans risque)
        self.places = horsligne.Emplacements()  # où est rangé chaque fichier, et sa version : fichier à part aussi
        self._token = None
        self._lecture = None                    # fil qui lit le jeton dans le trousseau (voir token)
        self._page = "login"
        self._busy = ""
        self._message = ""
        self._course = None
        self._login_mode = "password"
        self._dl = None                         # « Tout télécharger » en cours (un seul à la fois)
        self._seuls = set()                     # fichiers demandés un par un, en train d'arriver
        self._finished.connect(lambda fn, res: fn(res))
        if self.cache.site:
            if self.keyring.available:
                self._lire_jeton(self.cache.site)
            self._page = "main"
            courses = self.cache.data.get("courses", [])
            self._course = courses[0]["id"] if courses else None
            for c in courses:                   # avant toute mise à jour : elle peut changer l'ordre des fichiers
                self._fichiers_du_cours(c["id"], noter=False)
            self.places.enregistrer()

    # ------------------------------------------------------------ jeton (trousseau)
    def _lire_jeton(self, site):
        """Le trousseau répond en dehors du fil de la fenêtre : verrouillé (KWallet attend son mot de passe), il retardait
        l'ouverture de Campus jusqu'à 15 s."""
        def lire():
            fil.jeton = self.keyring.lookup(site)
            self._finished.emit(self._jeton_lu, fil)
        fil = self._lecture = threading.Thread(target=lire, daemon=True)
        fil.jeton = None
        fil.start()

    def _jeton_lu(self, fil):
        if self._lecture is fil:                # sinon : déjà demandé (token), ou remplacé par une nouvelle connexion
            self.token = fil.jeton
        if not self._token:
            self.changed.emit()                 # « Hors ligne » ; sinon rien ne change à l'écran, qui dit déjà « En ligne »
        elif self._token == fil.jeton and os.environ.get("SMOKY_CAMPUS_NO_SYNC") is None:
            QTimer.singleShot(300, self.refresh)

    @property
    def token(self):
        """Le jeton ; attend la réponse du trousseau si elle n'est pas arrivée. L'affichage passe par `online`, qui
        n'attend jamais."""
        fil = self._lecture
        if fil is not None:
            fil.join()
            if self._lecture is fil:
                self._token, self._lecture = fil.jeton, None
        return self._token

    @token.setter
    def token(self, jeton):
        self._token, self._lecture = jeton, None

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
        return self._lecture is not None or bool(self._token)     # trousseau pas encore lu : « En ligne », le cas courant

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
        return [{"id": c["id"], "name": c.get("fullname", ""), "short": c.get("shortname", "")}
                for c in self.cache.data.get("courses", [])]

    @Property("QVariant", notify=changed)
    def course(self):
        """Numéro du cours ouvert : à part de la liste, qui n'est donc pas refaite (ni ramenée en haut, ni privée du
        focus) chaque fois qu'on ouvre un cours."""
        return self._course

    def _course_name(self, cid):
        return next((c.get("fullname", "") for c in self.cache.data.get("courses", []) if c["id"] == cid), "")

    @Property(str, notify=changed)
    def courseName(self):
        return self._course_name(self._course)

    @Property("QVariantList", notify=changed)
    def sections(self):
        if self._course is None:
            return []
        dest = {f["id"]: str(f["dest"]) for f in self._fichiers_du_cours(self._course)}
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
                    local = dest.get(horsligne.identite(f.get("fileurl") or ""), "")
                    item["files"].append({"name": store.sans_inversion(f.get("filename", "")), "size": human_size(int(f.get("filesize") or 0)),
                                          "url": f.get("fileurl", ""), "path": local})
                items.append(item)
            if items or sec.get("summary"):
                out.append({"name": sec.get("name", ""), "items": items})
        return out

    @Property("QVariantMap", notify=changed)
    def locaux(self):
        """Fichiers du cours déjà hors ligne : {chemin: vrai}. À part de `sections` : un téléchargement ne refait pas
        toute la liste (elle remontait en haut et le bouton touché perdait le focus, à chaque fichier)."""
        return {f["path"]: True for s in self.sections for m in s["items"] for f in m["files"] if os.path.exists(f["path"])}

    # ------------------------------------------------------------ cours hors ligne (« Tout télécharger »)
    def _fichiers_du_cours(self, cid, noter=True):
        """Fichiers d'un cours, une fois chacun, avec leur place sur le PC (voir horsligne.py)."""
        out = self.places.fichiers(self._course_name(cid), [
            f for sec in self.cache.data.get("contents", {}).get(str(cid), [])
            for mod in sec.get("modules", []) for f in mod.get("contents", [])])
        if noter:
            self.places.enregistrer()
        return out

    def _present(self, f):
        """Reprise : un fichier déjà là, dans la version de la Moodle, n'est pas retéléchargé."""
        return self.places.etat(f) == "present"

    @Property("QVariantMap", notify=changed)
    def nouvelles(self):
        """Fichiers déjà hors ligne, remplacés depuis par l'enseignant : {chemin: vrai}."""
        return {str(f["dest"]): True for f in self._fichiers_du_cours(self._course)
                if self.places.etat(f) == "nouvelle"} if self._course is not None else {}

    @Property(int, notify=changed)
    def offlineTotal(self):
        return len(self._fichiers_du_cours(self._course)) if self._course is not None else 0

    @Property(int, notify=changed)
    def offlineLocal(self):
        if self._course is None:
            return 0
        return sum(1 for f in self._fichiers_du_cours(self._course) if self._present(f))

    @Property(bool, notify=changed)
    def dlActive(self):
        return self._dl is not None

    @Property(str, notify=changed)
    def dlText(self):
        """Progression : « 3 / 12 » (fichiers traités, réussis ou non, sur fichiers à télécharger)."""
        d = self._dl
        return f"{d['faits'] + d['erreurs']} / {d['total']}" if d else ""

    @Slot()
    def downloadCourse(self):
        """Télécharge tous les fichiers du cours affiché pour le travail hors ligne."""
        if self._dl is not None:
            self.say("Un téléchargement de cours est déjà en cours")
            return
        if self._course is None:
            return
        cname = self._course_name(self._course)
        fichiers = self._fichiers_du_cours(self._course)
        todo = [f for f in fichiers if not self._present(f) and f["dest"] not in self._seuls]
        if not fichiers:
            self.say("Ce cours n'a aucun fichier à télécharger")
            return
        if not todo:
            self.say("Le dernier fichier de ce cours arrive" if self._seuls else "Tout ce cours est déjà disponible hors ligne")
            return
        if not self.token:
            self.say("Hors ligne : reconnecte-toi pour télécharger ce cours")
            return
        horsligne.oublier_partiels(todo[0]["dest"].parent, fichiers)
        besoin = sum(max(0, f["size"] - horsligne.deja_recu(f)) for f in todo)
        try:
            libre = store.espace_libre(store.files_dir())
        except OSError:
            libre = 0
        if libre < besoin + MARGE_DISQUE:
            self.say(f"Espace disque insuffisant : {human_size(besoin)} à télécharger, "
                     f"{human_size(max(0, libre - MARGE_DISQUE))} disponibles")
            return
        stop = threading.Event()
        self._dl = d = {"course": self._course, "name": cname, "total": len(todo), "faits": 0, "erreurs": 0,
                        "stop": stop, "premiere": "", "dests": {f["dest"] for f in todo}}
        m = d["moodle"] = self._moodle()

        def un(f):
            if stop.is_set():
                return "annule"
            try:
                m.download(f["url"], f["dest"], stop, lambda recu: self.places.ranger(f, recu))
                res = True
            except (MoodleError, OSError) as e:
                res = "annule" if stop.is_set() else f"{f['name']} : {e}"
            self._finished.emit(self._dl_un, res)
            return res

        file = queue.SimpleQueue()
        for f in todo:
            file.put(f)

        def ouvrier():
            while not stop.is_set():
                try:
                    f = file.get_nowait()
                except queue.Empty:
                    return
                un(f)

        def target():
            # fils « daemon » : fermer la fenêtre n'attend pas la fin d'un gros fichier (la suite est
            # demandée au prochain essai)
            ouvriers = [threading.Thread(target=ouvrier, daemon=True) for _ in range(min(PARALLELE, len(todo)))]
            try:
                for t in ouvriers:
                    t.start()
                for t in ouvriers:
                    t.join()
            finally:
                self._finished.emit(self._dl_fin, d)

        threading.Thread(target=target, daemon=True).start()
        self.say(f"Téléchargement de {len(todo)} fichier{'s' if len(todo) > 1 else ''} pour le hors ligne…")
        self.changed.emit()

    def _dl_un(self, res):
        d = self._dl
        if d is None:
            return
        if res is True:
            d["faits"] += 1
        elif res != "annule":
            d["erreurs"] += 1
            # jamais de jeton dans un message (il n'y est pas, mais on s'en assure)
            d["premiere"] = d["premiere"] or (res.replace(self.token, "…") if self.token else res)
        self.changed.emit()

    def _dl_fin(self, d):
        self._dl = None
        garde = " ; ta version modifiée est gardée à côté" if d["moodle"].gardes else ""
        if d["stop"].is_set():
            self.say(f"Téléchargement annulé : {d['faits']} / {d['total']} fichiers")
        elif d["erreurs"]:
            self.say(f"{d['faits']} / {d['total']} fichiers téléchargés, {d['erreurs']} en erreur ({d['premiere']})" + garde)
        else:
            self.say(f"Cours disponible hors ligne : {d['total']} fichier{'s' if d['total'] > 1 else ''} téléchargé"
                     f"{'s' if d['total'] > 1 else ''}"
                     + garde)
        self.changed.emit()

    @Slot()
    def cancelDownload(self):
        if self._dl is not None:
            self._dl["stop"].set()
            self.say("Annulation du téléchargement…")

    @Property("QVariantList", notify=changed)
    def assignments(self):
        now = time.time()
        planned = set(self._planner_titles())
        out = []
        for a in self.cache.data.get("assignments", []):
            due = store.date_sure(a.get("due"))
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
                grade = echeances._texte(g.get("gradeformatted")) or "–"      # Moodle y met parfois une icône HTML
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
        store._ecrire(f, {"site": m.site, "passport": passport, "time": time.time()})      # 0600 dès la création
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

    def montrerElement(self, element):
        """--ouvrir cours:<n°>, echeance:<n°> ou activite:<n°> : dans la copie hors ligne, sans rien demander à la Moodle.
        Page de connexion : une adresse ou un mot de passe est peut-être en train d'être tapé, rien ne bouge."""
        ouvrir = _smoky_ui("ouvrir")
        genre, ident, _page = ouvrir.lire(element) or ("", "", 0)
        if self._page != "main":
            return
        if genre == "cours":
            cid = next((c["id"] for c in self.cache.data.get("courses", []) if ouvrir.etiquette(c["id"]) == ident), None)
            if cid is None:
                self.say("Ce cours n'est plus dans ta liste")
                return
            self.openCourse(cid)
            self.montrerCours.emit()
        elif genre in ("echeance", "activite"):
            sorte = "devoir" if genre == "echeance" else genre
            for i, e in enumerate(self._echeances()):
                if e["genre"] == sorte and ouvrir.etiquette(e["id"]) == ident:
                    self.montrerEcheance.emit(i, f"{sorte} {e['id']}")
                    return
            self.say("Cette échéance n'est plus dans la liste")

    @Slot()
    def logout(self):
        self.cancelDownload()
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
            res = echeances.synchroniser(m, self.cache, self.ech)     # ne lève rien : garde la copie précédente
            self._vers_planner(m.site)
            return res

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
        f = self._fichier(url)
        if f is None:
            return
        if f["dest"].exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(f["dest"])))
            return
        self._telecharger(f, "Hors ligne : ce fichier n'a pas encore été téléchargé", "Téléchargé", ouvrir=True)

    @Slot(str)
    def updateFile(self, url):
        """« nouvelle version » : celle que l'enseignant a mise depuis (une version annotée est gardée à côté)."""
        f = self._fichier(url)
        if f is not None:
            self._telecharger(f, "Hors ligne : reconnecte-toi pour mettre à jour ce fichier", "Mis à jour")

    def _fichier(self, url):
        ident = horsligne.identite(url)
        return next((f for f in self._fichiers_du_cours(self._course) if f["id"] == ident), None)

    def _telecharger(self, f, hors_ligne, fait, ouvrir=False):
        if not self.token:
            self.say(hors_ligne)
            return
        # jamais deux écritures du même fichier : elles le gâcheraient
        if self._dl is not None and f["dest"] in self._dl["dests"]:
            self.say("Ce fichier arrive avec le téléchargement du cours en cours")
            return
        if f["dest"] in self._seuls:
            return
        self._seuls.add(f["dest"])
        m = self._moodle()

        def done(res):
            self._seuls.discard(f["dest"])
            if isinstance(res, Exception):
                self.say(str(res))
            else:
                self.say(f"{fait} : {res.name}" + (" ; ta version modifiée est gardée à côté" if m.gardes else ""))
                if ouvrir and os.environ.get("SMOKY_CAMPUS_NO_OPEN") is None:
                    QDesktopServices.openUrl(QUrl.fromLocalFile(str(res)))
            self.changed.emit()
        self._run(f"Téléchargement de {f['name']}…",
                  lambda: m.download(f["url"], f["dest"], ranger=lambda recu: self.places.ranger(f, recu)), done)

    @Slot(str)
    def openLink(self, url):
        if url and QUrl(url).scheme() in ("https", "http"):      # jamais file:// ni une autre appli (texte de la Moodle)
            QDesktopServices.openUrl(QUrl(url))
        elif url:
            self.say("Lien refusé : ce n'est pas une page web")

    # ------------------------------------------------------------ SMOKY PLANNER
    def _planner(self):
        if PLANNER_LIB not in sys.path:
            sys.path.insert(0, PLANNER_LIB)
        from smoky_planner import model as pm     # noqa: E402
        return pm

    def _vers_planner(self, site):
        """Échéances reportées dans les devoirs de Planner (fil de travail). Planner absent ou illisible : Campus continue."""
        try:
            from . import versplanner
            versplanner.reporter(site, echeances.liste(self.cache.data.get("assignments", []), self.ech.pour(site), site, set()))
        except Exception as e:
            print(f"échéances non reportées dans Planner : {type(e).__name__}", file=sys.stderr)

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
            from . import versplanner        # écrit sous le verrou de Planner et de ses rappels
            versplanner.ajouter(self.cache.site, {"genre": "devoir", "id": aid, "name": a["name"],
                                                  "course": a.get("course", ""), "ts": a.get("due") or 0})
            self.say(f"« {a['name']} » ajouté aux devoirs de SMOKY PLANNER")
        except Exception as e:
            self.say(f"SMOKY PLANNER indisponible : {e}")
        self.changed.emit()


def _smoky_ui(module="capture"):
    """Module partagé smoky_ui.<module> (capture : tests ; ouvrir : --ouvrir) : dossier smoky-ui voisin, comme le QML."""
    ici = Path(__file__).resolve().parents[2]
    for d in (os.environ.get("SMOKY_UI_DIR"), ici / "smoky-ui", ici / "lib/smoky-ui", "/usr/lib/smoky-ui"):
        if d and Path(d, "smoky_ui/capture.py").is_file():
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))
            break
    return importlib.import_module("smoky_ui." + module)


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

    ouvrir = _smoky_ui("ouvrir")
    element = ouvrir.demande(sys.argv)

    # Une seule fenêtre : le retour de connexion (nouveau lancement avec l'adresse) est transmis à la première.
    name = f"smoky-campus-{os.getuid()}"
    server = None
    if not os.environ.get("SMOKY_MULTI_INSTANCE"):  # tests : plusieurs fenêtres autorisées (comme les autres applis)
        sock = QLocalSocket()
        sock.connectToServer(name)
        if sock.waitForConnected(300):
            sock.write(url_arg.encode() if url_arg else ouvrir.message(element))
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
    _smoky_ui("assistant").brancher(engine, "Campus")
    engine.load(QUrl.fromLocalFile(str(HERE / "main.qml")))
    if not engine.rootObjects():
        return 1
    def incoming():
        msg = ouvrir.recevoir(server.nextPendingConnection(), 1000)
        if msg is None:
            return
        demande, jeton = ouvrir.comprendre(msg)
        if msg.startswith("smokycampus:"):
            backend.handleUrl(msg)
        ouvrir.devant(engine.rootObjects()[0], jeton)
        if demande:
            backend.montrerElement(demande)
    if server is not None:
        server.newConnection.connect(incoming)
    if url_arg:
        QTimer.singleShot(200, lambda: backend.handleUrl(url_arg))
    if element:
        QTimer.singleShot(0, lambda: backend.montrerElement(element))

    shot = os.environ.get("SMOKY_CAMPUS_SCREENSHOT")
    if shot:
        capture_ui = _smoky_ui()
        capture_ui.tailles(engine.rootObjects()[0], "CAMPUS")
        if os.environ.get("SMOKY_CAMPUS_PANEL"):          # fenêtre étroite : colonne « À rendre » ouverte
            engine.rootObjects()[0].setProperty("asgOpen", True)
        if os.environ.get("SMOKY_CAMPUS_TOUT_TELECHARGER"):   # capture pendant « Tout télécharger »
            backend.downloadCourse()

        def capture():
            try:
                capture_ui.capturer(engine.rootObjects()[0], shot)   # défauts puis image
            finally:
                app.quit()
        QTimer.singleShot(int(os.environ.get("SMOKY_CAMPUS_SHOT_DELAY", "900")), capture)
    code = app.exec()
    backend.cancelDownload()                    # fenêtre fermée : on n'entame plus de nouveau fichier
    del engine
    return code


if __name__ == "__main__":
    sys.exit(main())
