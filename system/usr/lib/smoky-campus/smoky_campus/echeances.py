"""SMOKY CAMPUS — échéances : ce qui reste à rendre, regroupé par date, avec l'état de chaque devoir.

Avant (v1.11), la colonne « À rendre » listait tous les devoirs du cache, rendus ou non : un devoir déjà
déposé passait en rouge « en retard » le lendemain de la date limite, et un brouillon jamais envoyé
(piège classique de Moodle : « Envoyer le devoir » oublié) ressemblait à un devoir rendu.

Sources (service web de l'appli mobile, celui de la connexion) :
- mod_assign_get_submission_status (un appel par devoir encore visible) : état du dépôt (nouveau, brouillon,
  envoyé, rouvert), dépôt en ligne activé ou non, prolongation personnelle, note et retour du correcteur ;
- core_calendar_get_action_events_by_timesort (un appel) : les autres activités datées à faire (tests,
  leçons, ateliers…). Moodle retire de cette liste ce qui est déjà fait.

Copie hors ligne : ~/.local/share/smoky-campus/echeances.json, fichier SÉPARÉ de cache.json. Une version plus
ancienne de Campus ne l'ouvre jamais : un retour arrière ostree ne la fait pas planter et ne l'efface pas.
Écriture atomique (fichier .tmp, fsync, renommage) et copie de la version précédente en .bak, relue si le
fichier principal est abîmé. Les clés inconnues (écrites par une version plus récente) sont gardées.
Jamais de jeton dans ce fichier : seulement des états, des dates, des noms et des adresses de la Moodle.
"""

from __future__ import annotations

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from . import store
from .moodle import AuthError, MoodleError

VERSION = 1
FICHIER = "echeances.json"
JOUR = 86400
GARDE_RETARD = 7 * JOUR          # un devoir en retard non rendu reste visible 7 jours…
GARDE_MODIFIABLE = 60 * JOUR     # … ou tant que Moodle accepte encore un dépôt (au plus 60 jours)
GARDE_RENDU = 7 * JOUR           # un devoir rendu reste dans « Rendus » 7 jours après sa date limite
MAX_DEVOIRS = 80                 # au plus 80 appels d'état par mise à jour
FILS = 4                         # appels en parallèle (comme l'appli mobile, sans charger la Moodle)

# Ordre d'affichage des groupes de la colonne
GROUPES = ("En retard", "Aujourd'hui", "Demain", "Dans les 7 jours", "Plus tard", "Sans date limite", "Rendus")
JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
ACTIVITES = {"quiz": "Test", "lesson": "Leçon", "workshop": "Atelier", "feedback": "Sondage", "choice": "Choix",
             "scorm": "SCORM", "forum": "Forum", "h5pactivity": "Activité", "data": "Base de données",
             "glossary": "Glossaire", "survey": "Enquête", "chat": "Chat", "lti": "Outil externe"}


# ---------------------------------------------------------------- fichier hors ligne

class Echeances:
    """États des devoirs et autres activités datées, gardés à part de cache.json."""

    def __init__(self, path: Path | None = None):
        self.path = path or store.data_dir() / FICHIER
        self.data = self._lire()

    @property
    def bak(self) -> Path:
        return self.path.with_name(self.path.name + ".bak")

    @staticmethod
    def _valide(d) -> bool:
        return (isinstance(d, dict) and isinstance(d.get("etats", {}), dict)
                and isinstance(d.get("autres", []), list))

    def _lire(self) -> dict:
        for f in (self.path, self.bak):
            try:
                d = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if self._valide(d):
                return d
        return {}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data["version"] = max(VERSION, int(self.data.get("version") or 0))
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        if self.path.exists():
            # la version précédente devient le .bak (copie atomique elle aussi), seulement si elle est lisible
            try:
                ancien = json.loads(self.path.read_text())
            except (OSError, ValueError):
                ancien = None
            if self._valide(ancien):
                tb = self.bak.with_name(self.bak.name + ".tmp")
                fd = os.open(tb, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(ancien, f, ensure_ascii=False)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tb, self.bak)
        os.replace(tmp, self.path)

    def clear(self):
        self.data = {}
        for f in (self.path, self.bak, self.path.with_name(self.path.name + ".tmp")):
            f.unlink(missing_ok=True)

    def pour(self, site: str) -> dict:
        """Les données seulement si elles viennent de cette Moodle (autre compte : rien)."""
        return self.data if self.data.get("site") == site else {}


# ---------------------------------------------------------------- lecture des réponses Moodle

def _texte(html) -> str:
    """« <b>15,00</b>&nbsp;/&nbsp;20,00 » → « 15,00 / 20,00 » (notes et barèmes de la Moodle)."""
    t = re.sub(r"<[^>]+>", "", str(html or ""))
    for a, b in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&#39;", "'"), ("&quot;", '"')):
        t = t.replace(a, b)
    return re.sub(r"\s+", " ", t).strip()


