"""SMOKY NOTES — données : cahiers, pages, traits. Aucune dépendance graphique ici.

Un cahier est un dossier dans ~/Documents/SMOKY Notes/ :
    notebook.json        nom, liste des pages (id + fond)
    page-<id>.json       traits de la page
    formules-<id>.json   formules tapées de la page (v1.12) : fichier à part, qu'une version plus ancienne
                         de Notes (retour arrière ostree) ne lit ni ne réécrit, donc ne perd jamais
    source-<n>.pdf       PDF importés (les pages PDF servent de fond à annoter)

Coordonnées : unités « page » d'une feuille A4 de 794 × 1123 (96 points par pouce),
indépendantes du zoom à l'écran.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

PAGE_W, PAGE_H = 794.0, 1123.0
FORMAT = 1


def notes_root() -> Path:
    base = os.environ.get("SMOKY_NOTES_DIR")
    if base:
        return Path(base)
    docs = Path.home() / "Documents"
    return docs / "SMOKY Notes"


# ---------------------------------------------------------------- traits

@dataclass
class Stroke:
    tool: str                 # "stylo" ou "surligneur"
    color: str                # "#rrggbb"
    width: float              # épaisseur de base en unités page
    points: list = field(default_factory=list)   # [(x, y, pression 0..1), …]

    def bbox(self):
        if not self.points:
            return (0.0, 0.0, 0.0, 0.0)
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        m = self.width
        return (min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m)

    def to_json(self):
        return {"t": self.tool, "c": self.color, "w": round(self.width, 2),
                "p": [[round(x, 1), round(y, 1), round(p, 3)] for x, y, p in self.points]}

    @staticmethod
    def from_json(d):
        return Stroke(d.get("t", "stylo"), d.get("c", "#f2f2f4"), float(d.get("w", 2.0)),
                      [tuple(p) for p in d.get("p", []) if len(p) == 3])

    def moved(self, dx, dy):
        return Stroke(self.tool, self.color, self.width, [(x + dx, y + dy, p) for x, y, p in self.points])


def pen_width(base: float, pressure: float, tool: str) -> float:
    """Épaisseur réelle : le surligneur ne dépend pas de la pression, le stylo oui (40 % à 140 %)."""
    if tool == "surligneur":
        return base
    return base * (0.4 + 1.0 * max(0.0, min(1.0, pressure)))


def smooth_points(points, min_dist=0.6):
    """Retire les points trop proches (bruit du stylet) en gardant le premier et le dernier."""
    if len(points) < 3:
        return list(points)
    out = [points[0]]
    for p in points[1:-1]:
        if math.dist(p[:2], out[-1][:2]) >= min_dist:
            out.append(p)
    out.append(points[-1])
    return out


def _seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def stroke_hit(stroke: Stroke, x, y, radius) -> bool:
    """Le point (x, y) touche-t-il le trait (avec la marge de la gomme) ?"""
    x0, y0, x1, y1 = stroke.bbox()
    if x < x0 - radius or x > x1 + radius or y < y0 - radius or y > y1 + radius:
        return False
    pts = stroke.points
    if len(pts) == 1:
        return math.hypot(x - pts[0][0], y - pts[0][1]) <= radius + stroke.width
    for a, b in zip(pts, pts[1:]):
        if _seg_dist(x, y, a[0], a[1], b[0], b[1]) <= radius + stroke.width / 2:
            return True
    return False


def point_in_polygon(x, y, poly) -> bool:
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i][0], poly[i][1]
        xj, yj = poly[j][0], poly[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi:
            inside = not inside
        j = i
    return inside


def lasso_select(strokes, poly, ratio=0.6):
    """Indices des traits dont au moins 60 % des points sont dans le lasso."""
    if len(poly) < 3:
        return []
    chosen = []
    for i, s in enumerate(strokes):
        if not s.points:
            continue
        inside = sum(1 for x, y, _ in s.points if point_in_polygon(x, y, poly))
        if inside / len(s.points) >= ratio:
            chosen.append(i)
    return chosen


# ---------------------------------------------------------------- formules

@dataclass
class Formula:
    """Formule tapée en LaTeX simple, posée sur la page : (x, y) = coin haut-gauche, size = taille du texte."""
    source: str
    x: float
    y: float
    size: float = 28.0
    color: str = "auto"

    def to_json(self):
        return {"src": self.source, "x": round(self.x, 1), "y": round(self.y, 1),
                "s": round(self.size, 1), "c": self.color}

    @staticmethod
    def from_json(d):
        return Formula(str(d.get("src", "")), float(d.get("x", 0.0)), float(d.get("y", 0.0)),
                       float(d.get("s", 28.0)), str(d.get("c", "auto")))

    def moved(self, dx, dy):
        return Formula(self.source, self.x + dx, self.y + dy, self.size, self.color)


def boxes_in_lasso(boxes, poly):
    """Indices des boîtes (x0, y0, x1, y1) dont le centre est dans le lasso."""
    if len(poly) < 3:
        return []
    return [i for i, (x0, y0, x1, y1) in enumerate(boxes) if point_in_polygon((x0 + x1) / 2, (y0 + y1) / 2, poly)]


# ---------------------------------------------------------------- pages et cahiers

PAPERS = ("blanc", "lignes", "quadrillage", "points")


@dataclass
class Page:
    id: str
    background: str = "lignes"     # un des PAPERS, ou "pdf:<fichier>#<numéro de page>"
    strokes: list = field(default_factory=list)
    dirty: bool = False
    formulas: list = field(default_factory=list)

    @property
    def empty(self):
        return not self.strokes and not self.formulas

    @property
    def pdf_source(self):
        m = re.fullmatch(r"pdf:(.+)#(\d+)", self.background)
        return (m.group(1), int(m.group(2))) if m else None


class Notebook:
    def __init__(self, path: Path, name: str, pages=None, paper="lignes"):
        self.path = Path(path)
        self.name = name
        self.paper = paper
        self.pages: list[Page] = pages or []
        self.modified = time.time()

    # -- création / ouverture
    @staticmethod
    def create(name: str, root: Path | None = None, paper="lignes") -> "Notebook":
        root = root or notes_root()
        root.mkdir(parents=True, exist_ok=True)
        base = re.sub(r"[^\w\- ]+", "", name).strip() or "Cahier"
        path = root / base
        n = 2
        while path.exists():
            path = root / f"{base} {n}"
            n += 1
        path.mkdir(parents=True)
        nb = Notebook(path, name, paper=paper)
        nb.add_page()
        nb.save()
        return nb

    @staticmethod
    def open(path: Path) -> "Notebook":
        path = Path(path)
        meta = json.loads((path / "notebook.json").read_text())
        nb = Notebook(path, meta.get("name", path.name), paper=meta.get("paper", "lignes"))
        for p in meta.get("pages", []):
            page = Page(p["id"], p.get("bg", nb.paper))
            f = path / f"page-{page.id}.json"
            if f.exists():
                try:
                    data = json.loads(f.read_text())
                    page.strokes = [Stroke.from_json(s) for s in data.get("strokes", [])]
                except ValueError:
                    # Fichier abîmé : on garde la copie de sécurité si elle existe.
                    bak = f.with_suffix(".json.bak")
                    if bak.exists():
                        data = json.loads(bak.read_text())
                        page.strokes = [Stroke.from_json(s) for s in data.get("strokes", [])]
            page.formulas = Notebook._read_formulas(path / f"formules-{page.id}.json")
            nb.pages.append(page)
        if not nb.pages:
            nb.add_page()
        nb.modified = (path / "notebook.json").stat().st_mtime
        return nb

    @staticmethod
    def _read_formulas(f: Path):
        for candidate in (f, f.with_suffix(".json.bak")):
            if candidate.exists():
                try:
                    data = json.loads(candidate.read_text())
                    return [Formula.from_json(d) for d in data.get("formules", []) if d.get("src")]
                except (ValueError, AttributeError, TypeError):
                    continue          # fichier abîmé : on essaie la copie de sécurité
        return []

    # -- pages
    def add_page(self, background=None, index=None) -> Page:
        page = Page(uuid.uuid4().hex[:10], background or self.paper, dirty=True)
        if index is None:
            self.pages.append(page)
        else:
            self.pages.insert(index, page)
        return page

    def remove_page(self, page: Page):
        if len(self.pages) > 1:
            self.pages.remove(page)
            for f in (self.path / f"page-{page.id}.json", self.path / f"formules-{page.id}.json"):
                if f.exists():
                    f.unlink()

    # -- enregistrement (atomique : fichier temporaire puis renommage, et copie de sécurité)
    @staticmethod
    def _write(path: Path, data):
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        if path.exists():
            path.replace(path.with_suffix(path.suffix + ".bak"))
        tmp.replace(path)

    def save(self, only_dirty=True):
        for page in self.pages:
            if page.dirty or not only_dirty or not (self.path / f"page-{page.id}.json").exists():
                self._write(self.path / f"page-{page.id}.json",
                            {"format": FORMAT, "strokes": [s.to_json() for s in page.strokes]})
                ff = self.path / f"formules-{page.id}.json"
                if page.formulas or ff.exists():
                    self._write(ff, {"format": FORMAT, "formules": [f.to_json() for f in page.formulas]})
                page.dirty = False
        self._write(self.path / "notebook.json", {
            "format": FORMAT, "name": self.name, "paper": self.paper,
            "pages": [{"id": p.id, "bg": p.background} for p in self.pages],
        })
        self.modified = time.time()

    def import_pdf_file(self, pdf: Path, page_count: int, replace_blank=True) -> list[Page]:
        """Copie le PDF dans le cahier et ajoute une page par page du PDF."""
        n = 1
        while (self.path / f"source-{n}.pdf").exists():
            n += 1
        dest = self.path / f"source-{n}.pdf"
        dest.write_bytes(Path(pdf).read_bytes())
        if replace_blank and len(self.pages) == 1 and self.pages[0].empty and not self.pages[0].pdf_source:
            self.pages.clear()
        new = [self.add_page(f"pdf:{dest.name}#{i}") for i in range(page_count)]
        return new


def list_notebooks(root: Path | None = None):
    root = root or notes_root()
    if not root.exists():
        return []
    books = []
    for d in root.iterdir():
        if (d / "notebook.json").exists():
            try:
                meta = json.loads((d / "notebook.json").read_text())
                books.append((d, meta.get("name", d.name), len(meta.get("pages", [])),
                              (d / "notebook.json").stat().st_mtime))
            except (OSError, ValueError):
                continue
    return sorted(books, key=lambda b: -b[3])


# ---------------------------------------------------------------- annuler / rétablir

class History:
    """Pile d'actions : ("ajout", page, trait) · ("suppr", page, [(index, trait)]) ·
    ("deplace", page, idx, dx, dy[, idx_formules]) · ("groupe", page, [actions…]) pour un seul geste de gomme ·
    formules : ("ajout_f", page, formule) · ("suppr_f", page, [(index, formule)]) · ("modif_f", page, i, avant, après)."""

    def __init__(self, limit=300):
        self.undo_stack, self.redo_stack, self.limit = [], [], limit

    def push(self, action):
        self.undo_stack.append(action)
        del self.undo_stack[:-self.limit]
        self.redo_stack.clear()

    @staticmethod
    def _apply(action, reverse):
        kind, page = action[0], action[1]
        if kind == "groupe":
            for sub in (reversed(action[2]) if reverse else action[2]):
                History._apply(sub, reverse)
            return page
        if kind == "ajout":
            if reverse:
                page.strokes.remove(action[2])
            else:
                page.strokes.append(action[2])
        elif kind == "suppr":
            if reverse:
                for i, s in sorted(action[2], key=lambda t: t[0]):
                    page.strokes.insert(i, s)
            else:
                for i, s in sorted(action[2], key=lambda t: -t[0]):
                    del page.strokes[i]
        elif kind == "deplace":
            idx, dx, dy = action[2], action[3], action[4]
            if reverse:
                dx, dy = -dx, -dy
            for i in idx:
                page.strokes[i] = page.strokes[i].moved(dx, dy)
            for i in (action[5] if len(action) > 5 else ()):
                page.formulas[i] = page.formulas[i].moved(dx, dy)
        elif kind == "ajout_f":
            if reverse:
                page.formulas.remove(action[2])
            else:
                page.formulas.append(action[2])
        elif kind == "suppr_f":
            if reverse:
                for i, f in sorted(action[2], key=lambda t: t[0]):
                    page.formulas.insert(i, f)
            else:
                for i, f in sorted(action[2], key=lambda t: -t[0]):
                    del page.formulas[i]
        elif kind == "modif_f":
            page.formulas[action[2]] = action[3] if reverse else action[4]
        page.dirty = True
        return page

    def undo(self):
        if not self.undo_stack:
            return None
        a = self.undo_stack.pop()
        self.redo_stack.append(a)
        return self._apply(a, True)

    def redo(self):
        if not self.redo_stack:
            return None
        a = self.redo_stack.pop()
        self.undo_stack.append(a)
        return self._apply(a, False)


def erase_at(page: Page, x, y, radius):
    """Supprime les traits touchés ; renvoie [(index, trait)] pour pouvoir annuler."""
    removed = [(i, s) for i, s in enumerate(page.strokes) if stroke_hit(s, x, y, radius)]
    for i, _ in reversed(removed):
        del page.strokes[i]
    if removed:
        page.dirty = True
    return removed
