"""Lecture d'emplois du temps au format iCalendar (.ics) : ADE, Hyperplanning, Google Agenda…

Gère : lignes repliées, fuseaux (TZID, heures en UTC « Z »), journées entières (ignorées),
répétitions hebdomadaires (RRULE FREQ=WEEKLY avec UNTIL / COUNT / INTERVAL=1), EXDATE,
caractères échappés. Les autres répétitions sont dépliées jusqu'à 30 semaines.
"""

from __future__ import annotations

import re
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .model import guess_kind

LOCAL = None  # fuseau du système

# Un calendrier vient d'un serveur ou d'une pièce jointe : ces bornes, très au-dessus d'un vrai emploi du temps (une année
# ≈ 1 000 séances), évitent qu'un fichier piégé fige Planner et ses rappels, ou remplisse la mémoire.
TAILLE_MAX = 10_000_000                     # caractères
SEANCES_MAX = 20_000                        # après dépliage des répétitions
REPETITION_MAX = timedelta(days=3660)       # une répétition s'arrête au plus tard dix ans après son début
TEXTES = {"SUMMARY": 500, "LOCATION": 500, "UID": 1000, "DESCRIPTION": 20_000}       # longueur gardée


class Refus(ValueError):
    """Calendrier refusé : message écrit ici, sans l'adresse (celle d'un agenda privé vaut un mot de passe)."""


CONTROLE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")       # illisibles ; un caractère nul arrêtait les rappels


def unfold(text: str):
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw.startswith((" ", "\t")) and lines:
            lines[-1].append(raw[1:])         # morceaux réunis à la fin : « += » recopiait toute la ligne à chaque pli
        else:
            lines.append([raw])
    return ["".join(x) for x in lines]


def unescape(v: str) -> str:
    return CONTROLE.sub("", v).replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\").strip()


def parse_dt(value: str, params: dict):
    """Renvoie (datetime local sans fuseau, est_journée_entière)."""
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value[:8], "%Y%m%d"), True
    if value.endswith("Z"):
        dt = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        return dt.astimezone(LOCAL).replace(tzinfo=None), False
    dt = datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
    tz = params.get("TZID")
    if tz:
        try:
            dt = dt.replace(tzinfo=ZoneInfo(tz.strip('"'))).astimezone(LOCAL).replace(tzinfo=None)
        except Exception:
            pass   # fuseau inconnu : heure prise telle quelle
    return dt, False


def parse(text: str):
    """Liste de séances prêtes pour Planner.import_events (dict par séance)."""
    if len(text) > TAILLE_MAX:
        raise Refus("calendrier trop gros")
    events, cur = [], None
    for line in unfold(text):
        if line == "BEGIN:VEVENT":
            cur = {"exdates": []}
            continue
        if line == "END:VEVENT":
            if cur is not None:
                events.append(cur)
            cur = None
            continue
        if cur is None or ":" not in line:
            continue
        head, value = line.split(":", 1)
        name, *ps = head.split(";")
        params = dict(p.split("=", 1) for p in ps if "=" in p)
        name = name.upper()
        if name in ("DTSTART", "DTEND"):
            cur[name] = parse_dt(value, params)
        elif name in ("SUMMARY", "LOCATION", "DESCRIPTION", "UID"):
            cur[name] = unescape(value[:2 * TEXTES[name]])[:TEXTES[name]]
        elif name == "RRULE":
            cur["RRULE"] = dict(p.split("=", 1) for p in value.split(";") if "=" in p)
        elif name == "EXDATE":
            for v in value.split(","):
                cur["exdates"].append(parse_dt(v, params)[0].date().isoformat())
        elif name == "RECURRENCE-ID":
            cur["RECURRENCE-ID"] = parse_dt(value, params)[0].date().isoformat()
        elif name == "STATUS":
            cur["STATUS"] = value.upper()

    # Une date d'une série déplacée ou annulée (Google Agenda, Outlook) arrive en plus de la série : sans la retirer de
    # celle-ci, le cours s'affichait à l'ancienne heure ET à la nouvelle, ou restait alors qu'il est annulé.
    series = {}
    for ev in events:
        if "RRULE" in ev and "RECURRENCE-ID" not in ev and ev.get("UID"):
            series.setdefault(ev["UID"], ev)
    for ev in events:
        if "RECURRENCE-ID" in ev and ev.get("UID") in series:
            series[ev["UID"]]["exdates"].append(ev["RECURRENCE-ID"])

    out = []
    for ev in events:
        if "DTSTART" not in ev or ev.get("STATUS") == "CANCELLED":
            continue
        start, all_day = ev["DTSTART"]
        if all_day:
            continue
        end = ev.get("DTEND", (start + timedelta(hours=1), False))[0]
        title = ev.get("SUMMARY", "Cours") or "Cours"
        desc = ev.get("DESCRIPTION", "")
        base = {
            "title": title, "kind": guess_kind(title + " " + desc.split("\n")[0]),
            "room": ev.get("LOCATION", ""), "teacher": guess_teacher(desc), "notes": desc,
            "uid": ev.get("UID", ""), "exdates": ev["exdates"],
        }
        rr = ev.get("RRULE")
        if rr and rr.get("FREQ") == "WEEKLY" and rr.get("INTERVAL", "1") == "1" and "BYDAY" not in rr:
            until = None
            if "UNTIL" in rr:
                until = parse_dt(rr["UNTIL"], {})[0].date()
            elif "COUNT" in rr:
                until = (start + timedelta(weeks=int(rr["COUNT"]) - 1)).date()
            else:
                until = (start + timedelta(weeks=30)).date()
            until = min(until, (start + REPETITION_MAX).date())
            out.append({**base, "start": start.isoformat(timespec="minutes"),
                        "end": end.isoformat(timespec="minutes"), "weekly_until": until.isoformat()})
        elif rr:
            # Répétition plus rare : on déplie séance par séance (30 semaines maximum).
            for b, e in expand(start, end, rr, ev["exdates"]):
                out.append({**base, "start": b.isoformat(timespec="minutes"), "end": e.isoformat(timespec="minutes"),
                            "exdates": []})
        else:
            out.append({**base, "start": start.isoformat(timespec="minutes"), "end": end.isoformat(timespec="minutes")})
        if len(out) > SEANCES_MAX:
            raise Refus(f"calendrier trop gros (plus de {SEANCES_MAX} séances)")
    return out


_DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def expand(start, end, rr, exdates, max_weeks=30):
    freq = rr.get("FREQ")
    step = max(1, int(rr.get("INTERVAL", "1")))      # 0 : boucle sans fin
    until = parse_dt(rr["UNTIL"], {})[0] if "UNTIL" in rr else start + timedelta(weeks=max_weeks)
    until = min(until, start + REPETITION_MAX)
    count = min(int(rr.get("COUNT", SEANCES_MAX)), SEANCES_MAX)
    exdates = set(exdates)
    dur = end - start
    res = []
    if freq == "DAILY":
        d = start
        while d <= until and len(res) < count:
            res.append(d)
            d += timedelta(days=step)
    elif freq == "WEEKLY":
        days = [_DAYS[x[-2:]] for x in rr.get("BYDAY", "").split(",") if x[-2:] in _DAYS] or [start.weekday()]
        week0 = start - timedelta(days=start.weekday())
        w = 0
        while len(res) < count and week0 + timedelta(weeks=w) <= until:
            for wd in sorted(days):
                d = week0 + timedelta(weeks=w, days=wd)
                d = d.replace(hour=start.hour, minute=start.minute)
                if start <= d <= until and len(res) < count:
                    res.append(d)
            w += step
    else:
        res.append(start)
    return [(d, d + dur) for d in res if d.date().isoformat() not in exdates]


def guess_teacher(desc: str) -> str:
    """ADE met souvent groupes et enseignants dans la description : on garde une ligne « Nom Prénom »."""
    for line in desc.split("\n"):
        line = line.strip()
        if re.fullmatch(r"[A-ZÀ-Ý][A-ZÀ-Ý' -]{1,30} [A-ZÀ-Ý][a-zà-ÿ'-]+( [A-ZÀ-Ý][a-zà-ÿ'-]+)?", line):
            return line
        m = re.match(r"(?i)(enseignant|prof(esseur)?|intervenant)\s*:\s*(.+)", line)
        if m:
            return m.group(3).strip()
    return ""


def fetch(url: str, timeout=20, total=60) -> str:
    """Télécharge un calendrier (webcal:// accepté). `timeout` : silence du serveur ; `total` : durée entière, sinon un
    serveur au compte-goutte retiendrait les rappels sans limite. Un calendrier coupé est refusé, jamais importé."""
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    if not url.startswith(("https://", "http://")):
        raise Refus("adresse attendue en https://")
    req = urllib.request.Request(url, headers={"User-Agent": "SMOKY-PLANNER/0.6"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data, fin = bytearray(), time.monotonic() + total
        while len(data) <= TAILLE_MAX and (bloc := r.read1(65536)):
            data += bloc
            if time.monotonic() > fin:
                raise Refus("le serveur répond trop lentement")
    text = data.decode("utf-8", errors="replace")
    if "BEGIN:VCALENDAR" not in text:
        raise Refus("ce lien ne renvoie pas un calendrier .ics")
    if "END:VCALENDAR" not in text:              # connexion coupée : http.client ne lève rien
        raise Refus("calendrier reçu incomplet")
    return text


def raison(e: Exception) -> str:
    """Pourquoi un emploi du temps n'a pas été relu, pour le journal. Le texte d'une erreur d'urllib ou de http.client
    peut contenir l'adresse entière : seuls nos propres messages et le code du serveur sont repris."""
    import urllib.error
    if isinstance(e, Refus):
        return str(e)
    if isinstance(e, urllib.error.HTTPError):
        return f"le serveur a répondu {e.code}"
    return "serveur injoignable" if isinstance(e, OSError) else f"calendrier illisible ({type(e).__name__})"
