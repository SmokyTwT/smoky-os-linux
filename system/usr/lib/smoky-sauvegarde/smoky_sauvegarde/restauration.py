"""SMOKY Sauvegarde — restaurer : montrer, mettre de côté, remplacer, annuler.

On remplace par morceaux entiers, pour ne jamais mélanger deux époques : un cahier de Notes, tout Budget, tout Planner,
tout Campus, un réglage. Un cahier créé depuis la sauvegarde n'est pas touché.

Déroulement (dans $XDG_DATA_HOME/smoky-sauvegarde/avant/<date>/) :
  1. tout est extrait dans « nouveau/ », sommes vérifiées : une archive abîmée s'arrête ici, rien n'a bougé ;
  2. les fichiers qui vont changer sont copiés dans « avant/ » et relus, puis journal.json est écrit (« en cours ») ;
  3. chaque fichier est remplacé d'un coup (renommage) ; à la première erreur, tout est remis comme avant ;
  4. le journal passe à « fini » : « annuler » remet « avant/ », en mettant de côté à son tour ce qu'il remplace.
Une coupure pendant 3 laisse un journal « en cours » : la sauvegarde s'arrête et « annuler » est proposé.
"""
from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import re
import shutil
import signal
import time
from datetime import datetime
from pathlib import Path

from . import archive, sources
from .sources import NOMS, Erreur

GARDER_AVANT = 3
LIENS = "liens-planner.json"            # Campus : quel devoir de Planner correspond à quelle échéance


def dossier_avant() -> Path:
    return sources.donnees() / "smoky-sauvegarde/avant"


def _sha(contenu: bytes) -> str:
    return hashlib.sha256(contenu).hexdigest()


def _sha_fichier(p: Path) -> str:
    with archive._ouvrir_lecture(p) as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def destination_sure(appli: str, rel: str) -> Path:
    """Chemin réel d'un fichier de l'archive. Refusé si le chemin est interdit ou si un lien se trouve en route
    (un lien posé dans un cahier enverrait l'écriture ailleurs)."""
    if not sources.accepte(appli, rel):
        raise Erreur(f"chemin interdit ({sources._lisible(str(rel))})")
    p = sources.racine(appli)
    for morceau in rel.split("/"):
        p = p / morceau
        if p.is_symlink():
            raise Erreur(f"« {p} » est un lien : restauration refusée")
    return p


def _morceau(appli: str, rel: str) -> str:
    """Ce qui se remplace d'un bloc : un cahier de Notes, un réglage, tout le dossier d'une autre appli."""
    return rel.split("/")[0] if appli == "notes" else rel if appli == "reglages" else ""


def _actuel(p: Path) -> bytes | None:
    try:
        with archive._ouvrir_lecture(p) as f:
            return f.read()
    except FileNotFoundError:
        return None


def _meme_contenu(appli: str, rel: str, a: bytes, b: bytes | None) -> bool:
    """Même contenu, secrets mis à part : l'archive n'en a pas, ce n'est pas une différence à restaurer."""
    try:
        return b is not None and (json.loads(sources.nettoyer(appli, rel, a)[0]) == json.loads(sources.nettoyer(appli, rel, b)[0]))
    except (ValueError, RecursionError):
        return False


def _nom_cahier(rel: str, contenu: bytes | None) -> str:
    try:
        return str(json.loads(contenu or b"")["name"])
    except (ValueError, KeyError, TypeError):
        return rel.split("/")[0]


def _connexions(appli: str, rel: str, contenu: bytes | None, avant: bytes | None) -> list[str]:
    """Comptes dont ce fichier parle et que ce PC ne connaissait pas : leur secret n'est pas dans l'archive (il était dans
    le trousseau de l'autre PC), il faudra se reconnecter. Le trousseau n'est jamais lu ici."""
    if (appli, rel) not in (("campus", "cache.json"), ("reglages", "smoky/nas.json")):
        return []
    cles = ("site",) if appli == "campus" else ("adresse", "utilisateur")

    def compte(brut):
        try:
            d = json.loads(brut or b"{}")
            return tuple(str(d.get(c) or "") for c in cles)
        except (ValueError, AttributeError, RecursionError):
            return ("",) * len(cles)
    voulu = compte(contenu)
    return [] if not voulu[0] or voulu == compte(avant) else ["Campus" if appli == "campus" else "NAS"]


