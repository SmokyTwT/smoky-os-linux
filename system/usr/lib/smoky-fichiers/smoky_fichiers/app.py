"""SMOKY FICHIERS — gestionnaire de fichiers tactile (lien entre core.py et main.qml)."""
from __future__ import annotations

import importlib
import json
import os
import sys
import threading
from pathlib import Path

from PySide6.QtCore import (Property, QFileSystemWatcher, QMimeDatabase, QObject, QSize, QStandardPaths,
                            QStorageInfo, QTimer, QUrl, Signal, Slot, Qt)
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickImageProvider

from . import core
from .modele import Modele

HERE = Path(__file__).resolve().parent
LOGO = Path(os.environ.get("SMOKY_LOGO", "/usr/share/plymouth/themes/smoky/logo.png"))
MIME = QMimeDatabase()
# Ce qui bouge quand un disque arrive, part, est monté ou reçoit une étiquette : lu avant de lancer lsblk
TEMOINS = (Path("/proc/partitions"), Path("/proc/self/mountinfo"))
UDEV = Path("/run/udev/data")


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "smoky-fichiers.json"


def temoins_disques():
    """Partitions, montages et date de la base d'udev (étiquettes) ; None si on ne peut pas savoir."""
    try:
        lus = [p.read_bytes() for p in TEMOINS]
    except OSError:
        return None
    try:
        lus.append(UDEV.stat().st_mtime_ns)      # udev remplace un fichier de ce dossier à chaque événement
    except OSError:
        return None                              # sans udev, une étiquette changée passerait inaperçue
    return lus


