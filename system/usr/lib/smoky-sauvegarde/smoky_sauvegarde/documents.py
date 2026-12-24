"""SMOKY Sauvegarde — Documents, Images et Bureau, au choix (rien n'est pris tant qu'on n'a rien choisi).

Une copie en clair, à côté des archives des applis, sur une clé ou un autre disque :
    SMOKY Sauvegardes/Mes dossiers/Documents, Images, Bureau    la dernière copie, fichiers ordinaires
    SMOKY Sauvegardes/Mes dossiers/Anciennes versions/<date>/   ce qui a été remplacé ou supprimé, gardé VERSIONS jours
    SMOKY Sauvegardes/Mes dossiers/index.json                   taille, date et SHA-256 de chaque fichier
Elle se lit partout, même sans SMOKY OS. Les archives (.zip) ne changent pas : une ancienne version de SMOKY OS ignore ce
dossier. Le choix et l'état ont leurs propres fichiers (sauvegarde-documents.json), qu'elle ne réécrit donc jamais.

Seuls les fichiers nouveaux ou modifiés sont copiés (taille et date), par lots : écrits sous un nom provisoire, synchronisés,
relus sur la clé, et seulement alors mis en place. Une coupure ne perd que le lot en cours.
Jamais : lien suivi, fichier caché, secret reconnaissable à son nom, autre disque monté dans un de ces dossiers.
Remettre un fichier n'écrase jamais rien : si celui du PC est différent, la copie est posée à côté.
"""
from __future__ import annotations

import contextlib
import ctypes
import errno
import hashlib
import json
import os
import re
import secrets
import stat
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from . import archive, sources
from .sources import Erreur

DOSSIERS = {"documents": ("Documents", "XDG_DOCUMENTS_DIR", ("Documents",)),
            "images": ("Images", "XDG_PICTURES_DIR", ("Images", "Pictures")),
            "bureau": ("Bureau", "XDG_DESKTOP_DIR", ("Bureau", "Desktop"))}
MIROIR, ANCIENNES, INDEX = "Mes dossiers", "Anciennes versions", "index.json"
VERSIONS = 90                               # jours
LOT_OCTETS, LOT_FICHIERS = 256 << 20, 1000
RESERVE = 64 << 20                          # place toujours laissée libre sur la clé
JOUR = "%Y-%m-%d %Hh%Mm%S"
DATE = re.compile(r"\d{4}-\d\d-\d\d \d\dh\d\dm\d\d")

INUTILES = {"node_modules", "__pycache__", "lost+found", archive.DOSSIER}
JETABLES = re.compile(r"(?i)~\$.*|.*~|.*\.(?:tmp|part|partial|crdownload|lock)|thumbs\.db|desktop\.ini")
# Plus précis que sources.SENSIBLES : « Ressources.pdf » contient « sso », « Secrétariat.pdf » contient « secr »
SENSIBLES = re.compile(r"(?i)(?<![^\W_])(?:mots?[ _-]?de[ _-]?passe|mdp|passwords?|passwd|jetons?|tokens?|secrets?|credentials?"
                       r"|identifiants?|trousseau|keyring)(?![^\W_])|\.(?:key|pem|p12|pfx|gpg|asc|kdbx?|ovpn|ppk|jks|keystore)$"
                       r"|^id_(?:rsa|dsa|ecdsa|ed25519)")
# Noms que ces systèmes de fichiers refusent (clés USB, cartes, disques venus de Windows)
FAT = ("vfat", "msdos", "exfat", "ntfs", "ntfs3", "fuseblk")
INTERDITS = re.compile(r'[<>:"\\|?*]|[. ]$')

EXCLUS = (
    "Fichiers cachés, téléchargements inachevés, fichiers temporaires.",
    "Fichiers dont le nom annonce un secret (mots de passe, clés, coffre KeePassXC) : la copie n'est pas chiffrée. "
    "Copie toi-même un coffre KeePassXC : il est déjà chiffré.",
    "Raccourcis vers d'autres dossiers, et disques branchés dans ces dossiers.",
    "Cahiers de Notes : ils sont déjà dans la sauvegarde des applis.",
)


