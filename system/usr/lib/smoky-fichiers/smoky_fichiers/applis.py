"""SMOKY FICHIERS — « Ouvrir avec » et lancement des programmes.

Les applis viennent des fichiers .desktop installés (système, Flatpak, compte), jamais d'un .desktop croisé dans un
dossier. Leur ligne Exec est découpée ici selon la spécification freedesktop et lancée telle quelle (liste
d'arguments) : aucun shell ne la voit, donc un nom de fichier avec espaces, guillemets, « $(…) » ou retour à la ligne
reste un nom de fichier ; et comme le chemin passé est toujours absolu, un nom qui commence par « - » n'est jamais
pris pour une option.

Un programme (fichier exécutable, AppImage, script, .desktop, .exe, .jar) n'est jamais lancé sans confirmation :
`nature()` le reconnaît, main.qml demande, `lancer()` n'est appelé qu'ensuite.
"""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import QMimeDatabase

BUREAU = "KDE"


class LancementImpossible(Exception):
    """Expliqué en français, affichable tel quel."""


# ---------------------------------------------------------------- fichiers .desktop
_ECHAP = {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}


def _valeur(brut: str) -> str:
    """Échappements des valeurs d'un fichier .desktop : \\s \\n \\t \\r \\\\ (les autres restent tels quels)."""
    out, i = [], 0
    while i < len(brut):
        if brut[i] == "\\" and i + 1 < len(brut):
            out.append(_ECHAP.get(brut[i + 1], brut[i:i + 2]))
            i += 2
        else:
            out.append(brut[i])
            i += 1
    return "".join(out)


def lire_groupes(chemin) -> dict[str, dict[str, str]]:
    """Groupes d'un fichier .desktop ou mimeapps.list ; {} s'il est illisible. La première valeur d'une clé gagne."""
    try:
        texte = Path(chemin).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    out: dict[str, dict[str, str]] = {}
    courant = None
    for l in texte.split("\n"):
        l = l.strip()
        if not l or l.startswith("#"):
            continue
        if l.startswith("[") and l.endswith("]"):
            courant = out.setdefault(l[1:-1], {})
        elif courant is not None and "=" in l:
            k, v = l.split("=", 1)
            courant.setdefault(k.strip(), v.strip())
    return out


def _liste(v: str) -> list[str]:
    return [x.strip() for x in v.split(";") if x.strip()]


def dossiers_donnees() -> list[Path]:
    maison = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    autres = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return list(dict.fromkeys(Path(d) for d in [maison, *autres.split(":")] if d.startswith("/")))


def fichiers_mimeapps() -> list[Path]:
    """Associations, de la plus forte (choix de Smoky) à la plus faible (système)."""
    conf = [os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config"),
            *(os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":")]
    dossiers = [Path(d) for d in conf if d.startswith("/")] + [d / "applications" for d in dossiers_donnees()]
    return [d / n for d in dossiers for n in (f"{BUREAU.lower()}-mimeapps.list", "mimeapps.list")]


def decouper_exec(ligne: str) -> list[str]:
    """Découpe une ligne Exec (déjà désechappée) en arguments. Guillemets doubles seulement ; dedans, « \\ » protège
    \" ` $ et \\ . Aucune variable, aucun « ~ », aucune commande n'est interprétée."""
    args, cur, dedans, commence, i = [], [], False, False, 0
    while i < len(ligne):
        c = ligne[i]
        if dedans:
            if c == "\\" and i + 1 < len(ligne) and ligne[i + 1] in '"`$\\':
                cur.append(ligne[i + 1])
                i += 1
            elif c == '"':
                dedans = False
            else:
                cur.append(c)
        elif c == '"':
            dedans = commence = True
        elif c in " \t\n":
            if commence:
                args.append("".join(cur))
                cur, commence = [], False
        else:
            cur.append(c)
            commence = True
        i += 1
    if dedans:
        raise LancementImpossible("Guillemet non fermé dans la commande de cette appli")
    if commence:
        args.append("".join(cur))
    if not args:
        raise LancementImpossible("Cette appli n'a pas de commande")
    return args


