"""SMOKY NOTES — données : cahiers, pages, traits. Aucune dépendance graphique ici.

Rangement (v1.13) : ~/Documents/SMOKY Notes/dossiers.json dit dans quel dossier est chaque cahier. Les cahiers
ne bougent jamais sur le disque : une version plus ancienne de Notes (retour arrière ostree) les liste et les
ouvre tous, simplement sans dossiers.

Un cahier est un dossier dans ~/Documents/SMOKY Notes/ :
    notebook.json        nom, liste des pages (id + fond)
    page-<id>.json       traits de la page
    formules-<id>.json   formules tapées de la page (v1.12) : fichier à part, qu'une version plus ancienne
                         de Notes (retour arrière ostree) ne lit ni ne réécrit, donc ne perd jamais
    infinies.json        pages infinies (v1.15) et leur taille : {"pages": {id: {"l": largeur, "h": hauteur}}}.
                         Fichier à part, lui aussi : une version plus ancienne ouvre la page en A4 avec tous ses
                         traits (ceux d'au-delà de l'A4 sont gardés tels quels, simplement hors de sa feuille) et,
                         ne connaissant pas ce fichier, ne l'efface jamais : la page redevient infinie au retour.
    source-<n>.pdf       PDF importés (les pages PDF servent de fond à annoter) : une copie, l'original n'est jamais
                         modifié. Rouvrir le même PDF (mêmes octets) retrouve ce cahier (`cahier_du_pdf`)
    pdf.json             proportions des pages de PDF et origine de chaque source (v1.20) :
                         {"pages": {id: {"l", "h"}}, "sources": {"source-1.pdf": {"nom", "chemin"}}}. Fichier à part :
                         une version plus ancienne l'ignore et étire la page à l'A4 (traits gardés, fond déformé)

Coordonnées : unités « page » d'une feuille A4 de 794 × 1123 (96 points par pouce),
indépendantes du zoom à l'écran. Une page infinie part de l'A4 et s'agrandit par paliers vers le bas (une demi-A4
dès qu'on écrit à moins de MARGE_BAS du bord) et vers la droite (quand on écrit jusqu'au bord) ; elle ne rétrécit
jamais toute seule.
"""

from __future__ import annotations

import contextlib
import errno
import filecmp
import gc
import json
import math
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

PAGE_W, PAGE_H = 794.0, 1123.0
FORMAT = 1