def chemin_reglages() -> Path:
    return sources.config() / "smoky/sauvegarde-documents.json"


def chemin_etat() -> Path:
    return sources.etat() / "smoky/sauvegarde-documents.json"


def choix() -> list[str]:
    c = archive.lire_json(chemin_reglages()).get("dossiers")
    return [k for k in DOSSIERS if isinstance(c, list) and k in c]


def choisir(cles) -> list[str]:
    inconnus = [k for k in cles if k not in DOSSIERS]
    if inconnus:
        raise Erreur("dossier inconnu : choisis parmi " + ", ".join(DOSSIERS))
    archive.ecrire_json(chemin_reglages(), {"dossiers": [k for k in DOSSIERS if k in cles]})
    return choix()


def racine(cle: str) -> Path | None:
    """Vrai dossier de ce compte (~/.config/user-dirs.dirs : « Images » ou « Pictures » selon la langue du premier
    démarrage). None : absent, ou remis à ~ (c'est ainsi que xdg-user-dirs dit « pas de dossier »)."""
    _, variable, habituels = DOSSIERS[cle]
    maison = Path.home()
    p = None
    with contextlib.suppress(OSError, UnicodeDecodeError):
        for l in (sources.config() / "user-dirs.dirs").read_text().splitlines():
            if m := re.fullmatch(rf'\s*{variable}="(\$HOME(?=/|")|(?=/))((?:[^"\\]|\\.)*)"\s*', l):
                p = Path((str(maison) if m[1] else "") + re.sub(r"\\(.)", r"\1", m[2]))
    if p is None:
        p = next((maison / n for n in habituels if (maison / n).is_dir()), None)
    if p is None or not p.is_dir():
        return None
    p = Path(os.path.realpath(p))
    vraie = Path(os.path.realpath(maison))
    return None if p == vraie or p in vraie.parents else p


# ---------------------------------------------------------------- lire les dossiers

@dataclass(frozen=True)
class Fichier:
    ref: str                # « Images/2026/plage.jpg » : dossier choisi, puis chemin, avec « / »
    chemin: Path
    taille: int
    mtime_ns: int
    inode: int


@dataclass
class Releve:
    fichiers: dict = field(default_factory=dict)        # ref → Fichier
    laisses: list = field(default_factory=list)
    illisibles: list = field(default_factory=list)      # dossiers qu'on n'a pas pu lire : rien n'y est cru supprimé


def _nom_sain(nom: str) -> bool:
    return bool(nom) and nom not in (".", "..") and "/" not in nom and not any(
        ord(c) < 32 or 0x7F <= ord(c) < 0xA0 or 0xD800 <= ord(c) < 0xE000 for c in nom)


def permis(ref) -> bool:
    """Même règle à la copie et au retour : un index trafiqué sur une clé ne peut écrire que là où une vraie copie aurait lu."""
    if not isinstance(ref, str) or len(ref) > 4000:
        return False
    tete, _, reste = ref.partition("/")
    morceaux = reste.split("/")
    return (tete in {v[0] for v in DOSSIERS.values()} and all(_nom_sain(m) and not m.startswith(".") for m in morceaux)
            and not JETABLES.fullmatch(morceaux[-1]) and not any(SENSIBLES.search(m) for m in morceaux)
            and not INUTILES & set(morceaux[:-1]))


