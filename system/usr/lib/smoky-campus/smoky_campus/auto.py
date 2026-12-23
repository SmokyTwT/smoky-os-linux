"""SMOKY CAMPUS — mise à jour des échéances sans fenêtre : python3 -P -m smoky_campus.auto (v1.20).

Lancé au plus toutes les 12 h par les rappels de SMOKY PLANNER (smoky_planner/campus.py), qui ont déjà vérifié le réseau.
Lit seulement les devoirs, leur état et les activités datées (ni contenus, ni notes, ni fichiers), puis les reporte dans
Planner. Ne déverrouille jamais le trousseau : fermé, il ferait surgir une demande de mot de passe sans raison visible.

Code rendu : 0 fait, 3 pas connecté ou jeton refusé, 4 trousseau fermé, 1 réseau ou Moodle. Hors ligne, rien ne change.
Aucun message ne contient l'adresse de la Moodle, le jeton ni une réponse.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

from . import echeances, store, versplanner
from .moodle import AuthError, Moodle, MoodleError


def trousseau_ouvert(site: str) -> bool:
    """Le jeton est lisible sans rien demander (SearchItems de Secret Service : rend à part les éléments fermés).
    Ne démarre pas le trousseau s'il n'est pas lancé."""
    try:
        r = subprocess.run([os.environ.get("SMOKY_BUSCTL", "busctl"), "--user", "--auto-start=no", "--timeout=5", "call",
                            "org.freedesktop.secrets", "/org/freedesktop/secrets", "org.freedesktop.Secret.Service",
                            "SearchItems", "a{ss}", "2", "service", "smoky-campus", "site", site],
                           capture_output=True, text=True, timeout=10)
        return r.returncode == 0 and int(r.stdout.split()[1]) > 0          # « aoao 1 "/org/…/12" 0 »
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return False


def actualiser() -> int:
    cache = store.Cache()
    site = cache.site
    if not site:
        return 3
    if not trousseau_ouvert(site):
        return 4
    token = store.Keyring().lookup(site)
    if not token:
        return 3
    m = Moodle(site, token)
    try:
        cours = m.courses(cache.data.get("userid"))
        if not cours and cache.data.get("courses"):
            raise MoodleError("liste de cours vide")
        devoirs = store.devoirs(m, cours)
    except AuthError:
        return 3                             # la fenêtre de Campus le dira et proposera de se reconnecter
    cache = store.Cache()                    # la fenêtre a pu écrire, ou Smoky se déconnecter, entre-temps
    if cache.site != site:
        return 3
    cache.data["assignments"] = devoirs
    cache.save()
    ech = echeances.Echeances()
    echeances.synchroniser(m, cache, ech)
    if store.Cache().site != site:
        ech.clear()
        return 3
    versplanner.reporter(site, echeances.liste(devoirs, ech.pour(site), site, set()), time.time())
    return 0


def main() -> int:
    try:
        code = actualiser()
    except Exception as e:                   # réseau, Moodle, disque : le type seulement, jamais le texte
        print(f"échéances de Campus non actualisées : {type(e).__name__}", file=sys.stderr)
        return 1
    return code


if __name__ == "__main__":
    sys.exit(main())
