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


def safe_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name or "fichier")[:120]


# ---------------------------------------------------------------- trousseau

class Keyring:
    def __init__(self):
        self.tool = shutil.which(os.environ.get("SMOKY_SECRET_TOOL", "secret-tool"))

    @property
    def available(self):
        return self.tool is not None

    def store(self, site, token) -> bool:
        if not self.tool:
            return False
        r = subprocess.run([self.tool, "store", "--label=SMOKY CAMPUS (Moodle)", "service", "smoky-campus", "site", site],
                           input=token, text=True, capture_output=True, timeout=15)
        return r.returncode == 0

    def lookup(self, site):
        if not self.tool:
            return None
        r = subprocess.run([self.tool, "lookup", "service", "smoky-campus", "site", site],
                           capture_output=True, text=True, timeout=15)
        return r.stdout.strip() or None if r.returncode == 0 else None

    def clear(self, site):
        if self.tool:
            subprocess.run([self.tool, "clear", "service", "smoky-campus", "site", site], capture_output=True, timeout=15)


# ---------------------------------------------------------------- copie hors ligne

class Cache:
    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "cache.json"
        self.data = {}
        try:
            self.data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.data = {}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False))
        tmp.replace(self.path)

    def clear(self):
        self.data = {}
        self.path.unlink(missing_ok=True)

    @property
    def site(self):
        return self.data.get("site", "")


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
    assigns = []
    if courses:
        try:
            for course in m.assignments([c["id"] for c in courses]):
                for a in course.get("assignments", []):
                    assigns.append({"id": a["id"], "course": course.get("fullname", ""), "courseid": course.get("id"),
                                    "name": a.get("name", ""), "due": int(a.get("duedate") or 0),
                                    "cmid": a.get("cmid"), "intro": a.get("intro", "")})
        except AuthError:
            raise
        except Exception:
            assigns = cache.data.get("assignments", [])
    cache.data = {"site": m.site, "fetched": int(time.time()), "user": info.get("fullname", ""),
                  "userid": userid, "sitename": info.get("sitename", ""), "courses": courses,
                  "contents": contents, "grades": grades,
                  "assignments": sorted(assigns, key=lambda a: a["due"] or 1 << 40)}
    cache.save()
    return cache


def local_path(course_name: str, filename: str) -> Path:
    return files_dir() / safe_name(course_name) / safe_name(filename)