def relever(cle: str, autres=(), type_fs="") -> Releve:
    """Ce qu'il y a à copier dans ce dossier. `autres` : dossiers choisis à part (Bureau rangé dans Documents)."""
    r, base, nom = Releve(), racine(cle), DOSSIERS[cle][0]
    if base is None:
        r.illisibles.append(nom)
        r.laisses.append(f"{nom} : ce dossier n'existe pas sur ce PC")
        return r
    a_part = {Path(os.path.realpath(sources.racine("notes")))} | {p for p in map(racine, autres) if p and p != base}
    disque = os.stat(base).st_dev
    pile, casse = [(base, nom)], set()
    while pile:
        d, ref_d = pile.pop()
        try:
            with os.scandir(d) as it:
                entrees = sorted(it, key=lambda e: e.name)
        except OSError:
            r.illisibles.append(ref_d)
            r.laisses.append(f"« {sources._lisible(ref_d)} » : illisible")
            continue
        for e in entrees:
            if e.name.startswith("."):
                continue
            ref = f"{ref_d}/{e.name}"
            dire = lambda pourquoi: r.laisses.append(f"« {sources._lisible(ref)} » : {pourquoi}")
            try:
                s = e.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            except OSError:
                r.illisibles.append(ref)
                dire("illisible")
                continue
            if stat.S_ISLNK(s.st_mode):
                dire("raccourci, pas suivi")
            elif stat.S_ISDIR(s.st_mode):
                if e.name in INUTILES or Path(e.path) in a_part:
                    continue
                if SENSIBLES.search(e.name):
                    dire("peut contenir un secret")
                elif s.st_dev != disque:
                    dire("un autre disque")
                    r.illisibles.append(ref)
                elif not _nom_sain(e.name) or (type_fs in FAT and INTERDITS.search(e.name)):
                    dire("nom refusé par cette clé, renomme-le")
                else:
                    pile.append((Path(e.path), ref))
            elif not stat.S_ISREG(s.st_mode):
                continue
            elif JETABLES.fullmatch(e.name):
                continue
            elif SENSIBLES.search(e.name):
                dire("peut contenir un secret")
            elif not permis(ref) or (type_fs in FAT and INTERDITS.search(e.name)):
                dire("nom refusé par cette clé, renomme-le")
            elif type_fs in FAT and ref.casefold() in casse:
                dire("même nom qu'un autre, aux majuscules près")
            elif type_fs in ("vfat", "msdos") and s.st_size >= 1 << 32:
                dire("plus de 4 Go, trop gros pour cette clé (FAT32)")
            else:
                casse.add(ref.casefold())
                r.fichiers[ref] = Fichier(ref, Path(e.path), s.st_size, s.st_mtime_ns, s.st_ino)
    return r


def _relever_tout(cles, type_fs="") -> Releve:
    tout = Releve()
    for k in cles:
        r = relever(k, [a for a in cles if a != k], type_fs)
        tout.fichiers.update(r.fichiers)
        tout.laisses += r.laisses
        tout.illisibles += r.illisibles
    return tout


# ---------------------------------------------------------------- la copie sur la clé

def _verifier_disque(c: dict, d: Path):
    """Une copie de Documents sur le même disque prendrait le double de place sans protéger d'une panne."""
    if not c["montage"] and archive.montage_de(d)[0] == archive.montage_de(Path.home())[0]:
        raise Erreur("tes documents se copient sur une clé USB, une carte ou un autre disque : choisis-en un d'abord")


def _index(m: Path) -> dict:
    """Index de ce dossier, contrôlé (la clé a pu passer par d'autres mains) ; {} : pas une copie faite par SMOKY."""
    p = m / INDEX
    try:
        with archive._ouvrir_lecture(p) as f:
            brut = f.read(archive.MAX_PETIT + 1)
        d = json.loads(brut) if len(brut) <= archive.MAX_PETIT else {}
        if d.get("createur") != archive.CREATEUR or d.get("format") != 1:
            return {}

        def fiche(x):
            return (type(x["taille"]) is int and x["taille"] >= 0 and type(x["mtime_ns"]) is int
                    and 0 <= x["mtime_ns"] < 1 << 63 and re.fullmatch(r"[0-9a-f]{64}", x["sha256"]))
        d["fichiers"] = {r: x for r, x in d["fichiers"].items() if permis(r) and fiche(x)}
        d["anciennes"] = {r: x for r, x in d["anciennes"].items() if DATE.fullmatch(r.partition("/")[0])
                          and permis(r.partition("/")[2]) and fiche(x)}
        d["identifiant"], d["quand"] = str(d["identifiant"]), str(d["quand"])
        return d
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return {}


