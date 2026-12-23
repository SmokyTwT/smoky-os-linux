"""SMOKY CAMPUS — les échéances de la Moodle dans les devoirs de SMOKY PLANNER (v1.20).

Chaque échéance datée devient un devoir ORDINAIRE de planner.json : Planner, le widget « Aujourd'hui » et le rappel du
soir la montrent sans rien savoir de Campus, et une version plus ancienne aussi (retour arrière ostree).
Le lien (échéance ↔ devoir, ce qui a été écrit) est dans un fichier à part, liens-planner.json (0600, atomique, .bak).

Règles, dans l'ordre :
- un devoir déjà noté (même titre, même cours ou sans cours) est repris, jamais doublé ;
- ce que Smoky change à la main (titre, date, fait, supprimé) gagne toujours ;
- rendu dans la Moodle : coché ; rouvert par l'enseignant : décoché, seulement si c'est nous qui l'avions coché ;
- disparu de la Moodle : le devoir que nous avions créé est retiré, celui noté ou changé à la main reste ; liste entièrement vide :
  une panne plus sûrement qu'un départ, rien n'est touché.
"""

from __future__ import annotations

import copy
import os
import re
import sys
import time
import zlib
from datetime import datetime

from . import store

FICHIER = "liens-planner.json"
SUIVIS_MAX = 300                         # échéances suivies en même temps : une Moodle déréglée ne remplit pas Planner


def _modele():
    lib = os.environ.get("SMOKY_PLANNER_LIB", "/usr/lib/smoky-planner")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    from smoky_planner import model
    return model


def _valide(d) -> bool:
    return isinstance(d, dict) and isinstance(d.get("liens"), dict) and all(
        isinstance(v, dict) and isinstance(v.get("id"), str) for v in d["liens"].values())


def _propre(texte) -> str:
    return " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(texte or "")).split())[:300]


def _cle(e: dict) -> str:
    return f"{e['genre']}-{int(e['id'])}"


def _identifiant(site: str, cle: str) -> str:
    """Toujours le même pour une échéance : liens perdus, le devoir est retrouvé. Sûr dans une commande (le widget
    lance « smoky-planner fait <id> ») : lettres, chiffres et tirets, quoi que réponde la Moodle."""
    return f"campus-{zlib.crc32(site.encode()):08x}-{cle}"


def _due(e: dict) -> str:
    return datetime.fromtimestamp(e["ts"]).strftime("%Y-%m-%dT%H:%M")


def _reprendre(p, liens: dict, ident: str, titre: str, cours: str):
    """Devoir déjà là pour cette échéance, et pas encore lié à une autre."""
    pris = {v["id"] for v in liens.values()}
    libres = [h for h in p.homework if h.id not in pris]
    return (next((h for h in libres if h.id == ident), None)
            or next((h for h in libres if _propre(h.title).casefold() == titre.casefold()
                     and _propre(h.course).casefold() in ("", cours.casefold())), None))


def _lier(p, liens: dict, site: str, e: dict):
    m = _modele()
    cle, titre, cours, due = _cle(e), _propre(e["name"]), _propre(e["course"]), _due(e) if e["ts"] else ""
    ident = _identifiant(site, cle)
    h = _reprendre(p, liens, ident, titre, cours)
    if h is None:
        h = m.Homework(ident, titre, cours, due)
        p.homework.append(h)
    liens[cle] = {"id": h.id, "titre": titre, "due": due, "cree": h.id == ident}
    return h


def _reporter(p, liens: dict, site: str, elements: list, now: float):
    if not elements:                         # Moodle en maintenance, droits retirés un moment : ne pas vider Planner
        return
    elements = [e for e in elements if isinstance(e["id"], int)]
    a_faire = {_cle(e): e for e in elements if e["ts"] and e["groupe"] != "Rendus"}
    rendus = {_cle(e) for e in elements if e["groupe"] == "Rendus"}
    for cle, e in a_faire.items():
        lien = liens.get(cle)
        if lien is None:
            if e["ts"] >= now and len(liens) < SUIVIS_MAX:      # déjà en retard quand on la découvre : reste dans Campus
                _lier(p, liens, site, e)
            continue
        h = p.get_homework(lien["id"])
        if h is None:                        # supprimé par Smoky dans Planner
            continue
        if lien.pop("clos", False):
            h.done = False
        for champ, attribut, valeur in (("titre", "title", _propre(e["name"])), ("due", "due", _due(e))):
            if getattr(h, attribut) == lien.get(champ):
                setattr(h, attribut, valeur)
            lien[champ] = valeur
    for cle in [c for c in liens if c not in a_faire]:
        h = p.get_homework(liens[cle]["id"])
        if h is not None and cle in rendus:
            if not h.done:
                h.done = liens[cle]["clos"] = True
            continue
        if (h is not None and not h.done and liens[cle].get("cree")
                and (h.title, h.due) == (liens[cle].get("titre"), liens[cle].get("due"))):
            p.homework.remove(h)
        del liens[cle]


def _modifier(site: str, action):
    """Exécute action(planner, liens) sous le verrou de Planner ; n'écrit que ce qui a changé."""
    p = _modele().Planner()
    fichier = store.data_dir() / FICHIER
    with p.locked():
        p.load()
        if p.perdu:                          # planner.json illisible : Planner le dira, rien n'est écrit par-dessus
            return
        d = store.lire_sur(fichier, _valide) or {}
        liens = d.get("liens", {}) if d.get("site") == site else {}
        avant = copy.deepcopy((p.homework, liens))
        action(p, liens)
        if p.homework != avant[0]:
            p.save()
        if liens != avant[1]:
            store.ecrire_sur(fichier, {**d, "version": 1, "site": site, "liens": liens}, _valide)


def reporter(site: str, elements: list, now: float | None = None):
    """Met les devoirs de Planner d'accord avec la liste d'échéances de Campus (echeances.liste)."""
    _modifier(site, lambda p, liens: _reporter(p, liens, site, elements, time.time() if now is None else now))


def ajouter(site: str, element: dict):
    """Bouton « → Planner » : aussi pour une échéance sans date, ou supprimée de Planner puis voulue de nouveau."""
    def action(p, liens):
        lien = liens.get(_cle(element))
        if lien is None or p.get_homework(lien["id"]) is None:
            liens.pop(_cle(element), None)
            _lier(p, liens, site, element)
    _modifier(site, action)
