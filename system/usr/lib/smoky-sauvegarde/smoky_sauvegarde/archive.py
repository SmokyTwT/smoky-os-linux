"""SMOKY Sauvegarde — l'archive : écrire, relire, lister, garder les dernières.

Une archive est un .zip ordinaire (elle s'ouvre partout, même sans SMOKY OS), NON CHIFFRÉ :
    <appli>/<chemin>      les fichiers
    LISEZ-MOI.txt         quoi en faire
    manifeste.json        date, et pour chaque fichier : taille, date, SHA-256 ; ce qui a été laissé de côté
Le commentaire du zip est le SHA-256 du manifeste.

Une copie n'est « bonne » que relue : écrite sous un nom provisoire (caché, en .tmp), fsync, cache du noyau vidé, relue en
entier avec ses sommes, et seulement alors renommée. Une clé s'use : une fois par semaine, sur secteur, le passage du
minuteur relit en plus la sauvegarde relue il y a le plus longtemps (relire_une). Une coupure ne laisse qu'un .tmp,
jamais listé, effacé au passage suivant. Ne sont effacés que les fichiers faits par ce compte (identifiant dans le manifeste ou dans le nom provisoire).
"""
from __future__ import annotations

import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import struct
import time
import zipfile
import zlib
from datetime import datetime
from pathlib import Path

from . import sources
from .sources import NOMS, Erreur, Fichier

FORMAT = 1
CREATEUR = "smoky-sauvegarde"
DOSSIER = "SMOKY Sauvegardes"
NOM = re.compile(r"SMOKY-\d{4}-\d\d-\d\d-\d{6}(?:-\d+)?\.zip")
MANIFESTE, LISEZMOI = "manifeste.json", "LISEZ-MOI.txt"
BLOC = 1 << 20
MAX_MANIFESTE = 64 << 20
MAX_PETIT = 256 << 20          # tout sauf les PDF se lit d'un bloc, en mémoire
MAX_TOTAL = 256 << 30          # au-delà, une archive ment sur son contenu
BATTERIE_BASSE = 40            # % : en dessous et débranché, la sauvegarde automatique attend le lendemain
GARDER = 10
RELIRE = 7                     # jours entre deux relectures d'une sauvegarde déjà faite, au passage du minuteur
ABIMEE = (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, ValueError, KeyError, TypeError,
          AttributeError, struct.error, RecursionError)

TEXTE = """SMOKY OS : sauvegarde des applis (Notes, Budget, Planner, Campus, réglages), faite le {quand}.

Cette archive N'EST PAS CHIFFRÉE : toute personne qui l'a peut la lire.
Pour la remettre en place : SMOKY Helper, carte « Sauvegarde », ou dans un terminal :
    smoky-sauvegarde restaurer "{nom}"
Sans SMOKY OS, c'est un .zip ordinaire : les PDF et les fichiers .json s'ouvrent avec n'importe quel outil.

N'y sont pas :
{exclus}
"""


# ---------------------------------------------------------------- réglages, état, verrou

def lire_json(p: Path) -> dict:
    try:
        d = json.loads(p.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def ecrire_json(p: Path, d: dict):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)
    fsync_dossier(p.parent)


def fsync_dossier(d: Path):
    """Rend un renommage durable. Certains systèmes de fichiers (clés, FUSE) ne savent pas le faire : sans gravité."""
    try:
        fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
    except OSError as e:
        if e.errno in (errno.EINVAL, errno.EACCES):
            return
        raise
    try:
        os.fsync(fd)
    except OSError as e:
        if e.errno not in (errno.EINVAL, errno.ENOTSUP):
            raise
    finally:
        os.close(fd)


def chemin_reglages() -> Path:
    return sources.config() / "smoky/sauvegarde.json"


def chemin_etat() -> Path:
    return sources.etat() / "smoky/sauvegarde.json"


def lien_dossier() -> Path:
    """Lien vers le dossier choisi : la condition systemd du minuteur le suit (clé absente = lien cassé = rien lancé)."""
    return sources.config() / "smoky/sauvegarde-dossier"


def reglages() -> dict:
    c = lire_json(chemin_reglages())
    if not re.fullmatch(r"[0-9a-f]{12}", str(c.get("identifiant", ""))):
        c["identifiant"] = secrets.token_hex(6)
        ecrire_json(chemin_reglages(), c)
    c["dossier"] = str(c.get("dossier") or "")
    c["montage"] = str(c.get("montage") or "")
    c["auto"] = c.get("auto") is True
    g = c.get("garder")
    c["garder"] = min(100, max(2, g)) if isinstance(g, int) and not isinstance(g, bool) else GARDER
    return c