def etat_du_depot(res: dict) -> dict:
    """Réponse de mod_assign_get_submission_status → {etat, note, prolongation, modifiable, quand}.
    etat : « rendu », « brouillon » (déposé mais pas envoyé), « a_rendre », « sans_depot » (rendu hors Moodle)."""
    la = res.get("lastattempt") or {}
    equipe = la.get("teamsubmission") or {}
    depot = equipe if equipe.get("status") else (la.get("submission") or {})
    statut = depot.get("status") or "new"
    if statut == "submitted":
        etat = "rendu"
    elif statut == "draft":
        etat = "brouillon"
    elif la.get("submissionsenabled") is False:
        etat = "sans_depot"
    else:
        etat = "a_rendre"                   # nouveau, rouvert par l'enseignant, ou rien encore
    note = ""
    fb = res.get("feedback") or {}
    if fb.get("gradefordisplay") and (la.get("graded") or la.get("gradingstatus") == "graded" or fb.get("grade")):
        note = _texte(fb.get("gradefordisplay"))
    return {"etat": etat, "note": note, "prolongation": int(la.get("extensionduedate") or 0),
            "modifiable": bool(la.get("canedit", etat != "rendu")), "quand": int(depot.get("timemodified") or 0)}


def activite(e: dict) -> dict:
    """Évènement du calendrier (core_calendar_get_action_events_by_timesort) → activité datée à faire."""
    action = e.get("action") or {}
    cours = e.get("course") or {}
    return {"id": e.get("id"), "nom": e.get("activityname") or e.get("name") or "", "module": e.get("modulename") or "",
            "cours": cours.get("fullname", ""), "coursid": cours.get("id"),
            "date": int(e.get("timesort") or e.get("timestart") or 0), "url": action.get("url") or e.get("url") or ""}


# ---------------------------------------------------------------- mise à jour

def _a_suivre(a: dict, etat: dict, now: float) -> bool:
    """Devoir dont l'état peut encore changer ce qui est affiché (évite des centaines d'appels)."""
    due = max(int(a.get("due") or 0), int(etat.get("prolongation") or 0))
    if not due:
        return etat.get("etat") != "rendu" or now - (etat.get("quand") or 0) < 30 * JOUR
    return due >= now - GARDE_MODIFIABLE


def synchroniser(m, cache, ech: Echeances, now: float | None = None) -> dict:
    """Met à jour les états des devoirs du cache et les autres activités datées.
    Ne lève rien : un appel en échec garde l'état précédent de ce devoir (copie hors ligne).
    Le jeton vient d'être accepté par store.sync : un refus ici (« accessexception ») veut dire que la Moodle
    n'ouvre pas cette fonction, pas que la connexion a expiré — on le compte comme une erreur, sans déconnecter.
    Renvoie {"ok": n, "erreurs": n, "calendrier": bool}."""
    now = time.time() if now is None else now
    if ech.data.get("site") != m.site:
        ech.data = {k: v for k, v in ech.data.items() if k not in ("etats", "autres", "fetched")}
    anciens = ech.data.get("etats", {})
    devoirs = [a for a in cache.data.get("assignments", []) if _a_suivre(a, anciens.get(str(a["id"]), {}), now)]
    devoirs = sorted(devoirs, key=lambda a: abs((a.get("due") or now) - now))[:MAX_DEVOIRS]

    def un(a):
        try:
            return a["id"], etat_du_depot(m.call("mod_assign_get_submission_status", assignid=a["id"]))
        except (AuthError, MoodleError, KeyError, TypeError, ValueError, AttributeError):
            return a["id"], None

    with ThreadPoolExecutor(max_workers=FILS) as pool:
        resultats = list(pool.map(un, devoirs))
    connus = {str(a["id"]) for a in cache.data.get("assignments", [])}
    etats = {k: v for k, v in anciens.items() if k in connus}      # devoirs disparus du cache : oubliés
    ok = 0
    for aid, etat in resultats:
        if etat is not None:
            etats[str(aid)] = etat
            ok += 1
    calendrier = True
    try:
        res = m.call("core_calendar_get_action_events_by_timesort",
                     timesortfrom=int(now - GARDE_RETARD), limitnum=50, limittononsuspendedevents=True)
        autres = [activite(e) for e in (res or {}).get("events", []) if e.get("modulename") != "assign"]
        for x in autres:                    # « Ouvrir » ne mène qu'à la Moodle elle-même (pas file://, pas ailleurs)
            if x["url"] and not m.meme_site(x["url"]):
                x["url"] = ""
    except (AuthError, MoodleError, AttributeError, TypeError, ValueError):
        calendrier = False
        autres = ech.data.get("autres", [])
    ech.data.update({"site": m.site, "fetched": int(now), "etats": etats, "autres": autres})
    ech.save()
    return {"ok": ok, "erreurs": len(devoirs) - ok, "calendrier": calendrier}


# ---------------------------------------------------------------- liste affichée

def _jour(ts: float) -> datetime:
    return datetime.fromtimestamp(ts)


