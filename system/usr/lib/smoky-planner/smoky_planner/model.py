"""SMOKY PLANNER — le fichier des cours et des devoirs, pour Campus (échéances reportées) et les essais de la sauvegarde.

L'appli elle-même est en Rust (planner/) et réécrit exactement le même fichier : ne rien changer ici sans elle.

Fichier : ~/.local/share/smoky-planner/planner.json (écrit en entier puis remplacé, avec copie de secours).
Heures stockées en heure locale, sans fuseau (« 2026-12-07T08:00 »).
"""

from __future__ import annotations

import fcntl
import json
from contextlib import contextmanager
import os
import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path

FORMAT = 1


def data_path() -> Path:
    base = os.environ.get("SMOKY_PLANNER_DIR")
    if base:
        return Path(base) / "planner.json"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    return Path(xdg) / "smoky-planner" / "planner.json"


@dataclass
class Session:
    id: str
    title: str
    kind: str
    start: str                  # « 2026-12-07T08:00 »
    end: str
    room: str = ""
    teacher: str = ""
    notes: str = ""
    weekly_until: str = ""      # « 2027-01-15 » : se répète chaque semaine jusqu'à cette date
    exdates: list = field(default_factory=list)   # dates (« 2026-12-21 ») où la séance n'a pas lieu
    source: str = "manuel"      # « manuel » ou « ics:<id de la source> »
    uid: str = ""

@dataclass
class Homework:
    id: str
    title: str
    course: str = ""
    due: str = ""               # « 2026-12-09 » ou « 2026-12-09T23:59 »
    done: bool = False


@dataclass
class IcsSource:
    id: str
    name: str
    url: str = ""               # adresse https (ADE, Google Agenda…) ; vide si importé depuis un fichier
    last_import: str = ""


def _lire(cls, d: dict):
    """Un enregistrement du fichier ; une clé ajoutée par une version plus récente est ignorée (retour arrière)."""
    connues = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in d.items() if k in connues})


_ABSENT = object()


def fusionner(avant, moi, autre):
    """Deux écritures croisées (fenêtre, widget, rappels, Campus) : ce que j'ai changé depuis `avant`, reporté sur
    ce que l'autre a enregistré. Les listes d'éléments à « id » se fusionnent élément par élément. Le même élément changé
    des deux côtés : le mien ; supprimé d'un côté et changé de l'autre : gardé, jamais perdu."""
    if all(isinstance(x, list) for x in (avant, moi, autre)):
        if not all(isinstance(e, dict) and "id" in e for x in (avant, moi, autre) for e in x):
            return moi
        return list(fusionner(*({e["id"]: e for e in x} for x in (avant, moi, autre))).values())
    if not all(isinstance(x, dict) for x in (avant, moi, autre)):
        return moi
    if "id" in moi:                      # un élément est pris entier (montant et comptes vont ensemble), sauf ses listes
        return {k: fusionner(avant.get(k, []), v, autre.get(k, [])) if isinstance(v, list) else v for k, v in moi.items()}
    out = {}
    for k in {**autre, **moi}:
        a, m, o = (x.get(k, _ABSENT) for x in (avant, moi, autre))
        if m == a or m is _ABSENT and o != a:
            v = o
        elif o == a or o is _ABSENT:
            v = m
        else:
            v = fusionner(type(m)() if a is _ABSENT else a, m, o)
        if v is not _ABSENT:
            out[k] = v
    return out


def _signature(path: Path):
    """De quoi savoir si quelqu'un d'autre a réécrit le fichier ; None s'il n'existe pas."""
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_ino, st.st_size, st.st_mtime_ns