class Occupe(Erreur):
    """Une autre sauvegarde ou restauration tourne."""


@contextlib.contextmanager
def verrou():
    """Une seule sauvegarde ou restauration à la fois (minuteur, Helper, terminal)."""
    p = sources.etat() / "smoky/sauvegarde.lock"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Occupe("une sauvegarde ou une restauration est déjà en cours") from None
        yield


@contextlib.contextmanager
def verrou_planner(attente=45.0):
    """Verrou de Planner (planner.lock), que prennent l'appli, les widgets et les rappels avant d'écrire."""
    base = sources.racine("planner")
    if not base.is_dir():
        yield
        return
    with open(base / "planner.lock", "w") as f:
        limite = time.monotonic() + attente
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > limite:
                    raise Erreur("Planner met à jour l'emploi du temps : réessaie dans une minute") from None
                time.sleep(0.2)
        yield


def en_clair(e: OSError, ou="le dossier de sauvegarde") -> str:
    n = e.errno
    if n in (errno.ENOSPC, errno.EDQUOT):
        return f"plus assez de place dans {ou}"
    if n == errno.EFBIG:
        return "archive trop grosse pour cette clé (4 Go au plus en FAT32) : formate-la en exFAT ou choisis un autre dossier"
    if n == errno.EROFS:
        return f"{ou} est en lecture seule"
    if n in (errno.EACCES, errno.EPERM):
        return f"pas le droit d'écrire dans {ou}"
    if n in (errno.EIO, errno.ENODEV, errno.ENXIO, errno.ENOTCONN, errno.ESTALE, errno.ENOENT, errno.ESHUTDOWN,
             errno.ENOMEDIUM):
        return "la clé ou le disque a été retiré, ou ne répond plus"
    return f"erreur du disque ({e.strerror or n})"


# ---------------------------------------------------------------- dossier de destination

def montages() -> list[tuple[str, str, str]]:
    """[(périphérique, point de montage, type)] de /proc/self/mounts (SMOKY_MOUNTS pour les tests)."""
    decode = lambda t: re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), t)
    try:
        lignes = Path(os.environ.get("SMOKY_MOUNTS", "/proc/self/mounts")).read_text(errors="replace").splitlines()
    except OSError:
        return []
    return [(decode(c[0]), decode(c[1]), c[2])
            for c in (l.split(" ") for l in lignes) if len(c) >= 3]


def montage_de(p) -> tuple[str, str, str]:
    p = os.path.realpath(p)
    trouve = ("", "/", "")
    for m in montages():
        if (p == m[1] or p.startswith(m[1].rstrip("/") + "/")) and len(m[1]) >= len(trouve[1]):
            trouve = m
    return trouve


def amovible(point: str) -> bool:
    """Clé ou carte montée pour ce compte (SMOKY_MEDIAS remplace ces dossiers dans les tests)."""
    return point.startswith(tuple(os.environ.get("SMOKY_MEDIAS", "/run/media/:/media/").split(":")))


def monte(point: str) -> bool:
    return any(m[1] == point for m in montages())


def cles() -> list[dict]:
    """Clés USB, cartes microSD et disques externes montés où l'on peut écrire."""
    vus, sortie = set(), []
    for _, point, _ in montages():
        if amovible(point) and point not in vus and os.access(point, os.W_OK):
            vus.add(point)
            sortie.append({"nom": Path(point).name, "chemin": point})
    return sortie


def dossier_defaut() -> Path:
    return Path.home() / "Documents" / DOSSIER


def destination(c: dict, creer=False) -> Path:
    """Le dossier où sauvegarder. Seul le dossier par défaut est créé au besoin : recréer celui d'une clé débranchée
    écrirait sur le disque interne en laissant croire à une copie sur la clé."""
    if not c["dossier"]:
        d = dossier_defaut()
        if creer:
            d.mkdir(mode=0o700, parents=True, exist_ok=True)
        return d
    d = Path(c["dossier"])
    if c["montage"] and not monte(c["montage"]):
        raise Erreur(f"« {Path(c['montage']).name} » n'est pas branché : branche-le (et ouvre-le dans Fichiers), "
                     "ou choisis un autre dossier")
    if not d.is_dir():
        raise Erreur(f"le dossier « {d} » n'existe plus : choisis-en un autre")
    return d


