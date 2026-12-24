"""L'ancien Planner (tests/planner/ancien), piloté ligne par ligne par tests/croise.rs : une demande JSON, une réponse JSON."""
import copy
import json
import os
import random
import re
import sys
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from smoky_planner import changements, ics, model as m  # noqa: E402

SUITE = [0]


class Suite(str):
    """Identifiants à la suite, comme A_LA_SUITE en Rust."""
    def __getitem__(self, s):
        SUITE[0] += 1
        return f"{SUITE[0] - 1:0{s.stop}d}"


class Id:
    hex = Suite("")


m.uuid.uuid4 = lambda: Id

NOMS = ["TD Physique", "CM Maths", "TP Info", "Partiel d'algèbre", "", "Réunion", "tp-2 anglais", "CTD droit", "DS n°3", "Contrôle", "xDS",
        "café \"été\"; suite", "ligne\ndeux", "<b>gras</b> & co", "é\u202f€ 🎓", "l'ordi\\", "\x01\x7f", "straße CM", "SOUTENANCE", "a_CC", "  "]
SALLES = ["", "B204", "Amphi A", " B204 ", "salle\u00a07"]
PROFS = ["", "DUPONT Marie", "LE GOFF Anne Claire", "M. X"]


def hasard_dt(r, base=date(2026, 12, 7)):
    return datetime.combine(base + timedelta(days=r.randint(-40, 60)), datetime.min.time()) + timedelta(minutes=15 * r.randint(28, 80))


def iso(d):
    return d.isoformat(timespec="minutes")


def seance(r):
    b = hasard_dt(r)
    s = {"title": r.choice(NOMS), "start": iso(b), "end": iso(b + timedelta(minutes=r.choice((0, 10, 45, 60, 90, 120, 240, -30, 1500)))),
         "room": r.choice(SALLES), "teacher": r.choice(PROFS), "notes": r.choice(NOMS)}
    if r.random() < .4:
        s["weekly_until"] = (b.date() + timedelta(days=r.randint(-8, 120))).isoformat()
        s["exdates"] = [(b.date() + timedelta(days=7 * r.randint(0, 9))).isoformat() for _ in range(r.randint(0, 3))]
    return s


def creer(d, graine):
    """Des données au hasard, écrites par l'ancien modèle ; parfois abîmées, ou d'une version qui en sait plus."""
    r = random.Random(graine)
    p = m.Planner(Path(d, "planner.json"))
    for _ in range(r.choice((0, 1, 5, 40))):
        p.add_session(**seance(r))
    for i in range(r.randint(0, 3)):
        src = p.new_source(f"Agenda {i} {r.choice(NOMS)}", r.choice(("", "https://fac.example/x?cle=1")))
        p.import_events(src, evenements(r))
    for _ in range(r.randint(0, 8)):
        h = p.add_homework(r.choice(NOMS), r.choice(NOMS), r.choice(("", "2026-12-09", "2026-12-09T23:59", "2026-11-01", "2027-02-28T08:00")))
        h.done = r.random() < .3
    p.reminder_minutes = r.choice(m.RAPPELS) if hasattr(m, "RAPPELS") else 15
    p.save()
    if r.random() < .5:
        p.save()                                    # copie .bak
    f = Path(d, "planner.json")
    x = r.random()
    if x < .08:
        f.write_text(f.read_text()[:-20])
    elif x < .12:
        f.write_text("")
    elif x < .16:
        f.unlink()
    elif x < .2:
        f.write_text('{"sessions": [{"id": "sans titre"}]}')
    elif x < .24:                                   # écrit par une très ancienne version
        f.write_text(json.dumps({"sessions": [{"id": "a", "title": "x", "kind": "CM", "start": "2026-12-08T08:00", "end": "2026-12-08T09:00"}]}))
    elif x < .3:                                    # et par une plus récente
        t = json.loads(f.read_text())
        t["nouveau"] = {"a": [1, 2.5, None]}
        for e in t["sessions"] + t["homework"]:
            e["couleur"] = "bleu"
        f.write_text(json.dumps(t, ensure_ascii=False, indent=1))
    return {}