def adresse(chemin: str) -> str:
    """file://… d'un chemin (octets d'origine, même si le nom n'est pas en UTF-8)."""
    return "file://" + quote(os.fsencode(chemin))


SHELLS = ("sh", "bash", "dash", "zsh", "ksh", "fish")


def _code_de_shell(modele: list[str]) -> bool:
    """Le nom du fichier finirait-il dans le code d'un shell ? Où que soit le shell (« nice sh », « --command=sh ») et
    même si ses options sont regroupées (« bash -lc »). Donné en paramètre à part, après le code, il est sans danger."""
    for i, a in enumerate(modele):
        if os.path.basename(a.rpartition("=")[2]) not in SHELLS:
            continue
        for k in range(i + 1, len(modele)):
            if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", modele[k]):
                return any((len(x) > 2 or j == k + 1) and any(f"%{c}" in x for c in "fFuU") for j, x in enumerate(modele))
    return False


def commandes(appli: dict, chemins: list[str]) -> list[list[str]]:
    """Commandes à lancer pour ouvrir `chemins` : une seule si l'appli en accepte plusieurs (%F, %U), sinon une par
    fichier. Sans code de fichier dans Exec, le fichier est ajouté à la fin (comme Plasma)."""
    chemins = [os.path.abspath(c) for c in chemins]
    modele = decouper_exec(appli["exec"])
    if _code_de_shell(modele):
        # « sh -c "outil %f" » (interdit par la spécification) : le nom du fichier deviendrait du code pour ce shell
        raise LancementImpossible("Cette appli passe le nom du fichier à un shell : refusé par sécurité")
    codes = {a[i + 1] for a in modele for i in range(len(a) - 1) if a[i] == "%" and (i == 0 or a[i - 1] != "%")}
    if chemins and not codes & set("fFuU"):
        modele = [*modele, "%F"]
        codes = codes | {"F"}
    lots = [chemins] if not chemins or codes & set("FU") else [[c] for c in chemins]
    out = []
    for lot in lots:
        cmd: list[str] = []
        for a in modele:
            if a in ("%F", "%U"):
                cmd += lot if a == "%F" else [adresse(c) for c in lot]
                continue
            if a == "%i":
                cmd += ["--icon", appli["icon"]] if appli.get("icon") else []
                continue
            if a in ("%f", "%u") and not lot:
                continue
            res, i = [], 0
            while i < len(a):
                if a[i] == "%" and i + 1 < len(a):
                    c = a[i + 1]
                    if c == "%":
                        res.append("%")
                    elif c in "fF":
                        res.append(lot[0] if lot else "")
                    elif c in "uU":
                        res.append(adresse(lot[0]) if lot else "")
                    elif c == "c":
                        res.append(appli.get("name", ""))
                    elif c == "k":
                        res.append(appli.get("fichier", ""))
                    # %d %D %n %N %v %m : abandonnés par la spécification, retirés
                    i += 2
                else:
                    res.append(a[i])
                    i += 1
            texte = "".join(res)
            if texte or a == "" or "%" not in a:
                cmd.append(texte)
        out.append(cmd)
    return out


def lire_appli(chemin, ident="") -> dict | None:
    """Une appli d'après son .desktop, ou None (pas une appli, cachée, d'un autre bureau, programme absent)."""
    import shutil
    g = lire_groupes(chemin).get("Desktop Entry", {})
    if g.get("Type") != "Application" or g.get("Hidden", "").lower() == "true" or not g.get("Exec"):
        return None
    if g.get("OnlyShowIn") and BUREAU not in _liste(g["OnlyShowIn"]) or BUREAU in _liste(g.get("NotShowIn", "")):
        return None
    if g.get("TryExec") and not shutil.which(_valeur(g["TryExec"])):
        return None
    nom = _valeur(g.get("Name[fr_FR]") or g.get("Name[fr]") or g.get("Name") or ident)
    return {"id": ident, "name": nom, "icon": _valeur(g.get("Icon", "")), "exec": _valeur(g["Exec"]),
            "terminal": g.get("Terminal", "").lower() == "true", "mimes": _liste(g.get("MimeType", "")),
            "cachee": g.get("NoDisplay", "").lower() == "true", "chemin": _valeur(g.get("Path", "")),
            "fichier": str(chemin)}