# Pages infinies : paliers d'agrandissement, marges qui déclenchent un palier, et limites (taille d'un widget Qt)
PALIER_H, PALIER_W = PAGE_H / 2, PAGE_W / 2
MARGE_BAS = 300.0          # on écrit à moins de 300 unités du bas : la page gagne un palier, avant d'arriver au bord
MARGE_DROITE = 16.0        # à droite, seulement quand on écrit jusqu'au bord (sinon chaque fin de ligne élargirait)
LIMITE_H, LIMITE_W = 200 * PAGE_H, 4 * PAGE_W
INFINIES = "infinies.json"
PDFS = "pdf.json"
PDF_H = (20.0, 40 * PAGE_H)          # hauteurs admises d'une page de PDF ramenée à PAGE_W de large (jamais d'image géante)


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
    infinite: bool = False         # page infinie (jamais une page de PDF)
    width: float = PAGE_W          # taille en unités page : l'A4, ou plus pour une page infinie agrandie
    height: float = PAGE_H         # page de PDF : la hauteur qui garde ses proportions (diapositive, format Letter…)
    mesuree: bool = False          # page de PDF dont les proportions sont connues (pdf.json)

    @property
    def empty(self):
        return not self.strokes and not self.formulas

    def size_for(self, x1, y1):
        """(largeur, hauteur) qu'il faut pour que le contenu qui va jusqu'à (x1, y1) ait de la place : inchangée
        pour une page A4 ; pour une page infinie, agrandie par paliers entiers, jamais réduite, bornée."""
        w, h = self.width, self.height
        if not self.infinite:
            return w, h
        if y1 + MARGE_BAS > h:
            h = PAGE_H + math.ceil((y1 + MARGE_BAS - PAGE_H) / PALIER_H) * PALIER_H
        if x1 + MARGE_DROITE > w:
            w = PAGE_W + math.ceil((x1 + MARGE_DROITE - PAGE_W) / PALIER_W) * PALIER_W
        return min(max(w, self.width), LIMITE_W), min(max(h, self.height), LIMITE_H)

    def proportions(self, largeur, hauteur):
        """Page de PDF : lui donne les proportions du PDF, toujours PAGE_W unités de large."""
        if largeur > 0 and hauteur > 0 and math.isfinite(largeur) and math.isfinite(hauteur):
            self.width, self.mesuree = PAGE_W, True
            self.height = min(max(round(PAGE_W * hauteur / largeur, 1), PDF_H[0]), PDF_H[1])

    def grow_to(self, x1, y1) -> bool:
        """Agrandit la page infinie pour un contenu qui va jusqu'à (x1, y1) ; vrai si la taille a changé."""
        w, h = self.size_for(x1, y1)
        if (w, h) == (self.width, self.height):
            return False
        self.width, self.height = w, h
        self.dirty = True
        return True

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
        self._retirees: list[Page] = []       # pages supprimées pendant la séance : fichiers gardés (voir purger)
        self._abimes: list[Path] = []         # fichiers illisibles à l'ouverture : mis de côté par save, jamais écrasés
        self.sources: dict[str, dict] = {}    # fichier source-<n>.pdf -> {"nom", "chemin"} du PDF d'origine
        self._pdfs_ecrits = None              # contenu de pdf.json sur le disque
        self.perdues = 0                      # pages dont le fichier et sa copie sont illisibles : à dire à l'ouverture

    # -- création / ouverture
    @staticmethod
    def create(name: str, root: Path | None = None, paper="lignes", infinite=False) -> "Notebook":
        root = root or notes_root()
        root.mkdir(parents=True, exist_ok=True)
        base = re.sub(r"[^\w\- ]+", "", name).strip() or "Cahier"
        while len(base.encode()) > 200:           # 255 octets au plus par nom de fichier ; le titre entier est gardé
            base = base[:-1].rstrip()
        path = root / base
        n = 2
        while path.exists():
            path = root / f"{base} {n}"
            n += 1
        path.mkdir(parents=True)
        nb = Notebook(path, name, paper=paper)
        nb.add_page(infinite=infinite)
        try:
            nb.save()
            _noms_sur_le_disque(root)
        except OSError:                           # disque plein : pas de répertoire à moitié fait
            shutil.rmtree(path, ignore_errors=True)
            raise
        return nb

    @staticmethod
    def open(path: Path) -> "Notebook":
        with _sans_ramasse_miettes():
            return Notebook._ouvrir(Path(path))

    @staticmethod
    def _ouvrir(path: Path) -> "Notebook":
        abimes, decodeur = [], json.JSONDecoder(parse_float=_Nombres().__getitem__)
        meta = lire_cahier(path, abimes)
        nb = Notebook(path, meta.get("name", path.name), paper=meta.get("paper", "lignes"))
        nb._abimes = abimes
        for p in meta.get("pages", []):
            page = Page(p["id"], p.get("bg", nb.paper))
            f = path / f"page-{page.id}.json"
            avant = len(abimes)
            traits = _lire(f, lambda d: [Stroke.from_json(s) for s in d.get("strokes", [])], abimes, decodeur)
            nb.perdues += traits is None and len(abimes) > avant
            page.strokes = traits or []
            page.formulas = Notebook._read_formulas(path / f"formules-{page.id}.json", abimes)
            nb.pages.append(page)
        Notebook._read_infinite(path, nb.pages)
        nb._read_pdfs(abimes)
        if not nb.pages:
            nb.add_page()
        nb.modified = date_cahier(path)
        return nb

    @staticmethod
    def _read_formulas(f: Path, abimes=None):
        return _lire(f, lambda d: [Formula.from_json(x) for x in d.get("formules", []) if x.get("src")],
                     [] if abimes is None else abimes) or []

    @staticmethod
    def _read_infinite(path: Path, pages):
        """Pages infinies et leurs tailles (infinies.json, sinon sa copie de sécurité). Filet de sécurité : une page
        dont un trait ou une formule est entièrement hors de l'A4 (fichier perdu) redevient infinie, à la taille de
        son contenu : aucun trait ne reste caché hors de la feuille."""
        tailles = {}
        f = path / INFINIES
        for candidate in (f, f.with_suffix(".json.bak")):
            if candidate.exists():
                try:
                    data = json.loads(candidate.read_text())
                    for pid, d in dict(data.get("pages", {})).items():
                        w, h = float(d.get("l", PAGE_W)), float(d.get("h", PAGE_H))
                        if math.isfinite(w) and math.isfinite(h):
                            tailles[str(pid)] = (w, h)
                    break
                except (ValueError, AttributeError, TypeError):
                    tailles = {}
                    continue          # fichier abîmé : on essaie la copie de sécurité
        for page in pages:
            if page.pdf_source:
                continue
            # un trait entièrement hors de l'A4 a son premier point hors de l'A4 : sans aucun, rien à mesurer (cas courant)
            if page.id not in tailles and not page.formulas and not any(
                    s.points and (s.points[0][0] - s.width > PAGE_W or s.points[0][1] - s.width > PAGE_H) for s in page.strokes):
                continue
            x1, y1, dehors = 0.0, 0.0, False
            for s in page.strokes:
                if s.points:
                    b = s.bbox()
                    x1, y1 = max(x1, b[2]), max(y1, b[3])
                    dehors = dehors or b[0] > PAGE_W or b[1] > PAGE_H
            for fo in page.formulas:
                # boîte approchée (le modèle ne mesure pas le texte) : la fenêtre l'ajuste à l'affichage
                x1, y1 = max(x1, fo.x + fo.size), max(y1, fo.y + fo.size)
                dehors = dehors or fo.x > PAGE_W or fo.y > PAGE_H
            if page.id in tailles or dehors:
                w, h = tailles.get(page.id, (PAGE_W, PAGE_H))
                page.infinite = True
                page.width = min(max(PAGE_W, w), LIMITE_W)
                page.height = min(max(PAGE_H, h), LIMITE_H)
                page.grow_to(x1, y1)
                page.dirty = False

    def _read_pdfs(self, abimes):
        """Proportions des pages de PDF et origine des sources ; fichier perdu : pages étirées à l'A4, comme avant."""
        def lire(d):
            tailles = {str(k): (float(v["l"]), float(v["h"])) for k, v in dict(d.get("pages", {})).items()}
            sources = {str(k): {"nom": str(v.get("nom", "")), "chemin": str(v.get("chemin", ""))}
                       for k, v in dict(d.get("sources", {})).items()}
            return d, tailles, sources
        lu = _lire(self.path / PDFS, lire, abimes)
        if lu is not None:
            self._pdfs_ecrits, tailles, self.sources = lu
            for page in self.pages:
                if page.pdf_source and page.id in tailles:
                    page.proportions(*tailles[page.id])

    # -- pages
    def add_page(self, background=None, index=None, infinite=False) -> Page:
        page = Page(uuid.uuid4().hex[:10], background or self.paper, dirty=True)
        page.infinite = bool(infinite) and page.pdf_source is None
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

    # Vue des pages : l'ordre des pages est celui de notebook.json (connu de toutes les versions) ; les traits, les
    # formules et la taille infinie suivent la page par son identifiant, aucun fichier de page n'est déplacé.
    def deplacer(self, page: Page, index: int):
        """Met `page` au rang `index` (compté une fois la page retirée de sa place). Page inconnue : rien."""
        if any(p is page for p in self.pages):
            self.pages = [p for p in self.pages if p is not page]
            self.pages.insert(max(0, min(index, len(self.pages))), page)

    def retirer(self, page: Page) -> bool:
        """Enlève la page du cahier sans effacer ses fichiers (« Annuler » la remet). La dernière page reste."""
        if len(self.pages) < 2 or not any(p is page for p in self.pages):
            return False
        self.pages = [p for p in self.pages if p is not page]
        self._retirees.append(page)
        return True

    def remettre(self, page: Page, index: int):
        """Annule `retirer` : la page revient à son rang, et ses fichiers seront réécrits."""
        self._retirees = [p for p in self._retirees if p is not page]
        if not any(p is page for p in self.pages):
            self.pages.insert(max(0, min(index, len(self.pages))), page)
            page.dirty = True

    def purger(self):
        """Efface les fichiers des pages supprimées. À la fermeture du cahier seulement, après un enregistrement
        réussi : plus rien ne peut alors être annulé, et notebook.json ne liste plus ces pages."""
        for page in self._retirees:
            for f in (self.path / f"page-{page.id}.json", self.path / f"formules-{page.id}.json"):
                f.unlink(missing_ok=True)
        self._retirees = []

    # -- enregistrement (atomique : fichier temporaire puis renommage, et copie de sécurité)
    @staticmethod
    def _write(path: Path, data):
        """`path` existe à tout instant : la copie de sécurité est un second nom de l'ancien fichier, puis le nouveau
        le remplace d'un coup (avant, une coupure entre deux renommages laissait un cahier sans notebook.json)."""
        tmp = path.with_suffix(path.suffix + ".tmp")
        with open(tmp, "w") as f:
            f.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
            f.flush()
            os.fsync(f.fileno())                  # sinon une coupure peut laisser une page vide sous le bon nom
        if path.exists():
            bak, btmp = path.with_suffix(path.suffix + ".bak"), path.with_suffix(path.suffix + ".bak.tmp")
            btmp.unlink(missing_ok=True)
            try:
                os.link(path, btmp)
            except OSError:                       # disque sans liens (clé USB, partage réseau) : vraie copie
                shutil.copyfile(path, btmp)
            btmp.replace(bak)
        tmp.replace(path)

    def save(self, only_dirty=True):
        for f in self._abimes:
            if f.exists():
                f.replace(f.with_name(f"{f.name}.abime-{time.strftime('%Y%m%d-%H%M%S')}"))
        self._abimes = []
        for page in self.pages:
            f, ff = self.path / f"page-{page.id}.json", self.path / f"formules-{page.id}.json"
            if only_dirty and page.pdf_source and page.empty and not f.exists() and not ff.exists():
                page.dirty = False                # PDF jamais annoté ici : 200 pages = 200 fichiers vides de moins
                continue
            if page.dirty or not only_dirty or not f.exists():
                self._write(f, {"format": FORMAT, "strokes": [s.to_json() for s in page.strokes]})
                if page.formulas or ff.exists():
                    self._write(ff, {"format": FORMAT, "formules": [f.to_json() for f in page.formulas]})
                page.dirty = False
        infinies = {p.id: {"l": round(p.width, 1), "h": round(p.height, 1)} for p in self.pages if p.infinite}
        fi = self.path / INFINIES
        if infinies or fi.exists():
            # écrit avant notebook.json : une page infinie n'est jamais listée sans sa taille
            self._write(fi, {"format": FORMAT, "pages": infinies})
        pdfs = {"format": FORMAT, "sources": self.sources,
                "pages": {p.id: {"l": p.width, "h": p.height} for p in self.pages if p.mesuree}}
        if pdfs != (self._pdfs_ecrits or {"format": FORMAT, "sources": {}, "pages": {}}):
            self._write(self.path / PDFS, pdfs)
            self._pdfs_ecrits = json.loads(json.dumps(pdfs))
        # Un renommage peut attendre des dizaines de secondes avant d'être sur le disque (btrfs) : les pages y sont avant
        # d'être listées, et tout y est quand save() rend la main.
        _noms_sur_le_disque(self.path)
        self._write(self.path / "notebook.json", {
            "format": FORMAT, "name": self.name, "paper": self.paper,
            "pages": [{"id": p.id, "bg": p.background} for p in self.pages],
        })
        _noms_sur_le_disque(self.path)
        self.modified = time.time()

    def import_pdf_file(self, pdf: Path, page_count: int, replace_blank=True, tailles=None) -> list[Page]:
        """Copie le PDF dans le cahier et ajoute une page par page du PDF ; `tailles` : [(largeur, hauteur)] du PDF."""
        n = 1
        while (self.path / f"source-{n}.pdf").exists():
            n += 1
        dest = self.path / f"source-{n}.pdf"
        copier(Path(pdf), dest)
        if replace_blank and len(self.pages) == 1 and self.pages[0].empty and not self.pages[0].pdf_source:
            self._retirees.append(self.pages.pop())       # son fichier part à la purge, une fois le cahier enregistré
        self.sources[dest.name] = {"nom": Path(pdf).name, "chemin": os.path.abspath(pdf)}
        new = [self.add_page(f"pdf:{dest.name}#{i}") for i in range(page_count)]
        for page, taille in zip(new, tailles or []):
            page.proportions(*taille)
        return new


