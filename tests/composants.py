"""Aide commune des tests : les applis lancées depuis une copie du dépôt prennent les composants QML DE CETTE COPIE.

Les applis cherchent le module Smoky dans SMOKY_QML_DIR, puis dans /usr/lib/smoky-ui. Sur une machine de développement où
/usr/lib/smoky-ui mène à une autre copie du dépôt, les tests d'un worktree mesuraient les composants de l'autre copie :
un composant corrigé restait « en défaut », un composant cassé passait. Ce module pose SMOKY_QML_DIR à l'import.

Dans l'image installée (et sous tools/simuler-image.sh), les tests n'ont pas « system/ » à côté d'eux : rien n'est posé,
l'appli charge /usr/lib/smoky-ui comme chez Smoky. Une valeur déjà choisie est respectée.

Chaque suite qui ouvre une appli a un petit test_dossier_qml.py : « discover » l'importe avant de lancer le premier test, et
il vérifie, trace de Qt à l'appui, le dossier que l'appli charge vraiment. Pour lancer un seul fichier (-p, ou par son
chemin), poser SMOKY_QML_DIR à la main ou ajouter ce test au motif.
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
DEPOT = RACINE / "system/usr/lib/smoky-ui/qml"
INSTALLE = Path("/usr/lib/smoky-ui/qml")


def poser(depot=DEPOT, env=os.environ):
    """Pose SMOKY_QML_DIR si `depot` contient le module Smoky. Rend le dossier que les applis doivent charger."""
    if (Path(depot) / "Smoky/qmldir").is_file():
        env.setdefault("SMOKY_QML_DIR", str(depot))
    return Path(env.get("SMOKY_QML_DIR") or INSTALLE)


ATTENDU = poser()


def charge(appli, commande, env=None, **variables):
    """Ouvre l'appli en mode capture et rend le dossier d'où Qt a chargé le module Smoky (QML_IMPORT_TRACE).
    `appli` : nom des variables SMOKY_<APPLI>_SCREENSHOT… ; tout ce qu'elle écrit va dans un dossier jetable.
    Le Qt de Fedora envoie ses messages au journal quand il n'y a pas de terminal, et coupe les messages de détail
    (qtlogging.ini) : les deux sont levés ici. None : dans l'image installée, si ce Qt ne donne quand même aucune trace."""
    with tempfile.TemporaryDirectory() as d:
        image = Path(d) / "capture.png"
        e = dict(os.environ if env is None else env, HOME=d, XDG_CONFIG_HOME=d, XDG_DATA_HOME=d, XDG_STATE_HOME=d,
                 QT_QPA_PLATFORM="offscreen", QML_IMPORT_TRACE="1", QT_FORCE_STDERR_LOGGING="1",
                 QT_LOGGING_RULES="qt.qml.import.debug=true", QML_DISABLE_DISK_CACHE="1", SMOKY_MULTI_INSTANCE="1",
                 SMOKY_SECRET_TOOL="/bin/false", SMOKY_RCLONE="/bin/false")
        e[f"SMOKY_{appli}_SCREENSHOT"] = str(image)
        e.update(variables)
        r = subprocess.run([sys.executable, *map(str, commande)], env=e, capture_output=True, text=True, timeout=90)
        if not image.is_file():
            raise AssertionError(f"{appli} ne s'est pas ouverte : {r.stderr[-1500:]}")
        if "/qmldir" not in r.stderr and not DEPOT.is_dir():
            return None
        # le module peut être atteint par un lien (celui que build.sh pose dans les modules QML de Qt)
        lus = {str(Path(x, "Smoky").resolve().parent) for x in re.findall(r'loaded "?(?:file://)?(/[^"\n]+)/Smoky/qmldir', r.stderr)}
        if len(lus) != 1:
            raise AssertionError(f"{appli} : module Smoky chargé depuis {sorted(lus) or 'nulle part'}\n{r.stderr[-1500:]}")
        return Path(lus.pop())


def verifier(test, appli, module=None, commande=None, **variables):
    """L'appli de cette suite charge les composants attendus : ceux de cette copie, ou ceux de l'image installée."""
    if commande is None:
        depot = RACINE / f"system/usr/lib/smoky-{module}"
        lib = os.environ.get(f"SMOKY_{appli}_LIB") or (depot if depot.is_dir() else f"/usr/lib/smoky-{module}")
        commande = ["-m", f"smoky_{module}.app"]
        variables["PYTHONPATH"] = str(lib)
    lu = charge(appli, commande, **variables)
    if lu is not None:               # sans trace, dans l'image : un seul dossier possible, et l'appli s'est ouverte
        test.assertEqual(lu, ATTENDU.resolve())
