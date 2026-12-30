"""L'ancien Campus (tests/campus/anciens) et le faux serveur Moodle (tests/campus/fake_moodle.py), pilotés ligne par ligne par les
tests en Rust : une demande JSON, une réponse JSON."""
import contextlib
import io
import json
import os
import random
import sys
import time
from pathlib import Path

RACINE = Path(sys.argv[1])
sys.path[:0] = [str(RACINE / "tests/campus/anciens"), str(RACINE / "tests/planner/ancien"), str(RACINE / "tests/campus")]
os.environ.update(SMOKY_PLANNER_LIB=str(RACINE / "tests/planner/ancien"))
import fake_moodle  # noqa: E402
from smoky_campus import echeances, horsligne, moodle, store, versplanner  # noqa: E402

JOUR = 86400
SITE = "https://moodle.exemple.fr"
srv, URL = fake_moodle.start()
etat = {}


def retouche(reponses, base):
    time.sleep(etat.get("attente", 0))
    for cle, v in etat.items():
        if cle == "attente":
            continue
        reponses[cle] = json.loads(json.dumps(v).replace("{base}", base))


srv.retouche = retouche

# ---------------------------------------------------------------- hasard

NOMS = ["TD 1", "td 1", "Devoir maison n°2", "", "  Quiz\n1 ", "<b>gras</b> & co", "é\u202f€ 🎓", "straße", "STRASSE", "x" * 400, "\x01\x7f", "a\u202ecod"]
FICHIERS = ["sujet.pdf", "sujet.pdf", "SUJET.pdf", "../../x", ".bashrc", "td 1.tar.gz", "a" * 119 + " suite et fin.pdf", "x." + "e" * 140, "", "café: \"été\"?.odt",
            "sans-extension", "cours\u202efdp.exe", "...", "a\tb.pdf", "sujet (2).pdf"]
COURS = ["Automatique L1", "Maths : analyse / algèbre", "..", "Cours"]


def nombre(r):
    return r.choice((0, None, "12", "x", 5, 5.5, True, [], 10 ** 18, -3))


def date(r, now):
    return r.choice((0, None, now + r.randint(-95, 95) * JOUR + r.randint(-9999, 9999), now + r.randint(-20, 20) * JOUR, now * 1000, 10 ** 30, -5, str(now + JOUR), "x"))


def element(r, i, now):
    return {"id": i, "name": r.choice(NOMS), "course": r.choice(COURS + [""]), "due": date(r, now), "cmid": r.choice((None, 0, 12, "13"))}


def donnees(r, ids, now):
    e = {str(i): {"etat": r.choice(("rendu", "brouillon", "a_rendre", "sans_depot", "nouveau", None)), "note": r.choice(("", "15,50 / 20,00")),
                  "prolongation": date(r, now), "modifiable": r.choice((True, False)), "quand": r.choice((0, now - r.randint(0, 60) * JOUR))}
         for i in ids if r.random() < .8}
    autres = [{"id": r.choice((900 + k, None, "7")), "nom": r.choice(NOMS), "module": r.choice(("quiz", "lesson", "scorm", "inconnu", "")), "cours": r.choice(COURS),
               "date": date(r, now), "url": "https://moodle.exemple.fr/x"} for k in range(r.randint(0, 5))] + r.choice(([], ["abîmé"]))
    return r.choice(({}, {"etats": "abîmé", "autres": {"x": 1}}) + ({"etats": e, "autres": autres},) * 8)


def depot(r):
    """Réponse de mod_assign_get_submission_status, parfois abîmée"""
    essai = lambda: r.choice((None, [], {"status": r.choice(("submitted", "draft", "new", "reopened", "x", None, 3)), "timemodified": r.choice((5, 0, None, "7", "x"))}))
    la = {k: v() for k, v in (("submission", essai), ("teamsubmission", essai), ("submissionsenabled", lambda: r.choice((True, False, None))),
          ("canedit", lambda: r.choice((True, False, None))), ("graded", lambda: r.choice((True, False))), ("gradingstatus", lambda: r.choice(("graded", "notgraded", None))),
          ("extensionduedate", lambda: r.choice((None, 0, 1234, "x", 10 ** 30)))) if r.random() < .7}
    note = r.choice(("<b>15,50</b>&nbsp;/&nbsp;20,00", "-", "", None, 12, "<script>x</script>A+"))
    return r.choice(({}, {"lastattempt": None}, *({"lastattempt": la, "feedback": r.choice(({"gradefordisplay": note}, {}, None, []))},) * 6))


def evenement(r):
    return {"id": r.choice((1, None, "3")), "name": r.choice(NOMS), "activityname": r.choice((None, "", *NOMS)), "modulename": r.choice(("quiz", "assign", None)),
            "timesort": r.choice((0, 5, None, 10 ** 30, "9")), "course": r.choice((None, [], {"id": 7, "fullname": r.choice(NOMS)}, {"id": "7"})),
            "action": r.choice((None, {}, {"url": "https://m.example/x"}, {"url": 3})), "url": r.choice(("https://m.example/y", None, 5))}