def _noms(d: Path) -> list[Path]:
    """« Mes dossiers », « Mes dossiers 2 »… : un par PC (ou par installation) sur la même clé."""
    try:
        trouves = [p for p in d.iterdir() if re.fullmatch(re.escape(MIROIR) + r"(?: \d+)?", p.name)
                   and p.is_dir() and not p.is_symlink()]
    except OSError:
        return []
    return sorted(trouves, key=lambda p: (len(p.name), p.name))


def miroirs(c: dict, d: Path) -> list[tuple[Path, dict]]:
    """Copies lisibles de cette clé : celle de ce PC d'abord, puis la plus récente."""
    l = [(p, i) for p in _noms(d) if (i := _index(p))]
    l.sort(key=lambda x: x[1]["quand"], reverse=True)
    return sorted(l, key=lambda x: x[1]["identifiant"] != c["identifiant"])


def _miroir(c: dict, d: Path) -> tuple[Path, dict]:
    for p, i in miroirs(c, d):
        if i["identifiant"] == c["identifiant"]:
            return p, i
    n, p = 1, d / MIROIR
    while os.path.lexists(p):                # la copie d'un autre PC, ou un dossier inconnu : jamais mélangés
        n += 1
        p = d / f"{MIROIR} {n}"
    p.mkdir(mode=0o700)
    i = {"format": 1, "createur": archive.CREATEUR, "identifiant": c["identifiant"], "quand": "", "fichiers": {}, "anciennes": {}}
    archive.ecrire_json(p / INDEX, i)
    return p, i


def _sur(base: Path, rel: str, creer=False) -> Path:
    """base/rel, sans jamais traverser un lien."""
    p = base
    *dossiers, nom = rel.split("/")
    for m in dossiers:
        p = p / m
        if p.is_symlink():
            raise Erreur(f"« {sources._lisible(str(p))} » est un raccourci : copie refusée")
        if creer and not p.is_dir():
            p.mkdir(mode=0o700)
    p = p / nom
    if p.is_symlink():
        raise Erreur(f"« {sources._lisible(str(p))} » est un raccourci : copie refusée")
    return p


def _synchroniser(d: Path):
    fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
    try:
        if ctypes.CDLL(None, use_errno=True).syncfs(fd):
            n = ctypes.get_errno()
            raise OSError(n, os.strerror(n))
    finally:
        os.close(fd)


def _empreinte(p: Path) -> str:
    """SHA-256 relu sur le disque, pas en mémoire."""
    with archive._ouvrir_lecture(p) as f:
        with contextlib.suppress(OSError):
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        return hashlib.file_digest(f, "sha256").hexdigest()


def _present(p: Path, x: dict) -> bool:
    try:
        s = os.lstat(p)
    except OSError:
        return False
    return stat.S_ISREG(s.st_mode) and s.st_size == x["taille"]


def _mettre_de_cote(m: Path, index: dict, ref: str, jour: str, sha=""):
    """La copie actuelle de `ref` devient une ancienne version, même si l'index ne la connaît pas : un fichier écrit ou
    corrigé directement sur la clé, depuis un autre PC, n'existe nulle part ailleurs. `sha` : contenu qui prend sa place."""
    x = index["fichiers"].pop(ref, None)
    p = _sur(m, ref)
    try:
        s = os.lstat(p)
    except FileNotFoundError:
        return
    if not x or not _present(p, x) or abs(s.st_mtime - x["mtime_ns"] / 1e9) > 7300:      # FAT : 2 s, ou l'heure d'été
        x = None                             # pas ce que dit l'index : coupure, ou fichier touché sur la clé
        with contextlib.suppress(OSError):   # illisible : gardé quand même, sans fiche
            if stat.S_ISREG(s.st_mode):
                x = {"taille": s.st_size, "mtime_ns": max(0, s.st_mtime_ns), "sha256": _empreinte(p)}
        if x and x["sha256"] == sha:
            return
    os.replace(p, _sur(m, f"{ANCIENNES}/{jour}/{ref}", creer=True))
    if x:
        index["anciennes"][f"{jour}/{ref}"] = x
    _elaguer(p.parent, m)


def _elaguer(d: Path, arret: Path):
    """Retire les dossiers devenus vides."""
    while d != arret:
        try:
            d.rmdir()
        except OSError:
            return
        d = d.parent


