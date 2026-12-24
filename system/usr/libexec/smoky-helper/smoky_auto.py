#!/usr/bin/python3
"""SMOKY OS : interrupteurs de ce que la session fait seule en jeu, en cours et au vidéoprojecteur (SMOKY Helper, carte
« Automatique »). Le travail est fait par le service de session, /usr/bin/smoky-session (session/src/auto.rs), qui suit ce fichier :
un choix s'applique tout de suite.

Ils sont dans ~/.config/smoky/auto.json, par défaut {"jeu": true, "cours": true, "son": true, "ecran": true} ; une clé absente ou
illisible vaut « true » (même règle dans le service : test d'équivalence, tests/session). Aussi par la commande :
    python3 /usr/libexec/smoky-helper/smoky_auto.py                 montre les réglages
    python3 /usr/libexec/smoky-helper/smoky_auto.py cours non       coupe (oui : remet)
    python3 /usr/libexec/smoky-helper/smoky_auto.py son non         laisse le son en cours, garde le reste
Bibliothèque standard seulement.
"""

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SESSION = os.environ.get("SMOKY_SESSION", "/usr/bin/smoky-session")


# ---------------------------------------------------------------- interrupteur
def dossier_reglages():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky"


def _ecrire(f, texte):
    f.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    t = f.with_name(f".{f.name}.{os.getpid()}.tmp")
    t.write_text(texte)
    os.replace(t, f)


def _objet(f):
    try:
        d = json.loads(f.read_text())
    except (OSError, ValueError, RecursionError):
        return {}
    return d if isinstance(d, dict) else {}


def reglages():
    d = _objet(dossier_reglages() / "auto.json")
    return {c: d.get(c) not in (False, "non") for c in ("jeu", "cours")}


def son_voulu():
    """Couper le son en cours ? Clé à part : reglages() garde les deux interrupteurs de la v1.18."""
    return _objet(dossier_reglages() / "auto.json").get("son") not in (False, "non")


def ecran_voulu():
    """Silence quand les notifications iraient sur un écran externe ?"""
    return _objet(dossier_reglages() / "auto.json").get("ecran") not in (False, "non")


def dossier_etat():
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "smoky"


def regler(**choix):
    """regler(cours=False) : change un réglage et garde les autres clés du fichier (aussi celles d'une autre version)."""
    f = dossier_reglages() / "auto.json"
    if choix.get("ecran") and not ecran_voulu():
        (dossier_etat() / "auto-ecrans.json").unlink(missing_ok=True)       # on repart de zéro
    _ecrire(f, json.dumps({**_objet(f), **reglages(), **choix}, ensure_ascii=False, indent=1) + "\n")
    return reglages()


# ---------------------------------------------------------------- cours de SMOKY Planner
def cours():
    """Cours d'hier à demain, réunis quand ils se suivent : [(début, fin)], comme les voit le service. Vide s'il n'y en a pas."""
    try:
        r = subprocess.run([SESSION, "cours"], capture_output=True, text=True, timeout=10)
        return [(datetime.fromisoformat(b), datetime.fromisoformat(e)) for b, e in json.loads(r.stdout)]
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return []


# ---------------------------------------------------------------- commande
def main(argv):
    if len(argv) == 2 and argv[0] in ("jeu", "cours", "son", "ecran") and argv[1] in ("oui", "non"):
        regler(**{argv[0]: argv[1] == "oui"})
    elif argv:
        print(__doc__)
        return 64
    for c, v in {**reglages(), "son": son_voulu(), "ecran": ecran_voulu()}.items():
        print(f"{c} : {'oui' if v else 'non'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