def evenements(r, avant=()):
    """Un import : souvent le précédent, un peu changé."""
    out = [dict(e) for e in avant if r.random() < .9]
    for e in out:
        x = r.random()
        if x < .1:
            e["room"] = r.choice(SALLES)
        elif x < .2:
            dt = timedelta(minutes=15 * r.randint(-50, 900))
            e["start"], e["end"] = (iso(datetime.fromisoformat(e[k]) + dt) for k in ("start", "end"))
        elif x < .25:
            e["uid"] = r.choice(("", "refait", e.get("uid", "")))
        elif x < .28:
            e["end"] = iso(datetime.fromisoformat(e["end"]) + timedelta(minutes=30))
    for _ in range(r.choice((0, 1, 3, 12))):
        e = seance(r)
        e["kind"] = m.guess_kind(e["title"])
        e["uid"] = r.choice(("", f"uid-{r.randint(0, 9)}", str(r.random())))
        out.append(e)
    r.shuffle(out)
    return out


# ---------------------------------------------------------------- calculs

def calculs(p, du, au):
    du, au = date.fromisoformat(du), date.fromisoformat(au)
    occ = p.occurrences(du, au)
    return {"perdu": p.perdu, "rappel": p.reminder_minutes, "abimes": [f.name for f in p.abimes],
            "occurrences": [[iso(b), iso(e), s.id] for b, e, s in occ],
            "places": [[iso(x.debut), iso(x.fin), x.seance.id, x.couloir, x.couloirs, x.groupe, sorted(x.voisins)] for x in m.disposer(occ)],
            "conflits": [[x.seance.id for x in g] for g in p.conflits(du, au)],
            "chevauchements": [[[d.isoformat(), s.id] for d, s in p.chevauchements(x)] for x in p.sessions],
            "a_faire": [h.id for h in p.pending_homework()]}


def fichiers(d):
    return sorted([f.name.split(".abime")[0] + (".abime" if ".abime" in f.name else ""), f.read_text()] for f in Path(d).iterdir()
                  if f.suffix != ".lock")


def agir(p, actions):
    """Actions désignées par leur rang : les mêmes en Python et en Rust."""
    for a in actions:
        n, t = a["n"], a["texte"]
        sid = p.sessions[n % len(p.sessions)].id if p.sessions else "absent"
        hid = p.homework[n % len(p.homework)].id if p.homework else "absent"
        q = a["quoi"]
        if q == "ajouter":
            p.add_session(kind="CM", **a["seance"])
        elif q == "changer" and p.get(sid):
            p.get(sid).title, p.get(sid).room = t, "Z9"
        elif q == "supprimer":
            p.delete_session(sid)
        elif q == "sauter":
            p.delete_session(sid, a["jour"])
        elif q == "devoir":
            p.add_homework(t, "CM", a["jour"])
        elif q == "corriger":
            p.update_homework(hid, t, "TD", a["jour"] if n % 3 else "")
        elif q == "cocher":
            p.set_done(hid, bool(n % 2))
        elif q == "oter" and p.homework:
            p.homework.remove(p.get_homework(hid))
        elif q == "rappel":
            p.reminder_minutes = n % 60
        elif q == "importer":
            src = p.sources[n % len(p.sources)] if p.sources else p.new_source("Neuve")
            p.import_events(src, a["evenements"])


# ---------------------------------------------------------------- calendriers

ZONES = ["Europe/Paris", "America/New_York", "UTC", "Australia/Lord_Howe", "Inconnu/Ici", "Europe/Dublin", "../etc/passwd", "Asia/Kolkata",
         "Africa/Casablanca", "America/Santiago", "", "Etc/GMT+5", "Pacific/Apia", "/etc/localtime"]