def _oublier_anciennes(m: Path, index: dict):
    limite = datetime.now() - timedelta(days=VERSIONS)
    for r in list(index["anciennes"]):
        try:
            vieux = datetime.strptime(r.partition("/")[0], JOUR) < limite
        except ValueError:
            vieux = False
        if vieux:
            p = _sur(m, f"{ANCIENNES}/{r}")
            p.unlink(missing_ok=True)
            del index["anciennes"][r]
            _elaguer(p.parent, m)


def _en_pause() -> bool:
    """Jeu ou cours commencé (smoky-notify) : la copie automatique s'arrête après le fichier en cours et reprendra."""
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "smoky-notify/pause").exists()


def _a_copier(m: Path, index: dict, r: Releve) -> list[Fichier]:
    connus = index["fichiers"]
    return [f for ref, f in r.fichiers.items() if not (
        (x := connus.get(ref)) and (x["taille"], x["mtime_ns"]) == (f.taille, f.mtime_ns) and _present(m / ref, x))]


def _libre(d: Path) -> int:
    s = os.statvfs(d)
    return s.f_bavail * s.f_frsize


def mesurer() -> dict:
    """Avant de choisir : taille de chaque dossier, ce qui reste à copier, place sur la clé. N'écrit rien."""
    from .app import taille
    c, r = archive.reglages(), {"dossiers": [], "raison": "", "libre": None, "exclus": list(EXCLUS)}
    d, type_fs, index, m = None, "", {"fichiers": {}}, Path("/nulle-part")
    try:
        d = archive.destination(c)
        _verifier_disque(c, d)
        type_fs, r["libre"] = archive.montage_de(d)[2], _libre(d)
        if l := [x for x in miroirs(c, d) if x[1]["identifiant"] == c["identifiant"]]:
            m, index = l[0]
    except Erreur as e:
        r["raison"] = str(e)
    except OSError as e:
        r["raison"] = archive.en_clair(e)
    pris = choix()
    for k, (nom, _, _) in DOSSIERS.items():
        base = racine(k)
        x = {"cle": k, "nom": nom, "present": base is not None, "choisi": k in pris, "fichiers": 0, "taille": 0, "a_copier": 0,
             "laisses": []}
        if base is not None:
            rel = relever(k, [a for a in pris if a != k], type_fs)
            x.update(fichiers=len(rel.fichiers), taille=sum(f.taille for f in rel.fichiers.values()),
                     a_copier=sum(f.taille for f in _a_copier(m, index, rel)), laisses=rel.laisses[:200])
            x["texte"] = f"{taille(x['taille'])}, {len(rel.fichiers)} fichier{'s' if len(rel.fichiers) > 1 else ''}"
        r["dossiers"].append(x)
    return r


def etat() -> dict:
    """Résumé sans parcourir les dossiers."""
    e = archive.lire_json(chemin_etat())
    der, ech = e.get("reussie"), e.get("echec")
    return {"choix": choix(), "derniere": der if isinstance(der, dict) and der.get("quand") else None,
            "echec": ech if isinstance(ech, dict) and ech.get("message") else None}


def noter_echec(message: str):
    e = archive.lire_json(chemin_etat())
    e["echec"] = {"quand": datetime.now().astimezone().isoformat(timespec="seconds"), "message": message}
    archive.ecrire_json(chemin_etat(), e)


def faire(auto=False) -> dict:
    """Met la copie à jour. {copies, octets, fichiers, taille, laisses…}, ou {saute} si rien n'est choisi ou possible."""
    cles = choix()
    if not cles:
        return {"saute": "aucun dossier choisi"}
    try:
        with archive.verrou():
            return _faire(cles, auto)
    except archive.Occupe as e:
        if auto:
            return {"saute": str(e)}
        raise
    except OSError as e:
        raise Erreur("copie de tes documents interrompue : " + archive.en_clair(e, "la clé") + ". Ce qui était déjà copié reste") from e


