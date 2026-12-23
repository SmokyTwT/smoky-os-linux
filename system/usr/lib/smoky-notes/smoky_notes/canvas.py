"""SMOKY NOTES — la page sur laquelle on écrit.

Entrées :
- stylet : pression (épaisseur), bout gomme du stylet = gomme ;
- souris : dessine avec une pression moyenne ;
- doigt : fait défiler et zoomer (le reste de la main peut se poser sur l'écran sans tracer),
  sauf si « Dessiner au doigt » est activé.

Lasso (v1.13) : au-dessus de la sélection, une barre flottante (Dupliquer, Copier, Supprimer, cibles de 44 px)
et une poignée de 44 px au coin bas-droit pour agrandir / réduire ; un simple appui du lasso, quand quelque chose
a été copié, propose « Coller ici ». Ces boutons répondent aussi au doigt.

Paume : tant que le stylet est là (il écrit, survole, ou vient de partir), un contact de la main ne dessine rien, ne
termine pas le trait en cours et, côté fenêtre (NotesWindow), ne fait ni défiler ni zoomer la page. L'état du stylet
est commun à toutes les pages (ToolState) : la main est souvent posée sur la page suivante.

Outil « Formule » : un appui sur la page demande une formule (signal formula_requested) ; un appui sur une
formule existante la modifie, la glisser la déplace. Le lasso sélectionne traits et formules ensemble.

Rendu : les traits terminés sont dessinés une fois dans des tuiles en cache (carrés de 512 pixels de l'écran,
construits seulement quand ils deviennent visibles, en nombre borné pour toutes les pages : une très longue page
infinie n'alloue jamais d'image à sa taille) ; pendant l'écriture, seul le dernier petit segment est redessiné, et
le papier (lignes, quadrillage, points) n'est tracé que dans la zone à repeindre, pour une latence minimale.

Page infinie (v1.15) : elle s'agrandit par paliers (model.Page.grow_to) au lever du stylet, après un déplacement,
un collage, une formule ou « Annuler », jamais pendant le tracé ; s'agrandir ne redessine aucune tuile.
"""

from __future__ import annotations

import math
import time
from collections import OrderedDict
from itertools import count

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QImage, QPainter, QPainterPath, QPen, QPointingDevice,
                           QPolygonF)
from PySide6.QtWidgets import QWidget

from . import formule as fm
from . import model as m

DARK_PAPER = QColor("#1A1C22")   # papier sombre = « raised » de la charte
LIGHT_PAPER = QColor("#ffffff")
INK_LIGHT, INK_DARK = "#f2f2f4", "#16161a"


class TileCache:
    """Tuiles de traits déjà rendus, partagées par toutes les pages d'une fenêtre, les moins récemment vues
    oubliées d'abord : la mémoire est bornée (MAX tuiles de 512 × 512 pixels, 1 Mo chacune) quelles que soient la
    longueur des pages et leur nombre."""
    MAX = 48

    def __init__(self, limit=None):
        self.limit = limit or self.MAX
        self.tiles = OrderedDict()            # (propriétaire, colonne, rangée) -> QImage

    def get(self, key):
        img = self.tiles.get(key)
        if img is not None:
            self.tiles.move_to_end(key)
        return img

    def put(self, key, img):
        self.tiles[key] = img
        self.tiles.move_to_end(key)
        while len(self.tiles) > self.limit:
            self.tiles.popitem(last=False)

    def owned(self, owner):
        return [(k, img) for k, img in self.tiles.items() if k[0] == owner]

    def drop(self, owner, keep=None):
        """Oublie les tuiles d'une page (toutes, ou celles que `keep(colonne, rangée)` refuse)."""
        for k in [k for k in self.tiles if k[0] == owner and (keep is None or not keep(k[1], k[2]))]:
            del self.tiles[k]


class ToolState:
    """Outil courant, partagé par toutes les pages."""

    def __init__(self):
        self.tool = "stylo"            # stylo · surligneur · gomme · lasso · formule
        self.color = "auto"            # "auto" = encre claire sur papier sombre, foncée sur PDF
        self.width = 2.6
        self.highlight_color = "#ffe14d"
        self.highlight_width = 14.0
        self.finger_draws = False
        self.eraser_radius = 9.0
        self.formula_size = 28.0       # taille de la dernière formule tapée (Petit / Moyen / Grand)
        self.clipboard = None          # (traits, formules, x0, y0) copiés au lasso, collables sur toute page
        # jetons de la charte et icônes, fournis par la fenêtre (valeurs de secours pour les tests du canevas)
        self.jetons = {"raised": "#1A1C22", "strokeStrong": "#33363E", "ink": "#F2F2F4", "glacier": "#9FB8FF"}
        self.icones = {}
        self.tuiles = TileCache()      # rendu des traits, mémoire bornée pour toutes les pages
        self.stylet_jusqua = 0.0       # le stylet est « là » jusqu'à cet instant (time.monotonic)
        self.stylet_pose = False       # sa pointe touche l'écran

    REPOS_STYLET = 0.6                 # s sans événement du stylet avant de rendre la page au doigt

    def stylet_ecrit(self):
        """La pointe touche l'écran (un appui dont le lever se serait perdu est oublié au bout de 4 s)."""
        return self.stylet_pose and time.monotonic() < self.stylet_jusqua + 4.0

    def stylet_la(self):
        return time.monotonic() < self.stylet_jusqua or self.stylet_ecrit()


