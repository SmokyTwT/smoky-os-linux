"""Mettre devant la fenêtre de Notes déjà ouverte quand « Annoter dans Notes » vient d'une appli sans jeton d'activation.

Fichiers n'a aucun moyen public d'obtenir un jeton (ni Qt ni PySide n'en donnent) ; sans lui, KWin fait seulement clignoter la
fenêtre. On passe donc par ce que KWin offre à KRunner sur D-Bus : chercher une fenêtre, puis l'activer. Rien n'est installé
ni chargé dans KWin ; s'il ne répond pas, la fenêtre clignote comme avant.

« busctl » plutôt que QtDBus : PySide6 plante sur la réponse de Match (signature a(sssida{sv}))."""
from __future__ import annotations

import json
import subprocess
import threading

APPLI = "smoky-notes"                         # nom du fichier .desktop, donné par main() à Wayland
ACTIVER = "0_"                                # WindowsRunner::ActivateAction ; les autres ferment, réduisent, agrandissent…


def _appeler(*args):
    r = subprocess.run(["busctl", "--user", "--json=short", "--timeout=2", "call", "org.kde.KWin", *args],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=4, check=True)
    return (json.loads(r.stdout or "{}").get("data") or [None])[0]


def activer() -> bool:
    """Vrai si KWin a été prié d'activer la fenêtre de Notes (et d'elle seule : son .desktop est vérifié, un titre ne
    suffit pas)."""
    try:
        for trouve in _appeler("/WindowsRunner", "org.kde.krunner1", "Match", "s", APPLI) or []:
            ident = trouve[0]
            if not ident.startswith(ACTIVER):
                continue
            infos = _appeler("/KWin", "org.kde.KWin", "getWindowInfo", "s", ident[len(ACTIVER):]) or {}
            if infos.get("desktopFile", {}).get("data") == APPLI:
                _appeler("/WindowsRunner", "org.kde.krunner1", "Run", "ss", ident, "")
                return True
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError, IndexError, KeyError):
        pass                                  # autre bureau, KWin occupé, réponse inattendue
    return False


def bientot():
    """Sans attendre KWin dans le fil de l'interface."""
    threading.Thread(target=activer, daemon=True).start()