def date_ics(r, d):
    p, x = "", r.random()
    if x < .35:
        v = f"{d:%Y%m%dT%H%M%S}Z"
    elif x < .75:
        z = r.choice(ZONES)
        p, v = f";TZID={z}" if r.random() < .8 else f';TZID="{z}"', f"{d:%Y%m%dT%H%M%S}"
    elif x < .85:
        v = f"{d:%Y%m%dT%H%M%S}"
    elif x < .9:
        p, v = ";VALUE=DATE", f"{d:%Y%m%d}"
    elif x < .97:
        v = f"{d:%Y%m%dT%H%M%S}000"
    else:
        v = r.choice(("", "20261207", "20261207T0815", "20260230T080000", "2026127T080000Z", "20261207T080060", "99991231T235959Z", "00010101T000000Z",
                      "20261207t080000", "2026 1 7T080000", "19800101T 80000", "demain", "20261207T080000z", "99991231T233000"))
    return p, v


def calendrier(r):
    """Un calendrier plausible, parfois faux ou hostile."""
    faux = r.random() < .25
    lignes = ["BEGIN:VCALENDAR", "VERSION:2.0"]
    for i in range(r.randint(0, 9)):
        annee = r.choice((2026, 2026, 2026, 2027, 2040, 1975, 1900)) if r.random() < .3 else 2026
        d = datetime(annee, 1, 1) + timedelta(minutes=r.randint(0, 525_000), seconds=r.choice((0, 0, 30)))
        if r.random() < .3:                         # autour des changements d'heure
            d = r.choice((datetime(2026, 3, 29), datetime(2026, 10, 25), datetime(2026, 11, 1), datetime(2026, 3, 8), datetime(2045, 3, 26))) + timedelta(
                minutes=r.randint(0, 300))
        def quand(x):
            p, v = date_ics(r, x)
            while not faux and (x := x) and v not in (f"{x:%Y%m%dT%H%M%S}Z", f"{x:%Y%m%dT%H%M%S}", f"{x:%Y%m%d}", f"{x:%Y%m%dT%H%M%S}000"):
                p, v = date_ics(r, x)
            return f"{p}:{v}"
        lignes.append("BEGIN:VEVENT")
        if r.random() < .95:
            lignes.append("DTSTART" + quand(d))
        if r.random() < .9:
            lignes.append(r.choice(("DTEND", "dtend")) + quand(d + timedelta(minutes=r.choice((60, 90, 120, 0)))))
        if r.random() < .9:
            lignes.append(r.choice(("SUMMARY", "SUMMARY;LANGUAGE=fr", "Summary")) + ":" + r.choice(NOMS).replace("\n", "\\n") + r.choice(("", "\\, \\;x\\\\n", " : 2", "x" * 700)))
        if r.random() < .7:
            lignes.append("LOCATION:" + r.choice(SALLES))
        if r.random() < .8:
            lignes.append(f"UID:u{r.randint(0, 5)}")
        if r.random() < .7:
            lignes.append("DESCRIPTION:" + "\\n".join(r.sample(["Groupe 3", "DUPONT Marie", "enseignant : Jean  Petit", "Prof: ", "LE GOFF Anne Claire", "Professeur:X",
                                                               "DUPONT Marie Claire Anne", "D'ALEMBERT Jean-Luc", "Étienne Dupont", "ÉTÉ Émile", "INTERVENANT\u00a0:\tZoé", "A B", "ÀB Cd", "CM groupe", "TP"], r.randint(0, 5))))
        if r.random() < .5:
            u = d + timedelta(days=r.choice((0, 30, 90, 5000)))
            regle = ["FREQ=" + r.choice(("WEEKLY", "WEEKLY", "WEEKLY", "DAILY", "MONTHLY", "weekly"))]
            x = r.random()
            if x < .4:
                regle.append(r.choice((f"UNTIL={u:%Y%m%dT%H%M%S}Z", f"UNTIL={u:%Y%m%d}", f"UNTIL={u:%Y%m%dT%H%M%S}")))
            elif x < .7:
                regle.append("COUNT=" + r.choice(("0", "1", "5", "12", "400", " 7 ", "+3", "1_0")))
            if faux and r.random() < .4:
                regle.append(r.choice(("COUNT=-4", "COUNT=x", "COUNT=99999999999999999999999", "INTERVAL=99999999999999", "INTERVAL=", "UNTIL=x", "COUNT=1__0")))
            if r.random() < .4:
                regle.append("INTERVAL=" + r.choice(("1", "2", "3", "01", "0", "-2")))
            if r.random() < .4:
                regle.append("BYDAY=" + r.choice(("MO", "TU,TH", "FR,MO,MO", "1MO", "XX", "", "SU,", "MO,TU,WE,TH,FR,SA,SU")))
            r.shuffle(regle)
            lignes.append("RRULE:" + ";".join(regle))
            for _ in range(r.randint(0, 2)):
                lignes.append("EXDATE" + quand(d + timedelta(days=7 * r.randint(0, 5))))
        if r.random() < .15:
            lignes.append("RECURRENCE-ID" + quand(d + timedelta(days=7 * r.randint(0, 5))))
        if r.random() < .15:
            lignes.append("STATUS:" + r.choice(("CANCELLED", "cancelled", "CONFIRMED", "TENTATIVE")))
        if r.random() < .1:
            lignes.append(r.choice(("DTSTAMP:n'importe", "SANS DEUX POINTS", ":", ";;;:x", "X;=:y", "BEGIN:VEVENT", " suite", "\tsuite", "END:VEVENT", "UID:")))
        if r.random() < .97:
            lignes.append("END:VEVENT")
    lignes.append("END:VCALENDAR")
    out = []
    for x in lignes:                                # lignes repliées, n'importe où
        while len(x) > 20 and r.random() < .5:
            k = r.randint(1, len(x))
            out.append(x[:k])
            x = r.choice((" ", "\t")) + x[k:]
        out.append(x)
    return r.choice(("\r\n", "\n", "\r")).join(out)


