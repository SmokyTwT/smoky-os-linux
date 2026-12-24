"""SMOKY PLANNER — le réseau est-il là, et peut-on s'en servir sans rien coûter ? (v1.20)

Demandé par la fenêtre quand une actualisation est due (toutes les 12 h). Le service de session applique les mêmes règles
(session/src/reseau.rs ; test d'équivalence : tests/session) :
1. pause posée par le service de session (en jeu, en cours sur batterie) : on attend, comme la sauvegarde et la synchro NAS ;
2. aucune route par défaut (/proc/net) : hors ligne. Lecture de deux petits fichiers, aucun programme lancé ;
3. NetworkManager : portail de connexion pas encore passé, ou connexion limitée (partage du téléphone) : on attend.
Sans NetworkManager, une route suffit : l'essai se fait, et un échec espace les suivants.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

REVOIR = 600                                 # s avant de redemander à NetworkManager après un refus
NM = ("org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager", "org.freedesktop.NetworkManager")


def route() -> bool:
    """Une route par défaut (IPv4 ou IPv6) existe."""
    net = Path(os.environ.get("SMOKY_PROC", "/proc")) / "net"
    try:
        for ligne in (net / "route").read_text().splitlines()[1:]:
            c = ligne.split()
            if len(c) > 3 and c[1] == "00000000" and int(c[3], 16) & 1:
                return True
    except (OSError, ValueError):
        pass
    try:
        for ligne in (net / "ipv6_route").read_text().splitlines():
            c = ligne.split()
            if len(c) > 9 and c[0] == "0" * 32 and c[1] == "00" and c[9] != "lo":
                return True
    except OSError:
        pass
    return False


def en_pause() -> bool:
    d = os.environ.get("XDG_RUNTIME_DIR")
    return bool(d) and Path(d, "smoky-notify/pause").exists()


def utilisable() -> bool:
    """Réponse de NetworkManager : ni portail (2), ni hors ligne (1), ni connexion limitée (1 : oui, 3 : sans doute)."""
    try:
        r = subprocess.run([os.environ.get("SMOKY_BUSCTL", "busctl"), "--system", "--timeout=3", "get-property", *NM,
                            "Connectivity", "Metered"], capture_output=True, text=True, timeout=6)
        connexion, limite = (int(x.split()[1]) for x in r.stdout.splitlines()[:2])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return True
    return connexion not in (1, 2) and limite not in (1, 3)


class Reseau:
    """Réponse gardée après un refus de NetworkManager : jamais un programme lancé toutes les 30 s."""

    def __init__(self):
        self.revoir = 0.0

    def __call__(self) -> bool:
        if en_pause() or not route() or time.monotonic() < self.revoir:
            return False
        if utilisable():
            return True
        self.revoir = time.monotonic() + REVOIR
        return False
