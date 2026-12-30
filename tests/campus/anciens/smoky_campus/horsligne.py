"""SMOKY CAMPUS — où est rangé chaque fichier de cours, et dans quelle version (v1.21).

telechargements.json, à part de cache.json (une version plus ancienne de Campus l'ignore : retour arrière ostree), garde
pour chaque fichier de la Moodle son nom sur le PC et la version reçue :
- deux fichiers du même nom dans un cours : le premier garde son nom, les suivants « sujet (2).pdf », pour toujours,
  même si l'enseignant change l'ordre. Un fichier déjà téléchargé n'est ni déplacé ni retéléchargé ;
- l'enseignant remplace un fichier : la date ou la taille annoncées ne sont plus celles de la version reçue ;
- un fichier annoté n'est jamais écrasé : gardé à côté si la version de l'enseignant a vraiment changé, laissé en place sinon.
Gardé à la déconnexion, comme les fichiers. Ni jeton, ni adresse complète.
"""

from __future__ import annotations

import functools
import hashlib
import os
import re
import threading
import urllib.parse
from pathlib import Path

from . import store
from .moodle import garder_ancien, partiels

FICHIER = "telechargements.json"


@functools.lru_cache(maxsize=4096)              # relue des dizaines de fois par fichier à chaque affichage d'un cours
def identite(url: str) -> str:
    """Ce qui désigne un fichier sur la Moodle, quels que soient l'ordre, le numéro de révision (il change à chaque
    modification) et le jeton : « 14/mod_folder/content/td1.pdf »."""
    u = urllib.parse.urlsplit(url)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(u.query) if k not in ("token", "forcedownload")]
    m = re.search(r"/(?:tokenpluginfile\.php/[^/]+|pluginfile\.php)(/.+)", u.path)
    chemin = m.group(1) if m else dict(q).get("file", "") if u.path.endswith("pluginfile.php") else ""
    if not chemin:
        return urllib.parse.unquote(u.netloc.rpartition("@")[2] + u.path) + ("?" + urllib.parse.urlencode(sorted(q)) if q else "")
    return re.sub(r"(/mod_[a-z0-9_]+/content/)\d+/", r"\1", urllib.parse.unquote(chemin)).lstrip("/")