def libelle_date(ts: float, now: float) -> str:
    if not ts:
        return "sans date limite"
    d, n = _jour(ts), _jour(now)
    jours = (d.date() - n.date()).days
    if jours == 0:
        return f"aujourd'hui à {d:%H:%M}"
    if jours == 1:
        return f"demain à {d:%H:%M}"
    if jours == -1:
        return f"hier à {d:%H:%M}"
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]} à {d:%H:%M}"


def groupe_date(ts: float, now: float) -> str:
    if not ts:
        return "Sans date limite"
    if ts < now:
        return "En retard"
    jours = (_jour(ts).date() - _jour(now).date()).days
    if jours == 0:
        return "Aujourd'hui"
    if jours == 1:
        return "Demain"
    if _jour(ts) < _jour(now) + timedelta(days=7):
        return "Dans les 7 jours"
    return "Plus tard"


TEXTE_ETAT = {"rendu": "Rendu", "brouillon": "Brouillon non envoyé", "a_rendre": "À rendre",
              "sans_depot": "Dépôt hors Moodle", "inconnu": "État inconnu"}


def liste(assignments: list, donnees: dict, site: str, planifies: set, now: float | None = None) -> list:
    """Devoirs (avec leur état) et activités datées, triés par groupe puis par date.
    Chaque élément : id, genre (« devoir » ou « activite »), name, course, due, groupe, etat, etatTexte, note,
    late, soon, planned, url. Sans état connu (jamais synchronisé, ancienne copie) : « État inconnu »."""
    now = time.time() if now is None else now
    etats = donnees.get("etats", {}) if isinstance(donnees.get("etats"), dict) else {}
    out = []
    for a in assignments:
        e = etats.get(str(a.get("id")), {}) if isinstance(etats.get(str(a.get("id"))), dict) else {}
        etat = e.get("etat") if e.get("etat") in TEXTE_ETAT else "inconnu"
        due = max(int(a.get("due") or 0), int(e.get("prolongation") or 0))
        if etat == "rendu":
            if due and due < now - GARDE_RENDU:
                continue
            if not due and now - (e.get("quand") or now) > 30 * JOUR:
                continue
            groupe = "Rendus"
        else:
            if due and due < now:
                if etat == "sans_depot":
                    continue                    # rendu sur papier : plus rien à faire dans Moodle
                garde = GARDE_MODIFIABLE if (etat in ("a_rendre", "brouillon") and e.get("modifiable")) else GARDE_RETARD
                if due < now - garde:
                    continue
            groupe = groupe_date(due, now)
        cmid = a.get("cmid")
        texte = "En retard" if (etat == "a_rendre" and groupe == "En retard") else TEXTE_ETAT[etat]
        out.append({"id": a.get("id"), "genre": "devoir", "name": a.get("name", ""), "course": a.get("course", ""),
                    "due": libelle_date(due, now) + (" (prolongé)" if e.get("prolongation", 0) > (a.get("due") or 0) else ""),
                    "ts": due, "groupe": groupe, "etat": etat, "etatTexte": texte, "note": e.get("note", ""),
                    "late": groupe == "En retard", "soon": groupe in ("Aujourd'hui", "Demain"),
                    "planned": a.get("name", "") in planifies,
                    "url": f"{site}/mod/assign/view.php?id={cmid}" if (site and cmid) else ""})
    autres = donnees.get("autres", []) if isinstance(donnees.get("autres"), list) else []
    for ev in autres:
        if not isinstance(ev, dict):
            continue
        date = int(ev.get("date") or 0)
        if date and date < now - GARDE_RETARD:
            continue
        groupe = groupe_date(date, now)
        out.append({"id": ev.get("id"), "genre": "activite", "name": ev.get("nom", ""), "course": ev.get("cours", ""),
                    "due": libelle_date(date, now), "ts": date, "groupe": groupe, "etat": "a_faire",
                    "etatTexte": ACTIVITES.get(ev.get("module", ""), "Activité") + (" en retard" if groupe == "En retard" else " à faire"),
                    "note": "", "late": groupe == "En retard", "soon": groupe in ("Aujourd'hui", "Demain"),
                    "planned": False, "url": ev.get("url", "")})
    rang = {g: i for i, g in enumerate(GROUPES)}
    out.sort(key=lambda x: (rang[x["groupe"]], -x["ts"] if x["groupe"] == "Rendus" else (x["ts"] or 1 << 40), x["name"]))
    nb = {}
    for x in out:
        nb[x["groupe"]] = nb.get(x["groupe"], 0) + 1
    for i, x in enumerate(out):          # titre de groupe porté par son premier élément (liste QML simple)
        x["premier"] = i == 0 or out[i - 1]["groupe"] != x["groupe"]
        x["nbGroupe"] = nb[x["groupe"]]
    return out


def a_faire(elements: list) -> int:
    """Nombre de choses encore à faire (tout sauf « Rendus » et les dépôts hors Moodle)."""
    return sum(1 for x in elements if x["groupe"] != "Rendus" and x["etat"] != "sans_depot")