def _faire(cles, auto: bool) -> dict:
    from .app import taille
    c = archive.reglages()
    if auto and archive.batterie_basse():
        return {"saute": f"batterie sous {archive.BATTERIE_BASSE} %, sans chargeur"}
    try:
        d = archive.destination(c)
    except Erreur as e:
        if auto:                             # clé absente : ce n'est pas une panne
            return {"saute": str(e)}
        raise
    _verifier_disque(c, d)
    r = _relever_tout(cles, archive.montage_de(d)[2])
    m, index = _miroir(c, d)
    for reste in m.glob(".smoky-*.tmp"):
        reste.unlink(missing_ok=True)
    jour = datetime.now().strftime(JOUR)

    def ecrire_index():
        index["quand"] = datetime.now().astimezone().isoformat(timespec="seconds")
        archive.ecrire_json(m / INDEX, index)

    _oublier_anciennes(m, index)
    a_copier = _a_copier(m, index, r)
    besoin, libre = sum(f.taille for f in a_copier), _libre(d)
    if besoin + RESERVE > libre:
        raise Erreur(f"pas assez de place pour tes documents : {taille(besoin)} à copier, {taille(libre)} libres. Rien n'a été "
                     f"copié. Vide « {m.name} › {ANCIENNES} », choisis moins de dossiers ou une clé plus grande")
    # retirés du PC : gardés en ancienne version. Un dossier illisible aujourd'hui n'est pas un dossier vidé.
    tetes = {DOSSIERS[k][0] for k in cles}
    disparus = [ref for ref in index["fichiers"] if ref.partition("/")[0] in tetes and ref not in r.fichiers
                and not any(ref == i or ref.startswith(i + "/") for i in r.illisibles)]
    for ref in disparus:
        _mettre_de_cote(m, index, ref, jour)
    if disparus:
        ecrire_index()

    lot, copies, octets, arret = [], 0, 0, ""

    def valider():
        """Les fichiers du lot sont sur la clé, relus : ils prennent leur nom, puis l'index suit."""
        nonlocal copies
        if not lot:
            return
        _synchroniser(m)
        for tmp, f, sha in lot:
            if _empreinte(tmp) != sha:
                raise Erreur("un fichier relu sur la clé n'est pas le bon : elle est sans doute abîmée. Essaie une autre clé")
        for tmp, f, sha in lot:
            _mettre_de_cote(m, index, f.ref, jour, sha)
            os.replace(tmp, _sur(m, f.ref, creer=True))
            index["fichiers"][f.ref] = {"taille": f.taille, "mtime_ns": f.mtime_ns, "sha256": sha}
            copies += 1
        _synchroniser(m)
        ecrire_index()
        lot.clear()

    try:
        for n, f in enumerate(a_copier):
            if auto and (_en_pause() or (n % 50 == 0 and archive.batterie_basse())):
                arret = "en pause (jeu, cours ou batterie basse) : la suite à la prochaine sauvegarde"
                break
            tmp = m / f".smoky-{secrets.token_hex(6)}.tmp"
            sha = _copier(f, tmp)
            if sha is None:
                r.laisses.append(f"« {sources._lisible(f.ref)} » : modifié ou retiré pendant la copie, repris la prochaine fois")
                continue
            x = index["fichiers"].get(f.ref)
            if x and x["sha256"] == sha and _present(m / f.ref, x):      # date changée, contenu identique : pas une version de plus
                tmp.unlink()
                index["fichiers"][f.ref] = {**x, "mtime_ns": f.mtime_ns}
                os.utime(_sur(m, f.ref), ns=(f.mtime_ns, f.mtime_ns))
                continue
            lot.append((tmp, f, sha))
            octets += f.taille
            if sum(x.taille for _, x, _ in lot) >= LOT_OCTETS or len(lot) >= LOT_FICHIERS:
                valider()
        valider()
        if c["montage"] and not archive.monte(c["montage"]):
            raise OSError(errno.ENODEV, "clé retirée")
        ecrire_index()
    finally:
        for tmp, _, _ in lot:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
    total = {"fichiers": len(index["fichiers"]), "taille": sum(x["taille"] for x in index["fichiers"].values())}
    if not arret:
        with contextlib.suppress(OSError):
            archive.ecrire_json(chemin_etat(), {"reussie": {"quand": index["quand"], "dossier": str(m), **total}})
    return {"copies": copies, "octets": octets, "retires": len(disparus), "dossier": str(m), "laisses": r.laisses[:200],
            "nb_laisses": len(r.laisses), "arret": arret, **total}


