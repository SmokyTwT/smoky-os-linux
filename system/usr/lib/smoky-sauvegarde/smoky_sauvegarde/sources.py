"""SMOKY Sauvegarde — ce qui est sauvegardé, où ça se trouve, et ce qui n'entre jamais dans l'archive.

Les dossiers sont ceux que les applis calculent elles-mêmes (mêmes variables, même ordre) :
    notes     SMOKY_NOTES_DIR,   sinon ~/Documents/SMOKY Notes          cahiers, formules, PDF importés, dossiers
    budget    SMOKY_BUDGET_DIR,  sinon $XDG_DATA_HOME/smoky-budget       budget, épargne, comptes
    planner   SMOKY_PLANNER_DIR, sinon $XDG_DATA_HOME/smoky-planner      cours, devoirs, emplois du temps suivis
    campus    SMOKY_CAMPUS_DIR,  sinon $XDG_DATA_HOME/smoky-campus       copie hors ligne des cours, notes, échéances
    reglages  $XDG_CONFIG_HOME (~/.config)                               REGLAGES, fichier par fichier
Dans un dossier d'appli, on prend les formes de fichiers connues (.json, .json.bak, .pdf) et pas une liste de noms :
un fichier ajouté par une version future est sauvegardé sans rien changer ici. Tout le reste est laissé et signalé.

Secrets : le jeton Moodle et le mot de passe du NAS sont dans le trousseau, jamais lus ici. Un fichier au nom sensible
(sso.json, clés…) est refusé, et ceux des applis de NETTOYEES passent par nettoyer() : clés « token », « mot_de_passe »…
retirées, adresses d'emploi du temps contenant une clé personnelle vidées (Moodle authtoken, Google « private-… »).
"""
from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

NOMS = {"notes": "Notes", "budget": "Budget", "planner": "Planner", "campus": "Campus", "reglages": "Réglages"}
REGLAGES = ("smoky/nas.json", "smoky/essais.json", "smoky/nouveautes-vues", "smoky/hz-auto", "smoky/effets-auto",
            "smoky/jeu.conf", "smoky/jeu-par-jeu.conf", "smoky/jeux.json", "smoky-fichiers.json")
FORMES = {
    "notes": re.compile(r"(?:[^/]+/)?[^/]+\.(?:json(?:\.bak)?|pdf)"),
    "budget": re.compile(r"[^/]+\.json(?:\.bak)?"),
    "planner": re.compile(r"[^/]+\.json(?:\.bak)?"),
    "campus": re.compile(r"[^/]+\.json(?:\.bak)?"),
}
# sans intérêt et refaits par les applis : pas même signalés
JETABLES = re.compile(r"(?:.*\.(?:tmp|lock)|rappels\.json|\.directory|\.~lock.*|\.Trash.*)")
SENSIBLES = re.compile(r"(?i)sso|token|jeton|secret|passw|mots?[ _-]?de[ _-]?passe|credential|keyring|trousseau"
                       r"|\.(?:key|pem|p12|pfx|gpg|kdbx)$|^id_(?:rsa|dsa|ecdsa|ed25519)")
CLE_SECRETE = re.compile(r"(?i)token|jeton|passw|passport|mots?_?de_?passe|secret|private_?key|access_?key|api_?key|credential")
PARAMETRE_SECRET = re.compile(r"(?i)token|auth|secret|passw|pwd|api_?key|signature|idical|securi[sz]|^(?:sig|key|cle|k)$")
CHEMIN_SECRET = re.compile(r"/private-|/public-calendars/|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-|(?<![A-Za-z0-9])(?=[A-Za-z]*\d)[A-Za-z0-9]{24,}")
NETTOYEES = ("planner", "campus", "reglages")

