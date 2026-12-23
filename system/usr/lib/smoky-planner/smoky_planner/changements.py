"""SMOKY PLANNER — ce qui change dans un emploi du temps en ligne d'un import à l'autre (v1.20).

`poser` remplace les séances d'une source et rend les changements à signaler : salle, horaire, séance retirée. Comme la
comparaison porte sur ce qui est enregistré, un changement n'est vu qu'une fois : à l'import suivant, il fait partie de
l'état connu. Les séances ajoutées à la main ne sont jamais regardées ni touchées.

Heures enregistrées en heure locale : après un changement de fuseau, tout se décale sans que l'université ait rien
changé. Le fuseau du dernier import est donc gardé dans semaine.json (fichier à part, 0600, copie .bak) : s'il n'est plus
celui du PC, l'emploi du temps est relu sans attendre 12 h, et rien n'est annoncé.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from . import model as m

HORIZON = timedelta(days=60)
COMPARER_MAX = 1500                      # séances à venir ; au-delà ce n'est pas un emploi du temps, et tout serait figé
JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
LIBELLES = {"salle": "Changement de salle", "horaire": "Changement d'horaire", "retiree": "Séance retirée"}


# ---------------------------------------------------------------- fuseau de chaque import

def fuseau() -> str:
    """Fuseau du PC, sans l'heure d'été : « -3600 CET/CEST »."""
    time.tzset()
    return f"{time.timezone} {'/'.join(time.tzname)}"


def _fichier() -> Path:
    return m.data_path().with_name("semaine.json")


def _fuseaux() -> dict:
    f = _fichier()
    for chemin in (f, f.with_name(f.name + ".bak")):
        try:
            d = json.loads(chemin.read_text())["fuseaux"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if isinstance(d, dict):
            return d
    return {}


def fuseau_change(src_id: str) -> bool:
    """Dernier import fait dans un autre fuseau. Inconnu (import d'une version plus ancienne) : non."""
    return _fuseaux().get(src_id, fuseau()) != fuseau()


def _noter_fuseau(src_id: str):
    d = _fuseaux()
    if d.get(src_id) == fuseau():
        return
    f = _fichier()
    tmp = f.with_name(f.name + ".tmp")
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", opener=lambda p, o: os.open(p, o, 0o600)) as s:
            json.dump({"version": 1, "fuseaux": {**d, src_id: fuseau()}}, s)
            s.flush()
            os.fsync(s.fileno())
        if f.exists():
            f.replace(f.with_name(f.name + ".bak"))
        tmp.replace(f)
    except OSError:                          # disque plein : au pire, un import de plus
        pass


# ---------------------------------------------------------------- comparaison

@dataclass(frozen=True)
class Seance:
    uid: str
    titre: str
    debut: datetime
    fin: datetime
    salle: str


@dataclass(frozen=True)
class Changement:
    genre: str                               # « salle », « horaire » ou « retiree »
    avant: Seance
    apres: Seance | None = None

    @property
    def quand(self) -> datetime:
        return min(self.avant.debut, self.apres.debut) if self.apres else self.avant.debut


def _a_venir(planner, src) -> list:
    n, tag = m.now(), f"ics:{src.id}"
    return [Seance(s.uid, s.title, b, e, s.room.strip())
            for b, e, s in planner.occurrences(n.date(), (n + HORIZON).date()) if s.source == tag and b > n]


def comparer(avant: list, apres: list) -> list:
    """Changements entre deux listes de séances. Des UID refaits à chaque export (certains serveurs) ne comptent pas :
    une séance au même titre, à la même heure et dans la même salle est la même."""
    if max(len(avant), len(apres)) > COMPARER_MAX:
        return []
    reste = list(apres)

    def retirer(a, *criteres):
        for c in criteres:
            choix = [x for x in reste if c(a, x)]
            if choix:
                x = min(choix, key=lambda x: abs(x.debut - a.debut))
                reste.remove(x)
                return x
        return None

    meme_uid = lambda a, x: bool(a.uid) and a.uid == x.uid
    meme_titre = lambda a, x: a.titre == x.titre
    ici = lambda a, x: a.debut == x.debut
    pareil = lambda a, x: ici(a, x) and a.fin == x.fin and a.salle == x.salle
    proche = lambda a, x: abs(x.debut - a.debut) <= timedelta(days=7)
    # du plus sûr au plus large, toute la liste à chaque étape : une séance déplacée ne prend jamais la place d'une
    # autre restée au même endroit
    etapes = ((lambda a, x: meme_titre(a, x) and pareil(a, x),),
              (lambda a, x: meme_uid(a, x) and ici(a, x), lambda a, x: meme_titre(a, x) and ici(a, x)),
              (meme_uid,),
              (lambda a, x: meme_titre(a, x) and proche(a, x),))
    out, seuls = [], list(avant)
    for criteres in etapes:
        encore = []
        for a in seuls:
            x = retirer(a, *criteres)
            if x is None:
                encore.append(a)
            elif (a.debut, a.fin) != (x.debut, x.fin):
                out.append(Changement("horaire", a, x))
            elif a.salle and a.salle != x.salle:          # salle enfin indiquée : le rappel la donnera
                out.append(Changement("salle", a, x))
        seuls = encore
    out += [Changement("retiree", a) for a in seuls]
    return sorted(out, key=lambda c: c.quand)


def poser(planner: m.Planner, src: m.IcsSource, events: list) -> list | None:
    """Remplace les séances de `src` (sans enregistrer) ; renvoie les changements à signaler, après l'enregistrement.
    None : le PC a changé de fuseau depuis le dernier import, toutes les heures bougent, rien n'est à annoncer."""
    ailleurs, avant = fuseau_change(src.id), _a_venir(planner, src)
    planner.import_events(src, events)
    _noter_fuseau(src.id)
    return None if ailleurs else comparer(avant, _a_venir(planner, src))


# ---------------------------------------------------------------- textes

def _date(d: datetime) -> str:
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]} à {d:%H:%M}"