def _copier(f: Fichier, tmp: Path) -> str | None:
    """Copie et rend le SHA-256 ; None si le fichier a bougé ou disparu entre-temps."""
    h, n = hashlib.sha256(), 0
    try:
        e = archive._ouvrir_lecture(f.chemin)
    except OSError as err:
        if err.errno in (errno.ENOENT, errno.ELOOP, errno.EACCES, errno.EPERM, errno.ENOTDIR):
            return None
        raise
    try:
        with e, os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as s:
            while bloc := e.read(archive.BLOC):
                h.update(bloc)
                n += len(bloc)
                s.write(bloc)
        if n != f.taille or not archive._pareil(f):
            tmp.unlink()
            return None
        os.utime(tmp, ns=(f.mtime_ns, f.mtime_ns))
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise
    return h.hexdigest()


# ---------------------------------------------------------------- retrouver et remettre

def _simple(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", t.casefold()) if not unicodedata.combining(c))


def _copies() -> list[tuple[Path, dict]]:
    c = archive.reglages()
    l = miroirs(c, archive.destination(c))
    if not l:
        raise Erreur("aucune copie de tes documents dans ce dossier de sauvegarde")
    return l


def chercher(mot: str, limite=30) -> list[dict]:
    """Fichiers de la copie dont le nom ou le dossier contient tous ces mots ; les plus récents d'abord, puis les anciennes versions."""
    mots, trouves = _simple(mot).split(), []
    if not mots:
        return []
    for m, i in _copies():
        for ancienne, table in ((False, i["fichiers"]), (True, i["anciennes"])):
            for r, x in table.items():
                jour, ref = r.split("/", 1) if ancienne else ("", r)
                if all(t in _simple(ref) for t in mots):
                    trouves.append({"copie": m.name, "ref": f"{ANCIENNES}/{r}" if ancienne else r, "nom": ref.rpartition("/")[2],
                                    "ou": ref.rpartition("/")[0], "taille": x["taille"], "ancienne": ancienne,
                                    "quand": datetime.fromtimestamp(x["mtime_ns"] / 1e9).astimezone().isoformat(timespec="seconds")})
    trouves.sort(key=lambda x: x["quand"], reverse=True)
    return sorted(trouves, key=lambda x: x["ancienne"])[:limite]


def _destination(ref: str) -> tuple[Path, str]:
    """(dossier de ce PC, chemin dedans) pour « Images/2026/plage.jpg »."""
    tete, _, rel = ref.partition("/")
    cle = next(k for k, v in DOSSIERS.items() if v[0] == tete)
    base = racine(cle)
    if base is None:
        raise Erreur(f"le dossier {tete} n'existe pas sur ce PC")
    return base, rel


def _a_cote(p: Path, jour: str) -> Path:
    n, q = 1, p.with_name(f"{p.stem} (copie du {jour}){p.suffix}")
    while os.path.lexists(q):
        n += 1
        q = p.with_name(f"{p.stem} (copie du {jour}, {n}){p.suffix}")
    return q


def _poser(source: Path, x: dict, base: Path, rel: str, a_cote=True) -> tuple[str, Path]:
    """(« remis », « identique », « à côté » ou « gardé », chemin). Ne remplace jamais un fichier existant."""
    dest = _sur(base, rel)
    if os.path.lexists(dest):
        if _present(dest, x) and _empreinte(dest) == x["sha256"]:
            return "identique", dest
        if not a_cote:
            return "gardé", dest
    if not _present(source, x):
        raise Erreur(f"« {sources._lisible(rel)} » n'est plus sur la clé, ou il y a été modifié")
    dest = _sur(base, rel, creer=True)
    tmp = dest.with_name(f".smoky-{secrets.token_hex(6)}.tmp")
    h = hashlib.sha256()
    try:
        with archive._ouvrir_lecture(source) as e, \
                os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as s:
            while bloc := e.read(archive.BLOC):
                h.update(bloc)
                s.write(bloc)
            s.flush()
            os.fsync(s.fileno())
        if h.hexdigest() != x["sha256"]:
            raise Erreur(f"la copie de « {sources._lisible(rel)} » est abîmée sur la clé : rien n'a été remis")
        os.utime(tmp, ns=(x["mtime_ns"], x["mtime_ns"]))
        resultat = "remis"
        jour = datetime.fromtimestamp(x["mtime_ns"] / 1e9).strftime("%d-%m-%Y")
        while True:
            if os.path.lexists(dest):
                dest, resultat = _a_cote(_sur(base, rel), jour), "à côté"
            try:
                os.link(tmp, dest)           # refusé si le nom vient d'être pris : jamais de remplacement
                break
            except FileExistsError:
                continue
            except OSError as err:           # système de fichiers sans liens (exFAT) : le nom vient d'être vu libre
                if err.errno not in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP):
                    raise
                os.rename(tmp, dest)
                break
        archive.fsync_dossier(dest.parent)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
    return resultat, dest