EXCLUS = (
    "Jeton Moodle et mot de passe du NAS : ils restent dans le trousseau. Après une restauration sur un autre PC, "
    "reconnecte-toi dans Campus et NAS.",
    "Adresses d'emploi du temps contenant une clé personnelle : les cours sont gardés, l'adresse est à redonner "
    "sur un autre PC.",
    "Fichiers téléchargés par Campus (Documents/SMOKY Campus) : à retélécharger. Ceux que tu as modifiés avec une autre "
    "appli ne sont copiés qu'avec « Mes documents » ; un PDF annoté dans Notes l'est, avec son cahier.",
    "Caches, fichiers temporaires, rappels déjà envoyés, état des synchros du NAS.",
    "Police et réglages de KDE, jeux, et tes autres documents, sauf les dossiers choisis dans « Mes documents ».",
)


class Erreur(Exception):
    """Message en français, montré tel quel."""


def _xdg(variable: str, defaut: str) -> Path:
    return Path(os.environ.get(variable) or Path.home() / defaut)


def donnees() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share")


def config() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config")


def etat() -> Path:
    return _xdg("XDG_STATE_HOME", ".local/state")


def racine(appli: str) -> Path:
    if appli == "notes":
        return Path(os.environ.get("SMOKY_NOTES_DIR") or Path.home() / "Documents" / "SMOKY Notes")
    if appli == "reglages":
        return config()
    return Path(os.environ.get(f"SMOKY_{appli.upper()}_DIR") or donnees() / f"smoky-{appli}")


@dataclass(frozen=True)
class Fichier:
    appli: str
    rel: str            # chemin sous la racine de l'appli, avec « / »
    chemin: Path
    taille: int
    mtime_ns: int
    inode: int


def accepte(appli: str, rel: str) -> bool:
    """Ce chemin a-t-il le droit d'être dans une archive ? Même règle à la sauvegarde et à la restauration : une archive
    piégée ne peut écrire que là où une vraie archive écrirait (jamais « .. », chemin absolu, fichier caché, .desktop…)."""
    if appli not in NOMS or not isinstance(rel, str) or not rel or len(rel) > 1000:
        return False
    morceaux = rel.split("/")
    if any(m in ("", ".", "..") or len(m.encode("utf-8", "replace")) > 255 for m in morceaux):
        return False
    if "\\" in rel or any(ord(c) < 32 or 0x7F <= ord(c) < 0xA0 or 0xD800 <= ord(c) < 0xE000 for c in rel):
        return False
    if appli == "reglages":
        return rel in REGLAGES
    if morceaux[-1].startswith(".") or JETABLES.fullmatch(morceaux[-1]) or SENSIBLES.search(morceaux[-1]):
        return False
    return FORMES[appli].fullmatch(rel) is not None


def lister(appli: str, cahier: str | None = None) -> tuple[list[Fichier], list[str]]:
    """(fichiers à sauvegarder, chemins laissés de côté et pourquoi). Les liens ne sont jamais suivis.
    `cahier` : seulement ce cahier de Notes (« » : seulement les fichiers posés à côté des cahiers)."""
    base = racine(appli)
    pris, laisses = [], []

    def voir(rel: str):
        p = base / rel
        try:
            s = os.lstat(p)
        except FileNotFoundError:
            return
        if stat.S_ISREG(s.st_mode) and accepte(appli, rel):
            pris.append(Fichier(appli, rel, p, s.st_size, s.st_mtime_ns, s.st_ino))
        elif stat.S_ISLNK(s.st_mode):
            laisses.append(f"{NOMS[appli]} : « {_lisible(rel)} » est un lien")
        elif SENSIBLES.search(Path(rel).name):
            laisses.append(f"{NOMS[appli]} : « {_lisible(rel)} » peut contenir un secret")
        elif not JETABLES.fullmatch(Path(rel).name):
            laisses.append(f"{NOMS[appli]} : « {_lisible(rel)} » n'est pas un fichier de l'appli")

    if appli == "reglages":
        for rel in REGLAGES:
            voir(rel)
        return pris, laisses
    try:
        entrees = sorted(os.scandir(base), key=lambda e: e.name)
    except (FileNotFoundError, NotADirectoryError):
        return pris, laisses
    for e in entrees:
        if e.is_dir(follow_symlinks=False) and appli == "notes" and not e.name.startswith("."):
            if cahier in (None, e.name):
                for f in sorted(os.scandir(e.path), key=lambda x: x.name):
                    voir(f"{e.name}/{f.name}")
        elif not cahier:
            voir(e.name)
    return pris, laisses


