"""SMOKY PLANNER en ligne de commande (utilisé par le widget « Aujourd'hui » du bureau).

    smoky-planner fait <id>             marquer un devoir comme fait
    smoky-planner afaire <id>           le remettre à faire
    smoky-planner devoir "<titre>" [AAAA-MM-JJ] [cours]

Écrit sous verrou (fichier .lock) : l'appli ouverte relit le fichier toute seule.
"""
import sys
from datetime import date

from . import model as m

VERBS = ("fait", "afaire", "devoir")


def main(argv) -> int:
    if not argv or argv[0] not in VERBS:
        print(__doc__)
        return 64
    verb, args = argv[0], argv[1:]
    p = m.Planner()
    with p.locked():
        p.load()                                    # relire sous verrou : version la plus récente
        if verb in ("fait", "afaire"):
            if not args or not p.set_done(args[0], verb == "fait"):
                print("err devoir introuvable")
                return 1
        else:
            if not args or not args[0].strip():
                print("err titre manquant")
                return 1
            due = args[1] if len(args) > 1 else ""
            if due:
                try:
                    date.fromisoformat(due)
                except ValueError:
                    print("err date attendue : AAAA-MM-JJ")
                    return 1
            p.add_homework(args[0].strip(), args[2] if len(args) > 2 else "", due)
        p.save()
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
