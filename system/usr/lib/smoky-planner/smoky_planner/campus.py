"""SMOKY PLANNER — date des dernières échéances de SMOKY CAMPUS (la fenêtre l'affiche). Le service de session les fait relire au plus
toutes les 12 h par un petit programme à part (smoky-campus-echeances.service ; quand : session/src/actualiser.rs)."""

from __future__ import annotations

import os
from pathlib import Path


def derniere() -> float:
    """Heure de la dernière mise à jour des échéances (0 : jamais)."""
    base = os.environ.get("SMOKY_CAMPUS_DIR")
    d = Path(base) if base else Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "smoky-campus"
    try:
        return (d / "echeances.json").stat().st_mtime
    except OSError:
        return 0.0