def is_light_page(page: m.Page, dark_theme: bool) -> bool:
    return page.pdf_source is not None or not dark_theme


def resolve_color(color: str, light: bool) -> QColor:
    if color == "auto":
        return QColor(INK_DARK if light else INK_LIGHT)
    return QColor(color)


def draw_stroke(p: QPainter, s: m.Stroke, scale: float, light: bool, dx=0.0, dy=0.0, zone=None):
    """`zone` (x0, y0, x1, y1, en unités page) : seuls les morceaux de stylo qui peuvent la toucher sont tracés (trait en
    cours : son début n'est pas redessiné à chaque point). L'appelant y compte la longueur du plus grand morceau."""
    pts = s.points
    if not pts:
        return
    color = resolve_color(s.color, light)
    if s.tool == "surligneur":
        color.setAlpha(95 if light else 80)
        pen = QPen(color, s.width * scale, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        path = QPainterPath(QPointF((pts[0][0] + dx) * scale, (pts[0][1] + dy) * scale))
        for x, y, _ in pts[1:]:
            path.lineTo((x + dx) * scale, (y + dy) * scale)
        if len(pts) == 1:
            path.lineTo((pts[0][0] + dx) * scale + 0.01, (pts[0][1] + dy) * scale)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        return
    # Stylo : épaisseur variable, courbes lissées entre les milieux des segments.
    pen = QPen(color, 1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setBrush(Qt.NoBrush)
    if len(pts) == 1:
        x, y, pr = pts[0]
        pen.setWidthF(m.pen_width(s.width, pr, s.tool) * scale)
        p.setPen(pen)
        p.drawPoint(QPointF((x + dx) * scale, (y + dy) * scale))
        return

    def pt(i):
        return QPointF((pts[i][0] + dx) * scale, (pts[i][1] + dy) * scale)

    def mid(a, b):
        return QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)

    start, suivant = pt(0), 1
    morceaux = range(1, len(pts))
    if zone is not None:
        a, b, c, d = zone
        morceaux = [i for i, (x, y, _p) in enumerate(pts) if a <= x <= c and b <= y <= d and i]
    for i in morceaux:
        if i != suivant:
            start = mid(pt(i - 1), pt(i)) if i > 1 else pt(0)
        suivant = i + 1
        cur = pt(i)
        end = mid(cur, pt(i + 1)) if i + 1 < len(pts) else cur
        path = QPainterPath(start)
        path.quadTo(cur, end)
        pen.setWidthF(m.pen_width(s.width, (pts[i - 1][2] + pts[i][2]) / 2, s.tool) * scale)
        p.setPen(pen)
        p.drawPath(path)
        start = end


def formula_box(f: m.Formula):
    """Rectangle (x0, y0, x1, y1) de la formule, en unités page."""
    w, h = fm.dimensions(f.source, f.size)
    return (f.x, f.y, f.x + w, f.y + h)


def draw_formula(p: QPainter, f: m.Formula, scale: float, light: bool, dx=0.0, dy=0.0):
    fm.dessiner(p, f.source, f.x + dx, f.y + dy, f.size, scale, resolve_color(f.color, light))


def _pas(debut, step, bas):
    """Premier multiple de `step` (compté depuis `debut`) qui n'est pas avant `bas`, au moins le premier."""
    return debut + max(0, math.ceil((bas - debut) / step)) * step


def draw_paper(p: QPainter, page: m.Page, rect: QRectF, scale: float, dark_theme: bool, pdf_image=None, clip=None):
    """Papier de la page `rect` ; avec `clip`, seules les lignes et les points de cette zone sont tracés (la zone
    repeinte pendant l'écriture, ou une bande d'une page infinie à l'export) : même dessin, beaucoup moins d'appels."""
    light = is_light_page(page, dark_theme)
    zone = rect if clip is None else rect.intersected(QRectF(clip).adjusted(-2, -2, 2, 2))
    if zone.isEmpty():
        return
    p.fillRect(zone, LIGHT_PAPER if light else DARK_PAPER)
    if pdf_image is not None:
        p.drawImage(rect, pdf_image)
        return
    kind = page.background
    line = QColor("#d9dbe3") if light else QColor("#2A2D35")
    p.setPen(QPen(line, max(1.0, 0.8 * scale)))
    if kind == "lignes":
        step = 32 * scale
        y = _pas(rect.top() + 96 * scale, step, zone.top())
        fin = min(rect.bottom() - 24 * scale, zone.bottom() + 1)
        while y < fin:
            p.drawLine(QPointF(zone.left(), y), QPointF(zone.right(), y))
            y += step
        marge = QColor("#f2b8b0") if light else QColor("#4a2a26")
        p.setPen(QPen(marge, max(1.0, 0.8 * scale)))
        x = rect.left() + 72 * scale
        if zone.left() - 2 <= x <= zone.right() + 2:
            p.drawLine(QPointF(x, zone.top()), QPointF(x, zone.bottom()))
    elif kind == "quadrillage":
        step = 24 * scale
        x = _pas(rect.left() + step, step, zone.left())
        while x < min(rect.right(), zone.right() + 1):
            p.drawLine(QPointF(x, zone.top()), QPointF(x, zone.bottom()))
            x += step
        y = _pas(rect.top() + step, step, zone.top())
        while y < min(rect.bottom(), zone.bottom() + 1):
            p.drawLine(QPointF(zone.left(), y), QPointF(zone.right(), y))
            y += step
    elif kind == "points":
        step = 24 * scale
        r = max(1.5, 2.0 * scale)
        p.setPen(QPen(line.lighter(140) if not light else line.darker(115), r, Qt.SolidLine, Qt.RoundCap))
        y = _pas(rect.top() + step, step, zone.top() - r)
        x0 = _pas(rect.left() + step, step, zone.left() - r)
        while y < min(rect.bottom(), zone.bottom() + r):
            x = x0
            while x < min(rect.right(), zone.right() + r):
                p.drawPoint(QPointF(x, y))
                x += step
            y += step


class PageWidget(QWidget):
    changed = Signal(object)      # la page a été modifiée (sauvegarde automatique)
    formula_requested = Signal(object, float, float, int)   # (page, x, y, indice de la formule ou -1)
    stylet_arrive = Signal()      # le stylet s'approche alors qu'il n'était pas là : la main ne doit plus rien faire
    notice = Signal(str)          # court message pour la barre d'état (« Sélection copiée »…)

    CIBLE = 44                    # px écran : boutons flottants et poignée, comme le reste de SMOKY
    DECALAGE_DOUBLE = 24.0        # unités page : un double apparaît décalé, jamais pile sur l'original
    TUILE = 512                   # côté d'une tuile du cache, en pixels réels de l'écran (bords sans couture)
    _numeros = count(1)

    def __init__(self, notebook: m.Notebook, page: m.Page, tools: ToolState, history: m.History,
                 pdf_cache, dark_theme=True, parent=None):
        super().__init__(parent)
        self.nb, self.page, self.tools, self.history = notebook, page, tools, history
        self.pdf_cache, self.dark = pdf_cache, dark_theme
        self.zoom = 1.0
        self._uid = next(self._numeros)  # propriétaire de ses tuiles dans le cache partagé (tools.tuiles)
        self._tiles_dpr = None
        self._boxes = None              # boîtes des traits (unités page), dans l'ordre de page.strokes
        self._live = None               # trait en cours [(x, y, p)]
        self._pas_max = 0.0             # plus grand écart entre deux de ses points (unités page)
        self._live_tool = None
        self._erase_group = []
        self._lasso = None
        self._selection = []            # indices des traits sélectionnés
        self._sel_formulas = []         # indices des formules sélectionnées (lasso, ou formule saisie)
        self._formula_press = None      # (indice ou -1, x, y) : appui de l'outil Formule
        self._scale = None              # (ancre x, ancre y, boîte de départ, facteur, point saisi) : poignée tirée
        self._paste_at = None           # (x, y) : bulle « Coller ici »
        self._drag_from = None
        self._drag = (0.0, 0.0)
        self._geste_stylet = False      # le geste en cours est fait par le stylet (sinon souris ou doigt)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WA_TabletTracking)
        self.setMouseTracking(False)
        self.setFocusPolicy(Qt.NoFocus)

    # ------------------------------------------------------------ taille et cache
    def _page_size(self):
        return QSize(round(self.page.width * self.zoom), round(self.page.height * self.zoom))

    def set_zoom(self, z):
        self.zoom = z
        self.setFixedSize(self._page_size())
        self.invalidate()

    def sizeHint(self):
        return self._page_size()

    def invalidate(self):
        self.tools.tuiles.drop(self._uid)
        self._boxes = None
        self.update()

    @property
    def light(self):
        return is_light_page(self.page, self.dark)

    def stroke_boxes(self):
        """Boîtes des traits, calculées une fois par contenu (le lever du stylet ajoute la sienne)."""
        if self._boxes is None or len(self._boxes) != len(self.page.strokes):
            self._boxes = [s.bbox() for s in self.page.strokes]
        return self._boxes

    def content_box(self):
        """(x0, y0, x1, y1) de tout le contenu (traits et formules), en unités page, ou None si la page est vide."""
        boxes = [b for b, s in zip(self.stroke_boxes(), self.page.strokes) if s.points]
        boxes += [formula_box(f) for f in self.page.formulas]
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))

    def grow(self, box=None):
        """Page infinie : agrandit la page par paliers pour que `box` (sinon tout le contenu) ait de la place.
        Jamais pendant un tracé. Les tuiles déjà rendues restent valables (elles ne dépendent que du zoom)."""
        if not self.page.infinite:
            return False
        box = box or self.content_box()
        if box is None or not self.page.grow_to(box[2], box[3]):
            return False
        self.setFixedSize(self._page_size())
        self.update()
        self.changed.emit(self.page)
        return True

    def _tile_side(self):
        """Côté d'une tuile en pixels logiques du widget (TUILE pixels réels : bords alignés au pixel)."""
        dpr = self.devicePixelRatioF()
        if dpr != self._tiles_dpr:
            self._tiles_dpr = dpr
            self.tools.tuiles.drop(self._uid)
        return self.TUILE / dpr

    def _tile(self, c, r, t):
        key = (self._uid, c, r)
        img = self.tools.tuiles.get(key)
        if img is None:
            img = self._build_tile(c, r, t)
            self.tools.tuiles.put(key, img)
        return img

    def _build_tile(self, c, r, t):
        dpr = self.devicePixelRatioF()
        img = QImage(self.TUILE, self.TUILE, QImage.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.transparent)
        p = QPainter(img)
        z = self.zoom
        # zone de la tuile en unités page (les boîtes des traits comptent déjà leur épaisseur ; marge d'arrondi)
        self._dessiner_tuile(p, c, r, t, (c * t / z - 4, r * t / z - 4, (c + 1) * t / z + 4, (r + 1) * t / z + 4))
        p.end()
        return img

    def _dessiner_tuile(self, p, c, r, t, zone):
        """Traits et formules qui touchent `zone` (unités page), dans l'ordre de la page, sur la tuile (c, r)."""
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(-c * t, -r * t)
        z = self.zoom
        x0, y0, x1, y1 = zone

        def dedans(b):
            return b[2] >= x0 and b[0] <= x1 and b[3] >= y0 and b[1] <= y1

        actif = self._drag_from is not None or self._scale is not None
        moving = set(self._selection) if actif else set()
        moving_f = set(self._sel_formulas) if actif else set()
        boxes = self.stroke_boxes()
        # Surligneur d'abord : il reste sous l'encre ; les formules entre les deux (on peut les annoter).
        for i, s in enumerate(self.page.strokes):
            if s.tool == "surligneur" and i not in moving and dedans(boxes[i]):
                draw_stroke(p, s, z, self.light)
        for i, f in enumerate(self.page.formulas):
            if i not in moving_f and dedans(formula_box(f)):
                draw_formula(p, f, z, self.light)
        for i, s in enumerate(self.page.strokes):
            if s.tool != "surligneur" and i not in moving and dedans(boxes[i]):
                draw_stroke(p, s, z, self.light)

    def _refaire_zone(self, b):
        """Le contenu a changé dans la boîte `b` (unités page) : efface et redessine cette seule zone des tuiles déjà
        rendues (gomme, surligneur). Zone alignée sur les pixels de l'écran : même image qu'une tuile refaite."""
        t, z, dpr, n = self._tile_side(), self.zoom, self.devicePixelRatioF(), self.TUILE
        bords = (math.floor(b[0] * z * dpr) - 2, math.floor(b[1] * z * dpr) - 2,
                 math.ceil(b[2] * z * dpr) + 2, math.ceil(b[3] * z * dpr) + 2)
        for (_u, c, r), img in self.tools.tuiles.owned(self._uid):
            x0, y0 = max(0, bords[0] - c * n), max(0, bords[1] - r * n)
            x1, y1 = min(n, bords[2] - c * n), min(n, bords[3] - r * n)
            if x0 >= x1 or y0 >= y1:
                continue
            p = QPainter(img)
            p.setClipRect(QRectF(x0 / dpr, y0 / dpr, (x1 - x0) / dpr, (y1 - y0) / dpr))
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.fillRect(QRectF(0, 0, t, t), Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            k = z * dpr
            self._dessiner_tuile(p, c, r, t, ((x0 + c * n) / k - 2, (y0 + r * n) / k - 2, (x1 + c * n) / k + 2, (y1 + r * n) / k + 2))
            p.end()
        self._repeindre(b)

    def _repeindre(self, b):
        """Repeint l'écran dans la boîte `b` (unités page) seulement."""
        z = self.zoom
        self.update(QRectF(b[0] * z, b[1] * z, (b[2] - b[0]) * z, (b[3] - b[1]) * z).adjusted(-3, -3, 3, 3).toAlignedRect())

    def _add_to_tiles(self, stroke, b):
        """Trait d'encre ajouté : dessiné dans les seules tuiles déjà rendues qu'il touche (les autres le
        dessineront quand elles deviendront visibles). Un surligneur doit repasser sous l'encre : sa zone est
        redessinée."""
        t = self._tile_side()
        z = self.zoom
        c0, c1 = int(b[0] * z // t), int(b[2] * z // t)
        r0, r1 = int(b[1] * z // t), int(b[3] * z // t)
        if stroke.tool == "surligneur":
            self._refaire_zone(b)
            return
        for (_u, c, r), img in self.tools.tuiles.owned(self._uid):
            if c0 <= c <= c1 and r0 <= r <= r1:
                p = QPainter(img)
                p.setRenderHint(QPainter.Antialiasing)
                p.translate(-c * t, -r * t)
                draw_stroke(p, stroke, z, self.light)
                p.end()

    # ------------------------------------------------------------ dessin
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(0, 0, self.width(), self.height())
        clip = QRectF(ev.rect())
        pdf = None
        src = self.page.pdf_source
        if src and self.pdf_cache is not None:
            pdf = self.pdf_cache.image(self.nb.path / src[0], src[1], self.size() * self.devicePixelRatioF())
        draw_paper(p, self.page, rect, self.zoom, self.dark, pdf, clip)
        if self.page.infinite:
            self._paint_continue(p, clip)
        t = self._tile_side()
        zone = clip.intersected(rect)
        if not zone.isEmpty():
            for r in range(int(zone.top() // t), int((zone.bottom() - 1e-6) // t) + 1):
                for c in range(int(zone.left() // t), int((zone.right() - 1e-6) // t) + 1):
                    p.drawImage(QRectF(c * t, r * t, t, t), self._tile(c, r, t))
        if self._drag_from is not None or self._scale is not None:
            for s in self._preview_strokes():
                draw_stroke(p, s, self.zoom, self.light)
            for f in self._preview_formulas():
                draw_formula(p, f, self.zoom, self.light)
        if self._live and len(self._live) >= 1:
            z, marge = self.zoom, self._pas_max + 1.5 * self.tools.width + 2 / self.zoom
            draw_stroke(p, self._current_stroke(), z, self.light, zone=(
                clip.left() / z - marge, clip.top() / z - marge, clip.right() / z + marge, clip.bottom() / z + marge))
        if self._lasso and len(self._lasso) > 1:
            pen = QPen(QColor("#9FB8FF"), 1.5, Qt.DashLine)
            p.setPen(pen)
            p.setBrush(QColor(200, 210, 232, 25))
            p.drawPolygon(QPolygonF([QPointF(x * self.zoom, y * self.zoom) for x, y in self._lasso]))
        if self._selection or self._sel_formulas:
            r = self._selection_rect()
            if r is not None:
                glacier = QColor(self.tools.jetons["glacier"])
                p.setPen(QPen(glacier, 1.5, Qt.DashLine))
                voile = QColor(glacier)
                voile.setAlpha(18)
                p.setBrush(voile)
                p.drawRoundedRect(r, 8, 8)
                if self.tools.tool == "lasso" and self._drag_from is None:
                    self._paint_overlay(p)
        elif self._paste_at is not None:
            self._paint_overlay(p)
        p.end()

    def _paint_continue(self, p, clip):
        """Page infinie : un chevron discret en bas de la feuille dit qu'elle continue quand on y écrit."""
        z = self.zoom
        cx, cy = self.width() / 2, self.height() - 36 * z
        zone = QRectF(cx - 24 * z, cy - 12 * z, 48 * z, 24 * z)
        if not zone.intersects(clip):
            return
        couleur = QColor(self.tools.jetons["strokeStrong"]) if not self.light else QColor("#c4c7d0")
        p.save()
        p.setPen(QPen(couleur, max(1.5, 2.0 * z), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for k in (0, 1):
            y = cy - 6 * z + k * 9 * z
            p.drawPolyline(QPolygonF([QPointF(cx - 14 * z, y), QPointF(cx, y + 7 * z), QPointF(cx + 14 * z, y)]))
        p.restore()

    # ------------------------------------------------------------ barre flottante du lasso
    def _overlay_rects(self):
        """{nom: QRectF écran} des boutons flottants visibles (et de la poignée)."""
        c = self.CIBLE
        if self._paste_at is not None and not (self._selection or self._sel_formulas):
            x, y = self._paste_at[0] * self.zoom, self._paste_at[1] * self.zoom
            r = QRectF(x - 60, y - c - 12, 120, c)
            r.moveLeft(max(4.0, min(r.left(), self.width() - r.width() - 4)))
            r.moveTop(max(4.0, r.top()))
            return {"coller": r}
        r = self._selection_rect()
        if r is None or self.tools.tool != "lasso":
            return {}
        noms = ("dupliquer", "copier", "suppr")
        larg = len(noms) * c + (len(noms) - 1) * 4 + 8
        haut = c + 8
        bx = max(4.0, min(r.right() - larg, self.width() - larg - 4))
        by = r.top() - haut - 8
        if by < 4:
            by = r.bottom() + 8 + c / 2            # pas de place au-dessus : en dessous, après la poignée
        out = {"barre": QRectF(bx, by, larg, haut)}
        for k, nom in enumerate(noms):
            out[nom] = QRectF(bx + 4 + k * (c + 4), by + 4, c, c)
        out["poignee"] = QRectF(r.right() - c / 2, r.bottom() - c / 2, c, c)
        return out

    def _paint_overlay(self, p):
        j = self.tools.jetons
        rects = self._overlay_rects()
        p.save()
        fond, bord, encre = QColor(j["raised"]), QColor(j["strokeStrong"]), QColor(j["ink"])
        if "coller" in rects:
            r = rects["coller"]
            p.setPen(QPen(bord, 1))
            p.setBrush(fond)
            p.drawRoundedRect(r, 12, 12)
            ic = self.tools.icones.get("coller")
            if ic is not None:
                ic.paint(p, QRectF(r.left() + 12, r.top() + 11, 22, 22).toRect())
            p.setPen(encre)
            p.drawText(r.adjusted(40, 0, -8, 0), Qt.AlignVCenter | Qt.AlignLeft, "Coller ici")
            p.restore()
            return
        p.setPen(QPen(bord, 1))
        p.setBrush(fond)
        p.drawRoundedRect(rects["barre"], 14, 14)
        for nom in ("dupliquer", "copier", "suppr"):
            ic = self.tools.icones.get(nom)
            if ic is not None:
                ic.paint(p, rects[nom].adjusted(11, 11, -11, -11).toRect())
        h = rects["poignee"]
        p.setPen(QPen(QColor(j["glacier"]), 2))
        p.setBrush(fond)
        p.drawEllipse(h.center(), 9, 9)
        p.restore()

    def _overlay_hit(self, pos):
        for nom, r in self._overlay_rects().items():
            if nom != "barre" and r.contains(pos):
                return nom
        return None

    def _overlay_action(self, nom, pos):
        if nom == "dupliquer":
            self.duplicate_selection()
        elif nom == "copier":
            self.copy_selection()
        elif nom == "suppr":
            self.delete_selection()
        elif nom == "coller":
            x, y = self._paste_at
            self.paste(x, y)

    # ------------------------------------------------------------ aperçu pendant un geste
    def _selection_bbox(self):
        boxes = [self.page.strokes[i].bbox() for i in self._selection if i < len(self.page.strokes)]
        boxes += [formula_box(self.page.formulas[i]) for i in self._sel_formulas if i < len(self.page.formulas)]
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))

    def _preview_strokes(self):
        out = []
        for i in self._selection:
            if i < len(self.page.strokes):
                s = self.page.strokes[i]
                if self._scale is not None:
                    ax, ay, _b, k, _p = self._scale
                    s = m.scaled_stroke(s, ax, ay, k)
                else:
                    s = s.moved(*self._drag)
                out.append(s)
        return out

    def _preview_formulas(self):
        out = []
        for i in self._sel_formulas:
            if i < len(self.page.formulas):
                f = self.page.formulas[i]
                if self._scale is not None:
                    ax, ay, _b, k, _p = self._scale
                    f = m.scaled_formula(f, ax, ay, k)
                else:
                    f = f.moved(*self._drag)
                out.append(f)
        return out

    def _current_stroke(self, tool=None):
        t = tool or self._live_tool
        if t == "surligneur":
            return m.Stroke("surligneur", self.tools.highlight_color, self.tools.highlight_width, self._live)
        return m.Stroke("stylo", self.tools.color, self.tools.width, self._live)

    def _selection_rect(self):
        """Cadre écran de la sélection, à sa place pendant un déplacement ou un redimensionnement."""
        b = self._selection_bbox()
        if b is None:
            return None
        x0, y0, x1, y1 = b
        if self._scale is not None:
            ax, ay, _b, k, _p = self._scale
            x0, y0, x1, y1 = ax + (x0 - ax) * k, ay + (y0 - ay) * k, ax + (x1 - ax) * k, ay + (y1 - ay) * k
        elif self._drag_from is not None:
            dx, dy = self._drag
            x0, y0, x1, y1 = x0 + dx, y0 + dy, x1 + dx, y1 + dy
        z = self.zoom
        return QRectF(x0 * z - 6, y0 * z - 6, (x1 - x0) * z + 12, (y1 - y0) * z + 12)

    # ------------------------------------------------------------ entrées unifiées
    def _to_page(self, pos: QPointF):
        return pos.x() / self.zoom, pos.y() / self.zoom

    def formula_at(self, x, y, margin=6.0):
        """Indice de la formule sous (x, y) (la plus haute si elles se chevauchent), ou -1."""
        for i in range(len(self.page.formulas) - 1, -1, -1):
            x0, y0, x1, y1 = formula_box(self.page.formulas[i])
            if x0 - margin <= x <= x1 + margin and y0 - margin <= y <= y1 + margin:
                return i
        return -1

    def _press(self, pos, pressure, eraser=False):
        x, y = self._to_page(pos)
        tool = "gomme" if eraser else self.tools.tool
        if tool == "gomme":
            self._erase_group = []
            self._erase(x, y)
            self._live_tool = "gomme"
        elif tool == "formule":
            i = self.formula_at(x, y)
            self._formula_press = (i, x, y)
            self._selection = []
            self._sel_formulas = [i] if i >= 0 else []
            if i >= 0:
                self._drag_from = (x, y)          # glisser une formule la déplace ; un simple appui la modifie
                self._drag = (0.0, 0.0)
                self.invalidate()
            self._live_tool = "formule"
        elif tool == "lasso":
            hit = self._overlay_hit(pos)
            if hit == "poignee":
                b = self._selection_bbox()
                self._scale = (b[0], b[1], b, 1.0, (x, y))  # ancre : coin haut-gauche de la sélection
                self._live_tool = "lasso"
                self.invalidate()
                return
            if hit is not None:
                self._overlay_action(hit, pos)
                return
            self._paste_at = None
            r = self._selection_rect()
            if (self._selection or self._sel_formulas) and r is not None and r.contains(pos):
                self._drag_from = (x, y)
                self._drag = (0.0, 0.0)
                self.invalidate()
            else:
                self._selection = []
                self._sel_formulas = []
                self._lasso = [(x, y)]
            self._live_tool = "lasso"
        else:
            choisi = self._selection or self._sel_formulas or self._paste_at is not None
            self._selection = []
            self._sel_formulas = []
            self._live_tool = tool
            self._live, self._pas_max = [(x, y, pressure)], 0.0
            if choisi:
                self.update()                           # le cadre de la sélection et ses boutons s'effacent
            else:
                w = max(self.tools.width * 1.5, self.tools.highlight_width)
                self._repeindre((x - w, y - w, x + w, y + w))

    def _move(self, pos, pressure):
        x, y = self._to_page(pos)
        t = self._live_tool
        if t == "gomme":
            self._erase(x, y)
        elif t in ("lasso", "formule"):
            if self._scale is not None:
                ax, ay, (x0, y0, x1, y1), _k, (px, py) = self._scale
                w, h = max(1.0, x1 - x0), max(1.0, y1 - y0)
                # projection sur la diagonale, rapportée au point saisi : proportions gardées, aucun saut à l'appui
                depart = max(1.0, (px - ax) * w + (py - ay) * h)
                k = ((x - ax) * w + (y - ay) * h) / depart
                k = max(8.0 / max(w, h), 0.2, min(5.0, k))
                self._scale = (ax, ay, (x0, y0, x1, y1), k, (px, py))
                self.update()
            elif self._drag_from is not None:
                self._drag = (x - self._drag_from[0], y - self._drag_from[1])
                self.update()
            elif self._lasso is not None:
                self._lasso.append((x, y))
                self.update()
        elif self._live is not None:
            last, avant = self._live[-1], self._live[-2:][0]     # l'arrondi du dernier morceau change aussi
            self._live.append((x, y, pressure))
            self._pas_max = max(self._pas_max, math.hypot(x - last[0], y - last[1]))
            z = self.zoom
            w = (self.tools.highlight_width if t == "surligneur" else self.tools.width * 1.5) * z + 6
            r = QRectF(QPointF(min(avant[0], last[0], x) * z, min(avant[1], last[1], y) * z),
                       QPointF(max(avant[0], last[0], x) * z, max(avant[1], last[1], y) * z)).adjusted(-w, -w, w, w)
            self.update(r.toAlignedRect())

    def _release(self):
        t = self._live_tool
        self._live_tool = None
        if t == "gomme":
            if self._erase_group:
                self.history.push(("groupe", self.page, self._erase_group))
                self.changed.emit(self.page)
            self._erase_group = []
        elif t == "formule":
            i, x, y = self._formula_press
            self._formula_press = None
            dx, dy = self._drag
            self._drag_from, self._drag = None, (0.0, 0.0)
            if i >= 0 and abs(dx) + abs(dy) > 4.0:
                action = ("deplace", self.page, [], dx, dy, [i])
                m.History._apply(action, False)
                self.history.push(action)
                self.changed.emit(self.page)
                self.grow()
            else:
                self.formula_requested.emit(self, x, y, i)
            self._sel_formulas = []
            self.invalidate()
        elif t == "lasso":
            if self._scale is not None:
                k = self._scale[3]
                if abs(k - 1.0) > 0.01:
                    strokes = [(i, self.page.strokes[i], s) for i, s in zip(self._selection, self._preview_strokes())]
                    formulas = [(i, self.page.formulas[i], f) for i, f in zip(self._sel_formulas, self._preview_formulas())]
                    action = ("remplace", self.page, strokes, formulas)
                    m.History._apply(action, False)
                    self.history.push(action)
                    self.changed.emit(self.page)
                self._scale = None
                self.invalidate()
                self.grow()
            elif self._drag_from is not None:
                dx, dy = self._drag
                if abs(dx) + abs(dy) > 0.5:
                    action = ("deplace", self.page, list(self._selection), dx, dy, list(self._sel_formulas))
                    m.History._apply(action, False)
                    self.history.push(action)
                    self.changed.emit(self.page)
                self._drag_from, self._drag = None, (0.0, 0.0)
                self.invalidate()
                self.grow()
            elif self._lasso is not None:
                xs, ys = [p[0] for p in self._lasso], [p[1] for p in self._lasso]
                if self.tools.clipboard and max(xs) - min(xs) < 8 and max(ys) - min(ys) < 8:
                    self._paste_at = self._lasso[0]   # simple appui : proposer de coller ici
                    self._selection, self._sel_formulas = [], []
                else:
                    self._selection = m.lasso_select(self.page.strokes, self._lasso)
                    self._sel_formulas = m.boxes_in_lasso([formula_box(f) for f in self.page.formulas], self._lasso)
                self._lasso = None
                self.update()
        elif self._live:
            stroke = self._current_stroke(t)
            stroke.points = m.smooth_points(self._live)
            brut = self._current_stroke(t).bbox()       # tout ce que le trait en cours a pu montrer
            self._live = None
            self.page.strokes.append(stroke)
            self.page.dirty = True
            self.history.push(("ajout", self.page, stroke))
            box = stroke.bbox()
            if self._boxes is not None and len(self._boxes) == len(self.page.strokes) - 1:
                self._boxes.append(box)
            self._add_to_tiles(stroke, box)
            self._repeindre((brut[0] - stroke.width, brut[1] - stroke.width, brut[2] + stroke.width, brut[3] + stroke.width))
            self.grow(box)                  # page infinie : un palier de plus si on a écrit près du bord
            self.changed.emit(self.page)

    def _erase(self, x, y):
        boites = self.stroke_boxes()
        removed = m.erase_at(self.page, x, y, self.tools.eraser_radius, boites)
        if removed:
            self._erase_group.append(("suppr", self.page, removed))
            zones = [boites[i] for i, _s in removed]
            for i, _s in reversed(removed):
                del boites[i]
            for b in zones:
                self._refaire_zone(b)

    def clear_selection(self):
        if self._selection or self._sel_formulas or self._paste_at is not None:
            self._selection = []
            self._sel_formulas = []
            self._paste_at = None
            self.update()

    # ------------------------------------------------------------ copier, coller, dupliquer
    def copy_selection(self):
        b = self._selection_bbox()
        if b is None:
            return False
        self.tools.clipboard = ([self.page.strokes[i] for i in sorted(self._selection)],
                                [self.page.formulas[i] for i in sorted(self._sel_formulas)], b[0], b[1])
        self.notice.emit("Sélection copiée : avec le lasso, touchez une page pour la coller")
        return True

    def _add_items(self, strokes, formulas):
        """Ajoute des traits / formules (une seule action à annuler) et les sélectionne."""
        actions = [("ajout", self.page, s) for s in strokes] + [("ajout_f", self.page, f) for f in formulas]
        if not actions:
            return False
        action = ("groupe", self.page, actions)
        m.History._apply(action, False)
        self.history.push(action)
        n, nf = len(self.page.strokes), len(self.page.formulas)
        self._selection = list(range(n - len(strokes), n))
        self._sel_formulas = list(range(nf - len(formulas), nf))
        self._paste_at = None
        self.invalidate()
        self.grow()
        self.changed.emit(self.page)
        return True

    def duplicate_selection(self):
        d = self.DECALAGE_DOUBLE
        return self._add_items([self.page.strokes[i].moved(d, d) for i in sorted(self._selection)],
                               [self.page.formulas[i].moved(d, d) for i in sorted(self._sel_formulas)])

    def paste(self, x, y):
        """Colle le presse-papiers avec son coin haut-gauche en (x, y) (unités page)."""
        if not self.tools.clipboard:
            return False
        strokes, formulas, x0, y0 = self.tools.clipboard
        dx, dy = x - x0, y - y0
        if abs(dx) < 1 and abs(dy) < 1:
            dx = dy = self.DECALAGE_DOUBLE          # coller pile sur l'original : décalé, pour qu'on le voie
        return self._add_items([s.moved(dx, dy) for s in strokes], [f.moved(dx, dy) for f in formulas])

    def delete_selection(self):
        if not self._selection and not self._sel_formulas:
            return False
        actions = []
        if self._selection:
            actions.append(("suppr", self.page, [(i, self.page.strokes[i]) for i in sorted(self._selection)]))
        if self._sel_formulas:
            actions.append(("suppr_f", self.page, [(i, self.page.formulas[i]) for i in sorted(self._sel_formulas)]))
        action = ("groupe", self.page, actions)
        m.History._apply(action, False)
        self.history.push(action)
        self._selection = []
        self._sel_formulas = []
        self.invalidate()
        self.changed.emit(self.page)
        return True

    # ------------------------------------------------------------ stylet
    def tabletEvent(self, e):
        eraser = e.pointerType() == QPointingDevice.PointerType.Eraser
        t = e.type()
        tools, maintenant = self.tools, time.monotonic()
        if not tools.stylet_la():
            self.stylet_arrive.emit()
        tools.stylet_jusqua = maintenant + tools.REPOS_STYLET
        if t == e.Type.TabletPress:
            tools.stylet_pose = self._geste_stylet = True
            self._press(e.position(), e.pressure(), eraser)
        elif t == e.Type.TabletMove and self._live_tool is not None:
            self._move(e.position(), e.pressure())
        elif t == e.Type.TabletRelease:
            tools.stylet_pose = False
            if self._live_tool is not None:
                self._move(e.position(), e.pressure())
                self._release()
        e.accept()

    def annuler_geste_main(self):
        """Oublie, sans rien changer à la page, un geste commencé à la main (souris ou doigt) : le stylet arrive, ou
        un second doigt se pose pour zoomer. Un geste du stylet n'est jamais touché."""
        if self._live_tool is None or self._geste_stylet:
            return
        if self._erase_group:
            m.History._apply(("groupe", self.page, self._erase_group), True)
        self._live_tool = self._live = self._lasso = self._scale = self._drag_from = self._formula_press = None
        self._erase_group, self._drag = [], (0.0, 0.0)
        self.invalidate()

    # ------------------------------------------------------------ souris (et doigt si autorisé)
    def _mouse_ok(self, e):
        if self.tools.stylet_la():
            return False          # le stylet écrit ou vient d'écrire : on ignore les clics imités (paume)
        synthetic = e.source() != Qt.MouseEventSource.MouseEventNotSynthesized
        return self.tools.finger_draws or not synthetic

    def mousePressEvent(self, e):
        if (e.button() == Qt.LeftButton and not self.tools.stylet_la() and self.tools.tool == "lasso"
                and self._overlay_hit(e.position()) not in (None, "poignee")):
            # boutons flottants (Dupliquer, Copier, Supprimer, Coller ici) : le doigt aussi
            self._overlay_action(self._overlay_hit(e.position()), e.position())
            return
        if e.button() != Qt.LeftButton or not self._mouse_ok(e):
            e.ignore()
            return
        self._geste_stylet = False
        self._press(e.position(), 0.5)

    def mouseMoveEvent(self, e):
        if self._live_tool is None or self._geste_stylet or not self._mouse_ok(e):
            e.ignore()
            return
        self._move(e.position(), 0.5)

    def mouseReleaseEvent(self, e):
        if self._live_tool is None or self._geste_stylet:      # une paume qui se lève ne coupe pas le trait du stylet
            e.ignore()
            return
        self._release()