def _noms_sur_le_disque(dossier: Path):
    """Rend durables les créations et renommages faits dans `dossier` (fsync d'un fichier ne garde que son contenu)."""
    fd = os.open(dossier, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    except OSError as e:
        if e.errno in (errno.EIO, errno.ENOSPC, errno.EDQUOT):
            raise                                 # sinon : partage réseau qui ne sait pas le faire
    finally:
        os.close(fd)


def copier(source: Path, dest: Path):
    """Copie sans charger le fichier en mémoire ; sur btrfs les deux partagent leurs blocs (immédiat, aucune place prise)."""
    with open(source, "rb") as e, open(dest, "wb") as s:
        try:
            while os.copy_file_range(e.fileno(), s.fileno(), 1 << 30):
                pass
        except OSError:                           # autre système de fichiers, partage réseau : copie ordinaire
            e.seek(0)
            s.seek(0)
            s.truncate()
            shutil.copyfileobj(e, s, 1 << 20)
        s.flush()
        os.fsync(s.fileno())
    if dest.stat().st_size != Path(source).stat().st_size:      # NAS coupé, fichier encore en téléchargement
        raise OSError(errno.EIO, "le fichier a changé pendant la copie")


def cahier_du_pdf(pdf: Path, root: Path | None = None):
    """Cahier qui annote déjà ce PDF (mêmes octets, quels que soient son nom et son dossier), le plus récent ; ou None.
    Une source dont toutes les pages ont été supprimées ne compte pas."""
    taille = Path(pdf).stat().st_size
    for path, *_ in list_notebooks(root):
        for f in sorted(path.glob("source-*.pdf")):
            try:
                if f.stat().st_size == taille and filecmp.cmp(pdf, f, shallow=False) and any(
                        str(p.get("bg", "")).startswith(f"pdf:{f.name}#") for p in lire_cahier(path)["pages"]):
                    return path
            except (OSError, ValueError):
                continue
    return None


def est_cahier(path: Path) -> bool:
    return (path / "notebook.json").exists() or (path / "notebook.json.bak").exists()


class _Nombres(dict):
    """Un seul objet par nombre écrit dans un cahier : les coordonnées ont une décimale et se répètent sans arrêt. Un gros
    cahier (500 000 points) prend deux fois moins de mémoire."""
    def __missing__(self, texte):
        n = self[texte] = float(texte)
        return n


@contextlib.contextmanager
def _sans_ramasse_miettes():
    """Pendant qu'on crée des centaines de milliers d'objets tous gardés, il les reparcourt sans rien trouver à rendre
    (un quart du temps d'ouverture d'un gros cahier)."""
    actif = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if actif:
            gc.enable()


def _lire(f: Path, lire, abimes: list, decodeur=None):
    """`f` passé par `lire`, sinon sa copie de sécurité ; None si aucun n'est lisible. Les fichiers présents mais
    illisibles (coupés, vides, secteur défectueux, contenu inattendu) sont ajoutés à `abimes`."""
    for candidate in (f, f.with_suffix(".json.bak")):
        try:
            texte = candidate.read_text()
            return lire(json.loads(texte) if decodeur is None else decodeur.decode(texte))
        except FileNotFoundError:
            continue
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            abimes.append(candidate)
    return None


def lire_cahier(path: Path, abimes=None) -> dict:
    """notebook.json, ou sa copie de sécurité s'il est absent ou abîmé : un cahier ne disparaît jamais de la liste
    à cause d'une coupure de courant. Lève l'erreur du premier fichier si aucun n'est lisible."""
    erreur = None
    for nom in ("notebook.json", "notebook.json.bak"):
        try:
            meta = json.loads((path / nom).read_text())
            if isinstance(meta, dict) and isinstance(meta.get("pages", []), list) and all(
                    isinstance(p, dict) and isinstance(p.get("id"), str) for p in meta.get("pages", [])):
                return meta
            raise ValueError(f"{nom} : contenu inattendu")
        except (OSError, ValueError) as e:
            erreur = erreur or e
            if abimes is not None and not isinstance(e, FileNotFoundError):
                abimes.append(path / nom)
    raise erreur


def date_cahier(path: Path) -> float:
    f = path / "notebook.json"
    return (f if f.exists() else path / "notebook.json.bak").stat().st_mtime


class Folders:
    """Dossiers de cahiers : {"dossiers": [{"id", "nom", "ouvert"}], "rangement": {nom du répertoire du cahier: id}}.
    Un cahier dont le dossier n'existe plus revient à la racine : aucun cahier n'est jamais caché ni perdu."""
    FILE = "dossiers.json"

    def __init__(self, root: Path):
        self.root = Path(root)
        self.folders: list[dict] = []
        self.places: dict[str, str] = {}

    @staticmethod
    def load(root: Path | None = None) -> "Folders":
        fo = Folders(root or notes_root())
        f = fo.root / Folders.FILE
        for candidate in (f, f.with_suffix(".json.bak")):
            if not candidate.exists():
                continue
            try:
                data = json.loads(candidate.read_text())
                folders = [{"id": str(d["id"]), "nom": str(d.get("nom") or "Dossier"), "ouvert": bool(d.get("ouvert", True))}
                           for d in data.get("dossiers", []) if isinstance(d, dict) and d.get("id")]
                places = {str(k): str(v) for k, v in dict(data.get("rangement", {})).items()}
            except (ValueError, TypeError, KeyError, AttributeError):
                continue          # fichier abîmé : on essaie la copie de sécurité
            fo.folders, fo.places = folders, places
            break
        return fo

    def save(self):
        self.root.mkdir(parents=True, exist_ok=True)
        ids = {d["id"] for d in self.folders}
        # on oublie les cahiers disparus et les dossiers supprimés (jamais l'inverse : aucun cahier n'est touché)
        Notebook._write(self.root / self.FILE, {
            "format": FORMAT, "dossiers": self.folders,
            "rangement": {k: v for k, v in sorted(self.places.items())
                          if v in ids and est_cahier(self.root / k)}})
        _noms_sur_le_disque(self.root)

    def get(self, folder_id):
        return next((d for d in self.folders if d["id"] == folder_id), None)

    def create(self, name: str) -> str:
        fid = uuid.uuid4().hex[:8]
        self.folders.append({"id": fid, "nom": name.strip() or "Dossier", "ouvert": True})
        return fid

    def rename(self, folder_id, name: str):
        d = self.get(folder_id)
        if d is not None and name.strip():
            d["nom"] = name.strip()

    def delete(self, folder_id) -> list[str]:
        """Supprime le dossier ; ses cahiers reviennent à la racine (jamais effacés). Renvoie leurs répertoires."""
        moved = [k for k, v in self.places.items() if v == folder_id]
        for k in moved:
            del self.places[k]
        self.folders = [d for d in self.folders if d["id"] != folder_id]
        return moved

    def place(self, notebook_path: Path, folder_id):
        key = Path(notebook_path).name
        if folder_id is None or self.get(folder_id) is None:
            self.places.pop(key, None)
        else:
            self.places[key] = folder_id

    def folder_of(self, notebook_path: Path):
        fid = self.places.get(Path(notebook_path).name)
        return fid if self.get(fid) is not None else None

    def set_open(self, folder_id, opened: bool):
        d = self.get(folder_id)
        if d is not None:
            d["ouvert"] = bool(opened)

    def tree(self, books):
        """[(dossier ou None, [cahiers…])] : les dossiers (ordre de création, vides compris), puis les cahiers
        sans dossier. `books` = résultat de list_notebooks()."""
        groups = {d["id"]: [] for d in self.folders}
        loose = []
        for b in books:
            fid = self.folder_of(b[0])
            (groups[fid] if fid else loose).append(b)
        return [(d, groups[d["id"]]) for d in self.folders] + [(None, loose)]


def list_notebooks(root: Path | None = None):
    root = root or notes_root()
    if not root.exists():
        return []
    books = []
    for d in root.iterdir():
        if est_cahier(d):
            try:
                meta = lire_cahier(d)
                books.append((d, meta.get("name", d.name), len(meta.get("pages", [])), date_cahier(d)))
            except (OSError, ValueError):
                continue
    return sorted(books, key=lambda b: -b[3])


# ---------------------------------------------------------------- annuler / rétablir

class History:
    """Pile d'actions : ("ajout", page, trait) · ("suppr", page, [(index, trait)]) ·
    ("deplace", page, idx, dx, dy[, idx_formules]) · ("groupe", page, [actions…]) pour un seul geste de gomme ·
    formules : ("ajout_f", page, formule) · ("suppr_f", page, [(index, formule)]) · ("modif_f", page, i, avant, après) ·
    redimensionnement : ("remplace", page, [(i, trait avant, après)], [(i, formule avant, après)]) ·
    vue des pages : ("page_suppr", page, cahier, rang) · ("page_deplace", page, cahier, rang avant, rang après)."""

    def __init__(self, limit=300):
        self.undo_stack, self.redo_stack, self.limit = [], [], limit

    def push(self, action):
        self.undo_stack.append(action)
        del self.undo_stack[:-self.limit]
        self.redo_stack.clear()

    @staticmethod
    def _apply(action, reverse):
        kind, page = action[0], action[1]
        if kind == "page_suppr":
            action[2].remettre(page, action[3]) if reverse else action[2].retirer(page)
            return page
        if kind == "page_deplace":
            action[2].deplacer(page, action[3] if reverse else action[4])
            return page
        if kind == "groupe":
            for sub in (reversed(action[2]) if reverse else action[2]):
                History._apply(sub, reverse)
            return page
        if kind == "ajout":
            if reverse:
                _remove_same(page.strokes, action[2])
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
                _remove_same(page.formulas, action[2])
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
        elif kind == "remplace":
            # redimensionnement au lasso : on garde les objets d'avant et d'après (aucune dérive de calcul)
            for i, old, new in action[2]:
                page.strokes[i] = old if reverse else new
            for i, old, new in action[3]:
                page.formulas[i] = old if reverse else new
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


def _remove_same(items, obj):
    for i in range(len(items) - 1, -1, -1):
        if items[i] is obj:
            del items[i]
            return
    items.remove(obj)


def scaled_stroke(s: Stroke, x0, y0, k) -> Stroke:
    """Trait agrandi / réduit de k autour du point (x0, y0) ; la pression ne change pas."""
    return Stroke(s.tool, s.color, s.width * k, [(x0 + (x - x0) * k, y0 + (y - y0) * k, p) for x, y, p in s.points])


def scaled_formula(f: Formula, x0, y0, k) -> Formula:
    return Formula(f.source, x0 + (f.x - x0) * k, y0 + (f.y - y0) * k, f.size * k, f.color)


def erase_at(page: Page, x, y, radius, boites=None):
    """Supprime les traits touchés ; renvoie [(index, trait)] pour pouvoir annuler. `boites` : celles des traits, déjà
    calculées (sinon chaque point de chaque trait est relu à chaque mouvement de la gomme)."""
    removed = [(i, s) for i, s in enumerate(page.strokes)
               if (boites is None or boites[i][0] - radius <= x <= boites[i][2] + radius
                   and boites[i][1] - radius <= y <= boites[i][3] + radius) and stroke_hit(s, x, y, radius)]
    for i, _ in reversed(removed):
        del page.strokes[i]
    if removed:
        page.dirty = True
    return removed
