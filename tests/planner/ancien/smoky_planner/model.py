"""SMOKY PLANNER — données : séances de cours, devoirs, réglages. Sans interface graphique.

Fichier : ~/.local/share/smoky-planner/planner.json (écrit en entier puis remplacé, avec copie de secours).
Heures stockées en heure locale, sans fuseau (« 2026-12-07T08:00 »).
"""

from __future__ import annotations

import fcntl
import json
from contextlib import contextmanager
import os
import re
import time as horloge
import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import date, datetime, time, timedelta
from pathlib import Path

KINDS = ("CM", "TD", "TP", "Examen", "Autre")
# Charte « Chrome liquide sombre » : types de cours en nuances d'argent (sobre, monochrome), seul l'examen
# garde la braise (alerte). Le libellé du type est toujours écrit : la couleur n'est jamais seule à porter le sens.
KIND_COLORS = {"CM": "#D1D5DB", "TD": "#A4A8B2", "TP": "#8E95A2", "Examen": "#FF6A45", "Autre": "#6A6E78"}
FORMAT = 1
# Délais proposés pour le rappel avant un cours, en minutes (0 = aucun rappel). « reminder_minutes » existe dans
# planner.json depuis la première version : une version plus ancienne lit et garde ce choix (retour arrière sans perte).
RAPPELS = (0, 5, 10, 15, 30, 60)


def data_path() -> Path:
    base = os.environ.get("SMOKY_PLANNER_DIR")
    if base:
        return Path(base) / "planner.json"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    return Path(xdg) / "smoky-planner" / "planner.json"


def now() -> datetime:
    """Heure actuelle (remplaçable pour les tests : SMOKY_PLANNER_NOW=2026-12-07T07:50).
    tzset : un programme déjà lancé garde sinon le fuseau de son démarrage (rappels décalés jusqu'à la reconnexion)."""
    horloge.tzset()
    fake = os.environ.get("SMOKY_PLANNER_NOW")
    return datetime.fromisoformat(fake) if fake else datetime.now().replace(microsecond=0)


def guess_kind(title: str) -> str:
    t = title.upper()
    if re.search(r"\b(EXAMEN|EXAM|PARTIEL|DS|CC|CONTR[ÔO]LE|INTERRO|SOUTENANCE)\b", t):
        return "Examen"
    for k in ("CM", "TD", "TP"):
        if re.search(rf"(^|[^A-Z]){k}([^A-Z]|$)", t):
            return k
    return "Autre"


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

    @property
    def start_dt(self):
        return datetime.fromisoformat(self.start)

    @property
    def end_dt(self):
        return datetime.fromisoformat(self.end)

    def occurrences(self, day_from: date, day_to: date):
        """Couples (début, fin) des séances dont la date est entre day_from et day_to inclus."""
        s, e = self.start_dt, self.end_dt
        until = date.fromisoformat(self.weekly_until) if self.weekly_until else s.date()
        out = []
        if s.date() < day_from and self.weekly_until:
            weeks = (day_from - s.date()).days // 7
            s, e = s + timedelta(weeks=weeks), e + timedelta(weeks=weeks)
        while s.date() <= min(until, day_to):
            if s.date() >= day_from and s.date().isoformat() not in self.exdates:
                out.append((s, e))
            if not self.weekly_until:
                break
            s, e = s + timedelta(weeks=1), e + timedelta(weeks=1)
        return out