def _lisible(texte: str) -> str:
    return "".join(c if c.isprintable() else "?" for c in texte)[:120]


# ---------------------------------------------------------------- secrets

def adresse_secrete(url: str) -> bool:
    """Une adresse qui donne accès à elle seule : identifiants, clé en paramètre, ou long code dans le chemin."""
    try:
        u = urlsplit(url)
        parametres = parse_qsl(u.query, keep_blank_values=True)
    except ValueError:
        return True                      # illisible : dans le doute, on ne la garde pas
    return bool(u.username or u.password or CHEMIN_SECRET.search(u.path)
                or any(PARAMETRE_SECRET.search(c) for c, _ in parametres))


def _adresse_sans_cle(url: str) -> str:
    try:
        u = urlsplit(url)
        q = parse_qsl(u.query, keep_blank_values=True)
    except ValueError:
        return ""
    garde = [(c, v) for c, v in q if not PARAMETRE_SECRET.search(c)]
    chemin = re.sub(r"(/tokenpluginfile\.php/)[^/]+", r"\1", u.path)     # Moodle : jeton personnel de fichiers, dans le chemin
    if len(garde) == len(q) and chemin == u.path and not (u.username or u.password):
        return url
    return urlunsplit((u.scheme, u.netloc.rpartition("@")[2], chemin, urlencode(garde), u.fragment))


def _sans_secret(v):
    if isinstance(v, dict):
        return {c: _sans_secret(x) for c, x in v.items() if not CLE_SECRETE.search(str(c))}
    if isinstance(v, list):
        return [_sans_secret(x) for x in v]
    if isinstance(v, str) and "://" in v:
        return re.sub(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s\"'<>]+", lambda m: _adresse_sans_cle(m.group()), v)
    return v


def _places_sans_secret(d: dict) -> dict:
    """telechargements.json de Campus : les clés y sont des noms de cours et de fichiers (« Tokens et secrets », « Mots de
    passe.pdf »), pas des réglages secrets. Seul un fichier désigné par une adresse à clé est retiré."""
    def adresse_a_cle(ident):
        return any(PARAMETRE_SECRET.search(c) for c, _ in parse_qsl(ident.partition("?")[2], keep_blank_values=True))
    return {**_sans_secret({c: x for c, x in d.items() if c != "dossiers"}), "dossiers": {
        cours: {i: _sans_secret(x) for i, x in fichiers.items() if not adresse_a_cle(i)} if isinstance(fichiers, dict) else {}
        for cours, fichiers in d["dossiers"].items()}}


def nettoyer(appli: str, rel: str, contenu: bytes) -> tuple[bytes, list[str]]:
    """(contenu sans secret, emplois du temps dont l'adresse a été retirée). Contenu identique à l'octet près s'il n'y
    avait rien à retirer. ValueError si le fichier est illisible : on ne peut pas dire s'il contient un secret."""
    if appli not in NETTOYEES or ".json" not in rel:
        return contenu, []
    d = json.loads(contenu)
    retirees = []
    propre = json.loads(contenu)
    if appli == "planner" and isinstance(propre, dict):
        for s in propre.get("sources") or []:
            if isinstance(s, dict) and s.get("url") and adresse_secrete(str(s["url"])):
                s["url"] = ""
                retirees.append(str(s.get("name") or "Emploi du temps"))
    elif appli == "campus" and rel.startswith("telechargements.json") and isinstance(propre, dict) \
            and isinstance(propre.get("dossiers"), dict):
        propre = _places_sans_secret(propre)
    else:                                # jamais les notes d'un cours de Planner : un lien Zoom y a besoin de son « pwd »
        propre = _sans_secret(propre)
    if propre == d:
        return contenu, []
    return json.dumps(propre, ensure_ascii=False, indent=1).encode(), retirees