def remettre(ref: str, copie="") -> dict:
    """Remet un fichier de la copie (référence donnée par « chercher »), sans jamais écraser celui du PC."""
    ancienne = ref.startswith(ANCIENNES + "/")
    r = ref[len(ANCIENNES) + 1:] if ancienne else ref
    with archive.verrou():
        for m, i in _copies():
            x = i["anciennes" if ancienne else "fichiers"].get(r)
            if x is None or (copie and m.name != copie):
                continue
            base, rel = _destination(r.partition("/")[2] if ancienne else r)
            try:
                if _libre(base) < x["taille"] + RESERVE:
                    raise OSError(errno.ENOSPC, "plein")
                resultat, dest = _poser(_sur(m, ref), x, base, rel)
            except OSError as e:
                raise Erreur(archive.en_clair(e, "ce PC") + " : rien n'a changé") from e
            return {"resultat": resultat, "chemin": str(dest), "nom": dest.name}
    raise Erreur("ce fichier n'est pas dans la copie (voir « smoky-sauvegarde documents chercher »)")


def tout_remettre(copie="") -> dict:
    """PC neuf : remet tout ce qui manque. Un fichier déjà là, même différent, n'est pas touché."""
    with archive.verrou():
        copies = [x for x in _copies() if x[1]["fichiers"] and (not copie or x[0].name == copie)]
        if not copies:
            raise Erreur("aucune copie de tes documents dans ce dossier de sauvegarde")
        m, i = copies[0]
        bilan = {"copie": m.name, "remis": 0, "identiques": 0, "gardes": 0, "rates": []}
        manque, bases = {}, {}
        for tete in {ref.partition("/")[0] for ref in i["fichiers"]}:
            try:
                bases[tete] = _destination(tete + "/")[0]
            except Erreur as e:
                bilan["rates"].append(str(e))
        for ref, x in i["fichiers"].items():
            base = bases.get(ref.partition("/")[0])
            if base and not os.path.lexists(base / ref.partition("/")[2]):
                manque[base] = manque.get(base, 0) + x["taille"]
        try:
            if manque and sum(manque.values()) + RESERVE > min(_libre(b) for b in manque):
                raise OSError(errno.ENOSPC, "plein")
            for ref, x in i["fichiers"].items():
                base = bases.get(ref.partition("/")[0])
                if base is None:
                    continue
                try:
                    resultat, _ = _poser(_sur(m, ref), x, base, ref.partition("/")[2], a_cote=False)
                except Erreur as e:
                    bilan["rates"].append(str(e))
                    continue
                bilan[{"remis": "remis", "identique": "identiques"}.get(resultat, "gardes")] += 1
        except OSError as e:
            raise Erreur(archive.en_clair(e, "ce PC") + f". Déjà remis : {bilan['remis']} ; rien n'a été écrasé") from e
        bilan["rates"] = bilan["rates"][:50]
        return bilan