class IconProvider(QQuickImageProvider):
    """image://icone/<nom> : icône du thème (Smoky → Breeze sombre), sinon une tuile neutre."""

    def __init__(self):
        super().__init__(QQuickImageProvider.Pixmap)

    def requestPixmap(self, name, size, requested):
        s = requested if requested.isValid() and requested.width() > 0 else QSize(64, 64)
        icon = QIcon(name) if name.startswith("/") else QIcon.fromTheme(name)     # une appli peut donner un chemin
        if icon.isNull() and "-" in name:
            icon = QIcon.fromTheme(name.split("-")[0] + "-x-generic")
        if not icon.isNull():
            pm = icon.pixmap(s)
            if not pm.isNull():
                return pm
        pm = QPixmap(s)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        folder = name.startswith(("folder", "inode-directory", "user-"))
        p.setBrush(QColor("#C8D2E8" if folder else "#2A2A32"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(s.width() * 0.12, s.height() * 0.18, s.width() * 0.76, s.height() * 0.66, s.width() * 0.14, s.width() * 0.14)
        p.end()
        return pm


def maison() -> Path:
    """Dossier personnel, chemin réel : sur SMOKY, /home est un lien vers /var/home et la navigation
    travaille en chemins réels ; sans cela « Accueil » devenait « Système / var / home / smoky »."""
    return Path.home().resolve()


class Files(QObject):
    changed = Signal()
    messageChanged = Signal()
    clipboardChanged = Signal()
    busyChanged = Signal()
    placesChanged = Signal()
    infosPretes = Signal()                   # premier usage de la boîte « Propriétés »
    confirmationDemandee = Signal("QVariantMap")    # lancer un programme : main.qml demande d'abord
    trashUndoChanged = Signal()              # une mise à la corbeille peut être annulée (ou ne peut plus l'être)
    _transferDone = Signal(str, list)        # message, nouveaux chemins (depuis le fil de copie)
    _mounted = Signal(bool, str)             # résultat du montage (depuis le fil de montage)
    _ejected = Signal(bool, str)             # résultat de l'éjection (depuis le fil d'éjection)
    _searchEnded = Signal(int, int, bool)    # recherche n° …, nombre de résultats, limite atteinte

    def __init__(self, start: str | None = None):
        super().__init__()
        self._path = str(Path(start or Path.home()).resolve())
        self._back, self._forward = [], []
        self._entries: list[core.Entry] = []
        self._modele = Modele(self._fiche, self)     # ce que montrent la grille et la liste
        self._query = ""
        self._message = ""
        self._busy = False
        self._busy_text = ""                 # ce que dit la pilule pendant une opération longue
        self._ejecting = ""                  # disque (/dev/…) en cours d'éjection
        self._gen = 0                        # numéro de la recherche en cours : les lots d'une ancienne sont ignorés
        self._stop: threading.Event | None = None
        self._searching = False
        self._annoncer = False
        self._trouves: list = []             # (n° de recherche, résultat) déposés par le fil, relevés par _drain
        self._verrou = threading.Lock()
        self._releve = QTimer(self, interval=120, timeout=self._drain)    # lots : l'interface suit sans saccade
        self._undo: list[str] = []           # chemins DANS la corbeille de la dernière mise à la corbeille
        self._undo_text = ""
        self._clip, self._clip_move = [], False
        self._infos = None                   # créé à la première ouverture de « Propriétés »
        self._corbeilles: list = []          # (nom de la clé, chemin) des corbeilles non vides des clés montées
        self._fil, self._bilan = None, ""    # copie ou éjection en cours, et ce qu'elle a donné
        self._a_confirmer = None             # ce qui sera lancé si Smoky confirme
        cfg = self._load_cfg()
        self._hidden = bool(cfg.get("hidden", False))
        self._view = cfg.get("view", "grille")
        self._sort = cfg.get("sort", "nom")
        self._pins = [p for p in cfg.get("pins", []) if os.path.isdir(p)]
        self._watch = QFileSystemWatcher(self)
        self._watch.directoryChanged.connect(lambda *_: self._debounce.start())
        self._debounce = QTimer(self, singleShot=True, interval=250, timeout=self.refresh)
        self._transferDone.connect(self._after_transfer)
        self._mounted.connect(self._after_mount)
        self._ejected.connect(self._after_eject)
        self._searchEnded.connect(self._on_search_ended)
        self._temoins = temoins_disques()    # avant lsblk : un disque arrivé pendant sa lecture n'est pas manqué
        self._drives = self._scan_drives()
        self._suivre_corbeilles()
        self._drive_timer = QTimer(self, interval=4000, timeout=self._veiller_disques)
        self._drive_timer.start()
        self.refresh()

    # ------------------------------------------------------------------ réglages
    def _load_cfg(self) -> dict:
        try:
            return json.loads(config_path().read_text())
        except (OSError, ValueError):
            return {}

    def _save_cfg(self):
        p = config_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"hidden": self._hidden, "view": self._view, "sort": self._sort, "pins": self._pins},
                                  ensure_ascii=False, indent=1))
        os.replace(tmp, p)

    def say(self, text):
        self._message = core.nom_visible(text)
        self.messageChanged.emit()

    # ------------------------------------------------------------------ navigation
    def _set_path(self, path, record=True):
        path = str(Path(path).resolve())
        if not os.path.isdir(path):
            self.say("Ce dossier n'existe pas")
            return False
        if not os.access(path, os.R_OK | os.X_OK):
            self.say("Accès refusé à ce dossier")
            return False
        if record and path != self._path:
            self._back.append(self._path)
            self._forward.clear()
        self._path = path
        self._query = ""
        self.refresh()
        return True

    @Slot(str)
    def go(self, path):
        self._set_path(os.path.expanduser(path))

    @Slot()
    def back(self):
        if self._back:
            self._forward.append(self._path)
            self._set_path(self._back.pop(), record=False)

    @Slot()
    def forward(self):
        if self._forward:
            self._back.append(self._path)
            self._set_path(self._forward.pop(), record=False)

    @Slot()
    def up(self):
        parent = str(Path(self._path).parent)
        if parent != self._path:
            self._set_path(parent)

    @Slot()
    def refresh(self):
        try:
            if self._query:
                self._entries = []
                self._start_search()
            else:
                self._cancel_search()
                self._entries = core.list_dir(self._path, self._hidden, self._sort)
        except core.FileError as e:
            self._entries = []
            self.say(str(e))
        if self._watch.directories():
            self._watch.removePaths(self._watch.directories())
        self._watch.addPath(self._path)
        self._montrer()

    @Slot(str)
    def search(self, text):
        self._query = text.strip()
        self._annoncer = True                # le bilan (« N résultats ») seulement pour une recherche demandée
        self.refresh()

    # ------------------------------------------------------------------ recherche (fil de fond)
    # os.walk dans le fil de l'interface figeait l'appli sur un gros dossier (Accueil avec ~/Games…). La recherche
    # tourne maintenant dans un fil, qui dépose chaque résultat ; l'interface les relève par lots toutes les 120 ms
    # (même quand le parcours traverse longtemps des dossiers sans rien trouver). Une nouvelle frappe, un changement
    # de dossier ou de réglage arrête l'ancienne (Event + numéro de recherche : un résultat d'une ancienne est ignoré).
    def _cancel_search(self):
        if self._stop is not None:
            self._stop.set()
            self._stop = None
        self._gen += 1
        self._releve.stop()
        with self._verrou:
            self._trouves.clear()
        if self._searching:
            self._searching = False
            self.busyChanged.emit()

    def _start_search(self):
        self._cancel_search()
        gen, stop = self._gen, threading.Event()
        # relancée par un rafraîchissement (dossier modifié, corbeille…) : silencieuse, pour ne pas chasser
        # la pilule « Annuler » d'une mise à la corbeille faite depuis les résultats
        annoncer, self._annoncer = self._annoncer, False
        self._stop = stop
        self._searching = True
        self.busyChanged.emit()
        root, text, hidden, limite = self._path, self._query, self._hidden, core.RECHERCHE_MAX

        def work():
            n = 0
            try:
                for e in core.search_iter(root, text, hidden, stop=stop.is_set):
                    with self._verrou:
                        self._trouves.append((gen, e))
                    n += 1
                    if n >= limite:
                        break
            except Exception as e:  # noqa: BLE001 : la recherche ne doit jamais rester « en cours »
                print("recherche interrompue :", e, file=sys.stderr)
            finally:
                self._searchEnded.emit(gen, n if annoncer else -1, n >= limite)

        self._releve.start()
        threading.Thread(target=work, daemon=True).start()

    def _drain(self):
        with self._verrou:
            lot = [e for g, e in self._trouves if g == self._gen]
            self._trouves.clear()
        if lot:
            self._entries.extend(lot)
            self._montrer()

    def _on_search_ended(self, gen, n, plein):
        if gen != self._gen:
            return
        self._drain()
        self._releve.stop()
        self._stop = None
        self._searching = False
        self.busyChanged.emit()
        if n < 0:                            # recherche relancée en silence
            return
        if plein:
            self.say(f"{n} premiers résultats : précise ta recherche")
        else:
            self.say("Aucun résultat" if n == 0 else f"{n} résultat{'s' if n > 1 else ''}")

    @Property(bool, notify=busyChanged)
    def searching(self):
        return self._searching

    # ------------------------------------------------------------------ données pour l'interface
    @Property(str, notify=changed)
    def path(self):
        return self._path

    @Property(str, notify=changed)
    def title(self):
        if self._query:
            return f"Recherche « {self._query} »"
        home = str(maison())
        if self._path == home:
            return "Accueil"
        if core.corbeille_de(self._path) == Path(self._path):
            return "Corbeille"
        return core.nom_visible(Path(self._path).name) or "/"

    @Property("QVariantList", notify=changed)
    def crumbs(self):
        p = Path(self._path)
        home = maison()
        parts = []
        if p == home or home in p.parents:
            parts.append({"name": "Accueil", "path": str(home)})
            rel = p.relative_to(home).parts
            cur = home
        else:
            parts.append({"name": "Système", "path": "/"})
            rel = p.parts[1:]
            cur = Path("/")
        for r in rel:
            cur = cur / r
            parts.append({"name": core.nom_visible(r), "path": str(cur)})
        return parts

    @Property(bool, notify=changed)
    def canBack(self):
        return bool(self._back)

    @Property(bool, notify=changed)
    def canForward(self):
        return bool(self._forward)

    def _montrer(self):
        """Le modèle d'abord, puis « changed » : QML lit alors un modèle à jour."""
        self._modele.suivre(self._entries, (self._path, self._query, self._sort))
        self.changed.emit()

    @Property(QObject, constant=True)
    def modele(self):
        return self._modele

    @Property("QVariantList", notify=changed)
    def entries(self):
        """Tout le dossier d'un coup (tests) ; l'interface passe par `modele`, jamais par cette liste."""
        return [self._fiche(e) for e in self._entries]

    def _fiche(self, e):
        if e.is_dir:
            icon = "folder"
            kind = "Dossier"
        else:
            mt = MIME.mimeTypeForFile(e.path, QMimeDatabase.MatchExtension)
            icon = mt.iconName()
            kind = mt.comment() or "Fichier"
        ext = os.path.splitext(e.name)[1].lower()
        thumb = QUrl.fromLocalFile(e.path).toString() if (ext in core.IMAGE_EXT and e.size < 25_000_000) else ""
        return {"name": core.nom_visible(e.name), "brut": e.name, "path": e.path, "dir": e.is_dir, "hidden": e.hidden,
                "size": "" if e.is_dir else core.human_size(e.size),
                "date": core.human_date(e.mtime) if e.mtime else "",
                "icon": "image://icone/" + icon, "thumb": thumb, "kind": kind,
                "where": core.nom_visible(str(Path(e.path).parent)) if self._query else ""}

    @Property(int, notify=changed)
    def count(self):
        return len(self._entries)

    @Property("QVariantList", notify=placesChanged)
    def places(self):
        home = maison()
        std = [("Accueil", str(home), "user-home"),
               ("Bureau", QStandardPaths.writableLocation(QStandardPaths.DesktopLocation), "user-desktop"),
               ("Documents", QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation), "folder-documents"),
               ("Téléchargements", QStandardPaths.writableLocation(QStandardPaths.DownloadLocation), "folder-download"),
               ("Images", QStandardPaths.writableLocation(QStandardPaths.PicturesLocation), "folder-pictures"),
               ("Musique", QStandardPaths.writableLocation(QStandardPaths.MusicLocation), "folder-music"),
               ("Vidéos", QStandardPaths.writableLocation(QStandardPaths.MoviesLocation), "folder-videos")]
        std = [(n, os.path.realpath(p) if p else p, i) for n, p, i in std]   # mêmes chemins réels que la navigation
        out = [{"name": n, "path": p, "icon": "image://icone/" + i, "pin": False}
               for n, p, i in std if p and os.path.isdir(p) and (p != str(home) or n == "Accueil")]
        seen = {o["path"] for o in out}
        for p in self._pins:
            if p not in seen:
                out.append({"name": core.nom_visible(Path(p).name), "path": p, "icon": "image://icone/folder", "pin": True})
        t = core.trash_dir()
        out.append({"name": "Corbeille", "path": str(t), "icon": "image://icone/user-trash", "pin": False})
        # ce qui est supprimé sur une clé reste sur la clé : sans cette ligne, on ne le retrouvait nulle part
        out += [{"name": "Corbeille de " + core.nom_visible(nom), "path": p, "icon": "image://icone/user-trash", "pin": False}
                for nom, p in self._corbeilles]
        return out

    @Property("QVariantList", notify=placesChanged)
    def volumes(self):
        out = []
        for v in QStorageInfo.mountedVolumes():
            root = v.rootPath()
            if (not v.isValid() or not v.isReady() or v.bytesTotal() <= 0
                    or not root.startswith(("/run/media/", "/media/"))):
                continue
            free = core.human_size(v.bytesAvailable())
            out.append({"name": v.displayName() or Path(root).name, "path": root,
                        "icon": "image://icone/drive-removable-media", "detail": f"{free} libres"})
        return out

    def _scan_drives(self):
        import subprocess
        try:
            r = subprocess.run(["lsblk", "-J", "-b", "-o", core.LSBLK_COLONNES],
                               capture_output=True, text=True, timeout=5)
            return core.drives_from_lsblk(json.loads(r.stdout or "{}"))
        except (OSError, ValueError, subprocess.SubprocessError):
            self._temoins = None                 # nouvel essai au passage suivant
            return []

    def _suivre_corbeilles(self):
        """Corbeilles non vides des clés montées : la colonne n'est refaite que si elles changent."""
        c = [(str(d.get("label") or d["dev"]), str(t)) for d in self._drives if d.get("mountpoint")
             for t in [core.corbeille_du_disque(d["mountpoint"])] if t]
        if c != self._corbeilles:
            self._corbeilles = c
            self.placesChanged.emit()

    def _veiller_disques(self):
        """Toutes les 4 s : trois lectures en mémoire (≈ 0,05 ms), et lsblk (un processus, ≈ 3 ms) seulement si
        quelque chose a bougé. Avant : lsblk à chaque fois, même fenêtre réduite."""
        t = temoins_disques()
        if t is None or t != self._temoins:
            self._temoins = t
            self._poll_drives()

    def _poll_drives(self):
        """Clé USB branchée / retirée : la colonne se met à jour, seulement si ça change."""
        d = self._scan_drives()
        if d != self._drives:
            self._drives = d
            self.placesChanged.emit()
            self._suivre_corbeilles()

    @Property("QVariantList", notify=placesChanged)
    def drives(self):
        """Partitions non système (clés USB, disques externes…), montées ou non."""
        return [{**d, "label": core.nom_visible(str(d.get("label") or ""))} for d in self._drives]

    @Slot("QVariantMap")
    def openDrive(self, drive):
        """Ouvre une partition ; la monte d'abord si besoin (NTFS : lecture seule)."""
        import subprocess
        if drive.get("mountpoint"):
            self._set_path(drive["mountpoint"])
            return
        self._set_busy(f"Ouverture de « {drive.get('label')} »…")

        def work():
            cmd = core.mount_command(drive)
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0 and "--no-user-interaction" in cmd:
                cmd.remove("--no-user-interaction")             # demande le mot de passe (polkit)
                r = subprocess.run(cmd, capture_output=True, text=True)
            self._mounted.emit(r.returncode == 0, (r.stdout + r.stderr).strip())

        threading.Thread(target=work, daemon=True).start()

    def _after_mount(self, ok, out):
        self._set_busy("")
        self._drives = self._scan_drives()
        self.placesChanged.emit()
        self._suivre_corbeilles()
        if not ok:
            self.say("Impossible d'ouvrir ce disque : " + (out.splitlines()[-1] if out else "erreur"))
            return
        mp = out.split(" at ")[-1].rstrip(".") if " at " in out else ""
        if mp and os.path.isdir(mp):
            self._set_path(mp)
            self.say("Disque ouvert")

    @Slot("QVariantMap")
    def eject(self, drive):
        """Éjecte un disque amovible (ou démonte un disque interne ouvert) avant qu'on le retire.
        Jamais pendant une copie : elle écrit peut-être dessus. Si on regarde ce disque, on revient à l'Accueil."""
        if self._busy:
            self.say("Attends la fin de l'opération en cours avant d'éjecter")
            return
        mp = drive.get("mountpoint") or ""
        if not mp:
            return
        if self._path == mp or self._path.startswith(mp.rstrip("/") + "/"):
            self._set_path(str(maison()))            # la surveillance du dossier quitte aussi ce disque
        # une clé à plusieurs partitions n'est mise hors tension que si les autres ne sont plus montées
        eteindre = not any(d.get("disk") == drive.get("disk") and d.get("dev") != drive.get("dev")
                           and d.get("mountpoint") for d in self._drives)
        self._ejecting = drive.get("dev", "")
        self._set_busy(f"Éjection de « {drive.get('label')} »…")
        self.placesChanged.emit()

        def work():
            try:
                ok, msg = core.eject(dict(drive), eteindre=eteindre)
            except Exception as e:  # noqa: BLE001 (udisksctl absent, délai dépassé…) : on le dit, sans planter
                ok, msg = False, f"Impossible d'éjecter « {drive.get('label')} » : {e}"
            self._bilan = msg
            self._ejected.emit(ok, msg)

        self._en_fond(work)

    def _after_eject(self, ok, msg):
        self._ejecting = ""
        self._set_busy("")
        self._drives = self._scan_drives()
        self.placesChanged.emit()
        self._suivre_corbeilles()
        self.say(msg)

    @Property(str, notify=placesChanged)
    def ejecting(self):
        return self._ejecting

    def _en_fond(self, work):
        self._fil = threading.Thread(target=work, daemon=True)
        self._fil.start()

    def finir(self):
        """Fenêtre fermée pendant une copie ou une éjection : la finir au lieu de la couper, puis dire le résultat."""
        import subprocess
        if self._fil is None or not self._fil.is_alive():
            return
        self._fil.join()
        try:
            subprocess.run(["notify-send", "-a", "SMOKY Fichiers", "-i", "smoky-fichiers", "SMOKY Fichiers",
                            core.nom_visible(self._bilan)], timeout=10, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            print(core.nom_visible(self._bilan), file=sys.stderr)

    def _set_busy(self, text):
        self._busy, self._busy_text = bool(text), core.nom_visible(text)
        self.busyChanged.emit()

    @Property(str, notify=busyChanged)
    def busyText(self):
        """Ce que dit la pilule pendant une opération longue ; la recherche ne bloque rien (ni coller, ni éjecter)."""
        return self._busy_text or ("Recherche…" if self._searching else "")

    @Property(bool, notify=changed)
    def showHidden(self):
        return self._hidden

    @Slot(bool)
    def setShowHidden(self, on):
        self._hidden = bool(on)
        self._save_cfg()
        self.refresh()

    @Property(str, notify=changed)
    def view(self):
        return self._view

    @Slot(str)
    def setView(self, v):
        if v in ("grille", "liste"):
            self._view = v
            self._save_cfg()
            self.changed.emit()

    @Property(str, notify=changed)
    def sort(self):
        return self._sort

    @Slot(str)
    def setSort(self, s):
        if s in ("nom", "date", "taille"):
            self._sort = s
            self._save_cfg()
            self.refresh()

    @Property(str, notify=messageChanged)
    def message(self):
        return self._message

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property(int, notify=clipboardChanged)
    def clipboardCount(self):
        return len(self._clip)

    @Property(bool, notify=clipboardChanged)
    def clipboardMove(self):
        return self._clip_move

    @Property(bool, notify=changed)
    def inTrash(self):
        return core.corbeille_de(self._path) is not None

    # ------------------------------------------------------------------ actions
    @Slot(str)
    def open(self, path):
        if os.path.isdir(path):
            self._set_path(path)
        else:
            from . import applis
            genre = applis.nature(path)
            if genre:
                self._demander(path, genre)
            else:
                self._ouvrir_document(path)

    def _ouvrir_document(self, path):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            self.say("Aucune appli ne sait ouvrir ce fichier")

    # ------------------------------------------------------------------ programmes et « Ouvrir avec »
    def _demander(self, path, genre, appli=None):
        """Un programme n'est jamais lancé sur un simple toucher : on dit ce que c'est, ce qui serait lancé, et on attend."""
        import shlex
        from . import applis
        nom, detail = os.path.basename(path), ""
        texte = {"programme": "Ce fichier est un programme : il pourra lire, modifier et supprimer tes fichiers.",
                 "raccourci": "Ce fichier est un raccourci : l'ouvrir lance la commande ci-dessous.",
                 "windows": "Ce fichier est un programme Windows : il pourra lire et modifier tes fichiers.",
                 "java": "Ce fichier est un programme Java : il pourra lire et modifier tes fichiers."}[genre]
        if appli:
            action, texte = (lambda: applis.ouvrir_avec(appli["id"], [path])), texte + f" {appli['name']} peut l'exécuter."
        elif genre in ("programme", "raccourci"):
            try:
                montree = applis.commande_de(path)[0]
                detail = shlex.join(montree) if genre == "raccourci" else ""
            except applis.LancementImpossible as e:
                self.say(str(e))
                return
            action = lambda: applis.lancer(path, montree=montree)
        else:
            action = lambda: self._ouvrir_document(path)
        self._a_confirmer = action
        self.confirmationDemandee.emit({"nom": core.nom_visible(nom), "chemin": path, "texte": texte,
                                        "detail": core.nom_visible(detail), "genre": genre,
                                        "bouton": f"Ouvrir avec {appli['name']}" if appli else "Lancer"})

    @Slot(bool)
    def confirmer(self, oui):
        """Réponse à la confirmation : c'est la seule voie vers le lancement d'un programme."""
        action, self._a_confirmer = self._a_confirmer, None
        if oui and action:
            self._essayer(action)

    def _essayer(self, action):
        from . import applis
        try:
            nom = action()
        except applis.LancementImpossible as e:
            self.say(str(e))
            return False
        if nom:
            self.say(f"Ouverture de {nom}…")
        return True

    @Slot(str, bool, result="QVariantList")
    def applisPour(self, path, toutes):
        from urllib.parse import quote
        from . import applis
        return [{"id": a["id"], "name": a["name"], "defaut": a["defaut"],
                 "icon": "image://icone/" + quote(a["icon"] or "application-x-executable", safe="")}
                for a in applis.applis_pour(path, toutes)]

    @Slot(str, result=bool)
    def annotable(self, path):
        """PDF que SMOKY NOTES, s'il est installé, peut ouvrir comme cahier (« Annoter dans Notes »)."""
        from . import applis
        return "application/pdf" in applis.types_de(path) and any(
            (d / "applications/smoky-notes.desktop").is_file() for d in applis.dossiers_donnees())

    @Slot(str, str)
    def ouvrirAvec(self, path, ident):
        from . import applis
        genre = applis.nature(path)
        appli = applis.applis().get(ident)
        # un éditeur qui déclare ce type l'ouvre comme un document ; un .exe, un .jar, ou un programme donné à une appli
        # qui ne le déclare pas (un terminal, par exemple) pourrait être exécuté : on demande
        if appli and genre and (genre in ("windows", "java") or not set(appli["mimes"]) & set(applis.types_de(path))):
            self._demander(path, genre, appli)
        else:
            self._essayer(lambda: applis.ouvrir_avec(ident, [path]))

    @Slot(str, result=str)
    def nomVisible(self, nom):
        return core.nom_visible(nom)

    @Property(QObject, notify=infosPretes)
    def infos(self):
        return self._infos

    @Slot("QVariantList", result=bool)
    def proprietes(self, paths):
        """Remplit la boîte « Propriétés » (infos.py, chargé au premier usage)."""
        if self._infos is None:
            from .infos import Infos
            self._infos = Infos(self)
            self.infosPretes.emit()
        if self._infos.ouvrir(paths):
            return True
        self.say("Cet élément n'existe plus")
        return False

    @Slot(str, result=bool)
    def newFolder(self, name):
        try:
            core.new_folder(self._path, name)
        except (core.FileError, OSError) as e:
            self.say(str(e) if isinstance(e, core.FileError) else f"Impossible : {core.raison(e)}")
            return False
        self.say(f"Dossier « {name.strip()} » créé")
        self.refresh()
        return True

    @Slot(str, str, result=bool)
    def rename(self, path, name):
        try:
            core.rename(path, name)
        except (core.FileError, OSError) as e:
            self.say(str(e) if isinstance(e, core.FileError) else f"Impossible : {core.raison(e)}")
            return False
        self.refresh()
        return True

    @Slot("QVariantList")
    def trash(self, paths):
        """Met à la corbeille et propose « Annuler » quelques secondes (pilule de main.qml)."""
        jetes = []
        for p in paths:
            try:
                jetes.append(core.move_to_trash(str(p)))
            except (core.FileError, OSError):
                pass
        rate = len(paths) - len(jetes)
        if not jetes:
            self._undo, self._undo_text = [], ""
            self.trashUndoChanged.emit()
            self.say(f"{rate} élément{'s' if rate > 1 else ''} n'{'ont' if rate > 1 else 'a'} pas pu aller à la corbeille")
        else:
            n = len(jetes)
            self._undo = jetes
            self._undo_text = (f"{n} élément{'s' if n > 1 else ''} mis à la corbeille"
                               + (f" ({rate} impossible{'s' if rate > 1 else ''})" if rate else ""))
            self.trashUndoChanged.emit()
        self.refresh()
        self._suivre_corbeilles()

    @Property(int, notify=trashUndoChanged)
    def undoCount(self):
        return len(self._undo)

    @Property(str, notify=trashUndoChanged)
    def undoText(self):
        return self._undo_text

    @Slot()
    def undoTrash(self):
        """Remet exactement ce qui vient d'être jeté à sa place (jamais d'écrasement : « nom (2) » si elle est prise)."""
        if not self._undo:
            return
        jetes, self._undo, self._undo_text = self._undo, [], ""
        self.trashUndoChanged.emit()
        n, erreur = 0, ""
        for t in reversed(jetes):
            try:
                core.restore(t)
                n += 1
            except (core.FileError, OSError) as e:
                erreur = str(e) if isinstance(e, core.FileError) else f"Impossible : {core.raison(e)}"
        if n == len(jetes):
            self.say(f"{n} élément{'s' if n > 1 else ''} remis en place")
        else:
            self.say(f"{n} sur {len(jetes)} remis en place ; {erreur}")
        self.refresh()
        self._suivre_corbeilles()

    @Slot("QVariantList")
    def copy(self, paths):
        self._clip, self._clip_move = [str(p) for p in paths], False
        self.clipboardChanged.emit()
        self.say(f"{len(paths)} élément{'s' if len(paths) > 1 else ''} copié{'s' if len(paths) > 1 else ''}")

    @Slot("QVariantList")
    def cut(self, paths):
        self._clip, self._clip_move = [str(p) for p in paths], True
        self.clipboardChanged.emit()
        self.say(f"{len(paths)} élément{'s' if len(paths) > 1 else ''} à déplacer")

    @Slot()
    def paste(self):
        if not self._clip or self._busy:
            return
        paths, move, dest = list(self._clip), self._clip_move, self._path
        self._set_busy("Déplacement en cours…" if move else "Copie en cours…")

        def work():
            faits = [0]
            try:
                done = core.transfer(paths, dest, move, progress=lambda i, _n: faits.__setitem__(0, i))
                msg = f"{len(done)} élément{'s' if len(done) > 1 else ''} {'déplacé' if move else 'collé'}{'s' if len(done) > 1 else ''}"
            except Exception as e:  # noqa: BLE001 : l'appli ne doit jamais rester « en cours », ni l'éjection bloquée
                done, msg = [], (str(e) if isinstance(e, core.FileError) else f"Impossible : {e}")
                if 0 < faits[0] < len(paths):
                    msg += f" ({faits[0]} sur {len(paths)} {'déplacés' if move else 'copiés'} avant)"
            self._bilan = msg
            self._transferDone.emit(msg, done)

        self._en_fond(work)

    def _after_transfer(self, msg, done):
        if self._clip_move:                  # arrêt en route : « Déplacer ici » reprend avec ce qui reste
            self._clip = [] if done else [p for p in self._clip if os.path.lexists(p)]
            self.clipboardChanged.emit()
        self._set_busy("")
        self.say(msg)
        self.refresh()
        self._suivre_corbeilles()

    @Slot("QVariantList")
    def restore(self, paths):
        n = 0
        for p in paths:
            try:
                core.restore(str(p))
                n += 1
            except (core.FileError, OSError) as e:
                self.say(str(e) if isinstance(e, core.FileError) else f"Impossible : {core.raison(e)}")
        if n:
            self.say(f"{n} élément{'s' if n > 1 else ''} restauré{'s' if n > 1 else ''}")
        self.refresh()
        self._suivre_corbeilles()

    @Slot()
    def emptyTrash(self):
        if self._undo:                       # plus rien à remettre en place
            self._undo, self._undo_text = [], ""
            self.trashUndoChanged.emit()
        try:
            n, rates = core.vider_corbeille(core.corbeille_de(self._path) or core.trash_dir())
        except (core.FileError, OSError) as e:
            self.say(str(e) if isinstance(e, core.FileError) else f"Impossible : {core.raison(e)}")
            return
        self.say(f"Corbeille vidée ({n} élément{'s' if n > 1 else ''})"
                 + (f", {rates} impossible{'s' if rates > 1 else ''} à supprimer" if rates else ""))
        self.refresh()
        self._suivre_corbeilles()

    @Slot(str)
    def pin(self, path):
        if os.path.isdir(path) and path not in self._pins:
            self._pins.append(path)
            self._save_cfg()
            self.placesChanged.emit()
            self.say(f"« {Path(path).name} » ajouté aux favoris")

    @Slot(str)
    def unpin(self, path):
        if path in self._pins:
            self._pins.remove(path)
            self._save_cfg()
            self.placesChanged.emit()

    @Slot(str)
    def terminalHere(self, path):
        import subprocess
        for cmd in (["konsole", "--workdir", path], ["ptyxis", "--working-directory", path]):
            try:
                subprocess.Popen(cmd, start_new_session=True)
                return
            except OSError:
                continue
        self.say("Aucun terminal trouvé")


def single_instance(key, args):
    """Une seule fenêtre ; une relance avec un dossier l'ouvre dans la fenêtre existante."""
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    if os.environ.get("SMOKY_MULTI_INSTANCE"):
        return False
    name = f"{key}-{os.getuid()}"
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):
        sock.write(("\n".join(args) or "show").encode())
        sock.waitForBytesWritten(500)
        sock.disconnectFromServer()
        return None
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.listen(name)
    return server