def activite(x):
    a = echeances.activite(x)
    return dict(a, url=str(a["url"]))                                    # un nombre à la place d'une adresse : du texte, puis refusé (autre site)


def lu(f, x):
    try:
        return f(x)
    except Exception:                                                    # une réponse abîmée arrêtait l'ancienne relecture
        return "panne"


def url(r):
    chemin = r.choice(("/pluginfile.php/14/mod_folder/content/3/td1.pdf", "/webservice/pluginfile.php/14/mod_resource/content/12/a%20b%2Fc.pdf",
                       "/tokenpluginfile.php/abc/14/mod_book/chapter/3/x.png", "/pluginfile.php", "/x/pluginfile.php", "/pluginfile.php/", "/a/mod_x/content/1/mod_y/content/2/z",
                       "/pluginfile.php/1/mod_a/content/1/mod_b/content/22/f", "/pluginfile.php/1/mod_/content/1/f", "/pluginfile.php/%C3%A9%ff%2", "/mod/x/view.php", "",
                       "/tokenpluginfile.php//14/x", "/pluginfile.phpx/14", "/pluginfile.php/14/mod_Folder/content/3/x"))
    q = "&".join(r.choice(("token=abc", "forcedownload=1", "file=%2F14%2Fmod_folder%2Fcontent%2F2%2Fa+b.pdf", "id=3", "a=", "b", "é=ü&c=%20+", "file=", "x=1;y=2", "rev=%7E~"))
                 for _ in range(r.randint(0, 4)))
    return r.choice(("https://m.example", "https://u:p@m.example:8443", "//m.example", "HTTP://M.example", "", "file:")) + chemin + r.choice(("", "?")) + q + r.choice(("", "", "#ancre?x=1"))


# ---------------------------------------------------------------- demandes

def fichiers(d):
    return sorted([p.name, p.read_text(errors="replace")] for p in Path(d).glob("*") if p.is_file() and p.suffix != ".lock")


def liste(q):
    r = random.Random(q["graine"])
    now = r.choice((1766000000, 1774742400 + r.randint(0, JOUR), 1792800000, 1767222000 + r.randint(-3700, 3700)))         # changements d'heure, réveillon
    devoirs = [element(r, i, now) for i in range(r.randint(0, 9))]
    d, prevus, site = donnees(r, range(9), now), r.sample(NOMS, 3), r.choice((SITE, SITE, ""))
    out = [{k: v for k, v in x.items()} for x in echeances.liste(devoirs, d, site, set(prevus), now)]
    return {"now": now, "devoirs": devoirs, "donnees": d, "prevus": prevus, "site": site, "liste": out, "a_faire": echeances.a_faire(out)}


def planner(q):
    """Une vie : la Moodle change, Smoky corrige à la main, parfois « → Planner ». Rend la suite des entrées et des fichiers."""
    r, now, out = random.Random(q["graine"]), 1766000000, []
    model = versplanner._modele()
    devoirs, etats = [], {}
    for tour in range(8):
        now += r.randint(0, 3) * JOUR
        if r.random() < .3:
            devoirs = []
        while len(devoirs) < 4 and r.random() < .8:
            devoirs.append(element(r, r.randint(1, 6), now))
        for a in devoirs:
            if r.random() < .3:
                a.update(due=date(r, now), name=r.choice(NOMS))
        etats = donnees(r, range(7), now)
        gestes = []
        if tour and r.random() < .6:
            p = model.Planner()
            for h in list(p.homework):
                g = r.choice(("", "", "fait", "titre", "date", "supprime"))
                gestes.append([h.id, g])
                if g == "fait":
                    h.done = not h.done
                elif g == "titre":
                    h.title = "à la main"
                elif g == "date":
                    h.due = "2025-12-19"
                elif g == "supprime":
                    p.homework.remove(h)
            if gestes:
                p.save()
        l = echeances.liste(devoirs, etats, SITE, set(), now)
        site = SITE if r.random() < .95 else "https://autre.exemple.fr"
        versplanner.reporter(site, l, now)
        ajout = next((x["id"] for x in l if x["genre"] == "devoir" and r.random() < .2), None)
        if ajout is not None:
            versplanner.ajouter(site, next(x for x in l if x["genre"] == "devoir" and x["id"] == ajout))
        out.append({"now": now, "devoirs": json.loads(json.dumps(devoirs)), "donnees": etats, "gestes": gestes, "site": site, "ajout": ajout,
                    "campus": fichiers(q["donnees"]), "planner": fichiers(q["planner"])})
    return out


