"""SMOKY NOTES — vignettes des pages : petites images faites à la demande, sans figer la fenêtre.

- Seules les pages visibles dans la grille sont demandées ; ce qui n'est plus visible sort de la file.
- Traits et formules : dessinés dans le fil de l'interface, mais par tranches de TRANCHE s entre deux événements.
  Un fil séparé lirait les traits pendant qu'on écrit, et Python ne le ferait pas avancer en parallèle.
- Fond d'une page de PDF (le seul travail lourd d'un bloc) : rendu par Qt dans son propre fil (QPdfPageRenderer).
- Mémoire bornée : LIMITE vignettes, les moins récemment vues oubliées d'abord.
"""

from __future__ import annotations

import time
from collections import OrderedDict

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter, QPen, QPolygonF

from . import model as m
from .canvas import draw_formula, draw_paper, formula_box, is_light_page, resolve_color

try:
    from PySide6.QtPdf import QPdfDocumentRenderOptions, QPdfPageRenderer
except ImportError:
    QPdfPageRenderer = None


def dessiner_trait_reduit(p: QPainter, s: m.Stroke, echelle: float, light: bool):
    """Trait à la taille d'une vignette : épaisseur moyenne et points espacés d'au moins un demi-pixel, bien plus
    rapide que le tracé complet et sans différence visible à cette taille."""
    pts = s.points
    couleur = resolve_color(s.color, light)
    if s.tool == "surligneur":
        couleur.setAlpha(95 if light else 80)
        epaisseur = s.width * echelle
    else:
        epaisseur = m.pen_width(s.width, sum(q[2] for q in pts) / len(pts), s.tool) * echelle
    p.setPen(QPen(couleur, max(0.9, epaisseur), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    ligne, x0, y0 = [], None, None
    for x, y, _p in pts:
        x, y = x * echelle, y * echelle
        if x0 is None or abs(x - x0) + abs(y - y0) >= 0.5:
            ligne.append(QPointF(x, y))
            x0, y0 = x, y
    if len(ligne) == 1:
        p.drawPoint(ligne[0])
    else:
        p.drawPolyline(QPolygonF(ligne))


class Vignettes(QObject):
    """Fabrique et cache. `demander` dit ce qui est visible ; `prete(id de page)` annonce chaque vignette finie."""
    prete = Signal(str)
    LIMITE = 120             # ≈ 25 Mo au plus à 125 %
    TRANCHE = 0.006          # s de dessin d'affilée, puis la main revient à la fenêtre
    LOT = 8                  # traits dessinés d'un bloc

    def __init__(self, pdf_cache, dark=True, parent=None):
        super().__init__(parent)
        self.pdf_cache, self.dark = pdf_cache, dark
        self.nb = None
        self.taille = QSize(148, 209)     # px logiques (proportions A4)
        self.dpr = 1.0
        self.images = OrderedDict()       # id de page -> QImage
        self.perimees = set()             # images à refaire, montrées telles quelles en attendant
        self.file = []                    # pages à dessiner, la plus urgente d'abord
        self._page = None                 # page en cours
        self._dessin = None               # son générateur
        self._rendus = {}                 # fichier PDF -> QPdfPageRenderer
        self._attendu = None              # numéro de la page de PDF dont le fond est en cours de rendu
        self._minuteur = QTimer(self, interval=0, timeout=self._avancer)
        # Qt ne répond pas quand une page de PDF est illisible : la file continue sans son fond
        self._garde = QTimer(self, singleShot=True, interval=4000, timeout=self._sans_fond)

    # -- contenu
    def ouvrir(self, nb):
        """Change de cahier : tout est oublié."""
        self.arreter()
        self.images.clear()
        self.perimees.clear()
        for r in self._rendus.values():
            r.deleteLater()
        self._rendus = {}
        self.nb = nb

    def arreter(self):
        """Plus rien n'est visible : le travail en cours est abandonné."""
        self._minuteur.stop()
        self.file = []
        self._page = self._dessin = self._attendu = None

    def oublier(self, page: m.Page):
        """Le contenu de la page a changé."""
        if page.id in self.images:
            self.perimees.add(page.id)
        if self._page is page:
            self._page = self._dessin = self._attendu = None

    def image(self, page: m.Page):
        img = self.images.get(page.id)
        if img is not None:
            self.images.move_to_end(page.id)
        return img

    def demander(self, pages, dpr=1.0):
        """Pages visibles maintenant, dans l'ordre où on veut les voir arriver."""
        if dpr != self.dpr:
            self.dpr = dpr
            self.images.clear()
            self.perimees.clear()
        self.file = [p for p in pages if p is not self._page and (p.id not in self.images or p.id in self.perimees)]
        if self.file or self._dessin is not None:
            self._minuteur.start()

    # -- travail
    def _avancer(self):
        fin = time.perf_counter() + self.TRANCHE
        while time.perf_counter() < fin:
            if self._dessin is None:
                if self._attendu is not None or not self.file:
                    self._minuteur.stop()       # plus rien, ou un fond de PDF arrive : _fond_pret relance
                    return
                self._page = self.file.pop(0)
                if self._demander_fond(self._page):
                    continue
                self._dessin = self._dessiner(self._page, None)
            if next(self._dessin, "fini") == "fini":
                self._page = self._dessin = None

    def _pixels(self):
        return QSize(round(self.taille.width() * self.dpr), round(self.taille.height() * self.dpr))

    def _taille_de(self, page):
        """Pixels de la vignette ; une page de PDF garde ses proportions (diapositive, format Letter…)."""
        pixels = self._pixels()
        if not page.mesuree:
            return pixels
        e = min(pixels.width() / page.width, pixels.height() / page.height)
        return QSize(max(1, round(page.width * e)), max(1, round(page.height * e)))

    def _demander_fond(self, page) -> bool:
        src = page.pdf_source
        if not src or QPdfPageRenderer is None or self.pdf_cache is None or self.nb is None:
            return False
        chemin = self.nb.path / src[0]
        doc = self.pdf_cache.doc(chemin)
        if doc is None or src[1] >= doc.pageCount():
            return False
        rendu = self._rendus.get(chemin)
        if rendu is None:
            rendu = self._rendus[chemin] = QPdfPageRenderer(self)
            rendu.setRenderMode(QPdfPageRenderer.RenderMode.MultiThreaded)
            rendu.setDocument(doc)
            rendu.pageRendered.connect(self._fond_pret)
        # la demande est notée avant : une réponse immédiate (image déjà prête) n'est pas perdue
        self._attendu = (chemin, src[1])
        options = QPdfDocumentRenderOptions()
        options.setRenderFlags(QPdfDocumentRenderOptions.RenderFlag.Annotations)      # comme à l'écran
        rendu.requestPage(src[1], self._taille_de(page), options)
        self._garde.start()
        return True

    def _sans_fond(self):
        if self._attendu is not None and self._page is not None:
            self._attendu = None
            self._dessin = self._dessiner(self._page, None)
            self._minuteur.start()

    def _fond_pret(self, numero, _taille, image, *_reste):
        if self._attendu is None or self._page is None or self.sender() is not self._rendus.get(self._attendu[0]) \
                or self._attendu[1] != numero:
            return                              # demande abandonnée entre-temps
        self._attendu = None
        self._dessin = self._dessiner(self._page, image)
        self._minuteur.start()

    def _dessiner(self, page, fond):
        """Générateur : rend la main tous les LOT traits. Page infinie : on montre le haut de la page."""
        pixels = self._taille_de(page)
        img = QImage(pixels, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        echelle = pixels.width() / page.width
        bas = pixels.height() / echelle
        light = is_light_page(page, self.dark)
        cadre = QRectF(0, 0, pixels.width(), max(pixels.height(), page.height * echelle))
        traits = [s for s in page.strokes if s.points and s.points[0][1] <= bas + 200]
        operations = [lambda p: draw_paper(p, page, cadre, echelle, self.dark, fond, QRectF(img.rect()))]
        operations += [lambda p, s=s: dessiner_trait_reduit(p, s, echelle, light) for s in traits
                       if s.tool == "surligneur"]
        operations += [lambda p, f=f: draw_formula(p, f, echelle, light) for f in page.formulas
                       if formula_box(f)[1] <= bas]
        operations += [lambda p, s=s: dessiner_trait_reduit(p, s, echelle, light) for s in traits
                       if s.tool != "surligneur"]
        for k in range(0, len(operations), self.LOT):
            # le peintre ne vit jamais entre deux tranches : si le travail est abandonné, l'image disparaît sans lui
            p = QPainter(img)
            p.setRenderHint(QPainter.Antialiasing)
            for op in operations[k:k + self.LOT]:
                op(p)
            p.end()
            yield
        img.setDevicePixelRatio(self.dpr)
        self.images[page.id] = img
        self.images.move_to_end(page.id)
        self.perimees.discard(page.id)
        while len(self.images) > self.LIMITE:
            self.perimees.discard(self.images.popitem(last=False)[0])
        self.prete.emit(page.id)