def applis() -> dict[str, dict]:
    """Applis installées, par identifiant (« org.kde.kate.desktop »). Le premier dossier qui porte un identifiant
    gagne : une appli masquée dans le compte (Hidden=true) reste masquée."""
    out: dict[str, dict] = {}
    vus: set[str] = set()
    for base in (d / "applications" for d in dossiers_donnees()):
        for racine, sous, noms in os.walk(base):
            sous.sort()
            for n in sorted(noms):
                if not n.endswith(".desktop"):
                    continue
                f = os.path.join(racine, n)
                ident = os.path.relpath(f, base).replace(os.sep, "-")
                if ident in vus:
                    continue
                vus.add(ident)
                a = lire_appli(f, ident)
                if a:
                    out[ident] = a
    return out


def types_de(chemin: str) -> list[str]:
    """Type du fichier puis ses parents, du plus précis au plus général (text/x-python, text/plain). Le type fourre-tout
    application/octet-stream n'est gardé que s'il est seul."""
    mt = QMimeDatabase().mimeTypeForFile(chemin)
    tous = [mt.name(), *mt.aliases()]
    for t in mt.allAncestors():
        tous.append(t)
    precis = [t for t in dict.fromkeys(tous) if t != "application/octet-stream"]
    return precis or ["application/octet-stream"]


def applis_pour(chemin: str, toutes=False) -> list[dict]:
    """Applis qui savent ouvrir ce fichier, celle par défaut d'abord ; `toutes` : ensuite les autres, par nom."""
    connues = applis()
    assoc = [lire_groupes(f) for f in fichiers_mimeapps()]
    ordre: list[str] = []
    defaut = ""
    for t in types_de(chemin):
        retires: set[str] = set()
        plus: list[str] = []
        for g in assoc:                                    # du plus fort au plus faible
            for i in _liste(g.get("Default Applications", {}).get(t, "")):
                if i in connues and i not in retires:
                    if not defaut:
                        defaut = i
                    plus.append(i)
            plus += [i for i in _liste(g.get("Added Associations", {}).get(t, "")) if i not in retires]
            retires |= set(_liste(g.get("Removed Associations", {}).get(t, "")))
        plus += [i for i, a in connues.items() if t in a["mimes"] and i not in retires]
        ordre += plus
    ids = [i for i in dict.fromkeys(ordre) if i in connues and (not connues[i]["cachee"] or i == defaut)]
    if defaut:
        ids.remove(defaut)
        ids.insert(0, defaut)
    if toutes:
        reste = [i for i, a in connues.items() if i not in ids and not a["cachee"]]
        ids += sorted(reste, key=lambda i: connues[i]["name"].casefold())
    return [{**connues[i], "defaut": i == defaut} for i in ids]


# ---------------------------------------------------------------- programmes : jamais sans confirmation
WINDOWS = ("application/x-ms-dos-executable", "application/x-msdownload", "application/x-msi", "application/x-bat",
           "application/vnd.microsoft.portable-executable", "application/x-ms-shortcut", "application/x-mswinurl")