def _entier(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _un_seul_nom(nom: str) -> bool:
    return nom not in ("", ".", "..") and "/" not in nom and "\0" not in nom


def _valide(d) -> bool:
    return isinstance(d, dict) and isinstance(d.get("dossiers"), dict) and all(
        isinstance(x, dict) and all(isinstance(e, dict) and isinstance(e.get("nom"), str) and _un_seul_nom(e["nom"])
                                    for e in x.values()) for x in d["dossiers"].values())


def _empreinte(p: Path) -> str:
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class Emplacements:
    def __init__(self):
        self.path = store.data_dir() / FICHIER
        self._d = store.lire_sur(self.path, _valide) or {"version": 1, "dossiers": {}}
        self._verrou = threading.RLock()            # deux téléchargements à la fois, et la fenêtre
        self._change = False

    def enregistrer(self):
        with self._verrou:
            if not self._change:
                return
            try:
                store.ecrire_sur(self.path, self._d, _valide)
                self._change = False
            except OSError:                          # disque plein : réessayé au prochain changement
                pass

    # ------------------------------------------------------------ rangement
    def fichiers(self, cours: str, contenus: list) -> list:
        """Fichiers d'un cours (contenus de la Moodle, dans l'ordre), chacun avec sa place : `dest`."""
        dossier, out = store.safe_name(cours), {}
        for f in contenus:
            if f.get("type") != "file" or not f.get("fileurl"):
                continue
            nom = f.get("filename") or "fichier"
            out.setdefault(identite(f["fileurl"]), {
                "url": f["fileurl"], "name": nom, "size": _entier(f.get("filesize")), "modifie": _entier(f.get("timemodified"))})
        rep = store.files_dir() / dossier
        try:
            presents = set(os.listdir(rep))         # une lecture du dossier, au lieu d'une question par fichier
        except OSError:
            presents = set()
        with self._verrou:
            places = self._d["dossiers"].setdefault(dossier, {}) if out else {}
            self._placer(rep, places, {i: f for i, f in out.items() if i not in places})
            for i, f in out.items():
                f.update(id=i, dossier=dossier, dest=rep / places[i]["nom"])
                if places[i]["nom"] in presents:
                    self._adopter(places[i], f)
        return list(out.values())

    def _placer(self, rep: Path, places: dict, neufs: dict):
        pris = {e["nom"] for e in places.values()}
        groupes = {}
        for i, f in neufs.items():
            groupes.setdefault(store.safe_name(f["name"]), []).append(i)
        suivants = []
        for nom, ids in groupes.items():
            if nom not in pris:
                # déjà sur le PC : à celui dont c'est la taille, sinon au premier (ce que faisait Campus avant la v1.21)
                try:
                    taille = (rep / nom).stat().st_size
                except OSError:
                    taille = -1
                premier = next((i for i in ids if neufs[i]["size"] == taille), ids[0])
                places[premier] = {"nom": nom}
                pris.add(nom)
                ids = [i for i in ids if i != premier]
            suivants += [(i, nom) for i in ids]
        for i, nom in suivants:
            base, ext = os.path.splitext(nom)
            n = 2
            while (libre := f"{base[:110]} ({n}){ext}") in pris or (rep / libre).exists():
                n += 1
            places[i] = {"nom": libre}
            pris.add(libre)
        self._change = self._change or bool(neufs)

    def _adopter(self, e: dict, f: dict):
        """Fichier téléchargé avant la v1.21, de la taille annoncée : c'est cette version-là."""
        if "taille" in e or f["size"] <= 0:
            return
        try:
            if f["dest"].stat().st_size != f["size"]:
                return
        except OSError:
            return
        e.update(taille=f["size"], modifie=f["modifie"])
        self._change = True

    # ------------------------------------------------------------ version
    def etat(self, f: dict) -> str:
        """« absent », « present », « nouvelle » (remplacé par l'enseignant depuis), ou « differe » (d'avant la v1.21,
        d'une autre taille : incomplet, annoté ou dépassé, on ne peut pas savoir)."""
        try:
            taille = f["dest"].stat().st_size
        except OSError:
            return "absent"
        with self._verrou:
            e = self._d["dossiers"][f["dossier"]][f["id"]]
            if "taille" in e:                        # version connue : le fichier du PC peut avoir été annoté
                change = (f["size"] > 0 and f["size"] != e["taille"]) or (e.get("modifie") and f["modifie"] and f["modifie"] != e["modifie"])
                return "nouvelle" if change else "present"
        return "present" if f["size"] in (0, taille) else "differe"

    def ranger(self, f: dict, recu: Path) -> bool:
        """Met le fichier reçu à sa place et note sa version. Vrai si un fichier modifié sur le PC a été gardé à côté."""
        dest, neuf, garde = f["dest"], _empreinte(recu), False
        with self._verrou:
            e = self._d["dossiers"][f["dossier"]][f["id"]]
            try:
                s = dest.stat()
                intact = [s.st_mtime_ns, s.st_size] == e.get("disque")
            except OSError:
                intact = True                        # rien à cette place
            if not intact and e.get("sha256") == neuf:
                recu.unlink()                        # annoté, et l'enseignant n'a pas changé le contenu : rien ne bouge
            else:
                garde = not intact and garder_ancien(dest, recu)
                os.replace(recu, dest)
                s = dest.stat()
                e["disque"] = [s.st_mtime_ns, s.st_size]
            e.update(taille=f["size"] if f["size"] > 0 else dest.stat().st_size, modifie=f["modifie"], sha256=neuf)
            self._change = True
            self.enregistrer()
        return garde


def deja_recu(f: dict) -> int:
    """Octets d'un téléchargement coupé, qui n'auront pas à être repris."""
    part, info = partiels(f["dest"])
    try:
        return part.stat().st_size if info.exists() else 0
    except OSError:
        return 0


def oublier_partiels(rep: Path, sauf=()):
    """Téléchargements coupés de fichiers retirés depuis : ils sont cachés, personne ne les effacerait."""
    garder = {p.name for f in sauf for p in partiels(f["dest"])}
    for p in rep.glob(".*.part*.tmp"):
        if p.name not in garder:
            p.unlink(missing_ok=True)
