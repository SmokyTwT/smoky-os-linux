"""SMOKY PLANNER — demande à SMOKY CAMPUS de relire les échéances Moodle, au passage des rappels (v1.20).

Campus ne se mettait à jour que fenêtre ouverte. Ici, au plus toutes les 12 h, et seulement si Campus a déjà servi
(cache.json) : un petit programme séparé (smoky_campus.auto) lit les échéances, les reporte dans les devoirs, puis
s'arrête. Il n'est jamais attendu : les rappels passent pendant ce temps. Ce module ne voit ni le jeton ni les réponses.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

AGE = 12 * 3600
DUREE_MAX = 300                              # au-delà : arrêté
ATTENTES = {0: 3600, 3: AGE, 4: 1800}        # code rendu : fait, pas connecté ou jeton refusé, trousseau fermé


def dossier() -> Path:
    base = os.environ.get("SMOKY_CAMPUS_DIR")
    return Path(base) if base else Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "smoky-campus"


def derniere() -> float:
    """Heure de la dernière mise à jour des échéances (0 : jamais)."""
    try:
        return (dossier() / "echeances.json").stat().st_mtime
    except OSError:
        return 0.0


class Campus:
    def __init__(self):
        self.proc, self.debut, self.suivant, self.echecs = None, 0.0, 0.0, 0

    def due(self) -> bool:
        return (dossier() / "cache.json").exists() and not 0 <= time.time() - derniere() < AGE

    def passe(self, reseau):
        t = time.monotonic()
        if self.proc is not None:
            code = self.proc.poll()
            if code is None:
                if t - self.debut > DUREE_MAX:
                    self.proc.kill()         # relevé au passage suivant
                return
            self.proc = None
            self.echecs = 0 if code == 0 else self.echecs + 1
            self.suivant = t + ATTENTES.get(code, min(7200, 300 * 2 ** min(self.echecs, 5)))
            return
        if t < self.suivant or not self.due() or not reseau():
            return
        ici = Path(__file__).resolve().parents[1]
        lib = os.environ.get("SMOKY_CAMPUS_LIB", str(ici.with_name("smoky-campus")))
        try:
            self.proc = subprocess.Popen([sys.executable, "-P", "-m", "smoky_campus.auto"], stdin=subprocess.DEVNULL,
                                         env={**os.environ, "PYTHONPATH": lib, "SMOKY_PLANNER_LIB": str(ici)})
            self.debut = t
        except OSError:
            self.suivant = t + AGE