def choisir(chemin: str) -> dict:
    """Change le dossier (vide : celui par défaut). Dans un dossier existant, on crée « SMOKY Sauvegardes »."""
    c = reglages()
    if chemin:
        p = Path(chemin)
        if not p.is_absolute() or not p.is_dir():
            raise Erreur("ce dossier n'existe pas")
        p = Path(os.path.realpath(p))
        d = p if p.name == DOSSIER else p / DOSSIER
        for appli in ("notes", "budget", "planner", "campus"):
            r = Path(os.path.realpath(sources.racine(appli)))
            if d == r or r in d.parents:
                raise Erreur(f"choisis un dossier en dehors de ceux de {NOMS[appli]}")
        try:
            d.mkdir(mode=0o700, exist_ok=True)
            essai = d / f".SMOKY-{c['identifiant']}-essai.tmp"
            os.close(os.open(essai, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600))
            essai.unlink()
        except OSError as e:
            raise Erreur(en_clair(e, "ce dossier")) from e
        point = montage_de(d)[1]
        c.update(dossier=str(d), montage=point if amovible(point) else "")
    else:
        c.update(dossier="", montage="")
    ecrire_json(chemin_reglages(), c)
    relier(c)
    return c


def relier(c: dict):
    d = Path(c["dossier"]) if c["dossier"] else dossier_defaut()
    if not c["dossier"] and c["auto"]:
        destination(c, creer=True)
    l = lien_dossier()
    if l.is_symlink() and os.readlink(l) == str(d):
        return
    tmp = l.with_name(l.name + ".tmp")
    tmp.unlink(missing_ok=True)
    os.symlink(d, tmp)
    os.replace(tmp, l)


# ---------------------------------------------------------------- écrire

class _Instable(Exception):
    """Une appli a écrit pendant la lecture."""


def tout_lister() -> list[Fichier]:
    return [f for appli in NOMS for f in sources.lister(appli)[0]]


def empreinte(fichiers) -> str:
    h = hashlib.sha256()
    for f in sorted(fichiers, key=lambda f: (f.appli, f.rel)):
        h.update(f"{f.appli}/{f.rel}\0{f.taille}\0{f.mtime_ns}\0".encode())
    return h.hexdigest()


def _pareil(f: Fichier) -> bool:
    try:
        s = os.lstat(f.chemin)
    except OSError:
        return False
    return (s.st_size, s.st_mtime_ns, s.st_ino) == (f.taille, f.mtime_ns, f.inode)


def _ouvrir_lecture(p: Path):
    return os.fdopen(os.open(p, os.O_RDONLY | os.O_NOFOLLOW), "rb")


def _entree(nom: str, mtime: float, tasser=True) -> zipfile.ZipInfo:
    t = time.localtime(mtime)
    i = zipfile.ZipInfo(nom, (min(2107, max(1980, t.tm_year)), *t[1:5], min(59, t.tm_sec)))
    i.compress_type = zipfile.ZIP_DEFLATED if tasser else zipfile.ZIP_STORED      # un PDF est déjà compressé
    i.external_attr = 0o100600 << 16
    return i


def _lire_groupe(appli: str, cahier: str) -> tuple[list, list, list]:
    """Un cahier de Notes ou le dossier d'une autre appli, lu d'un seul tenant : ([(fichier, contenu)] des petits
    fichiers, [PDF], laissés de côté). Relu si l'appli enregistre pendant ce temps (elle remplace ses fichiers un à un)."""
    for essai in range(8):
        fichiers, laisses = sources.lister(appli, cahier)
        gros = [f for f in fichiers if f.rel.endswith(".pdf")]
        try:
            contenus = []
            for f in fichiers:
                if f not in gros:
                    with _ouvrir_lecture(f.chemin) as e:
                        contenus.append((f, e.read()))
            if sources.lister(appli, cahier)[0] == fichiers:
                return contenus, gros, laisses
        except FileNotFoundError:
            pass
        time.sleep(0.1 * (essai + 1))
    raise _Instable


