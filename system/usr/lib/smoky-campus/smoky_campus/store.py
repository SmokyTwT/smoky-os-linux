"""SMOKY CAMPUS — ce qui est gardé sur le PC.

- Jeton Moodle : dans le trousseau chiffré du système (Secret Service, via `secret-tool`).
  Jamais dans un fichier. Sans trousseau, on reste connecté seulement le temps de la session.
- Copie hors ligne des cours, devoirs et notes : ~/.local/share/smoky-campus/cache.json
- États des devoirs et autres échéances (v1.12) : echeances.json à côté, fichier à part (voir echeances.py)
- Fichiers téléchargés : ~/Documents/SMOKY Campus/<cours>/
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .moodle import AuthError, Moodle


def data_dir() -> Path:
    base = os.environ.get("SMOKY_CAMPUS_DIR")
    if base:
        return Path(base)
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "smoky-campus"


def files_dir() -> Path:
    base = os.environ.get("SMOKY_CAMPUS_FILES")
    return Path(base) if base else Path.home() / "Documents" / "SMOKY Campus"


def sans_inversion(name: str) -> str:
    """Sans les caractères invisibles qui retournent le sens de lecture : « cours[U+202E]fdp.desktop » s'affichait
    « courspotksed.pdf »."""
    return re.sub("[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", name)


def safe_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", sans_inversion(name))
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name or "fichier")[:120]


# ---------------------------------------------------------------- trousseau

class Keyring:
    """Un trousseau verrouillé (KWallet attend son mot de passe) ou en panne vaut un trousseau vide : Campus s'ouvre."""

    def __init__(self):
        self.tool = shutil.which(os.environ.get("SMOKY_SECRET_TOOL", "secret-tool"))

    @property
    def available(self):
        return self.tool is not None

    def store(self, site, token) -> bool:
        if not self.tool:
            return False
        r = self._lancer("store", "--label=SMOKY CAMPUS (Moodle)", "service", "smoky-campus", "site", site, entree=token)
        return r is not None and r.returncode == 0

    def lookup(self, site):
        if not self.tool:
            return None
        r = self._lancer("lookup", "service", "smoky-campus", "site", site)
        return r.stdout.strip() or None if r is not None and r.returncode == 0 else None

    def clear(self, site):
        if self.tool:
            self._lancer("clear", "service", "smoky-campus", "site", site)

    def _lancer(self, *args, entree=None):
        try:
            return subprocess.run([self.tool, *args], input=entree, text=True, capture_output=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return None


# ---------------------------------------------------------------- écriture sûre (cache.json, echeances.json)

def _ecrire(path: Path, data):
    """Écrit `data` (JSON) dans `path` en entier ou pas du tout : fichier .tmp à côté (droits 0600), fsync,
    puis renommage atomique."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, path)


def lire_sur(path: Path, valide=lambda d: isinstance(d, dict)):
    """Contenu JSON de `path`, ou de sa copie `path.bak` si le fichier est absent ou abîmé ; None sinon."""
    for f in (path, path.with_name(path.name + ".bak")):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if valide(d):
            return d
    return None


def ecrire_sur(path: Path, data, valide=lambda d: isinstance(d, dict)):
    """Écriture atomique de `data` ; la version précédente, si elle est lisible, devient `path.bak`
    (une coupure de courant n'emporte jamais les deux)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            ancien = json.loads(path.read_text())
        except (OSError, ValueError):
            ancien = None
        if ancien is not None and valide(ancien):
            _ecrire(path.with_name(path.name + ".bak"), ancien)
    _ecrire(path, data)


def effacer_sur(path: Path):
    for f in (path, path.with_name(path.name + ".bak"), path.with_name(path.name + ".tmp")):
        f.unlink(missing_ok=True)


# ---------------------------------------------------------------- copie hors ligne

class Cache:
    """cache.json : même format qu'en v1.11 (un objet JSON), pour qu'un retour arrière ostree le relise.
    v1.12 : écriture sûre (fsync, 0600, copie .bak relue si le fichier est abîmé)."""

    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "cache.json"
        self.data = lire_sur(self.path) or {}

    def save(self):
        ecrire_sur(self.path, self.data)

    def clear(self):
        self.data = {}
        effacer_sur(self.path)
        self.path.with_suffix(".tmp").unlink(missing_ok=True)       # fichier temporaire de la v1.11

    @property
    def site(self):
        return self.data.get("site", "")


def date_sure(v) -> int:
    """Date Unix reçue de la Moodle ; 0 (« sans date ») si elle est absurde (millisecondes, texte, après 2100) : une seule
    faisait échouer toute la liste."""
    try:
        v = int(v or 0)
    except (TypeError, ValueError, OverflowError):
        return 0
    return v if 0 < v < 4_102_444_800 else 0


def devoirs(m: Moodle, courses: list) -> list:
    """Devoirs de ces cours, au format de cache.json, du plus proche au plus lointain (sans date à la fin)."""
    assigns = [{"id": a["id"], "course": course.get("fullname", ""), "courseid": course.get("id"),
                "name": a.get("name", ""), "due": date_sure(a.get("duedate")),
                "cmid": a.get("cmid"), "intro": a.get("intro", "")}
               for course in (m.assignments([c["id"] for c in courses]) if courses else [])
               for a in course.get("assignments", [])]
    return sorted(assigns, key=lambda a: a["due"] or 1 << 40)


def sync(m: Moodle, cache: Cache, log=lambda s: None):
    """Récupère tout ce qu'il faut pour travailler hors ligne. Lève AuthError si le jeton est refusé."""
    info = m.site_info()
    userid = info["userid"]
    log("cours")
    courses = sorted(m.courses(userid), key=lambda c: (-int(c.get("lastaccess") or 0), c.get("fullname", "")))
    contents, grades = {}, {}
    for c in courses:
        cid = str(c["id"])
        log(c.get("shortname") or c.get("fullname", ""))
        try:
            contents[cid] = m.contents(c["id"])
        except AuthError:
            raise
        except Exception:
            contents[cid] = cache.data.get("contents", {}).get(cid, [])
        try:
            grades[cid] = m.grades(c["id"], userid)
        except AuthError:
            raise
        except Exception:
            grades[cid] = cache.data.get("grades", {}).get(cid, [])
    try:
        assigns = devoirs(m, courses)
    except AuthError:
        raise
    except Exception:
        assigns = cache.data.get("assignments", [])
    cache.data = {"site": m.site, "fetched": int(time.time()), "user": info.get("fullname", ""),
                  "userid": userid, "sitename": info.get("sitename", ""), "courses": courses,
                  "contents": contents, "grades": grades, "assignments": assigns}
    cache.save()
    return cache


def espace_libre(path: Path) -> int:
    """Octets libres sur le disque qui recevra `path` (premier dossier existant en remontant)."""
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


def local_path(course_name: str, filename: str) -> Path:
    return files_dir() / safe_name(course_name) / safe_name(filename)
