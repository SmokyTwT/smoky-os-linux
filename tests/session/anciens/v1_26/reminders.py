"""SMOKY PLANNER — rappels (service utilisateur smoky-planner-rappels).

- Avant chaque cours : « Dans 15 min : TD Allemand · 10:15 · Salle B204 ». Le délai se choisit dans l'appli
  (15 min par défaut, 0 = aucun) ; il est dans planner.json, relu ici dès que le fichier change.
- Chaque soir à partir de 18 h : les devoirs à rendre le lendemain, une seule fois par jour.
- Partiels (séances de type « Examen ») : compte à rebours J-7 et J-3 (à partir de 9 h), J-1 (à partir de
  18 h, pour réviser la veille) et le matin même (à partir de 7 h).
- Emplois du temps en ligne (ADE, Google Agenda…) : réimportés toutes les 12 h ; un nouveau partiel
  apparu, une salle ou un horaire changé, une séance retirée sont signalés une fois (changements.py). Seulement si le
  réseau est là et n'est pas limité (reseau.py). Même passage pour les échéances de SMOKY CAMPUS (campus.py).
- PC éteint ou en veille toute la soirée : les devoirs du jour sont rappelés au matin (à partir de 7 h).
Les rappels déjà envoyés sont notés dans ~/.local/state/smoky-planner/rappels.json : pas de doublon,
même si le service redémarre.
"""

from __future__ import annotations

import html
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from smoky_planner import changements, model as m
from campus import Campus
from reseau import Reseau

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
# (jours avant le partiel, heure à partir de laquelle on prévient ce jour-là)
COMPTE_A_REBOURS = ((7, 9), (3, 9), (1, 18), (0, 7))
ACTUALISATION = timedelta(hours=12)


def quand(b) -> str:
    return f"{JOURS[b.weekday()]} {b.day} {MOIS[b.month - 1]} à {b:%H:%M}"


def titre_examen(j: int, title: str) -> str:
    if j == 0:
        return f"Aujourd'hui : {title}"
    if j == 1:
        return f"Demain : {title}"
    return f"Dans {j} jours : {title}"


def state_path() -> Path:
    base = os.environ.get("SMOKY_PLANNER_DIR")
    if base:
        return Path(base) / "rappels.json"
    xdg = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local/state")
    return Path(xdg) / "smoky-planner" / "rappels.json"


def notify(title, body, urgency="normal"):
    try:
        subprocess.run(["notify-send", "-a", "SMOKY PLANNER", "-i", "smoky-planner", "-u", urgency, title,
                        html.escape(body, quote=False)],        # corps balisé : titres et salles viennent de l'ICS
                       timeout=10, check=False)
    except (OSError, ValueError, subprocess.SubprocessError):     # ValueError : caractère nul dans un titre enregistré
        pass


def check(planner: m.Planner, sent: dict) -> list:
    """Envoie les rappels dus ; renvoie la liste des clés envoyées (pour les tests)."""
    n = m.now()
    done = []
    lead = timedelta(minutes=planner.reminder_minutes)
    for b, e, s in planner.occurrences(n.date(), (n + lead).date()):
        key = f"cours:{s.id}:{b.isoformat()}"
        if not (n < b <= n + lead):
            continue
        # Déjà rappelé dans le délai choisi. Un rappel envoyé avec un délai plus long (60 min) ne remplace pas
        # celui de 5 min choisi entre-temps.
        if key in sent and b - datetime.fromisoformat(sent[key]) <= lead:
            continue
        mins = max(1, round((b - n).total_seconds() / 60))
        details = " · ".join(x for x in (f"{b:%H:%M}", s.room, s.teacher) if x)
        notify(f"Dans {mins} min : {s.title}", details)
        sent[key] = n.isoformat()
        done.append(key)
    # Partiels : compte à rebours
    for b, e, s in planner.occurrences(n.date(), n.date() + timedelta(days=7)):
        if s.kind != "Examen" or b <= n:
            continue
        j = (b.date() - n.date()).days
        for jours, heure in COMPTE_A_REBOURS:
            key = f"examen:{s.id}:{b.date().isoformat()}:J-{jours}"
            if j != jours or n.hour < heure or key in sent:
                continue
            details = " · ".join(x for x in (quand(b), s.room) if x)
            notify(titre_examen(j, s.title), details, "critical" if j <= 1 else "normal")
            sent[key] = n.isoformat()
            done.append(key)
    # Devoirs : la veille au soir ; le jour même si ce rappel n'est pas parti (PC en veille ou éteint), même clé
    for jour, heure, mot in ((n.date(), 7, "aujourd'hui"), (n.date() + timedelta(days=1), 18, "demain")):
        key = f"devoirs:{jour.isoformat()}"
        if n.hour < heure or key in sent:
            continue
        due = [h for h in planner.pending_homework() if h.due_dt and h.due_dt.date() == jour and h.due_dt > n]
        if due:
            body = "\n".join(f"• {h.title}" + (f" ({h.course})" if h.course else "") for h in due[:6])
            notify(f"Pour {mot} : {len(due)} devoir{'s' if len(due) > 1 else ''}", body)
            sent[key] = n.isoformat()
            done.append(key)
    # Oubli des rappels de plus de 10 jours (le compte à rebours des partiels couvre 7 jours)
    limit = (n - timedelta(days=10)).isoformat()
    for k in [k for k, v in sent.items() if v < limit]:
        del sent[k]
    return done