def start_dir(args) -> str | None:
    for a in args:
        p = QUrl(a).toLocalFile() if a.startswith("file:") else a
        if p and os.path.exists(p):
            return p if os.path.isdir(p) else str(Path(p).parent)
    return None


def _smoky_ui(module="capture"):
    """Module partagé smoky_ui.<module> (capture : tests ; assistant : Claude) : dossier smoky-ui voisin, comme le module QML."""
    ici = Path(__file__).resolve().parents[2]
    for d in (os.environ.get("SMOKY_UI_DIR"), ici / "smoky-ui", ici / "lib/smoky-ui", "/usr/lib/smoky-ui"):
        if d and Path(d, "smoky_ui/capture.py").is_file():
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))
            break
    return importlib.import_module("smoky_ui." + module)


def main():
    app = QGuiApplication(sys.argv)
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    server = single_instance("smoky-fichiers", args)
    if server is None:
        return 0
    for _f in sorted(Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(_f))
    # police système choisie dans Helper (« maquette » ou « classique », ~/.config/smoky/police)
    _choix = os.environ.get("SMOKY_POLICE") or ((lambda f: f.read_text().strip() if f.is_file() else "")(
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky/police"))
    font = QFont({"classique": "Nunito"}.get(_choix, "Inter"))
    font.setPointSizeF(max(10.0, app.font().pointSizeF()))
    app.setFont(font)
    app.setApplicationName("SMOKY FICHIERS")
    app.setDesktopFileName("smoky-fichiers")
    app.setWindowIcon(QIcon.fromTheme("smoky-fichiers"))
    files = Files(start_dir(args))
    engine = QQmlApplicationEngine()
    for _d in (os.environ.get("SMOKY_QML_DIR"), "/usr/lib/smoky-ui/qml", str(HERE.parents[1] / "smoky-ui/qml")):
        if _d and Path(_d, "Smoky/qmldir").exists():
            engine.addImportPath(_d)
            break
    engine.addImageProvider("icone", IconProvider())
    engine.rootContext().setContextProperty("files", files)
    engine.rootContext().setContextProperty("logoUrl", QUrl.fromLocalFile(str(LOGO)) if LOGO.exists() else "")
    _smoky_ui("assistant").brancher(engine, "Fichiers")
    engine.load(QUrl.fromLocalFile(str(HERE / "main.qml")))
    if not engine.rootObjects():
        return 1
    if server:
        def incoming():
            c = server.nextPendingConnection()
            if c:
                c.waitForReadyRead(300)
                msg = bytes(c.readAll()).decode(errors="ignore").split("\n")
                c.close()
                d = start_dir(msg)
                if d:
                    files.go(d)
            w = engine.rootObjects()[0]
            w.show()
            w.raise_()
            w.requestActivate()
        server.newConnection.connect(incoming)
    shot = os.environ.get("SMOKY_FICHIERS_SCREENSHOT")
    if shot:
        capture_ui = _smoky_ui()
        capture_ui.tailles(engine.rootObjects()[0], "FICHIERS")

        def capture():
            try:
                capture_ui.capturer(engine.rootObjects()[0], shot)   # défauts puis image
            except Exception as e:  # noqa: BLE001
                print("capture impossible :", e, file=sys.stderr)
            app.quit()

        QTimer.singleShot(int(os.environ.get("SMOKY_FICHIERS_DELAY", "1200")), capture)
    code = app.exec()
    del engine
    if server:
        server.close()                       # une relance ouvre une nouvelle fenêtre pendant que la copie se finit
    files.finir()
    return code


if __name__ == "__main__":
    sys.exit(main())