def _remplir(z: zipfile.ZipFile, c: dict, nom: str, quand: datetime) -> tuple[dict, list[Fichier]]:
    m = {"format": FORMAT, "createur": CREATEUR, "identifiant": c["identifiant"], "nom": nom,
         "quand": quand.isoformat(timespec="seconds"), "fichiers": [], "laisses": [], "abimes": [],
         "adresses_retirees": []}
    pris = []

    def noter(f, sha, taille):
        m["fichiers"].append({"appli": f.appli, "rel": f.rel, "taille": taille, "mtime": max(0, f.mtime_ns // 10**9),
                              "sha256": sha})

    for appli in NOMS:
        cahiers = sorted({f.rel.split("/")[0] for f in sources.lister(appli)[0] if "/" in f.rel}) if appli == "notes" else []
        for cahier in ["", *cahiers]:
            contenus, gros, laisses = _lire_groupe(appli, cahier)
            m["laisses"] += laisses
            pris += [f for f, _ in contenus] + gros
            for f, brut in contenus:
                retirees = []
                try:
                    if ".json" in f.rel:
                        json.loads(brut)
                        brut, retirees = sources.nettoyer(appli, f.rel, brut)
                except (ValueError, RecursionError):
                    m["abimes"].append(f"{NOMS[appli]} : {f.rel}")
                    if appli in sources.NETTOYEES:
                        m["laisses"].append(f"{NOMS[appli]} : « {f.rel} » est abîmé, impossible d'y chercher un secret")
                        continue
                m["adresses_retirees"] += [r for r in retirees if r not in m["adresses_retirees"]]
                z.writestr(_entree(f"{appli}/{f.rel}", f.mtime_ns / 1e9), brut)
                noter(f, hashlib.sha256(brut).hexdigest(), len(brut))
            for f in gros:
                h, n = hashlib.sha256(), 0
                with _ouvrir_lecture(f.chemin) as e, z.open(_entree(f"{appli}/{f.rel}", f.mtime_ns / 1e9, False), "w",
                                                            force_zip64=f.taille > (1 << 31)) as s:
                    while bloc := e.read(BLOC):
                        h.update(bloc)
                        n += len(bloc)
                        s.write(bloc)
                if not _pareil(f) or n != f.taille:
                    raise _Instable
                noter(f, h.hexdigest(), n)
    z.writestr(_entree(LISEZMOI, quand.timestamp()), TEXTE.format(
        quand=quand.strftime("%d/%m/%Y à %H:%M"), nom=nom, exclus="\n".join("  - " + x for x in sources.EXCLUS)))
    brut = json.dumps(m, ensure_ascii=False, indent=1).encode()
    z.writestr(_entree(MANIFESTE, quand.timestamp()), brut)
    z.comment = hashlib.sha256(brut).hexdigest().encode()
    return m, pris


def _nom_libre(d: Path, quand: datetime) -> str:
    base = quand.strftime("SMOKY-%Y-%m-%d-%H%M%S")
    n, nom = 2, f"{base}.zip"
    while os.path.lexists(d / nom):
        nom = f"{base}-{n}.zip"
        n += 1
    return nom


def faire(auto=False) -> dict:
    """Fait une sauvegarde. Renvoie {nom, dossier, taille, fichiers, laisses…} ou {saute: raison} (automatique)."""
    try:
        return _decider(auto)
    except Occupe as e:
        if auto:                         # la copie se fait déjà, à la main : pas une panne à annoncer
            return {"saute": str(e)}
        raise
    except OSError as e:
        raise Erreur("sauvegarde interrompue : " + en_clair(e) + ". Les anciennes sauvegardes n'ont pas bougé") from e


def _decider(auto: bool) -> dict:
    from . import restauration
    with verrou():
        c = reglages()
        if auto and not c["auto"]:
            return {"saute": "la sauvegarde automatique est désactivée"}
        if auto and batterie_basse():
            return {"saute": f"batterie sous {BATTERIE_BASSE} %, sans chargeur"}
        if restauration.interrompue():
            raise Erreur("une restauration a été interrompue : annule-la d'abord (« Annuler la restauration »)")
        try:
            d = destination(c, creer=True)
        except Erreur as e:
            if auto:
                return {"saute": str(e)}
            raise
        r = _faire_ou_sauter(c, d, auto)
        if auto and (mauvaise := relire_une(c, d)):
            if "saute" in r and mauvaise["nom"] == (lire_json(chemin_etat()).get("reussie") or {}).get("nom"):
                r = _faire(c, d)         # la seule copie de l'état actuel était perdue
            r["mauvaise"] = mauvaise
        return r


def _faire_ou_sauter(c: dict, d: Path, auto: bool) -> dict:
    fichiers = tout_lister()
    if not fichiers:
        if auto:
            return {"saute": "rien à sauvegarder"}
        raise Erreur("rien à sauvegarder pour l'instant : les applis n'ont encore rien enregistré")
    derniere = lire_json(chemin_etat()).get("reussie") or {}
    if (auto and derniere.get("dossier") == str(d) and derniere.get("empreinte") == empreinte(fichiers)
            and NOM.fullmatch(str(derniere.get("nom"))) and _taille(d / derniere["nom"]) == derniere.get("taille")
            and derniere["nom"] not in _mauvaises(d)):
        return {"saute": "rien n'a changé depuis la dernière sauvegarde"}
    return _faire(c, d)


def _taille(p: Path) -> int | None:
    """None : absent, lien ou fichier spécial."""
    try:
        s = os.lstat(p)
    except OSError:
        return None
    return s.st_size if stat.S_ISREG(s.st_mode) else None


def _faire(c: dict, d: Path) -> dict:
    provisoire = f".SMOKY-{c['identifiant']}-"
    for vieux in d.glob(provisoire + "*.tmp"):          # restes d'une coupure, faits par ce compte
        vieux.unlink(missing_ok=True)
    tmp = d / f"{provisoire}{secrets.token_hex(4)}.tmp"
    quand = datetime.now().astimezone()
    nom = _nom_libre(d, quand)
    fd = os.open(tmp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w+b") as f:
            for essai in range(4):
                f.seek(0)
                f.truncate()
                try:
                    with zipfile.ZipFile(f, "w", compresslevel=6) as z:
                        m, fichiers = _remplir(z, c, nom, quand)
                    break
                except (_Instable, FileNotFoundError):
                    if not d.is_dir():
                        raise OSError(errno.ENODEV, "dossier disparu") from None
                if essai == 3:
                    raise Erreur("une appli enregistre sans arrêt : laisse-la finir, puis réessaie")
                time.sleep(0.5 + essai)
            f.flush()
            os.fsync(f.fileno())
            with contextlib.suppress(OSError):           # relire le disque, pas la mémoire
                os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        try:
            relu = verifier(tmp)
        except Erreur as e:
            if not tmp.exists():
                raise OSError(errno.ENODEV, "clé retirée") from e
            raise Erreur(f"la copie relue n'est pas bonne ({e}) : elle a été jetée. Essaie une autre clé") from e
        if relu != m:
            raise Erreur("la copie relue ne correspond pas : elle a été jetée. Essaie une autre clé")
        if c["montage"] and not monte(c["montage"]):
            raise OSError(errno.ENODEV, "clé retirée")
        os.rename(tmp, d / nom)
        fsync_dossier(d)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise
    taille = (d / nom).stat().st_size
    e = lire_json(chemin_etat())
    e["reussie"] = {"nom": nom, "quand": m["quand"], "dossier": str(d), "taille": taille, "empreinte": empreinte(fichiers)}
    e.pop("echec", None)
    with contextlib.suppress(OSError):       # disque du PC plein, copie sur une clé : elle est bonne, ne pas dire le contraire
        ecrire_json(chemin_etat(), e)
        relier(c)
    # une copie d'un fichier déjà abîmé n'est pas une bonne copie : elle ne pousse aucune ancienne vers la sortie
    effacees = [] if m["abimes"] else _eclaircir(d, nom, c)
    return {"nom": nom, "dossier": str(d), "taille": taille, "fichiers": len(m["fichiers"]), "laisses": m["laisses"],
            "abimes": m["abimes"], "adresses_retirees": m["adresses_retirees"], "effacees": effacees}


def _eclaircir(d: Path, nouvelle: str, c: dict) -> list[str]:
    """Garde les c["garder"] dernières sauvegardes de ce compte, celle qui vient d'être vérifiée comprise (même si
    l'horloge a reculé). Une archive d'un autre PC, illisible ou au manifeste inconnu n'est jamais effacée."""
    miennes = [a for a in liste(d) if a["bonne"] and a["identifiant"] == c["identifiant"] and a["nom"] != nouvelle]
    effacees = []
    for a in miennes[c["garder"] - 1:]:
        with contextlib.suppress(OSError):
            (d / a["nom"]).unlink()
            effacees.append(a["nom"])
    return effacees


# ---------------------------------------------------------------- relire

@contextlib.contextmanager
def ouverte(chemin: Path):
    """Archive ouverte en lecture ; jamais un lien ni un fichier spécial."""
    try:
        f = os.fdopen(os.open(chemin, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb")
    except OSError as e:
        if e.errno == errno.ENOENT:
            raise Erreur("cette sauvegarde n'existe pas (ou plus)") from e
        if e.errno in (errno.ELOOP, errno.EISDIR):
            raise Erreur("ce n'est pas un fichier de sauvegarde") from e
        raise Erreur(en_clair(e, "cette sauvegarde")) from e
    with f:
        try:
            z = zipfile.ZipFile(f)
        except ABIMEE as e:
            raise Erreur("archive abîmée ou incomplète") from e
        except OSError as e:
            raise Erreur(en_clair(e, "cette sauvegarde")) from e
        with z:
            yield z


def manifeste(z: zipfile.ZipFile) -> dict:
    """Manifeste contrôlé : sa somme, chaque chemin permis, et le zip contient exactement ce qu'il annonce."""
    try:
        infos = z.infolist()
        noms = [i.filename for i in infos]
        if MANIFESTE not in noms or z.getinfo(MANIFESTE).file_size > MAX_MANIFESTE:
            raise Erreur("ce n'est pas une sauvegarde de SMOKY OS, ou elle est incomplète")
        brut = z.read(MANIFESTE)
        m = json.loads(brut)
        if m.get("createur") != CREATEUR or not isinstance(m.get("format"), int):
            raise Erreur("ce n'est pas une sauvegarde de SMOKY OS")
        if m["format"] > FORMAT:
            raise Erreur("cette sauvegarde vient d'une version plus récente de SMOKY OS : mets-le à jour d'abord")
        if z.comment != hashlib.sha256(brut).hexdigest().encode():
            raise Erreur("archive abîmée : son sommaire a été modifié")
        datetime.fromisoformat(m["quand"])
        attendus = {LISEZMOI: None, MANIFESTE: None}
        for x in m["fichiers"]:
            if not sources.accepte(x["appli"], x["rel"]):
                raise Erreur(f"archive refusée : chemin interdit ({sources._lisible(str(x['rel']))}). Si elle "
                             "vient d'une version plus récente de SMOKY OS, mets-le à jour d'abord")
            if (not re.fullmatch(r"[0-9a-f]{64}", x["sha256"]) or type(x["taille"]) is not int or x["taille"] < 0
                    or type(x["mtime"]) is not int or not 0 <= x["mtime"] < 1 << 34):
                raise ValueError("fiche illisible")
            attendus[f"{x['appli']}/{x['rel']}"] = x["taille"]
        if len(set(noms)) != len(noms) or len(attendus) != len(m["fichiers"]) + 2 or set(noms) != set(attendus):
            raise Erreur("archive refusée : son contenu ne correspond pas à son sommaire")
        for i in infos:
            if (i.external_attr >> 16) & 0o170000 not in (0, 0o100000) or i.is_dir() or i.flag_bits & 1:
                raise Erreur("archive refusée : elle contient un lien ou un élément spécial")
            if attendus[i.filename] is not None and i.file_size != attendus[i.filename]:
                raise Erreur("archive refusée : taille inattendue")
        if (sum(i.file_size for i in infos) > MAX_TOTAL
                or any(i.file_size > MAX_PETIT for i in infos if not i.filename.endswith(".pdf"))):
            raise Erreur("archive refusée : contenu démesuré")
        for cle in ("laisses", "abimes", "adresses_retirees"):
            if not isinstance(m.get(cle), list) or not all(isinstance(t, str) for t in m[cle]):
                raise ValueError("sommaire illisible")
        return m
    except ABIMEE as e:
        raise Erreur("archive abîmée ou incomplète") from e
    except OSError as e:
        raise Erreur(en_clair(e, "cette sauvegarde")) from e


def lire(z: zipfile.ZipFile, x: dict, vers=None) -> bytes | None:
    """Contenu d'un fichier de l'archive, somme vérifiée ; écrit dans le fichier ouvert `vers` s'il est donné."""
    h, n, morceaux = hashlib.sha256(), 0, []
    try:
        with z.open(f"{x['appli']}/{x['rel']}") as f:
            while bloc := f.read(BLOC):
                n += len(bloc)
                if n > x["taille"]:
                    break
                h.update(bloc)
                if vers is None:
                    morceaux.append(bloc)
                elif vers is not False:
                    vers.write(bloc)
    except ABIMEE as e:
        raise Erreur(f"archive abîmée : « {sources._lisible(x['rel'])} » est illisible") from e
    if n != x["taille"] or h.hexdigest() != x["sha256"]:
        raise Erreur(f"archive abîmée : « {sources._lisible(x['rel'])} » a changé")
    return b"".join(morceaux) if vers is None else None


def verifier(chemin: Path) -> dict:
    """Relit toute l'archive ; renvoie son manifeste, ou lève Erreur."""
    with ouverte(chemin) as z:
        m = manifeste(z)
        try:
            for x in m["fichiers"]:
                lire(z, x, False)
            z.read(LISEZMOI)
        except ABIMEE as e:
            raise Erreur("archive abîmée ou incomplète") from e
        except OSError as e:
            raise Erreur(en_clair(e, "cette sauvegarde")) from e
        return m


def liste(d: Path) -> list[dict]:
    """Archives du dossier, la plus récente en tête. « bonne » : sommaire correct (contenu relu par « verifier »)."""
    sortie, mauvaises = [], _mauvaises(d)
    try:
        entrees = [e for e in os.scandir(d) if NOM.fullmatch(e.name) and e.is_file(follow_symlinks=False)]
    except OSError as e:
        raise Erreur(en_clair(e)) from e
    rang = lambda e: (e.name[:23], int(e.name[24:-4] or 1))      # SMOKY-2026-12-22-193000[-2].zip
    for e in sorted(entrees, key=rang, reverse=True):
        a = {"nom": e.name, "taille": 0, "quand": "", "identifiant": "", "applis": [], "bonne": False}
        try:
            a["taille"] = e.stat(follow_symlinks=False).st_size
            with ouverte(Path(e.path)) as z:
                m = manifeste(z)
            presentes = {x["appli"] for x in m["fichiers"]}
            a.update(quand=m["quand"], identifiant=m.get("identifiant", ""), bonne=True,
                     applis=[NOMS[k] for k in NOMS if k in presentes])
            if e.name in mauvaises:      # sommaire juste, mais contenu trouvé abîmé par la relecture
                a.update(bonne=False, erreur=mauvaises[e.name])
        except (Erreur, OSError) as err:
            a["erreur"] = str(err) if isinstance(err, Erreur) else en_clair(err)
        sortie.append(a)
    return sortie


def retrouver(nom: str) -> Path:
    """« SMOKY-….zip » du dossier choisi, ou chemin d'une archive."""
    if "/" in nom:
        return Path(nom)
    return destination(reglages()) / nom


# ---------------------------------------------------------------- relecture périodique

def _marque(p: Path) -> list[int]:
    s = os.lstat(p)
    return [s.st_size, int(s.st_mtime)]


def _mauvaises(d: Path) -> dict[str, str]:
    """{nom: raison} des sauvegardes de ce dossier trouvées illisibles, tant que c'est le même fichier."""
    sortie = {}
    notees = lire_json(chemin_etat()).get("mauvaises")
    for nom, x in (notees if isinstance(notees, dict) else {}).items():
        with contextlib.suppress(OSError, KeyError, TypeError, IndexError):
            if x["dossier"] == str(d) and NOM.fullmatch(nom) and _marque(d / nom) == x["marque"]:
                sortie[nom] = str(x["raison"])
    return sortie


def _age(iso) -> float:
    """Jours depuis cette date ; infini si elle est illisible ou à venir (horloge corrigée depuis)."""
    try:
        j = (datetime.now().astimezone() - datetime.fromisoformat(iso)).total_seconds() / 86400
    except (TypeError, ValueError):
        return float("inf")
    return j if j >= -1 else float("inf")


def _relire(p: Path) -> str:
    """« » si l'archive est bonne, sinon ce qui ne va pas. Relit le disque, pas la mémoire ; un faux contact n'arrive pas
    deux fois de suite, alors qu'un fichier abîmé le reste."""
    for _ in range(2):
        with contextlib.suppress(OSError):
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            finally:
                os.close(fd)
        try:
            verifier(p)
            return ""
        except (Erreur, OSError) as e:
            raison = str(e) if isinstance(e, Erreur) else en_clair(e)
    return raison


def oublier_mauvaise(nom: str) -> None:
    """Relue en entier à la demande et bonne : elle est de nouveau proposée."""
    e = lire_json(chemin_etat())
    if isinstance(e.get("mauvaises"), dict) and e["mauvaises"].pop(nom, None):
        with contextlib.suppress(OSError):
            ecrire_json(chemin_etat(), e)


def relire_une(c: dict, d: Path) -> dict | None:
    """Relit la sauvegarde de ce PC relue il y a le plus longtemps, au plus une par semaine et jamais sur batterie.
    Renvoie {nom, quand, raison} si elle ne vaut plus rien : elle n'est pas effacée, mais ne compte plus parmi les bonnes."""
    if sur_batterie():
        return None
    e = lire_json(chemin_etat())
    relues = e.get("relues") if isinstance(e.get("relues"), dict) else {}
    if e.get("relecture") and _age(e["relecture"]) < RELIRE:
        return None
    try:
        miennes = [a for a in liste(d) if a["bonne"] and a["identifiant"] == c["identifiant"]]
    except Erreur:
        return None
    # une sauvegarde est relue en entier le jour où elle est faite
    age = {a["nom"]: min(_age(relues.get(a["nom"])), _age(a["quand"])) for a in miennes}
    a = max(miennes, key=lambda a: age[a["nom"]], default=None)
    if a is None or age[a["nom"]] < RELIRE:
        return None
    maintenant = datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        marque, raison = _marque(d / a["nom"]), _relire(d / a["nom"])
    except OSError:
        return None
    if raison and (_taille(d / a["nom"]) is None or (c["montage"] and not monte(c["montage"]))):
        return None                      # clé retirée pendant la relecture : rien à lui reprocher
    e = lire_json(chemin_etat())
    e["relecture"] = maintenant
    e["relues"] = {n: v for n, v in relues.items() if n in age}
    if raison:
        notees = e.get("mauvaises") if isinstance(e.get("mauvaises"), dict) else {}
        e["mauvaises"] = {**{n: x for n, x in notees.items() if n in _mauvaises(d)},
                          a["nom"]: {"dossier": str(d), "marque": marque, "raison": raison}}
    else:
        e["relues"][a["nom"]] = maintenant
    with contextlib.suppress(OSError):
        ecrire_json(chemin_etat(), e)
    return {"nom": a["nom"], "quand": a["quand"], "raison": raison} if raison else None


# ---------------------------------------------------------------- automatique

def _alimentation() -> tuple[list[int], bool]:
    """(niveaux des batteries du PC, chargeur branché). La batterie du stylet (scope = Device) ne compte pas."""
    def lire_(d, n):
        try:
            return (d / n).read_text().strip()
        except OSError:
            return ""
    niveaux, secteur = [], False
    for d in Path(os.environ.get("SMOKY_POWER_SUPPLY", "/sys/class/power_supply")).glob("*"):
        if lire_(d, "scope") == "Device":
            continue
        if lire_(d, "type") == "Battery" and lire_(d, "capacity").isdigit():
            niveaux.append(int(lire_(d, "capacity")))
        elif lire_(d, "type") in ("Mains", "USB") and lire_(d, "online") == "1":
            secteur = True
    return niveaux, secteur


def sur_batterie() -> bool:
    niveaux, secteur = _alimentation()
    return bool(niveaux) and not secteur


def batterie_basse() -> bool:
    """Sur batterie et sous BATTERIE_BASSE %."""
    return sur_batterie() and min(_alimentation()[0]) < BATTERIE_BASSE


def regler_auto(actif: bool) -> dict:
    """Active ou coupe le minuteur de ce compte (désactivé tant qu'on ne le demande pas)."""
    import subprocess
    c = reglages()
    c["auto"] = actif
    relier(c)                            # avant l'activation : la condition du service regarde ce lien
    try:
        r = subprocess.run([os.environ.get("SMOKY_SYSTEMCTL", "systemctl"), "--user", "enable" if actif else "disable",
                            "--now", "smoky-sauvegarde.timer"], capture_output=True, text=True, timeout=20)
        ok = r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if not ok and actif:
        raise Erreur("le minuteur n'a pas pu être activé : rien n'a changé")
    ecrire_json(chemin_reglages(), c)    # coupé : même si systemd refuse, le service ne fera plus rien
    return c


def noter_echec(message: str):
    e = lire_json(chemin_etat())
    e["echec"] = {"quand": datetime.now().astimezone().isoformat(timespec="seconds"), "message": message}
    ecrire_json(chemin_etat(), e)
