"""SMOKY PLANNER — lien entre les données (model.py) et la fenêtre (main.qml)."""

from __future__ import annotations

import importlib
import os
import sys
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QMetaObject, Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine

from . import model as m
# ics (lecture des .ics) est importé à l'import d'un emploi du temps seulement : il tire urllib.request, donc
# http.client, ssl et email, et zoneinfo (≈ 30 ms de processeur à chaque lancement, mesuré en v1.16 ;
# test tests/planner/test_demarrage.py).

HERE = Path(__file__).resolve().parent
LOGO = Path(os.environ.get("SMOKY_LOGO", "/usr/share/plymouth/themes/smoky/logo.png"))
JOURS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def hm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


class Backend(QObject):
    changed = Signal()
    messageChanged = Signal()
    montrer = Signal(str, str)              # --ouvrir : (« seance » ou « devoir », identifiant ou « » s'il n'existe plus)
    _reseauLa = Signal()                     # actualisation à l'ouverture : le réseau est là et n'est pas limité
    _telecharge = Signal(object)            # résultat d'un téléchargement .ics, émis depuis le fil de fond

    def __init__(self, planner: m.Planner):
        super().__init__()
        self.p = planner
        self._week = m.week_start(m.now().date())
        self._view = "semaine"
        self._day = m.now().weekday() if m.now().weekday() < 6 else 0
        self._message = "Emploi du temps illisible : l'ancien fichier sera gardé à côté." if planner.perdu else ""
        self._tick = QTimer(self, interval=60_000, timeout=self.changed.emit)
        self._tick.start()
        # Le widget « Aujourd'hui » peut cocher un devoir : on relit le fichier s'il change sans nous.
        self._stamp = self.p.stamp()
        self._watch = QFileSystemWatcher([str(self.p.path.parent)], self)
        self._watch.directoryChanged.connect(self._external_change)
        # Emplois du temps en ligne : téléchargés et lus dans un fil de fond (v1.16 ; avant, la fenêtre se figeait
        # jusqu'à 20 s sur un réseau lent). Un seul fil à la fois, qui vide la file d'attente.
        self._verrou = threading.Lock()
        self._attente = []                   # [(adresse, nom)] pas encore téléchargées
        self._en_cours = ""                  # adresse que le fil télécharge : plus en attente, pas encore finie
        self._fil = None
        self._arret = threading.Event()
        self._telecharge.connect(self._appliquer)
        self._reseauLa.connect(self.refreshSources)

    def _external_change(self, *_):
        st = self.p.stamp()
        if st and st != self._stamp:
            self._stamp = st
            with self.p.locked():
                self.p.load()
            self.changed.emit()

    # ------------------------------------------------------------ propriétés lues par la fenêtre
    def _get_message(self):
        return self._message

    message = Property(str, _get_message, notify=messageChanged)

    @Slot(str)
    def say(self, text):
        self._message = text
        self.messageChanged.emit()

    @Property(str, notify=changed)
    def view(self):
        return self._view

    @Property(str, notify=changed)
    def monthShort(self):
        """Mois de la semaine affichée (celui du jeudi), pour le coin de la grille en fenêtre étroite."""
        d = self._week + timedelta(days=3)
        return MOIS[d.month - 1]

    @Property(int, notify=changed)
    def weekYear(self):
        return (self._week + timedelta(days=3)).year

    @Property(str, notify=changed)
    def weekLabel(self):
        a, b = self._week, self._week + timedelta(days=6)
        if a.month == b.month:
            return f"{a.day} – {b.day} {MOIS[b.month - 1]} {b.year}"
        return f"{a.day} {MOIS[a.month - 1]} – {b.day} {MOIS[b.month - 1]} {b.year}"

    def _occ(self):
        return self.p.occurrences(self._week, self._week + timedelta(days=6))

    @Property(int, notify=changed)
    def dayCount(self):
        """5 jours, ou 6/7 si des cours tombent le samedi/dimanche."""
        last = max([b.weekday() for b, _, _ in self._occ()] + [4])
        return last + 1

    @Property("QVariantList", notify=changed)
    def days(self):
        today = m.now().date()
        out = []
        for i in range(self.dayCount):
            d = self._week + timedelta(days=i)
            out.append({"index": i, "label": f"{JOURS[i]} {d.day}", "iso": d.isoformat(), "today": d == today})
        return out

    @Property(int, notify=changed)
    def dayIndex(self):
        return min(self._day, self.dayCount - 1)

    @Property("QVariantList", notify=changed)
    def events(self):
        """Séances de la semaine, avec leur couloir : des cours qui se chevauchent sont posés côte à côte
        (« lane » parmi « lanes ») et chacun connaît les autres (« others ») pour sa fiche."""
        places = m.disposer(self._occ())
        out = []
        for p in places:
            b, e, s = p.debut, p.fin, p.seance
            out.append({
                "id": s.id, "title": s.title, "kind": s.kind, "color": m.KIND_COLORS.get(s.kind, m.KIND_COLORS["Autre"]),
                "day": b.weekday(), "date": b.date().isoformat(),
                "start": b.hour * 60 + b.minute, "end": max(e.hour * 60 + e.minute, b.hour * 60 + b.minute + 15),
                "time": f"{b:%H:%M} – {e:%H:%M}", "room": s.room, "teacher": s.teacher,
                "recurring": bool(s.weekly_until), "imported": s.source != "manuel", "notes": s.notes,
                "lane": p.couloir, "lanes": p.couloirs, "conflict": bool(p.voisins),
            })
        for p, ev in zip(places, out):
            ev["others"] = [{"id": out[i]["id"], "date": out[i]["date"], "title": out[i]["title"],
                             "time": out[i]["time"], "lane": out[i]["lane"]} for i in p.voisins]
        return out

    @Property("QVariantList", notify=changed)
    def conflicts(self):
        """Cours qui se chevauchent dans les 14 prochains jours (pas encore finis), pour l'encart d'alerte."""
        n = m.now()
        out = []
        for g in self.p.conflits(n.date(), n.date() + timedelta(days=13)):
            debut, fin = min(p.debut for p in g), max(p.fin for p in g)
            if fin <= n:
                continue
            titres = []
            for p in g:
                if p.seance.title not in titres:
                    titres.append(p.seance.title)
            out.append({"date": debut.date().isoformat(), "count": len(g), "titles": titres,
                        "when": f"{JOURS[debut.weekday()].lower()}. {debut.day} {MOIS[debut.month - 1]}"
                                f" · {debut:%H:%M} – {fin:%H:%M}"})
        return out

    @Property("QVariantList", notify=changed)
    def hours(self):
        ev = self._occ()
        first = min([b.hour for b, _, _ in ev] + [8])
        last = max([e.hour + (1 if e.minute else 0) for _, e, _ in ev] + [19])
        return list(range(max(0, first), min(24, last) + 1))

    @Property(int, notify=changed)
    def nowMinutes(self):
        n = m.now()
        return n.hour * 60 + n.minute

    @Property(int, notify=changed)
    def scrollMinutes(self):
        """Heure (en minutes) en haut de la grille à l'ouverture : une heure avant maintenant, ou plus tôt
        si un cours d'aujourd'hui pas encore fini commence avant (un cours en cours reste visible)."""
        n = m.now()
        cible = n.hour * 60 + n.minute - 60
        for b, e, s in self.p.occurrences(n.date(), n.date()):
            if e > n:
                cible = min(cible, b.hour * 60 + b.minute - 15)
        return max(0, min(cible, 18 * 60))

    @Property(int, notify=changed)
    def todayIndex(self):
        d = m.now().date()
        return (d - self._week).days if 0 <= (d - self._week).days < 7 else -1

    @Property("QVariantMap", notify=changed)
    def nextClass(self):
        n = m.now()
        for b, e, s in self.p.occurrences(n.date(), n.date() + timedelta(days=7)):
            if e > n:
                mins = int((b - n).total_seconds() // 60)
                if b <= n:
                    when = f"en cours, fin à {e:%H:%M}"
                elif b.date() == n.date():
                    when = f"dans {mins} min" if mins < 60 else f"aujourd'hui à {b:%H:%M}"
                elif b.date() == n.date() + timedelta(days=1):
                    when = f"demain à {b:%H:%M}"
                else:
                    when = f"{JOURS[b.weekday()].lower()}. à {b:%H:%M}"
                return {"title": s.title, "kind": s.kind, "color": m.KIND_COLORS.get(s.kind), "when": when,
                        "room": s.room, "valid": True}
        return {"valid": False}

    @Property("QVariantMap", notify=changed)
    def nextExam(self):
        """Prochain partiel dans les 60 jours : compte à rebours en jours (comme les rappels)."""
        n = m.now()
        for b, e, s in self.p.occurrences(n.date(), n.date() + timedelta(days=60)):
            if s.kind != "Examen" or b <= n:
                continue
            j = (b.date() - n.date()).days
            count = "aujourd'hui" if j == 0 else "demain" if j == 1 else f"J-{j}"
            return {"valid": True, "title": s.title, "count": count, "days": j,
                    "when": f"{JOURS[b.weekday()].lower()}. {b.day} {MOIS[b.month - 1]} à {b:%H:%M}",
                    "room": s.room}
        return {"valid": False}

    @Property("QVariantList", notify=changed)
    def homework(self):
        out = []
        today = m.now().date()
        for h in self.p.pending_homework() + [h for h in self.p.homework if h.done][-5:]:
            due = h.due_dt
            if due is None:
                label = ""
            else:
                delta = (due.date() - today).days
                label = ("en retard" if delta < 0 else "aujourd'hui" if delta == 0 else "demain" if delta == 1
                         else f"{JOURS[due.weekday()].lower()}. {due.day} {MOIS[due.month - 1]}")
            out.append({"id": h.id, "title": h.title, "course": h.course, "due": label, "done": h.done,
                        "late": bool(due and due.date() < today and not h.done)})
        return out

    @Property("QVariantList", notify=changed)
    def courses(self):
        """Cours proposés pour un devoir : ceux des 30 prochains jours d'abord (le plus proche en tête), puis les
        autres par ordre alphabétique ; un même intitulé n'apparaît qu'une fois."""
        n = m.now()
        vus, out = set(), []
        for b, e, s in self.p.occurrences(n.date(), n.date() + timedelta(days=30)):
            if e > n and s.title not in vus:
                vus.add(s.title)
                out.append(s.title)
        out += sorted({s.title for s in self.p.sessions} - vus, key=str.casefold)
        return out

    @Property(int, notify=changed)
    def reminderMinutes(self):
        return self.p.reminder_minutes

    @Property("QVariantList", constant=True)
    def reminderChoices(self):
        return list(m.RAPPELS)

    @Property("QVariantList", notify=changed)
    def sources(self):
        return [{"id": s.id, "name": s.name, "url": s.url, "last": s.last_import.replace("T", " à ")}
                for s in self.p.sources]

    @Property(str, notify=changed)
    def campusLast(self):
        """Date des échéances de SMOKY CAMPUS reportées dans les devoirs ; « » : Campus n'a jamais servi."""
        from . import campus
        t = campus.derniere()
        return f"{datetime.fromtimestamp(t):%Y-%m-%d à %H:%M}" if t else ""

    @Property("QVariantList", constant=True)
    def kinds(self):
        return [{"key": k, "color": m.KIND_COLORS[k]} for k in m.KINDS]

    # ------------------------------------------------------------ navigation
    @Slot()
    def prev(self):
        if self._view == "jour":
            self._move_day(-1)
        else:
            self._week -= timedelta(days=7)
        self.changed.emit()

    @Slot()
    def next(self):
        if self._view == "jour":
            self._move_day(1)
        else:
            self._week += timedelta(days=7)
        self.changed.emit()

    def _move_day(self, step):
        d = self._week + timedelta(days=self._day + step)
        self._week, self._day = m.week_start(d), d.weekday()

    @Slot()
    def today(self):
        n = m.now().date()
        self._week, self._day = m.week_start(n), n.weekday()
        self.changed.emit()

    @Slot(str)
    def setView(self, v):
        self._view = v
        self.changed.emit()

    @Slot(int)
    def selectDay(self, i):
        self._day = i
        self.changed.emit()

    @Slot(str)
    def goTo(self, day_iso):
        """Ouvre la vue Jour à une date (encart des chevauchements : les cours y sont tous côte à côte)."""
        d = date.fromisoformat(day_iso)
        self._week, self._day, self._view = m.week_start(d), d.weekday(), "jour"
        self.changed.emit()

    # ------------------------------------------------------------ --ouvrir seance:<étiquette> ou devoir:<étiquette>
    def montrerElement(self, element):
        """Fait montrer l'élément par la fenêtre, qui refuse si une saisie est en cours. Ne change aucune donnée."""
        ouvrir = _smoky_ui("ouvrir")
        genre, ident, _page = ouvrir.lire(element) or ("", "", 0)
        liste = {"seance": self.p.sessions, "devoir": self.p.homework}.get(genre)
        if liste is not None:
            self.montrer.emit(genre, next((x.id for x in liste if ouvrir.etiquette(x.id) == ident), ""))

    @Slot(str, result=str)
    def allerSeance(self, sid):
        """Va à la semaine de la prochaine fois (ou de la première, si le cours est terminé) ; renvoie son jour."""
        s = self.p.get(sid)
        if s is None:
            return ""
        n = m.now()
        proches = s.occurrences(n.date() - timedelta(days=1), max(n.date(), s.start_dt.date()) + timedelta(days=400))
        d = next((b.date() for b, e in proches if e > n), s.start_dt.date())
        self._week, self._day = m.week_start(d), d.weekday()
        self.changed.emit()
        return d.isoformat()

    # ------------------------------------------------------------ modifications
    def _commit(self, msg=""):
        try:
            with self.p.locked():
                self.p.save()
            self._stamp = self.p.stamp()
        except OSError as e:
            msg = f"Enregistrement impossible : {e}"
        self.changed.emit()
        if msg:
            self.say(msg)

    DISPARU = "Ce cours n'est plus dans l'emploi du temps."      # retiré par une actualisation, fiche ouverte

    @Slot("QVariantMap", result=bool)
    def saveSession(self, d):
        """d : id (vide = nouveau), title, kind, date (iso), start, end (minutes), room, teacher, weeks (0 = une fois)."""
        title = (d.get("title") or "").strip()
        if not title:
            self.say("Donne un nom au cours.")
            return False
        start, end = int(d["start"]), int(d["end"])
        if end <= start:
            self.say("L'heure de fin doit être après l'heure de début.")
            return False
        day = date.fromisoformat(d["date"])
        weeks = int(d.get("weeks", 0))
        fields = dict(title=title, kind=d.get("kind") or m.guess_kind(title),
                      start=f"{day.isoformat()}T{hm(start)}", end=f"{day.isoformat()}T{hm(end)}",
                      room=(d.get("room") or "").strip(), teacher=(d.get("teacher") or "").strip(),
                      weekly_until=(day + timedelta(weeks=weeks)).isoformat() if weeks > 0 else "")
        s = self.p.get(d.get("id") or "")
        if s is None and d.get("id"):        # retiré pendant la modification : pas de copie ajoutée à la main
            self.say(self.DISPARU)
            return True
        if s is None:
            s = self.p.add_session(**fields)
            msg = f"« {title} » ajouté"
        else:
            # Changer de jour déplace toute la série : les jours sans cours (vacances) suivent du même écart.
            ecart = day - s.start_dt.date()
            if ecart and s.exdates:
                s.exdates = [(date.fromisoformat(x) + ecart).isoformat() for x in s.exdates]
            for k, v in fields.items():
                setattr(s, k, v)
            msg = f"« {title} » modifié"
        self._commit(msg + self._avertir_chevauchement(s))
        return True

    def _avertir_chevauchement(self, s) -> str:
        """Fin du message quand le cours enregistré tombe en même temps qu'un autre (enregistré quand même :
        deux groupes de TD, une option… c'est parfois voulu)."""
        autres = self.p.chevauchements(s)
        if not autres:
            return ""
        jour, autre = autres[0]
        quand = f"{JOURS[jour.weekday()].lower()}. {jour.day} {MOIS[jour.month - 1]}"
        if len(autres) == 1:
            return f" · en même temps que « {autre.title} » ({quand})"
        return f" · en même temps que {len(autres)} cours (dès le {quand})"

    @Slot(str, str, bool)
    def deleteSession(self, sid, day, only_this):
        s = self.p.get(sid)
        if s is None:
            self.say(self.DISPARU)
        else:
            self.p.delete_session(sid, day if only_this else None)
            self._commit(f"« {s.title} » supprimé" + (" pour ce jour" if only_this and s.weekly_until else ""))

    @Slot(str, int, result=str)
    def dateFor(self, sid, day_idx):
        """Date d'un cours dans l'éditeur : jour `day_idx` (0 = lundi) de la semaine de sa PREMIÈRE séance pour un
        cours existant (le modifier depuis une semaine plus tardive ne recale plus la série, v1.12), de la semaine
        affichée pour un nouveau cours."""
        s = self.p.get(sid) if sid else None
        base = m.week_start(s.start_dt.date()) if s else self._week
        return (base + timedelta(days=day_idx)).isoformat()

    @Slot(str, int, int, result=str)
    def untilFor(self, sid, day_idx, weeks):
        """Dernière séance d'un cours répété `weeks` semaines (« chaque semaine jusqu'au … »)."""
        return self.untilLabel(self.dateFor(sid, day_idx), weeks)

    @Slot(str, result="QVariantMap")
    def sessionInfo(self, sid):
        s = self.p.get(sid)
        if s is None:
            self.say(self.DISPARU)
            return {}
        weeks = 0
        if s.weekly_until:
            weeks = max(0, (date.fromisoformat(s.weekly_until) - s.start_dt.date()).days // 7)
        return {"id": s.id, "title": s.title, "kind": s.kind, "room": s.room, "teacher": s.teacher,
                "start": s.start_dt.hour * 60 + s.start_dt.minute, "end": s.end_dt.hour * 60 + s.end_dt.minute,
                "weeks": weeks, "imported": s.source != "manuel"}

    @Slot(str, str, str)
    def addHomework(self, title, course, due_iso):
        if title.strip():
            self.p.add_homework(title.strip(), course.strip(), due_iso)
            self._commit(f"Devoir ajouté · {course.strip()}" if course.strip() else "Devoir ajouté")

    @Slot(str)
    def toggleHomework(self, hid):
        for h in self.p.homework:
            if h.id == hid:
                h.done = not h.done
        self._commit()

    @Slot(str, result="QVariantMap")
    def homeworkInfo(self, hid):
        """Devoir à modifier : jour seulement (« 2026-12-16 » ou « ») ; une heure limite éventuelle est gardée."""
        h = self.p.get_homework(hid)
        return {"id": h.id, "title": h.title, "course": h.course, "due": h.due[:10]} if h else {}

    @Slot(str, str, str, str, result=bool)
    def updateHomework(self, hid, title, course, due_iso):
        title, course = title.strip(), course.strip()
        if not title:
            self.say("Donne un nom au devoir.")
            return False
        if not self.p.update_homework(hid, title, course, due_iso):
            self.say("Ce devoir n'existe plus.")      # supprimé ailleurs pendant la modification
            return True
        self._commit(f"« {title} » modifié")
        return True

    @Slot(str, int, result=str)
    def shiftDate(self, day_iso, days):
        """Date décalée de `days` jours (« » : à partir d'aujourd'hui). On ne recule pas avant aujourd'hui, sauf pour
        un devoir déjà en retard, qui garde sa date."""
        today = m.now().date()
        d = date.fromisoformat(day_iso) if day_iso else today
        return max(d + timedelta(days=days), min(d, today)).isoformat()

    @Slot(str, result=str)
    def dateLabel(self, day_iso):
        return self.dueLabel((date.fromisoformat(day_iso) - m.now().date()).days) if day_iso else "sans date"

    @Slot(int)
    def setReminder(self, minutes):
        """Délai du rappel avant un cours. Le service des rappels regarde déjà la date du fichier à chaque passage :
        il prend le nouveau délai sans être relancé."""
        if minutes not in m.RAPPELS or minutes == self.p.reminder_minutes:
            return
        self.p.reminder_minutes = minutes
        self._commit(f"Rappel {minutes} min avant chaque cours" if minutes else "Plus de rappel avant les cours")

    @Slot(str)
    def deleteHomework(self, hid):
        """Appelé après confirmation (ConfirmButton : deux touchers)."""
        h = next((h for h in self.p.homework if h.id == hid), None)
        if h is None:
            return
        self.p.homework.remove(h)
        self._commit(f"« {h.title} » supprimé")

    @Slot(int, result=str)
    def dueIn(self, days):
        return (m.now().date() + timedelta(days=days)).isoformat()

    @Slot(int, result=str)
    def dueLabel(self, days):
        d = m.now().date() + timedelta(days=days)
        return "aujourd'hui" if days == 0 else "demain" if days == 1 else f"{JOURS[d.weekday()].lower()}. {d.day} {MOIS[d.month - 1]}"

    @Slot(int, result=str)
    def hm(self, minutes):
        return hm(minutes)

    @Slot(str, int, result=str)
    def untilLabel(self, day_iso, weeks):
        d = date.fromisoformat(day_iso) + timedelta(weeks=weeks)
        return f"{d.day} {MOIS[d.month - 1]} {d.year}"

    # ------------------------------------------------------------ import ICS
    def _import(self, text, nom):
        """Un fichier .ics ne montre souvent qu'une période : les cours déjà là en dehors sont gardés. Le même calendrier
        téléchargé deux fois (« ADECal (1).ics ») ne met pas chaque cours en double."""
        from . import ics
        try:
            events = ics.parse(text)
        except Exception as e:     # fichier mal formé
            self.say(f"Calendrier illisible : {e}")
            return
        if not events:
            self.say(f"Aucun cours dans « {nom} » : rien n'a changé")
            return
        source = next((s for s in self.p.sources if s.name == nom and not s.url), None) or self.p.new_source(nom)
        uids = {e["uid"] for e in events if e["uid"]}
        debut, fin = min(e["start"] for e in events)[:10], max(e.get("weekly_until") or e["start"] for e in events)[:10]
        hors = [s for s in self.p.sessions if s.source == f"ics:{source.id}" and s.uid not in uids
                and ((s.weekly_until or s.start)[:10] < debut or s.start[:10] > fin)]
        n = self.p.import_events(source, events)
        autres = {f"ics:{s.id}" for s in self.p.sources if not s.url and s is not source}
        doubles = {s.source for s in self.p.sessions if s.source in autres and s.uid in uids}
        self.p.sessions = [s for s in self.p.sessions if not (s.source in doubles and s.uid in uids)] + hors
        reste = {s.source for s in self.p.sessions}
        self.p.sources = [s for s in self.p.sources if f"ics:{s.id}" not in doubles - reste]
        self._commit(f"{n} séance{'s' if n > 1 else ''} importée{'s' if n > 1 else ''} depuis « {source.name} »")

    @Slot(str)
    def importFile(self, url):
        from . import ics
        path = Path(QUrl(url).toLocalFile() if url.startswith("file:") else url)
        try:
            with open(path, errors="replace") as f:
                text = f.read(ics.TAILLE_MAX + 1)      # au-delà : refusé par ics.parse, sans tout lire
        except OSError as e:
            self.say(f"Fichier illisible : {e}")
            return
        self._import(text, path.stem)

    @Slot(str, str)
    def importUrl(self, url, name):
        """Télécharge un emploi du temps en fond ; les cours arrivent quand il est lu (_appliquer)."""
        self._telecharger([(url.strip(), name.strip())])

    @Slot()
    def refreshSources(self):
        self._telecharger([(s.url, s.name) for s in self.p.sources if s.url])

    def refreshAuto(self):
        """À l'ouverture : hors ligne ou sur une connexion limitée, les derniers cours connus restent, sans message
        d'erreur. NetworkManager est interrogé hors du fil graphique."""
        if not any(s.url for s in self.p.sources):
            return

        def fond():
            from .reseau import Reseau
            if Reseau()() and not self._arret.is_set():
                self._reseauLa.emit()
        threading.Thread(target=fond, name="smoky-planner-reseau", daemon=True).start()

    def _telecharger(self, demandes):
        """Ajoute des adresses à la file ; lance le fil de fond s'il ne tourne pas déjà (une seule actualisation à
        la fois : une adresse déjà en attente, ou en cours de téléchargement, n'est pas redemandée)."""
        with self._verrou:
            if self._arret.is_set():
                return
            for d in demandes:
                if d[0] and d[0] != self._en_cours and all(d[0] != a for a, _ in self._attente):
                    self._attente.append(d)
            if not self._attente or (self._fil is not None and self._fil.is_alive()):
                return
            self._fil = threading.Thread(target=self._fond, name="smoky-planner-ics", daemon=True)
            self._fil.start()

    def _fond(self):
        """Fil de fond : téléchargement et lecture (ics.fetch garde sa limite de taille et ses adresses https/http).
        Rien n'est modifié ici : le résultat part vers le fil principal (signal), qui seul touche aux cours."""
        from . import ics
        while not self._arret.is_set():
            with self._verrou:
                if not self._attente:
                    self._fil = None
                    return
                url, nom = self._attente.pop(0)
                self._en_cours = url
            try:
                res = {"url": url, "nom": nom, "events": ics.parse(ics.fetch(url))}
            except Exception as e:           # réseau, adresse refusée, calendrier illisible : rien n'est perdu
                res = {"url": url, "nom": nom, "erreur": str(e)}
            with self._verrou:
                self._en_cours = ""
                if self._arret.is_set():
                    return
                self._telecharge.emit(res)

    @Slot(object)
    def _appliquer(self, res):
        """Fil principal : pose les cours d'une source téléchargée sur l'état ACTUEL (devoirs, cours ajoutés ou
        modifiés pendant le téléchargement gardés ; seules les séances de cette source sont remplacées)."""
        if self._arret.is_set():
            return
        if "erreur" in res:
            self.say(f"Téléchargement impossible : {res['erreur']}")
            return
        self._external_change()              # le widget « Aujourd'hui » a pu écrire pendant le téléchargement
        url = res["url"]
        src = next((s for s in self.p.sources if s.url == url), None) or self._sans_adresse(res)
        if src is None:
            src = self.p.new_source(res["nom"] or "Emploi du temps", url)
        src.url = url
        if not res["events"] and any(s.source == f"ics:{src.id}" for s in self.p.sessions):
            self.say(f"« {src.name} » est vide en ligne : les cours déjà là sont gardés.")
            return
        from . import changements            # tire subprocess : seulement quand un emploi du temps arrive
        n, messages = len(res["events"]), changements.messages(changements.poser(self.p, src, res["events"]) or [])
        self._commit(f"{n} séance{'s' if n > 1 else ''} importée{'s' if n > 1 else ''} depuis « {src.name} »")
        if messages:                         # vus ici, les rappels ne les verront plus : c'est à la fenêtre de le dire
            threading.Thread(target=self._annoncer, args=(messages,), daemon=True).start()

    def _sans_adresse(self, res):
        """L'emploi du temps déjà là, sans adresse, auquel elle est maintenant donnée : retirée d'une sauvegarde restaurée,
        ou venu d'un fichier. Reconnu à ses cours (même UID), jamais au nom seul. Traité comme nouveau, chaque cours était
        en double. Ses cours passés, que l'adresse ne montre souvent plus, restent dans la semaine."""
        uids = {e["uid"] for e in res["events"] if e.get("uid")}
        connus = {s.source for s in self.p.sessions if s.uid and s.uid in uids}
        src = next((s for s in self.p.sources if not s.url and f"ics:{s.id}" in connus), None)
        if src is not None:
            debut = min(e["start"] for e in res["events"])[:10]
            for s in self.p.sessions:
                if s.source == f"ics:{src.id}" and s.uid not in uids and (s.weekly_until or s.start)[:10] < debut:
                    s.source = "manuel"
        return src

    @staticmethod
    def _annoncer(messages):
        from . import reminders
        for message in messages:
            reminders.notify(*message)

    @Slot()
    def arreter(self, attente=1.0):
        """Fermeture : plus rien n'est appliqué ; on attend le fil de fond au plus `attente` s (un téléchargement
        bloqué sur le réseau ne retient pas la fermeture : le fil est « daemon »)."""
        with self._verrou:
            self._arret.set()
            self._attente.clear()
            fil = self._fil
        if fil is not None:
            fil.join(attente)





def single_instance(key, message=b"show"):
    """Une seule fenêtre par appli : si elle tourne déjà, on la réveille et on s'arrête.
    Renvoie le serveur local (à brancher sur la fenêtre) ou None si une autre instance a répondu."""
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    if os.environ.get("SMOKY_MULTI_INSTANCE"):      # tests : plusieurs fenêtres autorisées
        return False
    name = f"{key}-{os.getuid()}"
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):
        sock.write(message)
        sock.waitForBytesWritten(500)
        sock.disconnectFromServer()
        return None
    QLocalServer.removeServer(name)                 # socket orphelin d'un plantage
    server = QLocalServer()
    server.listen(name)
    return server


def wake_on(server, window, montrer):
    """Ramène la fenêtre au premier plan quand une autre instance frappe à la porte ; `montrer` reçoit l'élément
    qu'elle demande (--ouvrir), s'il y en a un."""
    if not server:
        return
    def incoming():
        ouvrir = _smoky_ui("ouvrir")
        texte = ouvrir.recevoir(server.nextPendingConnection())
        if texte is None:
            return
        element, jeton = ouvrir.comprendre(texte)
        ouvrir.devant(window() if callable(window) else window, jeton)   # fenêtre cherchée au dernier moment
        if element:
            montrer(element)
    server.newConnection.connect(incoming)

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
    from . import cli
    if len(sys.argv) > 1 and sys.argv[1] in cli.VERBS:
        return cli.main(sys.argv[1:])
    app = QGuiApplication(sys.argv)
    ouvrir = _smoky_ui("ouvrir")
    element = ouvrir.demande(sys.argv)
    _server = single_instance("smoky-planner", ouvrir.message(element))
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
    app.setApplicationName("SMOKY PLANNER")
    app.setDesktopFileName("smoky-planner")
    app.setWindowIcon(QIcon.fromTheme("smoky-planner"))
    backend = Backend(m.Planner())
    engine = QQmlApplicationEngine()
    # Système de design SMOKY partagé (module QML « Smoky » : jetons + composants)
    for _d in (os.environ.get("SMOKY_QML_DIR"), "/usr/lib/smoky-ui/qml",
               str(Path(__file__).resolve().parents[2] / "smoky-ui/qml"),
               str(Path(__file__).resolve().parents[2] / "lib/smoky-ui/qml")):
        if _d and Path(_d, "Smoky/qmldir").exists():
            engine.addImportPath(_d)
            break
    engine.rootContext().setContextProperty("planner", backend)
    engine.rootContext().setContextProperty("logoUrl", QUrl.fromLocalFile(str(LOGO)) if LOGO.exists() else "")
    _smoky_ui("assistant").brancher(engine, "Planner")
    engine.load(QUrl.fromLocalFile(str(HERE / "main.qml")))
    if not engine.rootObjects():
        return 1
    wake_on(_server, lambda: engine.rootObjects()[0], backend.montrerElement)
    if element:
        QTimer.singleShot(0, lambda: backend.montrerElement(element))
    # Met à jour les emplois du temps en ligne au démarrage (sans bloquer l'ouverture)
    if os.environ.get("SMOKY_PLANNER_NO_SYNC") is None:
        QTimer.singleShot(1500, backend.refreshAuto)
    shot = os.environ.get("SMOKY_PLANNER_SCREENSHOT")
    if shot:
        from PySide6.QtQuick import QQuickItem
        capture_ui = _smoky_ui()
        capture_ui.tailles(engine.rootObjects()[0], "PLANNER")
        if os.environ.get("SMOKY_PLANNER_PANEL"):
            engine.rootObjects()[0].setProperty("panelOpen", True)
        if os.environ.get("SMOKY_PLANNER_VUE"):            # vue Jour d'une date (AAAA-MM-JJ)
            backend.goTo(os.environ["SMOKY_PLANNER_VUE"])
        if os.environ.get("SMOKY_PLANNER_FICHE"):          # fiche du premier cours qui en chevauche d'autres
            QTimer.singleShot(300, lambda: QMetaObject.invokeMethod(engine.rootObjects()[0], "ficheConflit"))
        if os.environ.get("SMOKY_PLANNER_COURS"):          # cours choisi pour le devoir + liste des cours ouverte
            def choisir():
                root = engine.rootObjects()[0]
                root.findChild(QQuickItem, "coursDevoir").setProperty("cours", os.environ["SMOKY_PLANNER_COURS"])
                QMetaObject.invokeMethod(root, "choisirCours")     # liste créée à sa première ouverture (v1.16)
            QTimer.singleShot(300, choisir)
        if os.environ.get("SMOKY_PLANNER_ARMER"):          # premier « × » des devoirs armé (« Supprimer ? »)
            QTimer.singleShot(300, lambda: QMetaObject.invokeMethod(engine.rootObjects()[0], "armerSuppression"))

        if os.environ.get("SMOKY_PLANNER_OUVRIR"):         # « ficheNotes », « modifierDevoir » ou « choisirRappel »
            QTimer.singleShot(300, lambda: QMetaObject.invokeMethod(engine.rootObjects()[0],
                                                                    os.environ["SMOKY_PLANNER_OUVRIR"]))

        def capture():
            try:
                root = engine.rootObjects()[0]
                for nom in ("boutonDevoirs", "panneauDroite", "coinMois", "conflits", "boutonRappel"):   # état du volet, pour les tests
                    o = root.findChild(QQuickItem, nom)
                    if o is not None:
                        print(f"objet : {nom} visible={o.isVisible()} largeur={round(o.width())}", file=sys.stderr)
                # Cours de la grille (arbre visuel : findChild ne voit pas les éléments d'un Repeater)
                pile = [capture_ui.fenetre(root).contentItem()]
                while pile:
                    it = pile.pop()
                    pile.extend(it.childItems())
                    nom = it.objectName()
                    if nom == "seance":
                        ev = it.property("modelData")
                        print(f"seance : {ev['date']} {ev['time']} x={it.x():.0f} largeur={it.width():.0f} "
                              f"visible={it.isVisible()} caches={it.property('caches')} | {ev['title']}", file=sys.stderr)
                    elif nom == "titreCours" and it.isVisible():
                        lignes = (it.property("text") or "").replace("\n", " ⏎ ")
                        print(f"titre : largeur={it.width():.1f} contenu={it.property('contentWidth'):.1f} | {lignes}"
                              f" | {it.parentItem().parentItem().property('modelData')['title']}", file=sys.stderr)
                    elif nom == "coursPropose" and it.isVisible():
                        print(f"cours propose : {it.property('modelData') or '(aucun)'}", file=sys.stderr)
                    elif nom == "supprimerDevoir" and it.property("armed"):
                        print(f"devoir arme : largeur={it.width():.0f}", file=sys.stderr)
                    elif nom == "notesCours" and it.isVisible():
                        print(f"notes : hauteur={it.height():.0f} contenu={it.property('contentHeight'):.0f}", file=sys.stderr)
                    elif nom in ("devoirTitre", "devoirCours", "devoirDate") and it.isVisible():
                        print(f"{nom} : {it.property('text')}", file=sys.stderr)
                    elif nom == "delaiRappel" and it.isVisible():
                        print(f"delai : {it.property('text')} actif={it.property('active')}", file=sys.stderr)
                    elif nom == "autreCours" and it.isVisible():
                        print(f"fiche : {it.property('modelData')['title']}", file=sys.stderr)
                capture_ui.capturer(root, shot)        # défauts (tronqué, déborde, hors cadre, cible < 44) puis image
            finally:
                app.quit()

        QTimer.singleShot(int(os.environ.get("SMOKY_PLANNER_SHOT_DELAY", "900")), capture)
    app.aboutToQuit.connect(backend.arreter)       # téléchargement en cours : rien d'appliqué après la fermeture
    code = app.exec()
    del engine
    return code


if __name__ == "__main__":
    sys.exit(main())