class Planner:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else data_path()
        self.sessions: list[Session] = []
        self.homework: list[Homework] = []
        self.sources: list[IcsSource] = []
        self.reminder_minutes = 15
        self.abimes: list[Path] = []     # fichiers illisibles au dernier chargement : mis de côté, jamais écrasés
        self.perdu = False               # rien de lisible alors qu'il y avait un fichier : à dire à l'ouverture
        self._vu, self._base = None, {}  # le fichier tel qu'on l'a lu ou écrit en dernier (voir save)
        self.load()

    # -- fichier
    @staticmethod
    def _comprendre(d: dict):
        return ([_lire(Session, s) for s in d.get("sessions", [])], [_lire(Homework, h) for h in d.get("homework", [])],
                [_lire(IcsSource, s) for s in d.get("sources", [])], int(d.get("reminder_minutes", 15)))

    @staticmethod
    def _donnees(sessions, homework, sources, reminder_minutes) -> dict:
        return {"format": FORMAT, "reminder_minutes": reminder_minutes, "sessions": [asdict(s) for s in sessions],
                "homework": [asdict(h) for h in homework], "sources": [asdict(s) for s in sources]}

    def load(self):
        self.abimes, self.perdu, self._vu = [], False, _signature(self.path)
        for candidate in (self.path, self.path.with_suffix(".json.bak")):
            try:
                d = json.loads(candidate.read_text())
                lu = self._comprendre(d)
            except FileNotFoundError:
                continue
            except (OSError, ValueError, TypeError, AttributeError):       # coupé, vide, ou pas un emploi du temps
                self.abimes.append(candidate)
                continue
            self.sessions, self.homework, self.sources, self.reminder_minutes = lu
            self._base = d
            return
        self.perdu = bool(self.abimes)

    @contextmanager
    def locked(self):
        """Verrou de fichier : l'appli et les widgets du bureau n'écrivent jamais en même temps."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path.with_suffix(".lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                yield self
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)

    def _reprendre(self):
        """Le fichier a été réécrit depuis notre lecture (widget, rappels, Campus) : on y reporte nos changements, au lieu
        d'effacer les siens. Illisible : mis de côté par save, notre version reste."""
        try:
            d = json.loads(self.path.read_text())
            autre = self._donnees(*self._comprendre(d))
        except (OSError, ValueError, TypeError, AttributeError):
            self.abimes.append(self.path)
            return
        avant = self._donnees(*self._comprendre(self._base))
        moi = self._donnees(self.sessions, self.homework, self.sources, self.reminder_minutes)
        # le même cours importé des deux côtés a reçu deux identifiants : un seul reste
        def cle(s):
            return s["source"], s["uid"] or s["title"], s["start"]
        connus, ids = {s["id"] for s in avant["sessions"]}, {}
        for s in autre["sessions"]:
            if s["source"] != "manuel" and s["id"] not in connus:
                ids.setdefault(cle(s), []).append(s["id"])
        for s in moi["sessions"]:
            if s["id"] not in connus and ids.get(cle(s)):
                s["id"] = ids[cle(s)].pop(0)
        self.sessions, self.homework, self.sources, self.reminder_minutes = self._comprendre(fusionner(avant, moi, autre))

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if _signature(self.path) not in (None, self._vu):
            self._reprendre()
        data = self._donnees(self.sessions, self.homework, self.sources, self.reminder_minutes)
        tmp = self.path.with_suffix(".json.tmp")
        # 0600 : l'adresse privée d'un agenda en ligne (Google, ADE) vaut un mot de passe
        with open(tmp, "w", opener=lambda p, o: os.open(p, o, 0o600)) as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=1))
            f.flush()
            os.fsync(f.fileno())     # sur le disque avant de prendre le nom : une coupure laisse l'ancien ou le nouveau
        for f in self.abimes:        # un fichier illisible ne remplace pas la bonne copie, et reste récupérable
            if f.exists():
                f.replace(f.with_name(f"{f.name}.abime-{datetime.now():%Y%m%d-%H%M%S}"))
        self.abimes = []
        if self.path.exists():
            self.path.replace(self.path.with_suffix(".json.bak"))
        tmp.replace(self.path)
        self._vu, self._base = _signature(self.path), data

    # -- séances
    def add_session(self, **kw) -> Session:
        kw.setdefault("kind", "Autre")
        s = Session(id=uuid.uuid4().hex[:10], **kw)
        self.sessions.append(s)
        return s

    # -- devoirs
    def add_homework(self, title, course="", due="") -> Homework:
        h = Homework(uuid.uuid4().hex[:10], title, course, due)
        self.homework.append(h)
        return h

    def get_homework(self, hid):
        return next((h for h in self.homework if h.id == hid), None)

    def new_source(self, name, url="") -> IcsSource:
        return IcsSource(uuid.uuid4().hex[:8], name, url)