def examens(planner: m.Planner, jours=60) -> set:
    """Partiels à venir, sous une forme comparable d'un import à l'autre : (titre, début)."""
    n = m.now()
    return {(s.title, b.isoformat(timespec="minutes"))
            for b, e, s in planner.occurrences(n.date(), n.date() + timedelta(days=jours))
            if s.kind == "Examen" and b > n}


def a_actualiser(src, n: datetime) -> bool:
    try:
        age = n - datetime.fromisoformat(src.last_import)
    except ValueError:                           # jamais importé
        return True
    if not timedelta(0) <= age < ACTUALISATION:            # négatif : importé avec une horloge fausse
        return True
    return changements.fuseau_change(src.id)               # heures enregistrées dans l'ancien fuseau


def actualiser(planner: m.Planner, fetch=None, essais: dict | None = None, reseau=lambda: True) -> list:
    """Réimporte les emplois du temps en ligne vieux de plus de 12 h. Renvoie None si rien n'a été écrit,
    sinon les nouveaux partiels [(titre, début)] (déjà signalés). Un échec réseau ne change rien : nouvel essai après
    1, 2, 4… 60 min (`essais`, en mémoire : adresse → [échecs, heure du prochain essai]). `reseau` n'est demandé que si
    une actualisation est due ; sans réseau, ce n'est pas un échec : elle part dès qu'il revient."""
    n, essais = m.now(), {} if essais is None else essais
    dues = [src for src in planner.sources if src.url and a_actualiser(src, n)
            and time.monotonic() >= essais.get(src.url, (0, 0))[1]]
    if not dues or not reseau():
        return None
    from smoky_planner import ics                            # réseau (http, ssl) : chargé seulement quand il y a de quoi actualiser
    fetch, recus = fetch or ics.fetch, {}
    for src in dues:                             # hors du verrou : l'appli enregistre pendant ce temps
        echecs = essais.get(src.url, (0, 0))[0]  # effacé seulement une fois les cours enregistrés
        essais[src.url] = (echecs + 1, time.monotonic() + min(3600, 60 * 2 ** min(echecs, 6)))
        try:
            events = ics.parse(fetch(src.url))
            if not events and any(s.source == f"ics:{src.id}" for s in planner.sessions):
                raise ics.Refus("calendrier vide")      # serveur en maintenance : l'emploi du temps connu reste
        except Exception as e:
            print(f"emploi du temps « {src.name} » non actualisé : {ics.raison(e)}", file=sys.stderr)
            continue
        recus[src.id] = events
    if not recus:
        return None
    with planner.locked():
        planner.load()                           # l'appli a pu écrire entre-temps
        avant = examens(planner)
        sources = [s for s in planner.sources if s.id in recus]
        if not sources:                          # source retirée pendant le téléchargement
            return None
        poses = [changements.poser(planner, src, recus[src.id]) for src in sources]
        planner.save()
        for src in sources:
            essais.pop(src.url, None)
        changes = [c for p in poses for c in p or []]
        deplaces = {(c.apres.titre, c.apres.debut.isoformat(timespec="minutes")) for c in changes if c.apres}
        nouveaux = [] if None in poses else sorted(examens(planner) - avant - deplaces, key=lambda x: x[1])
    for message in changements.messages(changes):
        notify(*message)
    for title, debut in nouveaux[:3]:
        notify(f"Nouveau dans ton emploi du temps : {title}", quand(datetime.fromisoformat(debut)), "critical")
    return nouveaux


def load_sent(path: Path) -> dict:
    try:
        d = json.loads(path.read_text())
        for v in d.values():
            datetime.fromisoformat(v)
        return d
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def save_sent(path: Path, sent: dict):
    """Disque plein : les rappels restent en mémoire. Un échec ne doit pas arrêter le service : relancé par systemd,
    il aurait tout oublié et répété le même rappel toutes les 30 s."""
    tmp = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(sent))
        tmp.replace(path)
    except OSError as e:
        print(f"rappels envoyés non enregistrés : {e}", file=sys.stderr)


def attente(t: float) -> float:
    """Secondes jusqu'au début de la minute suivante : cours et délais sont à la minute, un tour par minute suffit et le
    rappel part à l'heure juste (avant : toutes les 30 s, donc jusqu'à 30 s trop tard)."""
    return 60 - t % 60 + 0.05


def main():
    path = state_path()
    sent = load_sent(path)
    planner, mtime, essais, reseau, campus = None, None, {}, Reseau(), Campus()
    while True:
        f = m.data_path()
        try:
            cur = f.stat().st_mtime
        except OSError:
            cur = None
        if planner is None or cur != mtime:
            planner, mtime = m.Planner(), cur
        try:
            if actualiser(planner, essais=essais, reseau=reseau) is not None:      # réécrit par nous : pas besoin de le relire
                mtime = f.stat().st_mtime
        except OSError as e:                     # disque plein : les rappels continuent
            print(f"emploi du temps non enregistré : {e}", file=sys.stderr)
        campus.passe(reseau)
        if check(planner, sent):
            save_sent(path, sent)
        if os.environ.get("SMOKY_PLANNER_ONCE"):
            save_sent(path, sent)
            return
        time.sleep(attente(time.time()))


if __name__ == "__main__":
    main()