def _detail(c: Changement) -> str:
    if c.genre == "retiree":
        return f"{_date(c.avant.debut)} : n'est plus dans ton emploi du temps"
    if c.genre == "salle":
        return f"{_date(c.apres.debut)} : {c.apres.salle or 'salle non indiquée'} (avant : {c.avant.salle})"
    if c.avant.debut == c.apres.debut:
        return f"{_date(c.apres.debut)}, fin à {c.apres.fin:%H:%M} (avant : {c.avant.fin:%H:%M})"
    return " · ".join(x for x in (f"{_date(c.apres.debut)} (avant : {_date(c.avant.debut)})", c.apres.salle) if x)


def messages(changements: list) -> list:
    """[(titre, texte, urgence)] : un message par cours et par sorte, un seul message au-delà de trois."""
    groupes: dict[tuple, list] = {}
    for c in changements:
        groupes.setdefault((c.genre, c.avant.titre), []).append(c)
    bientot = m.now() + timedelta(days=2)
    urgence = "critical" if any(c.quand <= bientot for c in changements) else "normal"
    plus = lambda cs: f"\net {len(cs) - 1} autre{'s' if len(cs) > 2 else ''} date{'s' if len(cs) > 2 else ''}" if len(cs) > 1 else ""
    if len(groupes) > 3:
        lignes = [f"• {titre}, {_detail(cs[0])}" for (_, titre), cs in list(groupes.items())[:5]]
        if len(groupes) > 5:
            lignes.append(f"et {len(groupes) - 5} de plus, dans SMOKY PLANNER")
        return [(f"{len(changements)} changements dans ton emploi du temps", "\n".join(lignes), urgence)]
    return [(f"{LIBELLES[genre]} : {titre}", _detail(cs[0]) + plus(cs), urgence) for (genre, titre), cs in groupes.items()]