def lire_ics(texte):
    try:
        l = ics.parse(texte)
    except Exception:
        return None
    return [[e["title"], e["kind"], e["start"], e["end"], e["room"], e["teacher"], e["notes"], e["uid"], e.get("weekly_until", ""), e["exdates"]] for e in l]


# ---------------------------------------------------------------- demandes

def ouvrir(d):
    p = m.Planner(Path(d, "planner.json"))
    # Défaut de l'ancienne version, corrigé dans la nouvelle : « supprimer ce jour » changeait aussi l'état de départ de la fusion, et
    # se perdait si quelqu'un d'autre venait d'écrire.
    p._base = copy.deepcopy(p._base)
    return p


def importer(d, graine):
    """Trois imports de suite de la même source."""
    r, p, out = random.Random(graine), ouvrir(d), []
    src, ev = p.new_source("Suivi"), []
    for _ in range(3):
        ev = evenements(r, ev)
        c = changements.poser(p, src, [dict(e) for e in ev])
        out.append({"evenements": ev, "changements": None if c is None else changements.messages(c)})
    p.save()
    return out


def repondre(q):
    os.environ["SMOKY_PLANNER_NOW"], os.environ["TZ"] = q.get("now", "2026-12-08T10:40"), q.get("tz", "Europe/Paris")
    os.environ["SMOKY_PLANNER_DIR"] = q.get("dossier", "/nulle/part")
    m.now()
    SUITE[0] = q.get("suite", 1)
    d = q.get("dossier")
    match q["quoi"]:
        case "creer":
            return creer(d, q["graine"])
        case "calculs":
            return calculs(ouvrir(d), q["du"], q["au"])
        case "agir":
            p = ouvrir(d)
            agir(p, q["actions"])
            p.save()
        case "croisees":
            a, b = ouvrir(d), ouvrir(d)
            agir(a, q["a"])
            a.save()
            agir(b, q["b"])
            b.save()
            agir(a, q["c"])
            a.save()
        case "importer":
            return importer(d, q["graine"])
        case "ics":
            t = calendrier(random.Random(q["graine"]))
            return {"texte": t, "lu": lire_ics(t)}
        case "lire":
            return lire_ics(q["texte"])
        case "genre":
            return [m.guess_kind(t) for t in q["titres"]]
    return fichiers(d)


for ligne in sys.stdin:
    print(json.dumps(repondre(json.loads(ligne))), flush=True)