def remettre_adresses(rel: str, contenu: bytes, actuel: bytes | None) -> tuple[bytes, list[str]]:
    """Restauration de Planner : une adresse retirée de l'archive est reprise du fichier actuel (même emploi du temps).
    Renvoie aussi les emplois du temps restés sans adresse."""
    try:
        d = json.loads(contenu)
        sources = [s for s in d.get("sources") or [] if isinstance(s, dict) and not s.get("url")]
    except (ValueError, AttributeError):
        return contenu, []
    connues = {}
    try:
        for s in json.loads(actuel or b"{}").get("sources") or []:
            connues[s.get("id")] = s.get("url") or ""
    except (ValueError, AttributeError):
        pass
    sans, change = [], False
    for s in sources:
        if connues.get(s.get("id")):
            s["url"] = connues[s["id"]]
            change = True
        else:
            sans.append(str(s.get("name") or "Emploi du temps"))
    return (json.dumps(d, ensure_ascii=False, indent=1).encode() if change else contenu), sans


# ---------------------------------------------------------------- applis ouvertes

# v1.28 : Budget, Planner, Fichiers et NAS (v1.32 : Campus) sont des programmes (Rust) ; leurs modules restent reconnus, sans gêner
PROGRAMMES = {"smoky-budget": "budget", "smoky-planner": "planner", "smoky-fichiers": "fichiers", "smoky-nas": "nas",
              "smoky-campus": "campus"}
MODULES = {"notes": "smoky_notes", "budget": "smoky_budget", "planner": "smoky_planner", "campus": "smoky_campus",
           "fichiers": "smoky_fichiers"}
MODULES_REGLAGES = {"smoky/nas.json": ("smoky_nas", "NAS"), "smoky-fichiers.json": ("smoky_fichiers", "Fichiers")}


def _commandes() -> list[list[str]]:
    """Commandes des programmes de ce compte (/proc ; SMOKY_PROC pour les tests)."""
    sortie = []
    for d in Path(os.environ.get("SMOKY_PROC", "/proc")).glob("[0-9]*"):
        try:
            if d.stat().st_uid == os.getuid():
                sortie.append((d / "cmdline").read_bytes().decode("utf-8", "replace").split("\0"))
        except OSError:
            continue
    return sortie


def applis_ouvertes(chemins) -> list[str]:
    """Noms des applis à fermer avant de remplacer ces (appli, rel) : elles réécriraient leur fichier en mémoire.
    Planner sans fenêtre (« --actualiser », « fait », « devoir »…) relit le fichier et prend son verrou : il ne gêne pas."""
    voulus = {}
    for appli, rel in chemins:
        if appli in MODULES:
            voulus[MODULES[appli]] = NOMS[appli]
        elif rel in MODULES_REGLAGES:
            module, nom = MODULES_REGLAGES[rel]
            voulus[module] = nom
    trouves = set()
    # v1.21 : lancées sans fenêtre par le service de session, elles écrivent les fichiers de Campus et de Planner
    fond = bool({"smoky_campus", "smoky_planner"} & set(voulus))
    for argv in _commandes():
        appli = PROGRAMMES.get(os.path.basename(argv[0]))
        if appli and f"smoky_{appli}" in voulus and (len(argv) < 2 or argv[1] in ("", "--ouvrir")
                                                     or appli == "fichiers" and not argv[1].startswith("--")      # son dossier
                                                     or argv[1].startswith("smokycampus:")):               # retour de l'université
            trouves.add(voulus[f"smoky_{appli}"])
        if fond and (appli == "campus" and argv[1:2] == ["--actualiser"] or ("-m", "smoky_campus.auto") in zip(argv, argv[1:])):
            trouves.add("la mise à jour des échéances (une minute)")
        if appli == "nas" and argv[1:2] == ["sync"]:         # la synchro de fond copie les fichiers en cours de remplacement
            trouves.add("la synchro du NAS")
        for avant, arg in zip(argv, argv[1:]):
            module, _, partie = arg.partition(".")
            if avant != "-m" or partie not in ("app", "main"):
                continue
            if module in voulus:
                trouves.add(voulus[module])
            elif module == "smoky_nas" and "sync" in argv:
                trouves.add("la synchro du NAS")
    return sorted(trouves)