def _rappels(m: dict, resume: dict) -> list[str]:
    """Ce qui reste à faire à la main après la restauration, en toutes lettres (terminal et Helper)."""
    t = []
    if "Campus" in resume["a_reconnecter"]:
        t.append("Campus : reconnecte-toi à la Moodle (la connexion n'est jamais dans la sauvegarde)")
    if "NAS" in resume["a_reconnecter"]:
        t.append("NAS : redonne ton mot de passe (il n'est jamais dans la sauvegarde)")
    if resume["sans_adresse"]:
        t.append("Planner › Importer : redonne l'adresse de " + ", ".join(sources._lisible(n) for n in resume["sans_adresse"])
                 + " ; d'ici là, ces cours ne se mettent plus à jour")
    c = archive.reglages()
    if m.get("identifiant") != c["identifiant"] and not c["auto"]:
        t.append("Sauvegarde automatique : désactivée sur ce PC, à activer si tu la veux")
    return t


def _delier(restaure: bytes, avant: bytes | None, liens: bytes | None) -> bytes | None:
    """Planner restauré seul : liens de Campus (liens-planner.json) sans ceux des devoirs créés depuis la sauvegarde, donc
    retirés par la restauration. Sinon Campus les croirait supprimés par Smoky et ne les remettrait jamais. Un devoir déjà
    absent avant (vraiment supprimé) garde son lien. None : rien à changer."""
    def devoirs(brut):
        return {h["id"] for h in json.loads(brut or b"{}").get("homework", [])}
    try:
        partis = devoirs(avant) - devoirs(restaure)
        d = json.loads(liens or b"{}")
        gardes = {c: x for c, x in d.get("liens", {}).items() if x["id"] not in partis}
        if len(gardes) == len(d.get("liens", {})):
            return None
    except (ValueError, AttributeError, KeyError, TypeError, RecursionError):
        return None                      # fichier abîmé : chaque appli le dira à son ouverture
    return json.dumps({**d, "liens": gardes}, ensure_ascii=False, indent=1).encode()


def _ecrire(p: Path, contenu: bytes) -> None:
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _creer(p) as f:
        f.write(contenu)
        f.flush()
        os.fsync(f.fileno())


def _comparer(z, m: dict, applis, vers: Path | None) -> tuple[list[dict], dict]:
    """Opérations à faire et résumé par appli. Avec `vers`, extrait aussi les nouveaux fichiers dans ce dossier."""
    ops, resume, sans_adresse, a_reconnecter, planner = [], {}, [], [], None
    for appli in NOMS:
        voulus = [x for x in m["fichiers"] if x["appli"] == appli and (not applis or appli in applis)]
        if not voulus:
            continue
        r = resume[appli] = {"appli": appli, "nom": NOMS[appli], "ajoutes": 0, "remplaces": 0, "retires": 0,
                             "identiques": 0, "plus_recents": 0, "cahiers": []}
        noms = {}
        for x in voulus:
            dest = destination_sure(appli, x["rel"])
            petit = not x["rel"].endswith(".pdf")
            contenu = archive.lire(z, x) if petit else None
            avant = _actuel(dest) if petit else None
            if appli == "planner":
                contenu, manque = sources.remettre_adresses(x["rel"], contenu, avant)
                if x["rel"] == "planner.json":
                    sans_adresse = [n for n in manque if n in m["adresses_retirees"]]
            a_reconnecter += _connexions(appli, x["rel"], contenu, avant)
            if x["rel"].endswith("/notebook.json"):
                noms[_morceau(appli, x["rel"])] = _nom_cahier(x["rel"], contenu)
            sha = _sha(contenu) if petit else x["sha256"]
            existe = os.path.lexists(dest)
            sha_avant = (_sha(avant) if petit else _sha_fichier(dest)) if existe else None
            if sha == sha_avant or (appli in sources.NETTOYEES and _meme_contenu(appli, x["rel"], contenu, avant)):
                r["identiques"] += 1
                continue
            if (appli, x["rel"]) == ("planner", "planner.json"):
                planner = (contenu, avant)
            r["remplaces" if existe else "ajoutes"] += 1
            if existe and int(dest.stat().st_mtime) > x["mtime"]:
                r["plus_recents"] += 1
            if vers:
                cible = vers / appli / x["rel"]
                cible.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with _creer(cible) as f:
                    if petit:
                        f.write(contenu)
                    else:
                        archive.lire(z, x, f)
                    f.flush()
                    os.fsync(f.fileno())
            ops.append({"appli": appli, "rel": x["rel"], "avant": sha_avant, "apres": sha, "mtime": x["mtime"]})
        morceaux = {_morceau(appli, x["rel"]) for x in voulus}
        presents = {x["rel"] for x in voulus}
        for f in sources.lister(appli)[0]:
            if _morceau(appli, f.rel) in morceaux and f.rel not in presents:
                destination_sure(appli, f.rel)
                r["retires"] += 1
                ops.append({"appli": appli, "rel": f.rel, "avant": _sha_fichier(f.chemin), "apres": None, "mtime": 0})
        if appli == "notes":
            touches = {_morceau(appli, o["rel"]) for o in ops if o["appli"] == "notes" and "/" in o["rel"]}
            r["cahiers"] = sorted(noms.get(t, t) for t in touches)
    if planner and "campus" not in resume:
        dest = destination_sure("campus", LIENS)
        liens = _actuel(dest)
        nouveaux = _delier(*planner, liens)
        if nouveaux is not None:
            if vers:
                _ecrire(vers / "campus" / LIENS, nouveaux)
            ops.append({"appli": "campus", "rel": LIENS, "avant": _sha(liens), "apres": _sha(nouveaux), "mtime": int(time.time())})
    return ops, {"applis": list(resume.values()), "sans_adresse": sans_adresse,
                 "a_reconnecter": a_reconnecter}


