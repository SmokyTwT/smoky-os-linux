"""SMOKY PLANNER — emplois du temps en ligne (ADE, Google Agenda…) relus : python3 -P -m smoky_planner.reminders.

Une passe, puis le programme s'arrête : les agendas vieux de plus de 12 h sont réimportés ; un nouveau partiel apparu, une salle ou
un horaire changé, une séance retirée sont signalés une fois (changements.py). Lancé (smoky-planner-actualiser.service) par le
service de session, qui a déjà vérifié le réseau et espace les essais après un échec : session/src/actualiser.rs. C'est lui aussi
qui envoie les rappels de cours, de partiels et de devoirs (session/src/rappels.rs).
"""

from __future__ import annotations

import html
import subprocess
import sys
from datetime import datetime, timedelta

from . import changements, model as m

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
ACTUALISATION = timedelta(hours=12)


def quand(b) -> str:
    return f"{JOURS[b.weekday()]} {b.day} {MOIS[b.month - 1]} à {b:%H:%M}"


def notify(title, body, urgency="normal"):
    try:
        subprocess.run(["notify-send", "-a", "SMOKY PLANNER", "-i", "smoky-planner", "-u", urgency, title,
                        html.escape(body, quote=False)],        # corps balisé : titres et salles viennent de l'ICS
                       timeout=10, check=False)
    except (OSError, ValueError, subprocess.SubprocessError):     # ValueError : caractère nul dans un titre enregistré
        pass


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


def actualiser(planner: m.Planner, fetch=None) -> list:
    """Réimporte les emplois du temps en ligne vieux de plus de 12 h. Renvoie None si rien n'a été écrit, sinon les nouveaux
    partiels [(titre, début)] (déjà signalés). Un échec réseau ne change rien : la source reste à relire."""
    n = m.now()
    dues = [src for src in planner.sources if src.url and a_actualiser(src, n)]
    if not dues:
        return None
    from . import ics                            # réseau (http, ssl) : chargé seulement quand il y a de quoi actualiser
    fetch, recus = fetch or ics.fetch, {}
    for src in dues:                             # hors du verrou : l'appli enregistre pendant ce temps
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
        changes = [c for p in poses for c in p or []]
        deplaces = {(c.apres.titre, c.apres.debut.isoformat(timespec="minutes")) for c in changes if c.apres}
        nouveaux = [] if None in poses else sorted(examens(planner) - avant - deplaces, key=lambda x: x[1])
    for message in changements.messages(changes):
        notify(*message)
    for title, debut in nouveaux[:3]:
        notify(f"Nouveau dans ton emploi du temps : {title}", quand(datetime.fromisoformat(debut)), "critical")
    return nouveaux


def main():
    try:
        actualiser(m.Planner())
    except OSError as e:                         # disque plein
        print(f"emploi du temps non enregistré : {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
