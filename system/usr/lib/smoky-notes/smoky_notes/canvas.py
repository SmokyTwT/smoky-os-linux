"""SMOKY NOTES — la page sur laquelle on écrit.

Entrées :
- stylet : pression (épaisseur), bout gomme du stylet = gomme ;
- souris : dessine avec une pression moyenne ;
- doigt : fait défiler et zoomer (le reste de la main peut se poser sur l'écran sans tracer),
  sauf si « Dessiner au doigt » est activé.

Outil « Formule » : un appui sur la page demande une formule (signal formula_requested) ; un appui sur une
formule existante la modifie, la glisser la déplace. Le lasso sélectionne traits et formules ensemble.

Rendu : les traits terminés sont dessinés une fois dans une image en cache ; pendant l'écriture,
seul le dernier petit segment est redessiné, pour une latence minimale.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QImage, QPainter, QPainterPath, QPen, QPointingDevice,
                           QPolygonF)
from PySide6.QtWidgets import QWidget

from . import formule as fm
from . import model as m

DARK_PAPER = QColor("#1A1C22")   # papier sombre = « raised » de la charte
LIGHT_PAPER = QColor("#ffffff")
INK_LIGHT, INK_DARK = "#f2f2f4", "#16161a"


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


def is_light_page(page: m.Page, dark_theme: bool) -> bool:
    return page.pdf_source is not None or not dark_theme


def resolve_color(color: str, light: bool) -> QColor:
    if color == "auto":
        return QColor(INK_DARK if light else INK_LIGHT)
    return QColor(color)


def draw_stroke(p: QPainter, s: m.Stroke, scale: float, light: bool, dx=0.0, dy=0.0):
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

    start = pt(0)
    for i in range(1, len(pts)):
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


def draw_paper(p: QPainter, page: m.Page, rect: QRectF, scale: float, dark_theme: bool, pdf_image=None):
    light = is_light_page(page, dark_theme)
    p.fillRect(rect, LIGHT_PAPER if light else DARK_PAPER)
    if pdf_image is not None:
        p.drawImage(rect, pdf_image)
        return
    kind = page.background
    line = QColor("#d9dbe3") if light else QColor("#2A2D35")
    p.setPen(QPen(line, max(1.0, 0.8 * scale)))
    if kind == "lignes":
        step = 32 * scale
        y = rect.top() + 96 * scale
        while y < rect.bottom() - 24 * scale:
            p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += step
        marge = QColor("#f2b8b0") if light else QColor("#4a2a26")
        p.setPen(QPen(marge, max(1.0, 0.8 * scale)))
        x = rect.left() + 72 * scale
        p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
    elif kind == "quadrillage":
        step = 24 * scale
        x = rect.left() + step
        while x < rect.right():
            p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += step
        y = rect.top() + step
        while y < rect.bottom():
            p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += step
    elif kind == "points":
        step = 24 * scale
        p.setPen(QPen(line.lighter(140) if not light else line.darker(115), max(1.5, 2.0 * scale), Qt.SolidLine, Qt.RoundCap))
        y = rect.top() + step
        while y < rect.bottom():
            x = rect.left() + step
            while x < rect.right():
                p.drawPoint(QPointF(x, y))
                x += step
            y += step


class PageWidget(QWidget):
    changed = Signal(object)      # la page a été modifiée (sauvegarde automatique)
    formula_requested = Signal(object, float, float, int)   # (page, x, y, indice de la formule ou -1)

    def __init__(self, notebook: m.Notebook, page: m.Page, tools: ToolState, history: m.History,
                 pdf_cache, dark_theme=True, parent=None):
        super().__init__(parent)
        self.nb, self.page, self.tools, self.history = notebook, page, tools, history
        self.pdf_cache, self.dark = pdf_cache, dark_theme
        self.zoom = 1.0
        self._cache = None              # traits terminés, à l'échelle du zoom
        self._live = None               # trait en cours [(x, y, p)]
        self._live_tool = None
        self._erase_group = []
        self._lasso = None
        self._selection = []            # indices des traits sélectionnés
        self._sel_formulas = []         # indices des formules sélectionnées (lasso, ou formule saisie)
        self._formula_press = None      # (indice ou -1, x, y) : appui de l'outil Formule
        self._drag_from = None
        self._drag = (0.0, 0.0)
        self._pen_until = 0.0
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WA_TabletTracking)
        self.setMouseTracking(False)
        self.setFocusPolicy(Qt.NoFocus)

    # ------------------------------------------------------------ taille et cache
    def set_zoom(self, z):
        self.zoom = z
        self.setFixedSize(QSize(round(m.PAGE_W * z), round(m.PAGE_H * z)))
        self.invalidate()

    def sizeHint(self):
        return QSize(round(m.PAGE_W * self.zoom), round(m.PAGE_H * self.zoom))

    def invalidate(self):
        self._cache = None
        self.update()

    @property
    def light(self):
        return is_light_page(self.page, self.dark)

    def _build_cache(self):
        dpr = self.devicePixelRatioF()
        img = QImage(round(self.width() * dpr), round(self.height() * dpr), QImage.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        moving = set(self._selection) if self._drag_from is not None else set()
        moving_f = set(self._sel_formulas) if self._drag_from is not None else set()
        # Surligneur d'abord : il reste sous l'encre ; les formules entre les deux (on peut les annoter).
        for i, s in enumerate(self.page.strokes):
            if s.tool == "surligneur" and i not in moving:
                draw_stroke(p, s, self.zoom, self.light)
        for i, f in enumerate(self.page.formulas):
            if i not in moving_f:
                draw_formula(p, f, self.zoom, self.light)
        for i, s in enumerate(self.page.strokes):
            if s.tool != "surligneur" and i not in moving:
                draw_stroke(p, s, self.zoom, self.light)
        p.end()
        self._cache = img

    # ------------------------------------------------------------ dessin
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(0, 0, self.width(), self.height())
        pdf = None
        src = self.page.pdf_source
        if src and self.pdf_cache is not None:
            pdf = self.pdf_cache.image(self.nb.path / src[0], src[1], self.size() * self.devicePixelRatioF())
        draw_paper(p, self.page, rect, self.zoom, self.dark, pdf)
        if self._cache is None:
            self._build_cache()
        p.drawImage(0, 0, self._cache)
        if self._drag_from is not None:
            dx, dy = self._drag
            for i in self._selection:
                if i < len(self.page.strokes):
                    draw_stroke(p, self.page.strokes[i], self.zoom, self.light, dx, dy)
            for i in self._sel_formulas:
                if i < len(self.page.formulas):
                    draw_formula(p, self.page.formulas[i], self.zoom, self.light, dx, dy)
        if self._live and len(self._live) >= 1:
            draw_stroke(p, self._current_stroke(), self.zoom, self.light)
        if self._lasso and len(self._lasso) > 1:
            pen = QPen(QColor("#9FB8FF"), 1.5, Qt.DashLine)
            p.setPen(pen)
            p.setBrush(QColor(200, 210, 232, 25))
            p.drawPolygon(QPolygonF([QPointF(x * self.zoom, y * self.zoom) for x, y in self._lasso]))
        if self._selection or self._sel_formulas:
            r = self._selection_rect()
            if r is not None:
                dx, dy = self._drag
                r = r.translated(dx * self.zoom, dy * self.zoom)
                p.setPen(QPen(QColor("#9FB8FF"), 1.5, Qt.DashLine))
                p.setBrush(QColor(200, 210, 232, 18))
                p.drawRoundedRect(r, 8, 8)
        p.end()

    def _current_stroke(self, tool=None):
        t = tool or self._live_tool
        if t == "surligneur":
            return m.Stroke("surligneur", self.tools.highlight_color, self.tools.highlight_width, self._live)
        return m.Stroke("stylo", self.tools.color, self.tools.width, self._live)

    def _selection_rect(self):
        boxes = [self.page.strokes[i].bbox() for i in self._selection if i < len(self.page.strokes)]
        boxes += [formula_box(self.page.formulas[i]) for i in self._sel_formulas if i < len(self.page.formulas)]
        if not boxes:
            return None
        z = self.zoom
        x0 = min(b[0] for b in boxes); y0 = min(b[1] for b in boxes)
        x1 = max(b[2] for b in boxes); y1 = max(b[3] for b in boxes)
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
            self._selection = []
            self._sel_formulas = []
            self._live_tool = tool
            self._live = [(x, y, pressure)]
            self.update()

    def _move(self, pos, pressure):
        x, y = self._to_page(pos)
        t = self._live_tool
        if t == "gomme":
            self._erase(x, y)
        elif t in ("lasso", "formule"):
            if self._drag_from is not None:
                self._drag = (x - self._drag_from[0], y - self._drag_from[1])
                self.update()
            elif self._lasso is not None:
                self._lasso.append((x, y))
                self.update()
        elif self._live is not None:
            last = self._live[-1]
            self._live.append((x, y, pressure))
            z = self.zoom
            w = (self.tools.highlight_width if t == "surligneur" else self.tools.width * 1.5) * z + 6
            r = QRectF(QPointF(min(last[0], x) * z, min(last[1], y) * z),
                       QPointF(max(last[0], x) * z, max(last[1], y) * z)).adjusted(-w, -w, w, w)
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
            else:
                self.formula_requested.emit(self, x, y, i)
            self._sel_formulas = []
            self.invalidate()
        elif t == "lasso":
            if self._drag_from is not None:
                dx, dy = self._drag
                if abs(dx) + abs(dy) > 0.5:
                    action = ("deplace", self.page, list(self._selection), dx, dy, list(self._sel_formulas))
                    m.History._apply(action, False)
                    self.history.push(action)
                    self.changed.emit(self.page)
                self._drag_from, self._drag = None, (0.0, 0.0)
                self.invalidate()
            elif self._lasso is not None:
                self._selection = m.lasso_select(self.page.strokes, self._lasso)
                self._sel_formulas = m.boxes_in_lasso([formula_box(f) for f in self.page.formulas], self._lasso)
                self._lasso = None
                self.update()
        elif self._live:
            stroke = self._current_stroke(t)
            stroke.points = m.smooth_points(self._live)
            self._live = None
            self.page.strokes.append(stroke)
            self.page.dirty = True
            self.history.push(("ajout", self.page, stroke))
            if self._cache is not None:
                if stroke.tool == "surligneur":
                    self._cache = None      # le surligneur doit repasser sous l'encre
                else:
                    p = QPainter(self._cache)
                    p.setRenderHint(QPainter.Antialiasing)
                    draw_stroke(p, stroke, self.zoom, self.light)
                    p.end()
            self.update()
            self.changed.emit(self.page)

    def _erase(self, x, y):
        removed = m.erase_at(self.page, x, y, self.tools.eraser_radius)
        if removed:
            self._erase_group.append(("suppr", self.page, removed))
            self.invalidate()

    def clear_selection(self):
        if self._selection or self._sel_formulas:
            self._selection = []
            self._sel_formulas = []
            self.update()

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
        self._pen_until = time.monotonic() + 0.6
        if t == e.Type.TabletPress:
            self._press(e.position(), e.pressure(), eraser)
        elif t == e.Type.TabletMove and self._live_tool is not None:
            self._move(e.position(), e.pressure())
        elif t == e.Type.TabletRelease and self._live_tool is not None:
            self._move(e.position(), e.pressure())
            self._release()
        e.accept()

    # ------------------------------------------------------------ souris (et doigt si autorisé)
    def _mouse_ok(self, e):
        if time.monotonic() < self._pen_until:
            return False          # le stylet vient d'écrire : on ignore les clics imités
        synthetic = e.source() != Qt.MouseEventSource.MouseEventNotSynthesized
        return self.tools.finger_draws or not synthetic

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or not self._mouse_ok(e):
            e.ignore()
            return
        self._press(e.position(), 0.5)

    def mouseMoveEvent(self, e):
        if self._live_tool is None or not self._mouse_ok(e):
            e.ignore()
            return
        self._move(e.position(), 0.5)

    def mouseReleaseEvent(self, e):
        if self._live_tool is None:
            e.ignore()
            return
        self._release()