def places(q):
    """Une vie de dossier de cours : fichiers ajoutés, remplacés, annotés, reçus. Rend chaque étape."""
    r, out = random.Random(q["graine"]), []
    rep = Path(q["fichiers"])
    pool = [{"type": r.choice(("file",) * 9 + ("url",)), "filename": r.choice(FICHIERS), "filesize": r.choice((0, 5, 7, None, "5")), "timemodified": r.choice((0, 1, 2)),
             "fileurl": url(r) if r.random() < .3 else f"https://m.example/pluginfile.php/{i}/mod_resource/content/{r.randint(0, 2)}/f"} for i in range(8)]
    e = horsligne.Emplacements()
    for _ in range(6):
        cours, contenus = r.choice(COURS), r.sample(pool, r.randint(0, 8))
        for f in contenus:
            if r.random() < .2:
                f.update(filesize=r.choice((5, 7, 9)), timemodified=r.randint(1, 5))
        d = rep / store.safe_name(cours)
        depot = [[r.choice(FICHIERS[:2] + ["sujet (2).pdf"]), "x" * r.choice((5, 7))]] if r.random() < .3 else []
        for n, c in depot:
            d.mkdir(parents=True, exist_ok=True)
            (d / n).write_text(c)
        if r.random() < .3:
            e = horsligne.Emplacements()                        # appli relancée
        l = e.fichiers(cours, contenus)
        etats = [e.etat(f) for f in l]
        recus = []
        for f in l:
            if r.random() < .4:
                c = r.choice("abc") * r.choice((5, 7))
                f["dest"].parent.mkdir(parents=True, exist_ok=True)
                (f["dest"].parent / "recu").write_text(c)
                recus.append([f["id"], c, e.ranger(f, f["dest"].parent / "recu")])
        annotes = [str(f["dest"].relative_to(rep)) for f in l if f["dest"].exists() and r.random() < .2]
        for a in annotes:
            with open(rep / a, "a") as h:
                h.write("annoté")
        e.enregistrer()
        t = json.loads((Path(q["donnees"]) / "telechargements.json").read_text()) if (Path(q["donnees"]) / "telechargements.json").exists() else None
        out.append({"cours": cours, "contenus": json.loads(json.dumps(contenus)), "depot": depot, "etats": etats, "recus": recus, "annotes": annotes, "places": t,
                    "fichiers": [[f["id"], str(f["dest"].relative_to(rep)), f["size"], f["modifie"]] for f in l],
                    "disque": sorted([str(p.relative_to(rep)), p.read_text()] for p in rep.rglob("*") if p.is_file())})
    return out


def synchroniser(q):
    m, c = moodle.Moodle(URL, fake_moodle.TOKEN), store.Cache()
    store.sync(m, c)
    e = echeances.Echeances()
    r = echeances.synchroniser(m, c, e)
    versplanner.reporter(m.site, echeances.liste(c.data["assignments"], e.pour(m.site), m.site, set()))
    return r


def normaliser(t):
    try:
        return moodle.normalize_site(t)
    except moodle.MoodleError as e:
        return {"erreur": str(e)}


def repondre(q):
    os.environ.update(SMOKY_CAMPUS_DIR=q.get("donnees", "/nulle/part"), SMOKY_CAMPUS_FILES=q.get("fichiers", "/nulle/part"), SMOKY_PLANNER_DIR=q.get("planner", "/nulle/part"),
                      TZ="Europe/Paris")
    time.tzset()
    match q["quoi"]:
        case "url":
            return URL
        case "poser":
            for k, v in q["valeurs"].items():
                if k == "etat":
                    etat.clear()
                    etat.update(v)
                elif k == "jeton":
                    fake_moodle.TOKEN = v
                elif k == "corps":
                    srv.corps = {a: b.encode() for a, b in v.items()}
                elif k == "lenteur":
                    srv.lenteur = v
                elif isinstance(getattr(srv, k), list):
                    getattr(srv, k)[:] = v
                else:
                    setattr(srv, k, set(v) if isinstance(getattr(srv, k), set) else v)
            return None
        case "lire":
            v = getattr(srv, q["nom"])
            return list(v) if isinstance(v, (set, tuple)) else v
        case "pdf":
            return fake_moodle.PDF.decode()
        case "adresses":
            r = random.Random(q["graine"])
            l = [url(r) for _ in range(200)]
            return [[u, horsligne.identite(u)] for u in l]
        case "textes":
            r = random.Random(q["graine"])
            l = ["".join(r.choice(("a", "<", ">", "/", " ", ".", "&amp;", "&nbsp;", "é", "\n", ":", "\u202e", "<b>", "%", "+", "-", "\x00", "&#39;", "😀", "\u2003", "&amp;lt;")) for _ in range(r.randint(0, 40)))
                 for _ in range(100)]
            return [[t, store.safe_name(t), echeances._texte(t), moodle.urllib.parse.quote_plus(t)] for t in l]
        case "reponses":
            r = random.Random(q["graine"])
            return [[[x, lu(echeances.etat_du_depot, x)] for x in (depot(r) for _ in range(100))], [[x, lu(activite, x)] for x in (evenement(r) for _ in range(50))]]
        case "sites":
            return [normaliser(t) for t in q["textes"]]
        case "liste":
            return liste(q)
        case "planner":
            return planner(q)
        case "places":
            return places(q)
        case "synchroniser":
            return synchroniser(q)
        case "relire":
            c, e = store.Cache(), echeances.Echeances()
            return {"cache": c.data, "echeances": e.data, "places": horsligne.Emplacements()._d}
    raise ValueError(q["quoi"])


for ligne in sys.stdin:
    with contextlib.redirect_stdout(io.StringIO()):
        rep = repondre(json.loads(ligne))
    print(json.dumps(rep), flush=True)