def nature(chemin: str) -> str:
    """Ce qu'ouvrir ce fichier lancerait : « programme », « raccourci » (.desktop), « windows », « java », ou « » (document).
    Sur une clé exFAT ou NTFS tous les fichiers sont marqués exécutables : le droit seul ne suffit donc pas, on regarde
    aussi le début du fichier (ELF ou « #! »)."""
    try:
        if not stat.S_ISREG(os.stat(chemin).st_mode):
            return ""
    except OSError:
        return ""
    reel = os.path.realpath(chemin)                        # un lien « photo.jpg » vers un programme reste un programme
    bas, types = reel.lower(), types_de(reel)
    if bas.endswith((".desktop", ".kdelnk")) or "application/x-desktop" in types:
        return "raccourci"
    if bas.endswith((".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".lnk")) or any(t in WINDOWS for t in types):
        return "windows"
    if bas.endswith(".jar") or "application/x-java-archive" in types or "application/java-archive" in types:
        return "java"
    if not os.access(chemin, os.X_OK):
        return ""
    try:
        with open(chemin, "rb") as f:
            debut = f.read(4)
    except OSError:                                        # exécutable mais illisible
        return "programme"
    return "programme" if debut[:2] == b"#!" or debut == b"\x7fELF" else ""


def environnement() -> dict[str, str]:
    """Celui de l'appli, sans le PYTHONPATH posé par /usr/bin/smoky-fichiers : il ne regarde pas les autres."""
    env = dict(os.environ)
    env.pop("XDG_ACTIVATION_TOKEN", None)              # celui qui a ouvert Fichiers : déjà utilisé, refusé par KWin
    ici = str(Path(__file__).resolve().parents[1])
    reste = [p for p in env.get("PYTHONPATH", "").split(":") if p and os.path.realpath(p) != ici]
    if reste:
        env["PYTHONPATH"] = ":".join(reste)
    else:
        env.pop("PYTHONPATH", None)
    return env


def _demarrer(cmd: list[str], dossier: str, popen=None):
    import subprocess
    popen = popen or subprocess.Popen
    try:
        # liste d'arguments, shell=False : rien n'est réinterprété
        popen(cmd, cwd=dossier if dossier and os.path.isdir(dossier) else None, env=environnement(), stdin=subprocess.DEVNULL,
              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except FileNotFoundError:
        raise LancementImpossible(f"Programme introuvable : {cmd[0]}")
    except PermissionError:
        raise LancementImpossible("Ce fichier ne peut pas être exécuté d'ici (droits, ou disque qui l'interdit)")
    except (OSError, ValueError) as e:                     # format d'exécutable inconnu, octet nul…
        raise LancementImpossible(f"Lancement impossible : {getattr(e, 'strerror', None) or e}")


def ouvrir_avec(ident: str, chemins: list[str], popen=None) -> str:
    """Ouvre `chemins` avec l'appli installée `ident` ; renvoie son nom."""
    a = applis().get(ident)
    if a is None:
        raise LancementImpossible("Cette appli n'est plus installée")
    for cmd in commandes(a, chemins):
        _demarrer((["konsole", "-e"] if a["terminal"] else []) + cmd,
                  a["chemin"] or os.path.dirname(os.path.abspath(chemins[0])), popen)
    return a["name"]


def commande_de(chemin: str) -> tuple[list[str], str, str]:
    """(commande, dossier, nom) pour lancer un programme ou un raccourci : montrée dans la confirmation, puis lancée."""
    chemin = os.path.abspath(chemin)
    if nature(chemin) == "raccourci":
        a = lire_appli(os.path.realpath(chemin), os.path.basename(chemin))
        if a is None:
            raise LancementImpossible("Ce raccourci ne lance aucune appli installée")
        return (["konsole", "-e"] if a["terminal"] else []) + commandes(a, [])[0], a["chemin"], a["name"]
    return [chemin], os.path.dirname(chemin), os.path.basename(chemin)


def lancer(chemin: str, popen=None, montree: list[str] | None = None) -> str:
    """Lance un programme ou un raccourci, APRÈS confirmation (main.qml, boîte « Lancer ce programme ? »).
    `montree` : la commande lue dans cette boîte ; si le raccourci a changé depuis, rien n'est lancé."""
    if nature(chemin) not in ("programme", "raccourci"):
        raise LancementImpossible("Ce fichier n'est pas un programme de SMOKY OS")
    cmd, dossier, nom = commande_de(chemin)
    if montree is not None and cmd != montree:
        raise LancementImpossible("Ce raccourci vient de changer : rien n'a été lancé")
    _demarrer(cmd, dossier, popen)
    return nom
