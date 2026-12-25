"""L'ancien moteur de Fichiers (smoky_fichiers.core, gardé pour la Visionneuse), piloté ligne par ligne par tests/croise.rs : une
demande JSON, une réponse JSON. Les chemins voyagent en hexadécimal : un nom n'est pas toujours de l'UTF-8."""
import json
import os
import sys
import unicodedata

sys.path.insert(0, sys.argv[1])
from smoky_fichiers import core  # noqa: E402

try:
    from PySide6.QtCore import QMimeDatabase
    MIME = QMimeDatabase()
except ImportError:
    MIME = None


def h(p):
    return os.fsencode(p).hex()


def de(x):
    return os.fsdecode(bytes.fromhex(x))


def essayer(f):
    try:
        return {"ok": f()}
    except core.FileError as e:
        return {"non": core.nom_visible(str(e))}  # la fenêtre l'affichait ainsi
    except OSError as e:
        return {"non": "Impossible : " + core.raison(e)}


def types(p, nom_seul):
    m = MIME.mimeTypeForFile(p, QMimeDatabase.MatchExtension if nom_seul else QMimeDatabase.MatchDefault)
    return [m.name(), sorted(m.aliases()), sorted(m.allAncestors())]


GESTES = {
    "lister": lambda p, caches, tri: essayer(lambda: [[h(e.name), e.is_dir, e.size] for e in core.list_dir(p, caches, tri)]),
    "chercher": lambda p, t, caches: sorted(h(e.path) for e in core.search_iter(p, t, caches)),
    "transferer": lambda v, d, move: essayer(lambda: [h(x) for x in core.transfer([de(x) for x in v], d, move)]),
    "renommer": lambda p, n: essayer(lambda: h(core.rename(p, n))),
    "creer": lambda p, n: essayer(lambda: h(core.new_folder(p, n))),
    "jeter": lambda p: essayer(lambda: h(core.move_to_trash(p))),
    "restaurer": lambda p: essayer(lambda: h(core.restore(p))),
    "vider": lambda p: essayer(lambda: list(core.vider_corbeille(core.Path(p)))),
    "nom": lambda p: core.nom_visible(p),
    "taille": lambda n: core.human_size(n),
    "date": lambda n: core.human_date(n),
    # un Python plus ancien ne connaît pas les lettres récentes : elles ne comptent pas
    "plier": lambda t: ["?" if unicodedata.category(c) == "Cn" else c.casefold() for c in t],
    "types": lambda p, nom_seul: types(p, nom_seul) if MIME else None,
}

for ligne in sys.stdin:
    geste, *args = json.loads(ligne)
    args = [de(a[1:]) if isinstance(a, str) and a.startswith("#") else a for a in args]
    print(json.dumps(GESTES[geste](*args)), flush=True)
