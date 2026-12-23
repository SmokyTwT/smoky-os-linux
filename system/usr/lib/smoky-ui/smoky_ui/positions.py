"""Où on en était dans un document : page, hauteur dans la page, zoom (Visionneuse : PDF ; Notes : cahiers).

Un fichier par appli dans ~/.local/state/smoky (jamais dans le document : une version plus ancienne de l'appli le
réécrirait sans ces clés, et un PDF ne doit pas changer parce qu'on l'a lu). Le perdre est sans gravité : absent,
abîmé ou trop gros, il est ignoré puis refait. Aucun minuteur ici : l'appli décide quand enregistrer().
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

MAX_CLES = 200                 # documents retenus, les plus anciens oubliés d'abord
MAX_OCTETS = 512 * 1024        # un fichier plus gros n'est pas le nôtre : pas lu


def dossier_etat() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "smoky"


class Positions:
    def __init__(self, fichier: Path):
        self.fichier = Path(fichier)
        self._tout: dict[str, dict] | None = None      # lu au premier besoin
        self._notees: dict[str, dict] = {}             # pas encore sur le disque

    def _lire(self) -> dict[str, dict]:
        try:
            with open(self.fichier, "rb") as f:
                brut = f.read(MAX_OCTETS + 1)
            if len(brut) > MAX_OCTETS:
                return {}
            positions = json.loads(brut)["positions"]
            return {str(k): v for k, v in positions.items() if isinstance(v, dict)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            return {}

    def lire(self, cle: str) -> dict | None:
        if self._tout is None:
            self._tout = self._lire()
        return self._notees.get(cle) or self._tout.get(cle)

    def derniere(self, parmi=None) -> str | None:
        """Clé du dernier document noté ; avec `parmi`, du dernier qui en fait partie (les autres ont disparu)."""
        if self._tout is None:
            self._tout = self._lire()
        ordre = [c for c in self._tout if c not in self._notees] + list(self._notees)
        return next((c for c in reversed(ordre) if parmi is None or c in parmi), None)

    def noter(self, cle: str, position: dict):
        """En mémoire seulement ; le document devient le dernier de la liste."""
        if cle == self.derniere() and position == self.lire(cle):
            return
        self._notees.pop(cle, None)
        self._notees[cle] = position

    def enregistrer(self) -> bool:
        """Écrit ce qui a changé, d'un coup (fichier temporaire puis renommage) ; rien à écrire : rien n'est touché.
        Le fichier est relu d'abord : une autre fenêtre de l'appli a pu noter ses propres documents."""
        if not self._notees:
            return True
        tout = self._lire()
        for cle, position in self._notees.items():
            tout.pop(cle, None)
            tout[cle] = position
        tout = dict(list(tout.items())[-MAX_CLES:])
        texte = json.dumps({"format": 1, "positions": tout}, ensure_ascii=False, separators=(",", ":"))
        while len(octets := texte.encode("utf-8", "surrogatepass")) > MAX_OCTETS:      # chemins démesurés
            tout = dict(list(tout.items())[len(tout) // 2 + 1:])
            texte = json.dumps({"format": 1, "positions": tout}, ensure_ascii=False, separators=(",", ":"))
        tmp = None
        try:
            self.fichier.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=f".{self.fichier.name}.", dir=self.fichier.parent)     # droits 600
            with os.fdopen(fd, "wb") as f:
                f.write(octets)
            os.replace(tmp, self.fichier)
        except OSError:                    # disque plein, dossier en lecture seule : on retentera à la prochaine
            if tmp:
                Path(tmp).unlink(missing_ok=True)
            return False
        self._tout, self._notees = tout, {}
        return True