def _creer(p: Path):
    return os.fdopen(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb")


def _resultat(m: dict, chemin: Path, ops, resume: dict) -> dict:
    return {"nom": chemin.name, "quand": m["quand"], "change": len(ops), "rappels": _rappels(m, resume) if ops else [],
            "ouvertes": sources.applis_ouvertes([(o["appli"], o["rel"]) for o in ops]), **resume}


def apercu(chemin: Path, applis=()) -> dict:
    """Ce qu'une restauration changerait. N'écrit rien."""
    try:
        with archive.ouverte(chemin) as z:
            m = archive.manifeste(z)
            ops, resume = _comparer(z, m, applis, None)
        return _resultat(m, chemin, ops, resume)
    except OSError as e:
        raise Erreur(archive.en_clair(e, "cette sauvegarde")) from e


# ---------------------------------------------------------------- journaux

def _journaux() -> list[tuple[Path, dict]]:
    """Restaurations faites, la plus récente en tête."""
    base = dossier_avant()
    dossiers = sorted((d for d in base.iterdir() if d.is_dir() and not d.is_symlink()), reverse=True) if base.is_dir() else []
    return [(d, j) for d in dossiers if (j := archive.lire_json(d / "journal.json")).get("etat")]


def interrompue() -> dict | None:
    return next(({"dossier": str(d), "quand": j["quand"]} for d, j in _journaux() if j["etat"] == "en cours"), None)


def annulable() -> dict | None:
    """La dernière restauration, si elle peut s'annuler ({quand, archive, interrompue})."""
    for _, j in _journaux():
        if j["etat"] == "annule":
            continue
        if j.get("annulation") and j["etat"] == "fini":
            return None
        rappels = j.get("rappels")
        return {"quand": j["quand"], "archive": j["archive"], "interrompue": j["etat"] == "en cours",
                "rappels": rappels if isinstance(rappels, list) else []}
    return None


# ---------------------------------------------------------------- appliquer

@contextlib.contextmanager
def _sans_interruption():
    """Fermer le terminal, Ctrl+C ou l'arrêt de la session n'interrompent pas le remplacement."""
    anciens = {}
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        with contextlib.suppress(ValueError):            # hors du fil principal (tests)
            anciens[s] = signal.signal(s, signal.SIG_IGN)
    try:
        yield
    finally:
        for s, a in anciens.items():
            signal.signal(s, a)


def _poser(source: Path | None, dest: Path, mtime: int):
    """dest devient une copie de source, d'un coup ; source None : dest disparaît (elle est déjà mise de côté)."""
    if source is None:
        dest.unlink(missing_ok=True)
        return
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = dest.with_name(f".smoky-{os.getpid()}.tmp")    # après une coupure : retiré par _sans_restes()
    tmp.unlink(missing_ok=True)
    try:
        with archive._ouvrir_lecture(source) as e, _creer(tmp) as s:
            shutil.copyfileobj(e, s, archive.BLOC)
            s.flush()
            os.fsync(s.fileno())
        if mtime:
            os.utime(tmp, (mtime, mtime))
        os.replace(tmp, dest)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise


def _appliquer(d: Path, ops: list[dict], origine: str, annulation=False, rappels=()) -> None:
    """Étapes 2 à 4 : `d`/nouveau contient déjà les nouveaux fichiers."""
    chemins = [(o["appli"], o["rel"]) for o in ops]

    def fermer():
        ouvertes = sources.applis_ouvertes(chemins)
        if ouvertes:
            raise Erreur("ferme d'abord " + " et ".join(ouvertes) + " : rien n'a changé")

    fermer()
    with (archive.verrou_planner() if any(a == "planner" for a, _ in chemins) else contextlib.nullcontext()):
        for o in ops:
            dest = destination_sure(o["appli"], o["rel"])
            if o["avant"] is None:
                if os.path.lexists(dest):
                    raise Erreur("une appli vient d'enregistrer : rien n'a changé, réessaie")
                continue
            copie = d / "avant" / o["appli"] / o["rel"]
            copie.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            o["mtime_avant"] = int(dest.stat().st_mtime)
            _poser(dest, copie, o["mtime_avant"])
            if _sha_fichier(copie) != o["avant"]:
                raise Erreur("une appli vient d'enregistrer : rien n'a changé, réessaie")
        j = {"format": 1, "quand": datetime.now().astimezone().isoformat(timespec="seconds"), "archive": origine,
             "annulation": annulation, "etat": "en cours", "rappels": list(rappels), "ops": ops}
        fermer()
        # une copie n'est à l'abri que si son nom l'est aussi : sinon une coupure garde le remplacement et perd « avant/ »
        for p, _, _ in os.walk(d / "avant", topdown=False):
            archive.fsync_dossier(Path(p))
        for p in (d, d.parent, d.parent.parent, d.parent.parent.parent):
            archive.fsync_dossier(p)
        with _sans_interruption():
            try:
                archive.ecrire_json(d / "journal.json", j)
            except OSError:                              # rien n'a bougé : ne pas laisser croire à une coupure
                with contextlib.suppress(OSError):
                    (d / "journal.json").unlink(missing_ok=True)
                raise
            try:
                for o in ops:
                    dest = destination_sure(o["appli"], o["rel"])
                    _poser(d / "nouveau" / o["appli"] / o["rel"] if o["apres"] else None, dest, o["mtime"])
                if ouvertes := sources.applis_ouvertes(chemins):      # elle a pu lire les anciens fichiers et les réécrirait
                    raise Erreur(f"{' et '.join(ouvertes)} : ouvert entre-temps, à fermer d'abord")
                for p in {destination_sure(o["appli"], o["rel"]).parent for o in ops}:
                    if p.is_dir():
                        archive.fsync_dossier(p)
                try:
                    archive.ecrire_json(d / "journal.json", {**j, "etat": "fini"})
                except OSError:                          # écrit quand même (seul son fsync a raté) : tout est en place
                    if archive.lire_json(d / "journal.json").get("etat") != "fini":
                        raise
            except (OSError, Erreur) as e:
                raison = archive.en_clair(e, "ton dossier personnel") if isinstance(e, OSError) else str(e)
                try:
                    _remettre(d, ops)
                except (OSError, Erreur):
                    raise Erreur(f"restauration interrompue ({raison}) : libère de la place puis annule-la, "
                                 "tes fichiers d'avant sont à l'abri") from e
                with contextlib.suppress(OSError):       # resté « en cours » : l'annuler ne changera rien
                    archive.ecrire_json(d / "journal.json", {**j, "etat": "annule"})
                raise Erreur(f"restauration impossible ({raison}) : tout a été remis comme avant") from e
    shutil.rmtree(d / "nouveau", ignore_errors=True)


def _sans_restes(ops):
    """Copies provisoires laissées par une coupure à côté des fichiers des applis (un PDF de cours pèse lourd)."""
    for p in {destination_sure(o["appli"], o["rel"]).parent for o in ops}:
        for reste in p.glob(".smoky-*.tmp") if p.is_dir() else ():
            if re.fullmatch(r"\.smoky-\d+\.tmp", reste.name):
                with contextlib.suppress(OSError):
                    reste.unlink()


def _remettre(d: Path, ops):
    for o in ops:
        _poser(d / "avant" / o["appli"] / o["rel"] if o["avant"] else None, destination_sure(o["appli"], o["rel"]),
               o.get("mtime_avant", 0))
    for p in {destination_sure(o["appli"], o["rel"]).parent for o in ops}:
        if p.is_dir():
            archive.fsync_dossier(p)


def _nouveau_dossier() -> Path:
    base = dossier_avant()
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    # le nom donne l'ordre : jamais avant la dernière, même si l'horloge a reculé
    nom = max([datetime.now().strftime("%Y-%m-%d-%H%M%S"), *(p.name[:17] for p in base.iterdir())])
    n = 1
    while True:
        d = base / f"{nom}-{n:04d}"
        try:
            d.mkdir(mode=0o700)
            return d
        except FileExistsError:
            n += 1


def _ranger():
    """Garde les GARDER_AVANT dernières mises de côté ; efface aussi les préparations abandonnées avant tout changement."""
    connus = _journaux()
    garde = {d for d, _ in connus[:GARDER_AVANT]} | {d for d, j in connus if j["etat"] == "en cours"}
    for d in dossier_avant().iterdir():
        if d.is_dir() and not d.is_symlink() and d not in garde:
            shutil.rmtree(d, ignore_errors=True)


def _place(octets: int):
    base = dossier_avant()
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    if shutil.disk_usage(base).free < octets + (32 << 20):
        raise OSError(errno.ENOSPC, "place insuffisante")


def restaurer(chemin: Path, applis=()) -> dict:
    """Remet les données de l'archive. L'état actuel est mis de côté d'abord ; « annuler » le remet."""
    with archive.verrou():
        if interrompue():
            raise Erreur("une restauration a été interrompue : annule-la d'abord")
        try:
            d = None
            try:
                with archive.ouverte(chemin) as z:
                    m = archive.manifeste(z)
                    # nouveaux fichiers, copie de l'état actuel et fichiers provisoires : trois fois la taille au pire
                    _place(3 * sum(x["taille"] for x in m["fichiers"] if not applis or x["appli"] in applis))
                    d = _nouveau_dossier()
                    ops, resume = _comparer(z, m, applis, d / "nouveau")
                res = _resultat(m, chemin, ops, resume)
                if ops:
                    _appliquer(d, ops, chemin.name, rappels=res["rappels"])
            finally:
                if d and not (d / "journal.json").exists():
                    shutil.rmtree(d, ignore_errors=True)
            _ranger()
            return res
        except OSError as e:
            raise Erreur(archive.en_clair(e, "ton dossier personnel") + " : rien n'a changé") from e


def annuler() -> dict:
    """Remet l'état d'avant la dernière restauration (ou d'avant une restauration interrompue)."""
    with archive.verrou():
        # une restauration interrompue d'abord, sinon la dernière
        d, j = next(iter(sorted((x for x in _journaux() if x[1]["etat"] != "annule"),
                                key=lambda x: x[1]["etat"] != "en cours")), (None, None))
        if d is None:
            raise Erreur("aucune restauration à annuler")
        try:
            _sans_restes(j["ops"])
            n = _nouveau_dossier()
            try:
                ops = []
                for o in j["ops"]:
                    dest = destination_sure(o["appli"], o["rel"])
                    actuel = _sha_fichier(dest) if os.path.lexists(dest) else None
                    if actuel == o["avant"]:
                        continue
                    if o["avant"]:
                        source = d / "avant" / o["appli"] / o["rel"]
                        if _sha_fichier(source) != o["avant"]:
                            raise Erreur(f"la copie mise de côté de « {o['rel']} » est abîmée : rien n'a changé")
                        cible = n / "nouveau" / o["appli"] / o["rel"]
                        cible.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                        _poser(source, cible, 0)
                    ops.append({"appli": o["appli"], "rel": o["rel"], "avant": actuel, "apres": o["avant"],
                                "mtime": o.get("mtime_avant", 0)})
                if ops:
                    _appliquer(n, ops, j["archive"], annulation=True)
            finally:
                if not (n / "journal.json").exists():
                    shutil.rmtree(n, ignore_errors=True)
            try:
                archive.ecrire_json(d / "journal.json", {**j, "etat": "annule"})
            except OSError:
                if not ops:                              # sinon tout est déjà remis : ne pas dire « rien n'a changé »
                    raise
            if ops and j["etat"] == "en cours" and j.get("annulation"):
                # une annulation coupée vient d'être défaite : la prochaine « annuler » reprend la restauration elle-même,
                # pas le mélange laissé par la coupure
                with contextlib.suppress(OSError):
                    archive.ecrire_json(n / "journal.json", {**archive.lire_json(n / "journal.json"), "etat": "annule"})
            _ranger()
            return {"annulee": j["archive"], "change": len(ops)}
        except OSError as e:
            raise Erreur(archive.en_clair(e, "ton dossier personnel") + " : rien n'a changé") from e