@dataclass
class Homework:
    id: str
    title: str
    course: str = ""
    due: str = ""               # « 2026-12-09 » ou « 2026-12-09T23:59 »
    done: bool = False

    @property
    def due_dt(self):
        if not self.due:
            return None
        d = datetime.fromisoformat(self.due) if "T" in self.due else datetime.combine(date.fromisoformat(self.due), time(23, 59))
        return d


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

    def stamp(self) -> int:
        """Date de modification du fichier (ns), pour repérer une écriture faite par quelqu'un d'autre."""
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return 0

    def set_done(self, hid: str, done: bool = True) -> bool:
        for h in self.homework:
            if h.id == hid:
                h.done = done
                return True
        return False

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
        kw.setdefault("kind", guess_kind(kw.get("title", "")))
        s = Session(id=uuid.uuid4().hex[:10], **kw)
        self.sessions.append(s)
        return s

    def get(self, sid):
        return next((s for s in self.sessions if s.id == sid), None)

    def delete_session(self, sid, only_date: str | None = None):
        """Supprime la séance, ou seulement une date d'une séance qui se répète."""
        s = self.get(sid)
        if s is None:
            return
        if only_date and s.weekly_until:
            s.exdates.append(only_date)
        else:
            self.sessions.remove(s)

    def occurrences(self, day_from: date, day_to: date):
        """Toutes les séances entre deux dates, triées : [(début, fin, séance)]."""
        out = []
        debut, fin = day_from.isoformat(), day_to.isoformat()
        for s in self.sessions:
            # un an d'emploi du temps importé : presque tout est hors de la période, inutile de lire ses dates une à une
            if not s.weekly_until and s.start[4:5] == "-" and not debut <= s.start[:10] <= fin:
                continue
            for b, e in s.occurrences(day_from, day_to):
                out.append((b, e, s))
        return sorted(out, key=lambda t: (t[0], t[2].title))

    # -- devoirs
    def add_homework(self, title, course="", due="") -> Homework:
        h = Homework(uuid.uuid4().hex[:10], title, course, due)
        self.homework.append(h)
        return h

    def get_homework(self, hid):
        return next((h for h in self.homework if h.id == hid), None)

    def update_homework(self, hid, title, course="", due="") -> bool:
        """Modifie un devoir (sans toucher à « fait »). due : jour « 2026-12-16 » ou « » ; une heure limite déjà
        enregistrée (« T23:59 ») suit le nouveau jour."""
        h = self.get_homework(hid)
        if h is None:
            return False
        h.title, h.course, h.due = title, course, due + h.due[10:] if due else ""
        return True

    def pending_homework(self):
        far = datetime(9999, 1, 1)
        return sorted((h for h in self.homework if not h.done), key=lambda h: h.due_dt or far)

    # -- import ICS
    def import_events(self, source: IcsSource, events: list[dict]):
        """Remplace les séances d'une source par celles d'un import (les séances manuelles restent). Une séance déjà là
        (même UID, même heure) garde son identifiant : sa fiche, ouverte pendant l'actualisation, la désigne encore.
        Déplacée (même UID, autre heure), elle le garde aussi : ses rappels d'examen déjà envoyés ne sont pas répétés."""
        tag = f"ics:{source.id}"
        ids: dict[tuple, list[str]] = {}
        for s in self.sessions:
            if s.source == tag:
                ids.setdefault((s.uid or s.title, s.start), []).append(s.id)
        self.sessions = [s for s in self.sessions if s.source != tag]
        gardes = [ids[c].pop(0) if ids.get(c := (ev.get("uid") or ev["title"], ev["start"])) else "" for ev in events]
        libres: dict[str, list[str]] = {}
        for (cle, _), restants in ids.items():
            libres.setdefault(cle, []).extend(restants)
        for ev, sid in zip(events, gardes):
            if not sid and ev.get("uid") and libres.get(ev["uid"]):
                sid = libres[ev["uid"]].pop(0)
            self.sessions.append(Session(id=sid or uuid.uuid4().hex[:10], source=tag, **ev))
        source.last_import = now().isoformat(timespec="minutes")
        if source not in self.sources:
            self.sources.append(source)
        return len(events)

    def new_source(self, name, url="") -> IcsSource:
        return IcsSource(uuid.uuid4().hex[:8], name, url)

    # -- chevauchements (calculés à la volée : rien n'est ajouté au fichier)
    def conflits(self, day_from: date, day_to: date):
        """Groupes de séances qui se chevauchent le même jour (au moins deux), dans l'ordre du temps."""
        places = disposer(self.occurrences(day_from, day_to))
        groupes = {}
        for p in places:
            groupes.setdefault(p.groupe, []).append(p)
        return [g for _, g in sorted(groupes.items()) if len(g) > 1]

    def chevauchements(self, session: Session):
        """Autres séances qui tombent en même temps qu'une occurrence de `session` :
        [(date du chevauchement, autre séance)], une seule fois par autre séance, la première date."""
        occ = session.occurrences(session.start_dt.date(),
                                  date.fromisoformat(session.weekly_until) if session.weekly_until else session.start_dt.date())
        if not occ:
            return []
        autres = {}
        for b, e, s in self.occurrences(occ[0][0].date(), occ[-1][0].date()):
            if s is session or s.id in autres:
                continue
            fin = max(e, b + DUREE_MINI)
            for b2, e2 in occ:
                if b < max(e2, b2 + DUREE_MINI) and b2 < fin:
                    autres[s.id] = (b.date(), s)
                    break
        return sorted(autres.values(), key=lambda t: (t[0], t[1].title))


# Une séance plus courte s'affiche sur 15 min dans la grille : on la compte de même pour les chevauchements.
DUREE_MINI = timedelta(minutes=15)


@dataclass
class Place:
    """Place d'une séance dans la grille : couloir (colonne) parmi `couloirs` dans son groupe de chevauchement."""
    debut: datetime
    fin: datetime
    seance: Session
    couloir: int = 0
    couloirs: int = 1
    groupe: int = 0                                  # numéro du groupe (séances liées par un chevauchement)
    voisins: list = field(default_factory=list)      # indices (dans la liste rendue) des séances qui la chevauchent


def disposer(occs):
    """Range côte à côte les séances qui se chevauchent : avant, la dernière recouvrait les autres dans la grille.

    occs : [(début, fin, séance)] (plusieurs jours possibles). Renvoie une Place par séance, dans le même ordre.
    Dans un groupe, chaque séance prend le premier couloir libre à son début ; toutes les séances du groupe
    partagent le même nombre de couloirs (même largeur). Une séance qui finit quand l'autre commence ne la
    chevauche pas."""
    places = [Place(b, max(e, b + DUREE_MINI), s) for b, e, s in occs]
    ordre = sorted(range(len(places)), key=lambda i: (places[i].debut, datetime.max - places[i].fin, places[i].seance.title))
    groupe, fin_groupe, jour, membres, fins = -1, None, None, [], []

    def clore():
        for i in membres:
            places[i].couloirs = len(fins)

    for i in ordre:
        p = places[i]
        if fin_groupe is None or p.debut.date() != jour or p.debut >= fin_groupe:
            clore()
            groupe, fin_groupe, jour, membres, fins = groupe + 1, p.fin, p.debut.date(), [], []
        libre = next((k for k, f in enumerate(fins) if f <= p.debut), None)
        if libre is None:
            libre = len(fins)
            fins.append(p.fin)
        else:
            fins[libre] = p.fin
        p.couloir, p.groupe = libre, groupe
        fin_groupe = max(fin_groupe, p.fin)
        membres.append(i)
    clore()
    for a in range(len(places)):
        for b in range(a + 1, len(places)):
            pa, pb = places[a], places[b]
            if pa.groupe == pb.groupe and pa.debut < pb.fin and pb.debut < pa.fin:
                pa.voisins.append(b)
                pb.voisins.append(a)
    return places


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())
