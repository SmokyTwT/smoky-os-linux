"""SMOKY NOTES — fenêtre principale : cahiers, outils, pages, import / export PDF."""

from __future__ import annotations

import bisect
import errno
import filecmp
import importlib
import os
import re
import shutil
import sys
import time
import zlib
from collections import OrderedDict
from pathlib import Path
from urllib.parse import quote, unquote_to_bytes

from PySide6.QtCore import QByteArray, QEvent, QMarginsF, QPointF, QRectF, QSize, QSizeF, Qt, QTimer, QUrl
from PySide6.QtGui import (QAction, QColor, QIcon, QImage, QKeySequence, QPageSize, QPainter,
                           QPdfWriter, QPixmap, QShortcut)
from PySide6.QtGui import Qt as QtTexte
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFileDialog, QFrame, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMenu, QMessageBox, QPinchGesture, QProgressBar, QScrollArea, QScroller,
                               QSizePolicy, QSpacerItem, QToolButton, QVBoxLayout, QWidget)

from . import devant
from . import export_fond
from . import formule as fm
from . import model as m
from . import pdf_vecteur
from . import recherche
from .canvas import PageWidget, ToolState, draw_formula, draw_paper, draw_stroke, formula_box
from .dialogue_dossiers import DialogueDossiers
from .dialogue_formule import DialogueFormule
from .vignettes import Vignettes
from .vue_pages import VuePages

try:
    from PySide6.QtPdf import QPdfDocument, QPdfDocumentRenderOptions
except ImportError:          # QtPdf absent : l'import de PDF est simplement désactivé
    QPdfDocument = None

APP_NAME = "SMOKY NOTES"

# ---------------------------------------------------------------- icônes (traits fins, style SMOKY)
_ICONS = {
    "cahiers": '<path d="M4 5h6v14H4zM14 5h6v14h-6z"/>',
    "stylo": '<path d="M4 20l1-5L16 4l4 4L9 19zM14 6l4 4"/>',
    "surligneur": '<path d="M5 19h6M7 15l8-11 5 4-8 11H7z"/>',
    "gomme": '<path d="M8 20h12M5 15l9-10 6 6-7 8H9z"/>',
    "formule": '<path d="M17.5 5H7l6 7-6 7h10.5"/>',
    "lasso": '<path d="M12 4c5 0 8 2.5 8 5.5S16 15 12 15s-8-2.5-8-5.5S7 4 12 4zM7 14c-1 2 0 4 2 5"/>',
    "annuler": '<path d="M9 7L4 12l5 5M4 12h10a6 6 0 0 1 0 12"/>',
    "retablir": '<path d="M15 7l5 5-5 5M20 12H10a6 6 0 0 0 0 12"/>',
    "page": '<path d="M6 3h9l4 4v14H6zM12 10v7M8.5 13.5h7"/>',
    "papier": '<path d="M5 4h14v16H5zM5 9h14M5 14h14"/>',
    "doigt": '<path d="M9 11V5a1.5 1.5 0 0 1 3 0v5M12 10V4a1.5 1.5 0 0 1 3 0v6M15 10V6a1.5 1.5 0 0 1 3 0v7c0 4-2.5 7-6 7-2.5 0-4-1-5.5-3L4 13c-.8-1 .5-2.5 1.7-1.7L9 14"/>',
    "export": '<path d="M12 3v12M7 10l5 5 5-5M5 20h14"/>',
    "claude": '<path d="M12 3l2 7 7 2-7 2-2 7-2-7-7-2 7-2z"/>',
    "pdf": '<path d="M6 3h9l4 4v14H6zM9 13h6M9 17h4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "zoomin": '<path d="M10 4a6 6 0 1 1 0 12 6 6 0 0 1 0-12zM15 15l5 5M7.5 10h5M10 7.5v5"/>',
    "zoomout": '<path d="M10 4a6 6 0 1 1 0 12 6 6 0 0 1 0-12zM15 15l5 5M7.5 10h5"/>',
    "suppr": '<path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13"/>',
    "dossier": '<path d="M3 7.5V18a1.5 1.5 0 0 0 1.5 1.5h15A1.5 1.5 0 0 0 21 18V9a1.5 1.5 0 0 0-1.5-1.5H12L10 5H4.5A1.5 1.5 0 0 0 3 6.5z"/>',
    "ouvert": '<path d="M7 10l5 5 5-5"/>',
    "ferme": '<path d="M10 7l5 5-5 5"/>',
    "dupliquer": '<path d="M9 9h10v10H9zM5 15V5h10"/>',
    "copier": '<path d="M8 4h8v3H8zM6 6H5v14h14V6h-1M9 12h6M9 16h4"/>',
    "pages": '<path d="M5 4h5v6H5zM14 4h5v6h-5zM5 14h5v6H5zM14 14h5v6h-5z"/>',
    "menu": '<path d="M12 5.5v.01M12 12v.01M12 18.5v.01" stroke-width="3"/>',
    "fermer": '<path d="M7 7l10 10M17 7L7 17"/>',
    "coller": '<path d="M8 4h8v3H8zM6 6H5v14h14V6h-1M12 10v7M9 14l3 3 3-3"/>',
}


def icon(name, color="#E6E6EA"):
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="%s" '
           'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">%s</svg>') % (color, _ICONS[name])
    pm = QPixmap()
    pm.loadFromData(QByteArray(svg.encode()), "SVG")
    ic = QIcon(pm)
    # outil sans effet pour l'instant : le même trait, estompé (Qt ne le grisait presque pas)
    eteint = QPixmap(pm.size())
    eteint.fill(Qt.transparent)
    p = QPainter(eteint)
    p.setOpacity(0.3)
    p.drawPixmap(0, 0, pm)
    p.end()
    ic.addPixmap(eteint, QIcon.Disabled)
    return ic


class ChromeLabel(QWidget):
    """Nom de l'appli dans la police des titres de la charte (Unbounded 500, blanc), comme la barre de titre
    (TitleBar) des autres applis SMOKY."""
    STOPS = ((0.0, "#FFFFFF"), (0.34, "#D3D5DB"), (0.50, "#767982"), (0.58, "#F5F6F9"), (0.80, "#B4B7BF"), (1.0, "#62656D"))

    def __init__(self, text, px=15, parent=None):
        super().__init__(parent)
        from PySide6.QtGui import QFont, QFontMetricsF
        self.setObjectName("nomAppli")
        self.setAccessibleName(text)
        self._text = text
        self._font = QFont("Unbounded")
        self._font.setPixelSize(px)
        self._font.setWeight(QFont.Light if px >= 30 else QFont.Medium)
        fm = QFontMetricsF(self._font)
        self._pad = 2
        self.setFixedSize(int(fm.horizontalAdvance(text)) + 2 * self._pad, int(fm.height()) + self._pad)
        self._ascent = fm.ascent()

    def text(self):
        return self._text

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setFont(self._font)
        p.setPen(QColor("#F2F2F4"))
        p.drawText(self._pad, int(self._pad / 2 + self._ascent), self._text)
        p.end()


def bulle(texte: str) -> str:
    """Texte d'infobulle montré tel quel : Qt lirait comme du HTML un nom de cahier (PDF importé) qui a des balises."""
    return QtTexte.convertFromPlainText(texte) if QtTexte.mightBeRichText(texte) else texte


class ElidedLabel(QLabel):
    """Titre qui se coupe proprement avec « … » selon la place réellement disponible."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.setTextFormat(Qt.PlainText)
        self._full = ""

    def setFullText(self, text):
        self._full = text
        self.setToolTip(bulle(text))
        self._apply()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply()

    def _apply(self):
        super().setText(self.fontMetrics().elidedText(self._full, Qt.ElideRight, max(20, self.width() - 2)))

    def minimumSizeHint(self):
        return QSize(min(120, self.fontMetrics().horizontalAdvance(self._full) + 4), super().minimumSizeHint().height())

    def sizeHint(self):
        return QSize(min(260, self.fontMetrics().horizontalAdvance(self._full) + 8), super().sizeHint().height())


class ChampRecherche(QLineEdit):
    """Champ avec un bouton « Effacer » de 44 px (celui de Qt en fait 22) ; Échap efface aussi."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("recherche")
        self.setPlaceholderText("Rechercher")
        self.setMinimumHeight(44)
        self.effacer = QToolButton(self, icon=icon("fermer"), toolTip="Effacer la recherche")
        self.effacer.setAccessibleName("Effacer la recherche")
        self.effacer.setFixedSize(44, 44)
        self.effacer.setIconSize(QSize(18, 18))
        self.effacer.setCursor(Qt.ArrowCursor)
        self.effacer.setFocusPolicy(Qt.NoFocus)
        self.effacer.hide()
        self.effacer.clicked.connect(self.clear)
        self.textChanged.connect(self._montrer_effacer)

    def _montrer_effacer(self, texte):
        self.effacer.setVisible(bool(texte))
        self.setTextMargins(0, 0, 36 if texte else 0, 0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.effacer.move(self.width() - 44, (self.height() - 44) // 2)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self.text():
            self.clear()
            return
        super().keyPressEvent(e)


def theme_tokens() -> dict:
    """Jetons de couleur du système de design SMOKY, lus dans Theme.qml (une seule source de vérité)."""
    # charte « Chrome liquide sombre » (valeurs de secours si Theme.qml est introuvable)
    tokens = {"bg": "#070709", "bar": "#0E0F12", "surface": "#111216", "raised": "#1A1C22", "hover": "#22252D",
              "stroke": "#24262D", "strokeStrong": "#33363E", "track": "#1F2127", "ink": "#F2F2F4",
              "silver": "#D1D5DB", "dim": "#A4A8B2", "faint": "#8E95A2", "glacier": "#9FB8FF"}
    here = Path(__file__).resolve()
    for d in (os.environ.get("SMOKY_QML_DIR"), "/usr/lib/smoky-ui/qml", str(here.parents[2] / "smoky-ui/qml")):
        f = Path(d or "", "Smoky/Theme.qml")
        if d and f.exists():
            for name, value in re.findall(r'readonly property color (\w+): "(#[0-9A-Fa-f]{6})"', f.read_text()):
                tokens[name] = value
            break
    return tokens


def build_style(t: dict) -> str:
    g = QColor(t["glacier"])
    sel = f"rgba({g.red()},{g.green()},{g.blue()},0.14)"
    sel_line = f"rgba({g.red()},{g.green()},{g.blue()},0.6)"
    app = QApplication.instance()
    titres = "Nunito" if app and app.font().family() == "Nunito" else "Unbounded"
    return f"""
QMainWindow, QWidget#fond {{ background: {t['bg']}; }}
QWidget {{ color: {t['ink']}; font-size: 13px; }}
QFrame#barre {{ background: {t['bar']}; border-bottom: 1px solid {t['stroke']}; }}
QFrame#cote {{ background: rgba(20,22,28,0.62); border-right: 1px solid {t['stroke']}; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 12px; padding: 6px; }}
QToolButton:hover {{ background: {t['hover']}; }}
QToolButton:checked {{ background: {sel}; border: 1px solid {sel_line}; }}
QToolButton:disabled {{ color: {t['faint']}; }}
QToolButton:checked:disabled {{ background: transparent; border: 1px solid {t['stroke']}; }}
QToolButton#couleur {{ border-radius: 14px; margin: 7px; }}
QToolButton#couleur:checked {{ border: 2px solid {t['ink']}; }}
QLabel#titre {{ font-size: 15px; font-weight: 600; }}
QLabel#sous {{ color: {t['dim']}; font-family: "{titres}"; font-size: 13px; font-weight: 500; letter-spacing: 1.6px; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ padding: 12px 12px; border-radius: 12px; margin: 2px 4px; color: {t['silver']}; border-left: 3px solid transparent; }}
QListWidget::item:selected {{ background: rgba(255,255,255,0.08); color: {t['ink']}; border-left: 3px solid {t['glacier']}; }}
QListWidget::item:hover {{ background: rgba(255,255,255,0.04); }}
QListWidget::item:disabled {{ color: {t['dim']}; }}
QListView#grillePages {{ background: transparent; border: none; outline: none; }}
QFrame#export {{ background: {t['bar']}; border-top: 1px solid {t['stroke']}; }}
QProgressBar {{ background: {t['hover']}; border: none; border-radius: 3px; }}
QProgressBar::chunk {{ background: {t['glacier']}; border-radius: 3px; }}
QFrame#message {{ background: {t['raised']}; border: 1px solid {t['strokeStrong']}; border-radius: 16px; }}
QScrollArea {{ background: {t['bg']}; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px; }}
QScrollBar::handle:vertical {{ background: {t['strokeStrong']}; border-radius: 3px; min-height: 40px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 4px; }}
QScrollBar::handle:horizontal {{ background: {t['strokeStrong']}; border-radius: 3px; min-width: 40px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QMenu {{ background: {t['raised']}; border: 1px solid {t['strokeStrong']}; border-radius: 16px; padding: 6px; }}
QMenu::item {{ padding: 12px 18px; min-height: 20px; border-radius: 8px; }}
QMenu::item:selected {{ background: {t['hover']}; }}
QDialog#dialogueFormule {{ background: {t['surface']}; }}
QMessageBox {{ background: {t['surface']}; }}
QMessageBox QPushButton {{ background: {t['raised']}; border: 1px solid {t['strokeStrong']}; border-radius: 12px;
                          padding: 0 16px; min-height: 44px; }}
QMessageBox QPushButton:default, QMessageBox QPushButton:focus {{ border: 1px solid {sel_line}; }}
QLabel#aide {{ color: {t['dim']}; }}
QLabel#alerte {{ color: {t.get('emberSoft', t['ink'])}; }}
QLineEdit {{ background: {t['raised']}; border: 1px solid {t['strokeStrong']}; border-radius: 12px; padding: 6px 12px;
             font-size: 15px; selection-background-color: {sel_line}; }}
QLineEdit:focus {{ border: 1px solid {sel_line}; }}
QToolButton#palette {{ background: {t['raised']}; border: 1px solid {t['stroke']}; font-size: 15px; }}
QToolButton#palette:hover {{ background: {t['hover']}; }}
QToolButton#principal {{ background: {sel}; border: 1px solid {sel_line}; font-weight: 600; padding: 6px 16px; }}
QToolButton#principal:disabled {{ background: transparent; border: 1px solid {t['stroke']}; color: {t['faint']}; }}
QToolButton#danger {{ color: {t.get('emberSoft', t['ink'])}; padding: 6px 16px; }}
QDialog#dialogueDossiers, QWidget#listeDossiers {{ background: {t['surface']}; }}
QToolButton#confirmer, QToolButton#ranger {{ background: {t['raised']}; border: 1px solid {t['strokeStrong']}; padding: 6px 12px; }}
QToolButton#confirmer[arme="true"] {{ background: {t.get('dangerFill', t['raised'])}; border: 1.5px solid {t.get('ember', t['ink'])};
                                     color: {t.get('emberSoft', t['ink'])}; }}
QToolButton#ranger:checked {{ background: {sel}; border: 1px solid {sel_line}; color: {t['ink']}; }}
"""



PEN_COLORS = [("auto", "Encre"), ("#6ea8ff", "Bleu"), ("#ff6a45", "Rouge"), ("#6fd3a0", "Vert")]
HL_COLORS = [("#ffe14d", "Jaune"), ("#7fd4ff", "Bleu clair"), ("#ff8fc8", "Rose"), ("#9cf08a", "Vert clair")]
WIDTHS = [(1.6, "Fin"), (2.6, "Moyen"), (4.2, "Épais")]


class PdfIllisible(Exception):
    """PDF refusé à l'import ; la raison est affichable telle quelle."""


def charger_pdf(path: Path):
    """QPdfDocument prêt, ou PdfIllisible avec la raison en français."""
    path = Path(path)
    if QPdfDocument is None:
        raise PdfIllisible("La lecture des PDF n'est pas installée (module QtPdf).")
    try:
        with open(path, "rb") as f:
            f.read(1)
    except FileNotFoundError:
        raise PdfIllisible("Ce fichier n'existe plus.")
    except OSError as e:
        raise PdfIllisible(f"Ce fichier ne peut pas être lu : {e.strerror or e}.")
    d = QPdfDocument(None)
    erreur = d.load(str(path))
    if erreur in (QPdfDocument.Error.IncorrectPassword, QPdfDocument.Error.UnsupportedSecurityScheme):
        raise PdfIllisible("Ce PDF est protégé par un mot de passe : Notes ne le garde pas, donc ne peut pas l'annoter.\n"
                           "Ouvre-le dans Firefox avec son mot de passe, imprime-le vers un PDF, puis annote cette copie.")
    if erreur != QPdfDocument.Error.None_ or d.pageCount() < 1:
        raise PdfIllisible("Ce fichier est abîmé, incomplet, ou n'est pas un PDF.")
    if d.pageCount() > PAGES_MAX:
        raise PdfIllisible(f"Ce PDF a {d.pageCount()} pages ; Notes en accepte {PAGES_MAX} au plus dans un cahier.")
    return d


PAGES_MAX = 2000


def tailles_pdf(d):
    """[(largeur, hauteur)] de chaque page, telle qu'on la voit (rotation comprise)."""
    tailles = [d.pagePointSize(i) for i in range(d.pageCount())]
    return [(t.width(), t.height()) for t in tailles]


def rendre_pdf(d, n: int, largeur: float, hauteur: float):
    """Image d'une page, bornée à PIXELS_MAX (très longue page à fort zoom : un peu moins nette, jamais une image géante).
    Les annotations déjà dans le PDF (remarques du prof, champs remplis) sont dessinées aussi."""
    k = min(1.0, (PIXELS_MAX / max(1.0, largeur * hauteur)) ** 0.5)
    o = QPdfDocumentRenderOptions()
    o.setRenderFlags(QPdfDocumentRenderOptions.RenderFlag.Annotations)
    return d.render(n, QSize(max(1, int(largeur * k)), max(1, int(hauteur * k))), o)


PIXELS_MAX = 16_000_000          # 64 Mo : une page A4 à 300 % tient presque dedans


class PdfCache:
    """Pages de PDF rendues en images, seulement quand elles s'affichent. Mémoire bornée en octets : les moins récemment
    vues sont oubliées d'abord (avant la v1.20 : 40 images quelle que soit leur taille, plus de 400 Mo sur le Z13)."""
    OCTETS = 128 << 20

    def __init__(self):
        self.docs, self.images, self.octets = {}, OrderedDict(), 0

    def doc(self, path: Path):
        if QPdfDocument is None:
            return None
        key = str(path)
        if key not in self.docs:
            d = QPdfDocument(None)
            d.load(key)
            self.docs[key] = d if d.pageCount() > 0 else None
        return self.docs[key]

    def oublier_sauf(self, dossier: Path):
        """Cahier changé : les images des autres cahiers sont rendues (leurs documents, petits, restent ouverts : un fil de
        rendu des vignettes peut encore en lire un)."""
        for key in [k for k in self.images if Path(k[0]).parent != dossier]:
            self.octets -= self.images.pop(key).sizeInBytes()

    def image(self, path: Path, n: int, size: QSize):
        key = (str(path), n, size.width(), size.height())
        img = self.images.get(key)
        if img is not None:
            self.images.move_to_end(key)
            return img
        d = self.doc(path)
        if d is None or n >= d.pageCount():
            return None
        img = self.images[key] = rendre_pdf(d, n, size.width(), size.height())
        self.octets += img.sizeInBytes()
        while self.octets > self.OCTETS and len(self.images) > 1:
            self.octets -= self.images.popitem(last=False)[1].sizeInBytes()
        return img


def bandes(boxes, hauteur):
    """Découpe d'une page infinie en bandes (y0, y1) d'au plus `hauteur` unités, une page A4 du PDF chacune.
    Chaque coupe remonte (d'un quart de page au plus) au-dessus de ce qui la traverserait, pour ne pas couper une
    ligne d'écriture ou une formule en deux ; la dernière bande est celle qui contient le bas du contenu (pas de
    page blanche à la fin)."""
    # intervalles verticaux occupés, fusionnés : [(haut, bas)] triés
    occupe = []
    for _x0, y0, _x1, y1 in sorted(boxes, key=lambda b: b[1]):
        if occupe and y0 <= occupe[-1][1]:
            occupe[-1][1] = max(occupe[-1][1], y1)
        else:
            occupe.append([y0, y1])
    hauts = [o[0] for o in occupe]
    bas = occupe[-1][1] if occupe else 0.0
    coupes, y0 = [], 0.0
    while True:
        y1 = y0 + hauteur
        if y1 >= bas:
            coupes.append((y0, y1))
            return coupes
        k = bisect.bisect_left(hauts, y1) - 1          # intervalle qui commence avant la coupe
        if k >= 0 and occupe[k][0] < y1 < occupe[k][1] and occupe[k][0] - 2 > y0 + hauteur * 0.75:
            y1 = occupe[k][0] - 2                       # juste au-dessus de la ligne traversée
        coupes.append((y0, y1))
        y0 = y1


def _dessiner_contenu(p, page, scale, zone=None):
    """Traits et formules d'une page (ceux qui touchent `zone` = (y0, y1) en unités page, si elle est donnée)."""
    def dedans(b):
        return zone is None or (b[3] >= zone[0] and b[1] <= zone[1])

    for s in page.strokes:
        if s.tool == "surligneur" and dedans(s.bbox()):
            draw_stroke(p, s, scale, light=True)
    for f in page.formulas:          # texte vectoriel : net à toutes les tailles, sélectionnable
        if dedans(formula_box(f)):
            draw_formula(p, f, scale, light=True)
    for s in page.strokes:
        if s.tool != "surligneur" and dedans(s.bbox()):
            draw_stroke(p, s, scale, light=True)


def export_pdf(nb: m.Notebook, out: Path, pdf_cache: PdfCache, dark_theme=True, suivi=lambda _part: None) -> bool:
    """Export vectoriel : papier clair, encre foncée (lisible et imprimable).
    Page de PDF : la page d'origine telle quelle (texte net et sélectionnable, format, liens), l'écriture par-dessus.
    PDF que `pdf_vecteur` ne sait pas recopier (chiffré, abîmé) : son fond devient une image à 240 points par pouce.
    Page infinie : découpée en pages A4 successives (imprimable, même format que les autres pages du cahier, lu
    de haut en bas comme à l'écran), coupée entre deux lignes d'écriture ; plus large que l'A4, elle est réduite à
    la largeur de l'A4 (aucune ligne coupée en largeur).
    Écrit à côté puis renommé : lève OSError si le disque refuse, et l'ancien PDF du même nom reste intact.
    Renvoie faux si un fond a dû être mis en image. `suivi` reçoit l'avancement, de 0 à 1 (il peut repartir de 0 : fond
    refait en image)."""
    part = out.with_name(f".{out.name[:60]}.export-{os.getpid()}")
    calque = part.with_name(part.name + ".calque")
    sources, net = {}, True
    try:
        for nom in dict.fromkeys(p.pdf_source[0] for p in nb.pages if p.pdf_source):
            try:
                sources[nom] = _source_vecteur(nb.path / nom, pdf_cache)
            except (pdf_vecteur.NonPris, OSError):
                net = False
        if sources:
            try:
                plan = _ecrire_pdf(nb, calque, pdf_cache, sources, lambda x: suivi(.6 * x))
                _verifier_ecriture(calque)
                pdf_vecteur.assembler(calque, plan, part, nb.name, APP_NAME)
                suivi(.75)
                _controler(nb, part, plan, pdf_cache, lambda x: suivi(.75 + .25 * x))
            except pdf_vecteur.NonPris:
                net = False
                _ecrire_pdf(nb, part, pdf_cache, {}, suivi)
        else:
            _ecrire_pdf(nb, part, pdf_cache, {}, suivi)
        _verifier_ecriture(part)
        os.replace(part, out)
        return net
    finally:
        for s in sources.values():
            s.fermer()
        part.unlink(missing_ok=True)
        calque.unlink(missing_ok=True)


def _verifier_ecriture(f: Path):
    """Qt ne signale pas un disque plein : un PDF entier finit par %%EOF."""
    with open(f, "rb+") as s:
        s.seek(max(0, os.fstat(s.fileno()).st_size - 32))
        if b"%%EOF" not in s.read():
            raise OSError(errno.ENOSPC, "PDF incomplet (plus de place sur le disque ?)")
        os.fsync(s.fileno())


def _source_vecteur(f: Path, pdf_cache):
    """Lecteur du PDF, s'il voit les mêmes pages, aux mêmes proportions, que celles montrées à l'écran."""
    lecteur = pdf_vecteur.Lecteur(f)
    try:
        d = pdf_cache.doc(f)
        if d is None or len(lecteur.pages) != d.pageCount():
            raise pdf_vecteur.NonPris("pages différentes de celles affichées")
        for page, (l, h) in zip(lecteur.pages, tailles_pdf(d)):
            x0, y0, x1, y1, r = lecteur.cadre(page)
            a, b = (x1 - x0, y1 - y0) if r in (0, 180) else (y1 - y0, x1 - x0)
            if abs(a * h - b * l) > 0.01 * a * h:
                raise pdf_vecteur.NonPris("pages différentes de celles affichées")
        return lecteur
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError) as e:
        lecteur.fermer()
        raise pdf_vecteur.NonPris("page inattendue") from e
    except pdf_vecteur.NonPris:
        lecteur.fermer()
        raise


CONTROLES = 16            # pages relues après un export, réparties : les annotées d'abord, et au moins 4 des autres


ECART_MAX = 30            # mesuré sur des exports justes : 0 à 5 ; un mot absent : plus de 60


def _controler(nb, f: Path, plan, pdf_cache, suivi):
    """Relit le PDF écrit et compare des pages, en petit, à ce que l'écran montre : un document que Notes aurait mal
    recopié (contenu inattendu) est refait avec un fond en image plutôt que donné faux."""
    d = QPdfDocument(None)
    d.load(str(f))
    if d.pageCount() != len(plan):
        raise pdf_vecteur.NonPris("relecture : pages manquantes")
    pages = {id(p): p for p in nb.pages if p.pdf_source}
    rangs = [(k, pages[p[3]]) for k, p in enumerate(plan) if p]
    repartis = lambda l, n: [l[i * len(l) // min(n, len(l))] for i in range(min(n, len(l)))]
    annotees = repartis([x for x in rangs if not x[1].empty], CONTROLES)
    rangs = annotees + repartis([x for x in rangs if x[1].empty], max(4, CONTROLES - len(annotees)))
    for fait, (k, page) in enumerate(rangs):
        suivi(fait / len(rangs))
        l, src = 500, page.pdf_source                 # à cette taille un trait fin a déjà sa vraie épaisseur
        h = max(8, min(4 * l, round(l * page.height / page.width)))
        voulue, lue = (QImage(l, h, QImage.Format_RGB32) for _ in range(2))
        for img, fond in ((voulue, rendre_pdf(pdf_cache.doc(nb.path / src[0]), src[1], l, h)), (lue, rendre_pdf(d, k, l, h))):
            img.fill(Qt.white)
            p = QPainter(img)
            p.setRenderHint(QPainter.Antialiasing)
            p.drawImage(QRectF(0, 0, l, h), fond)
            if img is voulue:
                p.scale(1.0, h / (page.height * l / page.width))
                _dessiner_contenu(p, page, l / page.width)
            p.end()
        if _ecart(voulue, lue) > ECART_MAX:
            raise pdf_vecteur.NonPris("relecture : page différente")


def _ecart(a: QImage, b: QImage) -> float:
    """Plus grand écart (0 à 255) entre deux images, sur leur version floue (cases de ≈ 11 px : l'anticrénelage n'y
    compte pas, un mot ou un trait absent si)."""
    t = QSize(max(1, a.width() // 11), max(1, a.height() // 11))
    petites = [i.scaled(t, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB32) for i in (a, b)]
    x, y = (bytes(i.constBits()) for i in petites)
    return max((abs(u - v) for k, (u, v) in enumerate(zip(x, y)) if k % 4 != 3), default=0)


def _ecrire_pdf(nb: m.Notebook, out: Path, pdf_cache: PdfCache, sources, suivi):
    w = QPdfWriter(str(out))
    w.setPageSize(QPageSize(QPageSize.A4))
    w.setPageMargins(QMarginsF(0, 0, 0, 0))
    w.setResolution(96)          # 1 unité page = 1 point à 96 ppp : A4 = 794 × 1123
    w.setTitle(nb.name)
    w.setCreator(APP_NAME)
    if nb.pages and nb.pages[0].mesuree:
        _format(w, nb.pages[0])
    p = QPainter()
    if not p.begin(w):
        raise OSError(errno.EACCES, "ce dossier refuse l'écriture")
    try:
        return _dessiner_pdf(nb, w, p, pdf_cache, sources, suivi)
    finally:
        p.end()


def _format(w: QPdfWriter, page):
    """Feuille de l'export : l'A4, ou la largeur de l'A4 aux proportions du PDF importé."""
    a4 = not page.mesuree or abs(page.height - m.PAGE_H) < 1.5
    w.setPageSize(QPageSize(QPageSize.A4) if a4 else
                  QPageSize(QSizeF(page.width * .75, page.height * .75), QPageSize.Point, "", QPageSize.ExactMatch))
    w.setPageMargins(QMarginsF(0, 0, 0, 0))


def _dessiner_pdf(nb: m.Notebook, w: QPdfWriter, p: QPainter, pdf_cache: PdfCache, sources, suivi):
    """Dessine toutes les pages ; `sources` : PDF dont le fond sera recopié ensuite (rien n'en est dessiné ici).
    Renvoie le plan pour `pdf_vecteur.assembler` : une entrée par page écrite."""
    p.setRenderHint(QPainter.Antialiasing)
    scale = min(w.width() / m.PAGE_W, w.height() / m.PAGE_H) if not nb.pages[0].mesuree else w.width() / m.PAGE_W
    premiere, plan = True, []
    for fait, page in enumerate(nb.pages):
        suivi(fait / len(nb.pages))
        if not premiere:
            _format(w, page)
        if page.infinite:
            k = min(1.0, m.PAGE_W / page.width)          # page élargie : réduite à la largeur de l'A4
            s = scale * k
            hauteur = m.PAGE_H / k
            boxes = [st.bbox() for st in page.strokes if st.points] + [formula_box(f) for f in page.formulas]
            for y0, y1 in bandes(boxes, hauteur):
                if not premiere:
                    w.newPage()
                premiere = False
                plan.append(None)
                feuille = QRectF(0, y0 * s, page.width * s, hauteur * s)
                p.save()
                p.translate(0, -y0 * s)
                p.setClipRect(feuille)
                draw_paper(p, page, QRectF(0, 0, page.width * s, max(page.height, y0 + hauteur) * s), s,
                           dark_theme=False, clip=feuille)
                p.setClipRect(QRectF(0, y0 * s, page.width * s, (y1 - y0) * s))
                _dessiner_contenu(p, page, s, (y0, y1))
                p.restore()
            continue
        if not premiere:
            w.newPage()
        premiere = False
        src = page.pdf_source
        if src and src[0] in sources and src[1] < len(sources[src[0]].pages):
            plan.append((sources[src[0]], src[1], not page.empty, id(page)))
            _dessiner_contenu(p, page, scale)
            continue
        plan.append(None)
        rect = QRectF(0, 0, page.width * scale, page.height * scale)
        img = None
        d = pdf_cache.doc(nb.path / src[0]) if src else None
        if d is not None and src[1] < d.pageCount():
            fond = rendre_pdf(d, src[1], page.width * 2.5, page.height * 2.5)
            img = QImage(fond.size(), QImage.Format_RGB32)
            img.fill(Qt.white)
            q = QPainter(img)
            q.drawImage(0, 0, fond)
            q.end()
            # du texte se range mieux sans perte (et reste net), une page scannée en JPEG : estimé sur une ligne sur 16
            lignes = b"".join(bytes(img.constScanLine(y)) for y in range(0, img.height(), 16))
            p.setRenderHint(QPainter.LosslessImageRendering, 16 * len(zlib.compress(lignes, 1)) < 1_500_000)
        draw_paper(p, page, rect, scale, dark_theme=False, pdf_image=img)
        _dessiner_contenu(p, page, scale)
    return plan


class NotesWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon.fromTheme("smoky-notes"))
        self.resize(1180, 820)
        self.tools = ToolState()
        self.tools.jetons = theme_tokens()
        self.tools.icones = {n: icon(n) for n in ("dupliquer", "copier", "coller", "suppr")}
        self.history = m.History()
        self.pdf_cache = PdfCache()
        self.vignettes = Vignettes(self.pdf_cache, parent=self)
        self.index_formules = recherche.IndexFormules()
        self._pincement_ignore = False       # pincement commencé avec le stylet sur la page : c'était la paume
        self._touche_ignoree = False         # suite de contacts commencée par la paume : rien n'en est transmis
        self.nb = None
        self._export = None                  # export en cours, dans un autre processus (export_fond)
        self.pages = []
        self._pdf_attendu = None             # PDF demandé pendant une saisie
        self.zoom = 1.0
        self.fit_width = True

        self.save_timer = QTimer(self, singleShot=True, interval=1200, timeout=self._sauver_bientot)
        self._non_ecrit = None              # moment du premier changement pas encore sur le disque
        # où on en est dans chaque cahier : retenu à part, au changement de cahier, à la fermeture, ou quand la page n'a
        # plus bougé depuis 3 s (~/.local/state/smoky, jamais dans le cahier)
        positions = _smoky_ui("positions")
        self.positions = positions.Positions(positions.dossier_etat() / "notes-positions.json")
        self.position_timer = QTimer(self, singleShot=True, interval=3000, timeout=self._retenir_position)
        self._reprise = None                 # (page, hauteur, colonne) à retrouver dès que la fenêtre a sa taille
        self._volet_voulu = True
        cote = os.environ.get("SMOKY_NOTES_COTE")          # captures des tests : volet imposé ouvert / fermé
        self._volet_force = None if cote is None else cote == "1"

        fond = QWidget(objectName="fond")
        root = QHBoxLayout(fond)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setCentralWidget(fond)

        # --- colonne des cahiers
        self.side = QFrame(objectName="cote")
        self.side.setFixedWidth(250)
        sl = QVBoxLayout(self.side)
        sl.setContentsMargins(10, 16, 10, 12)
        # titres du volet alignés à 16 px du bord, comme le nom des autres applis dans leur barre de titre (v1.02)
        nom = ChromeLabel("Notes")
        nom.setContentsMargins(0, 0, 0, 0)
        ligne_nom = QHBoxLayout()
        ligne_nom.setContentsMargins(3, 0, 0, 0)        # ChromeLabel dessine à son propre retrait, sans les marges
        ligne_nom.addWidget(nom)
        ligne_nom.addStretch(1)
        sl.addLayout(ligne_nom)
        sl.addSpacing(6)
        lab = QLabel("CAHIERS", objectName="sous")
        lab.setContentsMargins(5, 0, 0, 6)
        sl.addWidget(lab)
        self.recherche = ChampRecherche()
        self.recherche.setAccessibleName("Rechercher un cahier, un dossier ou une formule")
        self.recherche.setToolTip("Noms des cahiers et des dossiers, texte des formules tapées (Ctrl+F)")
        self.recherche.textChanged.connect(lambda _t: self._chercher_bientot.start())
        self.recherche.returnPressed.connect(self._ouvrir_premier_resultat)
        self.recherche.installEventFilter(self)
        self._chercher_bientot = QTimer(self, singleShot=True, interval=120, timeout=self._lancer_recherche)
        self._lire_formules = QTimer(self, interval=0, timeout=self._avancer_index)
        sl.addWidget(self.recherche)
        sl.addSpacing(4)
        self.folders = m.Folders.load()
        self.list = QListWidget()
        self.list.setIconSize(QSize(self.ICONE_LISTE, self.ICONE_LISTE))
        self.list.itemClicked.connect(self.list_clicked)
        for touche in (Qt.Key_Return, Qt.Key_Enter):       # au clavier : même effet qu'un appui
            QShortcut(QKeySequence(touche), self.list, activated=lambda: self.list_clicked(self.list.currentItem()),
                      context=Qt.WidgetShortcut)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.notebook_menu)
        # au doigt : appui long = même menu que le clic droit (renommer, ranger dans un dossier)
        self.list.viewport().grabGesture(Qt.TapAndHoldGesture)
        self.list.viewport().installEventFilter(self)
        sl.addWidget(self.list, 1)
        for text, ic, slot in (("Nouveau cahier", "plus", None),
                               ("Dossiers", "dossier", self.manage_folders),
                               ("Importer un PDF", "pdf", self.import_pdf)):
            b = QToolButton(text=text, icon=icon(ic))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.setMinimumHeight(44)
            if slot is None:
                # format choisi à la création : pages A4, ou une page infinie qui s'agrandit quand on écrit
                nmenu = QMenu(self)
                nmenu.addAction("Cahier à pages A4…", lambda: self.new_notebook(False))
                nmenu.addAction("Cahier à page infinie…", lambda: self.new_notebook(True))
                b.setMenu(nmenu)
                b.setPopupMode(QToolButton.InstantPopup)
                self.new_btn = b
            else:
                b.clicked.connect(slot)
            if ic == "pdf" and QPdfDocument is None:
                b.setEnabled(False)
                b.setToolTip("Module QtPdf absent")
            sl.addWidget(b)
        root.addWidget(self.side)

        # --- zone principale : barre d'outils + pages
        main = QVBoxLayout()
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        root.addLayout(main, 1)
        main.addWidget(self._toolbar())

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignHCenter)
        self.column = QWidget(objectName="fond")
        self.col_layout = QVBoxLayout(self.column)
        self.col_layout.setContentsMargins(24, 24, 24, 48)
        self.col_layout.setSpacing(24)
        self.col_layout.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.scroll.setWidget(self.column)
        main.addWidget(self.scroll, 1)
        for barre in (self.scroll.verticalScrollBar(), self.scroll.horizontalScrollBar()):
            barre.valueChanged.connect(lambda _v: self.position_timer.start())      # start(_v) prendrait _v pour un délai
        self.vue = VuePages(self.vignettes, self.tools.jetons, {"menu": icon("menu")})
        self.vue.hide()
        self.vue.aller.connect(self.aller_page)
        self.vue.deplacer.connect(self.deplacer_page)
        self.vue.supprimer.connect(self.supprimer_page)
        self.vue.annuler.connect(self.undo)
        self.vue.fermer.connect(self.fermer_vue)
        main.addWidget(self.vue, 1)
        main.addWidget(self._bandeau_export())
        # Doigt : défilement « à l'inertie » et pincement pour zoomer
        QScroller.grabGesture(self.scroll.viewport(), QScroller.TouchGesture)
        self.scroll.viewport().grabGesture(Qt.PinchGesture)
        self.scroll.viewport().installEventFilter(self)

        for seq, slot in ((QKeySequence.Undo, self.undo), (QKeySequence.Redo, self.redo),
                          (QKeySequence("Ctrl+Shift+Z"), self.redo), (QKeySequence.Delete, self.delete_selection),
                          (QKeySequence.ZoomIn, lambda: self.set_zoom(self.zoom * 1.15, False)),
                          (QKeySequence.ZoomOut, lambda: self.set_zoom(self.zoom / 1.15, False)),
                          (QKeySequence("Ctrl+E"), self.export), (QKeySequence.Copy, self.copy_selection),
                          (QKeySequence.Paste, self.paste), (QKeySequence("Ctrl+D"), self.duplicate_selection),
                          (QKeySequence("Ctrl+G"), self.basculer_vue), (QKeySequence.Find, self.focus_recherche)):
            QShortcut(seq, self, activated=slot, autoRepeat=seq != QKeySequence.Delete)     # Suppr tenue : une seule page

        # barre d'état seulement le temps d'un message (sinon elle mange 20 px de page en permanence)
        etat = self.statusBar()
        etat.hide()
        etat.messageChanged.connect(lambda texte: etat.setVisible(bool(texte)))

        self._adapter()
        self.refresh_list()
        books = m.list_notebooks()
        if books:
            # le dernier cahier ouvert ; effacé ou jamais noté : le dernier modifié
            self.open_notebook(Path(self.positions.derniere({str(b[0]) for b in books}) or books[0][0]))
        else:
            self.open_notebook(m.Notebook.create("Mon premier cahier").path, reprendre=False)

    # ------------------------------------------------------------ barre d'outils
    def _btn(self, ic, tip, slot=None, checkable=False):
        b = QToolButton(icon=icon(ic), toolTip=tip, checkable=checkable)
        b.setIconSize(QSize(22, 22))
        b.setFixedSize(44, 44)
        b.setAccessibleName(tip)
        if slot:
            b.clicked.connect(slot)
        return b

    def _toolbar(self):
        # Barre de titre de la charte (44 px + marges). En fenêtre étroite (demi-écran du Z13 : 768 px), les
        # actions passent sur une 2e ligne, puis les outils sur une 3e : la barre n'impose plus ~1 300 px.
        bar = QFrame(objectName="barre")
        self.bar = bar
        rangees = QVBoxLayout(bar)
        rangees.setContentsMargins(10, 8, 14, 8)
        rangees.setSpacing(4)
        self.rangees = [QHBoxLayout() for _ in range(3)]
        for r in self.rangees:
            r.setSpacing(4)
            rangees.addLayout(r)
        lay = self.rangees[0]
        lay.addWidget(self._btn("cahiers", "Afficher / masquer les cahiers", self.toggle_side))
        self.pages_btn = self._btn("pages", "Pages du cahier : aller, déplacer, supprimer (Ctrl+G)", self.basculer_vue,
                                   checkable=True)
        lay.addWidget(self.pages_btn)
        lay.addSpacing(4)
        self.title = ElidedLabel(objectName="titre")
        self.title.setProperty("libre", True)          # nom du cahier, choisi par l'utilisateur : peut s'élider
        self.title.setMaximumWidth(260)
        self.title.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        lay.addWidget(self.title)
        lay.addStretch(1)

        self.tb_outils = QWidget()
        lay = QHBoxLayout(self.tb_outils)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.tool_group = QButtonGroup(self)
        self.tool_buttons = {}
        for name, tip in (("stylo", "Stylo"), ("surligneur", "Surligneur"), ("gomme", "Gomme"),
                          ("lasso", "Sélection (lasso) : entourer puis déplacer")):
            b = self._btn(name, tip, checkable=True)
            b.clicked.connect(lambda _=False, n=name: self.set_tool(n))
            self.tool_group.addButton(b)
            self.tool_buttons[name] = b
            lay.addWidget(b)
            if name == "stylo":
                b.setChecked(True)
        lay.addSpacing(12)

        self.color_group = QButtonGroup(self)
        self.color_buttons = []
        for i in range(4):
            # pastille de 30 px dessinée, 44 px sous le doigt (marge de la feuille de style ; v0.97 : 30 × 30)
            b = QToolButton(objectName="couleur", checkable=True)
            b.setFixedSize(44, 44)
            b.clicked.connect(lambda _=False, k=i: self.set_color(k))
            self.color_group.addButton(b)
            self.color_buttons.append(b)
            lay.addWidget(b)
        lay.addSpacing(8)
        self.width_btn = QToolButton(text="Moyen")
        self.width_btn.setFixedHeight(44)
        self.width_btn.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self)
        for w, label in WIDTHS:
            menu.addAction(label, lambda w=w, label=label: self.set_width(w, label))
        self.width_btn.setMenu(menu)
        # largeur fixe, celle du plus long libellé (« Épais ») : jamais écrasé en « … », et la barre ne bouge pas
        # quand on change d'épaisseur ; c'est le titre du cahier qui s'élide en premier
        larg = 44
        for _w, label in WIDTHS:
            self.width_btn.setText(label)
            larg = max(larg, self.width_btn.sizeHint().width())
        self.width_btn.setText("Moyen")
        self.width_btn.setFixedWidth(larg)
        lay.addWidget(self.width_btn)

        self.tb_actions = QWidget()
        lay = QHBoxLayout(self.tb_actions)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(self._btn("annuler", "Annuler (Ctrl+Z)", self.undo))
        lay.addWidget(self._btn("retablir", "Rétablir (Ctrl+Maj+Z)", self.redo))
        self.suppr_btn = self._btn("suppr", "Supprimer la sélection", self.delete_selection)
        lay.addWidget(self.suppr_btn)
        lay.addSpacing(12)
        lay.addWidget(self._btn("zoomout", "Dézoomer", lambda: self.set_zoom(self.zoom / 1.15, False)))
        lay.addWidget(self._btn("zoomin", "Zoomer", lambda: self.set_zoom(self.zoom * 1.15, False)))
        # Outil Formule (v1.12) : rangé avec les insertions (page), pas avec les crayons, pour que la ligne des
        # outils tienne toujours en demi-écran volet ouvert ; il fait partie du même groupe exclusif d'outils.
        fb = self._btn("formule", "Formule : appuyer sur la page pour en taper une (LaTeX simple) ; "
                                  "appuyer sur une formule pour la modifier, la glisser pour la déplacer",
                       checkable=True)
        fb.clicked.connect(lambda _=False: self.set_tool("formule"))
        self.tool_group.addButton(fb)
        self.tool_buttons["formule"] = fb
        self.formula_btn = fb
        lay.addWidget(fb)
        pb = self._btn("page", "Ajouter une page")
        pmenu = QMenu(self)
        for kind, label in (("lignes", "Page lignée"), ("quadrillage", "Page quadrillée"),
                            ("points", "Page à points"), ("blanc", "Page blanche")):
            pmenu.addAction(label, lambda k=kind: self.add_page(k))
        pmenu.addSeparator()
        # page infinie : même fond, elle s'agrandit vers le bas (et à droite) quand on écrit près du bord
        for kind, label in (("lignes", "Page infinie lignée"), ("quadrillage", "Page infinie quadrillée"),
                            ("points", "Page infinie à points"), ("blanc", "Page infinie blanche")):
            pmenu.addAction(label, lambda k=kind: self.add_page(k, True))
        pmenu.addSeparator()
        pmenu.addAction("Supprimer la dernière page vide", self.remove_last_empty_page)
        pb.setMenu(pmenu)
        pb.setPopupMode(QToolButton.InstantPopup)
        lay.addWidget(pb)
        self.finger_btn = self._btn("doigt", "Dessiner au doigt (sinon le doigt fait défiler)", checkable=True)
        self.finger_btn.toggled.connect(lambda on: setattr(self.tools, "finger_draws", on))
        lay.addWidget(self.finger_btn)
        lay.addWidget(self._btn("export", "Exporter en PDF (Ctrl+E)", self.export))
        self._claude = None                                  # créé au premier appui : rien de chargé avant
        lay.addWidget(self._btn("claude", "Demander à Claude (voit la page affichée)", self.ouvrir_claude))
        self._paint_colors()
        self._lignes = None
        self._espace = QSpacerItem(12, 0, QSizePolicy.Fixed, QSizePolicy.Minimum)   # entre outils et actions
        self._ranger_barre(1)
        return bar

    def ouvrir_claude(self):
        """Panneau Claude commun aux applis (v1.22). L'écriture au stylet part en image, à l'envoi d'une question."""
        if self._claude is None:
            self._claude = _smoky_ui("assistant").Assistant("Notes", self._regard, self)
        self._claude.ouvrir()

    def _regard(self):
        return "Cahier : " + self.title._full, _smoky_ui("assistant").png(self.grab().toImage())

    # ------------------------------------------------------------ fenêtre étroite (demi-écran, tablette)
    VOLET = 250              # largeur du volet des cahiers
    REPLI = 1000             # sous cette largeur, le volet se replie tout seul (un appui le rouvre)

    def _ranger_barre(self, lignes):
        """Outils et actions sur la 1re ligne (1), actions sur la 2e (2), ou outils 2e et actions 3e (3)."""
        if lignes == self._lignes:
            return
        self._lignes = lignes
        r0, r1, r2 = self.rangees
        for w in (self.tb_outils, self.tb_actions):
            for r in self.rangees:
                r.removeWidget(w)
        r0.removeItem(self._espace)
        for r in (r1, r2):
            while r.count():
                r.takeAt(0)                                  # anciens ressorts
        if lignes == 1:
            r0.addWidget(self.tb_outils)
            r0.addItem(self._espace)
            r0.addWidget(self.tb_actions)
        elif lignes == 2:
            r0.addWidget(self.tb_outils)
            r1.addStretch(1)
            r1.addWidget(self.tb_actions)
        else:
            r1.addWidget(self.tb_outils)
            r1.addStretch(1)
            r2.addStretch(1)
            r2.addWidget(self.tb_actions)
        self.bar.setFixedHeight(16 + lignes * 44 + (lignes - 1) * 4)

    def _largeurs(self):
        """(début de la 1re ligne, outils, actions) en px, d'après les tailles réelles (police comprise)."""
        debut = 10 + 14 + 2 * (44 + 4) + 8 + self.title.minimumSizeHint().width() + 4
        return debut, self.tb_outils.sizeHint().width(), self.tb_actions.sizeHint().width()

    def _adapter(self):
        """Volet et lignes de la barre selon la largeur de la fenêtre ; minimum = ce qui tient vraiment."""
        w = self.width()
        etroite = w < self.REPLI
        if etroite != getattr(self, "_etroite", None):
            self._etroite = etroite
            self.side.setVisible(self._volet_voulu and not etroite if self._volet_force is None else self._volet_force)
        debut, outils, actions = self._largeurs()
        volet = self.VOLET if not self.side.isHidden() else 0   # isVisible() : faux avant show()
        dispo = w - volet
        if dispo >= debut + outils + 12 + actions:
            self._ranger_barre(1)
        elif dispo >= debut + outils:
            self._ranger_barre(2)
        else:
            self._ranger_barre(3)
        mini = max(debut, outils + 24, actions + 24) + volet
        if self.minimumWidth() != max(560, mini):
            self.setMinimumWidth(max(560, mini))

    def toggle_side(self):
        self._volet_force = None
        self._volet_voulu = self.side.isHidden()
        if self._volet_voulu and getattr(self, "_etroite", False):
            self._volet_force = True                         # rouvert à la main en fenêtre étroite : il reste
        self.side.setVisible(self._volet_voulu)
        self._adapter()
        QTimer.singleShot(0, self._fit)                     # la page se remet à la largeur qui reste

    def _paint_colors(self):
        hl = self.tools.tool == "surligneur"
        palette = HL_COLORS if hl else PEN_COLORS
        current = self.tools.highlight_color if hl else self.tools.color
        for b, (c, label) in zip(self.color_buttons, palette):
            shown = "#F2F2F4" if c == "auto" else c
            b.setStyleSheet(f"QToolButton#couleur {{ background: {shown}; }}"
                            f"QToolButton#couleur:disabled {{ background: {self.tools.jetons['strokeStrong']}; }}")
            b.setToolTip(label)
            b.setAccessibleName(label)
            b.setChecked(c == current)
            b.setEnabled(self.tools.tool in ("stylo", "surligneur", "formule"))

    # ------------------------------------------------------------ actions des outils
    def set_tool(self, name):
        self.tools.tool = name
        if name in self.tool_buttons:
            self.tool_buttons[name].setChecked(True)         # la barre montre toujours l'outil actif
        if name != "lasso":
            for w in self.pages:
                w.clear_selection()
        self._paint_colors()

    def set_color(self, k):
        if self.tools.tool == "surligneur":
            self.tools.highlight_color = HL_COLORS[k][0]
        else:
            self.tools.color = PEN_COLORS[k][0]
        self._paint_colors()

    def set_width(self, w, label):
        self.tools.width = w
        self.width_btn.setText(label)

    def undo(self):
        page = self.history.undo()
        self._after_history(page)

    def redo(self):
        page = self.history.redo()
        self._after_history(page)

    def _after_history(self, page):
        if page is None:
            return
        self.vignettes.oublier(page)
        if [w.page for w in self.pages] != self.nb.pages:      # page déplacée, supprimée ou remise
            self._ranger_pages()
            remise = any(p is page for p in self.nb.pages)
            if not self.vue.isHidden():
                self.vue.taire()
                self._remplir_vue(page if remise else None)
            elif remise:
                self.aller_page(self.nb.pages.index(page))    # on voit ce qui vient de revenir
            self.schedule_save()
            return
        if not self.vue.isHidden():
            self.vue.grille.demander_visibles()
        for w in self.pages:
            if w.page is page:
                w.clear_selection()
                w.invalidate()
                w.grow()                    # rétablir peut ramener un trait plus bas : la page infinie suit
        self.schedule_save()

    def delete_selection(self):
        if not self.vue.isHidden():                 # Suppr dans la vue des pages : la page choisie
            if self.vue.grille.hasFocus() and self.vue.grille.currentIndex().isValid():
                self.supprimer_page(self.vue.grille.currentIndex().row())
            return
        for w in self.pages:
            if w.delete_selection():
                return

    def copy_selection(self):
        for w in self.pages:
            if w.copy_selection():
                return

    def duplicate_selection(self):
        for w in self.pages:
            if (w._selection or w._sel_formulas) and w.duplicate_selection():
                return

    def paste(self):
        """Ctrl+V : sur la page où « Coller ici » est proposé, sinon au milieu de ce qu'on voit."""
        if not self.tools.clipboard or not self.pages or not self.vue.isHidden():
            return
        for w in self.pages:
            if w._paste_at is not None:
                w.paste(*w._paste_at)
                return
        vp = self.scroll.viewport()
        centre = vp.rect().center()
        for w in self.pages:
            pos = w.mapFrom(vp, centre)
            if w.rect().contains(pos):
                x, y = w._to_page(QPointF(pos))
                w.paste(x - 60, y - 40)
                return
        self.pages[0].paste(40, 40)

    # ------------------------------------------------------------ cahiers
    def _set_title(self):
        self.title.setFullText(self.nb.name)
        self.title.updateGeometry()

    ICONE_LISTE = 18          # chevron des dossiers, et retrait des cahiers rangés dedans
    ROLE_DOSSIER = Qt.UserRole + 1

    ROLE_PAGE = Qt.UserRole + 2
    MAX_FORMULES = 40         # formules montrées au plus par recherche (une requête trop courte en trouve des centaines)

    def refresh_list(self):
        if self.recherche.text().strip():
            self._montrer_resultats()
            return
        self.list.clear()
        # nom élidé « … » à la largeur du volet (Qt le coupait net, sans « … ») ; nom complet en bulle et pour
        # le lecteur d'écran. Volet de largeur fixe : marges du volet 20, de l'élément 30 + 8, barre de défilement 12 ;
        # une ligne avec icône (dossier, ou cahier rangé : retrait) perd encore l'icône et son espacement.
        place = self.VOLET - 20 - 38 - 12
        place_icone = place - self.ICONE_LISTE - 8
        fm = self.list.fontMetrics()
        retrait = QPixmap(self.ICONE_LISTE, self.ICONE_LISTE)
        retrait.fill(Qt.transparent)
        for folder, books in self.folders.tree(m.list_notebooks()):
            if folder is not None:
                n = len(books)
                compte = f"{n} cahier{'s' if n > 1 else ''}"
                ouvert = folder["ouvert"]
                it = QListWidgetItem(icon("ouvert" if ouvert else "ferme"),
                                     f"{fm.elidedText(folder['nom'], Qt.ElideRight, place_icone)}\n{compte}")
                it.setToolTip(bulle(folder["nom"]))
                it.setData(Qt.AccessibleTextRole,
                           f"Dossier {folder['nom']}, {compte}, {'ouvert' if ouvert else 'replié'}")
                it.setData(self.ROLE_DOSSIER, folder["id"])
                self.list.addItem(it)
                if not ouvert:
                    continue
            for path, name, n, _ in books:
                pages = f"{n} page{'s' if n > 1 else ''}"
                largeur = place if folder is None else place_icone
                it = QListWidgetItem(f"{fm.elidedText(name, Qt.ElideRight, largeur)}\n{pages}")
                if folder is not None:
                    it.setIcon(QIcon(retrait))
                it.setToolTip(bulle(name))
                it.setData(Qt.AccessibleTextRole, f"{name}, {pages}")
                it.setData(Qt.UserRole, str(path))
                self.list.addItem(it)
                if self.nb and Path(path) == self.nb.path:
                    it.setSelected(True)

    # -- recherche (noms des cahiers et des dossiers, texte des formules)
    def focus_recherche(self):
        if self.side.isHidden():
            self.toggle_side()
        self.recherche.setFocus(Qt.ShortcutFocusReason)
        self.recherche.selectAll()

    def _lancer_recherche(self):
        self._lire_formules.stop()
        if self.recherche.text().strip():
            self.save()                              # une formule tapée à l'instant se trouve aussi
            if self.index_formules.preparer(m.list_notebooks()):
                self._lire_formules.start()
        self.refresh_list()

    def _avancer_index(self):
        """Lit les formules par tranches de quelques ms, puis complète les résultats."""
        fin = time.perf_counter() + 0.006
        while time.perf_counter() < fin:
            if not self.index_formules.avancer():
                self._lire_formules.stop()
                self.refresh_list()
                return

    def _montrer_resultats(self):
        self.list.clear()
        place = self.VOLET - 20 - 38 - 12
        fm = self.list.fontMetrics()
        retrait = QPixmap(self.ICONE_LISTE, self.ICONE_LISTE)
        retrait.fill(Qt.transparent)
        reste = self.MAX_FORMULES
        for (path, name, n, _), folder, formules in recherche.chercher(
                m.list_notebooks(), self.folders, self.index_formules, self.recherche.text()):
            pages = f"{n} page{'s' if n > 1 else ''}"
            sous = f"{pages} · {folder['nom']}" if folder else pages
            it = QListWidgetItem(f"{fm.elidedText(name, Qt.ElideRight, place)}\n{fm.elidedText(sous, Qt.ElideRight, place)}")
            it.setToolTip(bulle(name))
            it.setData(Qt.AccessibleTextRole, f"{name}, {sous}")
            it.setData(Qt.UserRole, str(path))
            self.list.addItem(it)
            if self.nb and Path(path) == self.nb.path:
                it.setSelected(True)
            for rang, source in formules[:reste]:
                clair = recherche.texte_clair(source)
                it = QListWidgetItem(QIcon(retrait), f"{fm.elidedText(clair, Qt.ElideRight, place - self.ICONE_LISTE - 8)}"
                                                     f"\nPage {rang + 1}")
                it.setToolTip(bulle(clair))
                it.setData(Qt.AccessibleTextRole, f"Formule {clair}, page {rang + 1} de {name}")
                it.setData(Qt.UserRole, str(path))
                it.setData(self.ROLE_PAGE, rang)
                self.list.addItem(it)
            reste -= len(formules[:reste])
        if not self.list.count():
            texte = "Recherche…" if self._lire_formules.isActive() else "Aucun résultat"
            it = QListWidgetItem(f"{texte}\nNoms et formules tapées")
            it.setFlags(Qt.NoItemFlags)
            self.list.addItem(it)

    def _ouvrir_premier_resultat(self):
        if self._chercher_bientot.isActive():        # Entrée tapée avant la fin du délai de frappe
            self._chercher_bientot.stop()
            self._lancer_recherche()
        it = self.list.item(0)
        if self.recherche.text().strip() and it is not None and it.flags() & Qt.ItemIsEnabled:
            self.list_clicked(it)

    def list_clicked(self, it):
        if it is None:
            return
        fid = it.data(self.ROLE_DOSSIER)
        if fid:
            d = self.folders.get(fid)
            if d is not None:
                self.folders.set_open(fid, not d["ouvert"])     # un appui replie / déplie le dossier
                self.save_folders()
            return
        if not it.data(Qt.UserRole):
            return
        path, rang = Path(it.data(Qt.UserRole)), it.data(self.ROLE_PAGE)      # lus avant : la liste va être refaite
        if self.nb is None or path != self.nb.path or rang is None:
            self.open_notebook(path)
        if rang is not None and self.nb.path == path and rang < len(self.pages):
            self.aller_page(rang)

    def save_folders(self):
        try:
            self.folders.save()
        except OSError as e:
            self.statusBar().showMessage(f"Enregistrement des dossiers impossible : {e}", 8000)
        self.refresh_list()

    def manage_folders(self):
        dlg = DialogueDossiers(self.folders, self.nb.path if self.nb else None, self.nb.name if self.nb else "",
                               self.refresh_list, self)
        dlg.exec()
        self.refresh_list()

    def build_item_menu(self, it):
        """Menu d'un élément du volet (clic droit ou appui long)."""
        menu = QMenu(self)
        fid = it.data(self.ROLE_DOSSIER)
        if not fid and not it.data(Qt.UserRole):        # « Aucun résultat »
            return menu
        if fid:
            menu.addAction("Gérer les dossiers…", self.manage_folders)
            return menu
        path = Path(it.data(Qt.UserRole))
        menu.addAction("Renommer", lambda: self.rename_notebook(path))
        ranger = menu.addMenu(icon("dossier"), "Ranger dans")
        actuel = self.folders.folder_of(path)
        a = ranger.addAction("Sans dossier", lambda: self.place_notebook(path, None))
        a.setCheckable(True)
        a.setChecked(actuel is None)
        for d in self.folders.folders:
            a = ranger.addAction(d["nom"], lambda f=d["id"]: self.place_notebook(path, f))
            a.setCheckable(True)
            a.setChecked(actuel == d["id"])
        ranger.addSeparator()
        ranger.addAction("Nouveau dossier…", lambda: self.place_in_new_folder(path))
        return menu

    def place_notebook(self, path, folder_id):
        self.folders.place(path, folder_id)
        if folder_id is not None:
            self.folders.set_open(folder_id, True)         # on voit où le cahier est parti
        self.save_folders()

    def place_in_new_folder(self, path):
        name, ok = QInputDialog.getText(self, "Nouveau dossier", "Nom du dossier :", text="Nouveau dossier")
        if ok and name.strip():
            self.place_notebook(path, self.folders.create(name))

    def notebook_menu(self, pos):
        it = self.list.itemAt(pos)
        if not it:
            return
        menu = self.build_item_menu(it)
        if menu.actions():
            menu.exec(self.list.mapToGlobal(pos))

    def rename_notebook(self, path):
        nb = self.nb if self.nb and self.nb.path == path else m.Notebook.open(path)
        name, ok = QInputDialog.getText(self, "Renommer", "Nouveau nom :", text=nb.name)
        if ok and name.strip():
            ancien, nb.name = nb.name, name.strip()
            try:
                nb.save(only_dirty=True)
            except OSError as e:
                nb.name = ancien
                self._avis_disque("Ce cahier n'a pas pu être renommé", e)
                return
            if nb is self.nb:
                self._set_title()
            self.refresh_list()

    def new_notebook(self, infinite=False):
        titre = "Nouveau cahier à page infinie" if infinite else "Nouveau cahier"
        name, ok = QInputDialog.getText(self, titre, "Nom du cahier :", text="Nouveau cahier")
        if ok and name.strip():
            try:
                nb = m.Notebook.create(name.strip(), infinite=infinite)
            except OSError as e:
                self._avis_disque("Ce cahier n'a pas pu être créé", e)
                return
            self.open_notebook(nb.path, reprendre=False)

    def _avis_disque(self, quoi, e: OSError):
        raison = "plus assez de place sur le disque" if e.errno in (errno.ENOSPC, errno.EDQUOT) else e.strerror or e
        QMessageBox.warning(self, APP_NAME, f"{quoi} : {raison}.")

    def open_notebook(self, path: Path, reprendre=True):
        """Ouvre un cahier, à l'endroit et au zoom où il avait été laissé (`reprendre` faux : cahier tout neuf, même
        si un cahier effacé portait son nom)."""
        enregistre = self.save()
        if not enregistre and self.nb.path.is_dir():
            return                                  # disque plein : les traits non écrits restent à l'écran, avec le message
        if enregistre and self.nb is not None:
            self.nb.purger()                        # l'historique est oublié : une page supprimée ne reviendra plus
        self._noter_position()
        self.nb = m.Notebook.open(path)
        if self.nb.perdues:
            self.statusBar().showMessage(f"{self.nb.perdues} page{'s' if self.nb.perdues > 1 else ''} illisible"
                                         f"{'s' if self.nb.perdues > 1 else ''} : fichiers gardés dans le dossier du cahier", 15000)
        self.history = m.History()
        self.pdf_cache.oublier_sauf(self.nb.path)
        self._mesurer_pages()
        self.vignettes.ouvrir(self.nb)
        self._set_title()
        self._reprise = self._lire_position() if reprendre else None
        self._rebuild_pages()
        self.scroll.verticalScrollBar().setValue(0)
        self.scroll.horizontalScrollBar().setValue(0)
        if self.isVisible():
            self._reprendre()                       # sinon showEvent : la fenêtre n'a pas encore sa taille
        self.position_timer.start()                 # ce cahier est le dernier ouvert, même s'il n'est que regardé
        self.refresh_list()
        if not self.vue.isHidden():
            self._remplir_vue()                     # la vue des pages reste ouverte, sur le nouveau cahier

    def _mesurer_pages(self):
        """Cahier d'avant la v1.20 : ses pages de PDF pas encore annotées prennent leurs vraies proportions. Une page
        annotée reste étirée à l'A4, comme elle l'était quand on a écrit dessus (rien ne se décale) ; l'export, lui, remet
        l'écriture aux proportions du PDF."""
        for page in self.nb.pages:
            if page.pdf_source and page.empty and not page.mesuree:
                d = self.pdf_cache.doc(self.nb.path / page.pdf_source[0])
                if d is not None and page.pdf_source[1] < d.pageCount():
                    t = d.pagePointSize(page.pdf_source[1])
                    page.proportions(t.width(), t.height())

    # -- reprise : { page (identifiant), rang, y et x (unités page), zoom s'il n'est pas « à la largeur » }
    def _lire_position(self):
        """(page, fraction de sa hauteur ou None : son haut, colonne ou None) ; None : cahier jamais noté. Remet aussi son
        zoom. La page a pu être déplacée (suivie), supprimée (celle qui a pris sa place) : toujours une page du cahier."""
        d = self.positions.lire(str(self.nb.path))
        if d is None:
            return None

        def nombre(cle, mini, maxi):
            v = d.get(cle)
            return v if type(v) in (int, float) and mini <= v <= maxi else None
        zoom = nombre("zoom", 0.4, 3.0)
        self.fit_width = zoom is None
        self.zoom = zoom or self.zoom
        page = next((p for p in self.nb.pages if p.id == d.get("page")), None)
        if page is None:
            rang = d.get("rang")
            return self.nb.pages[max(0, min(rang if type(rang) is int else 0, len(self.nb.pages) - 1))], None, None
        y = nombre("y", -10_000, page.height)
        return page, None if y is None else y / page.height, nombre("x", -10_000, page.width)

    def _reprendre(self):
        """Revient où on en était dans le cahier qui vient de s'ouvrir."""
        if self._reprise is None:
            return
        reprise, self._reprise = self._reprise, None
        if self.vue.isHidden():
            self._fit()
            self._montrer_ecriture(*reprise)
        else:
            self._retour = reprise

    def _noter_position(self):
        """En mémoire. Rien tant que la reprise n'a pas eu lieu : ce serait noter le début du cahier."""
        if self.nb is None or not self.pages or self._reprise is not None or not self.nb.path.is_dir():
            return
        page, fraction, *colonne = self.position() if self.vue.isHidden() else self._retour
        rang = next((i for i, p in enumerate(self.nb.pages) if p is page), None)
        if rang is None:
            return
        d = {"page": page.id, "rang": rang, "y": round((fraction or 0.0) * page.height, 1)}
        barre = self.scroll.horizontalScrollBar()
        x = colonne[0] if colonne else (barre.value() - self.pages[rang].x()) / self.zoom if barre.maximum() else None
        if x is not None:
            d["x"] = round(x, 1)
        if not self.fit_width:
            d["zoom"] = round(self.zoom, 4)
        self.positions.noter(str(self.nb.path), d)

    def _retenir_position(self):
        if self.tools.stylet_ecrit():
            self.position_timer.start()             # pas d'écriture sur le disque au milieu d'un trait
            return
        self._noter_position()
        self.positions.enregistrer()

    def montrer_element(self, element):
        """--ouvrir cahier:<étiquette>[:page]. Jamais au milieu d'un trait, d'une fenêtre de saisie ou d'un menu : la
        fenêtre est seulement montrée. Un cahier déjà ouvert reste où il est, sauf si une page est demandée."""
        ouvrir = _smoky_ui("ouvrir")
        genre, ident, page = ouvrir.lire(element) or ("", "", 0)
        if genre != "cahier":
            return
        if self.occupee():
            self.statusBar().showMessage("Saisie en cours : le cahier demandé n'a pas été ouvert", 5000)
            return
        path = next((Path(b[0]) for b in m.list_notebooks() if ouvrir.etiquette(Path(b[0]).name) == ident), None)
        if path is None:
            self.statusBar().showMessage("Ce cahier n'existe plus", 5000)
            return
        if self.nb is None or path != self.nb.path:
            self.open_notebook(path)
        if self.nb.path == path and page:
            if page <= len(self.nb.pages):
                self.aller_page(page - 1)
            else:
                self.statusBar().showMessage(f"Ce cahier n'a plus de page {page}", 5000)

    def _rebuild_pages(self):
        for w in self.pages:
            w.setParent(None)
            w.deleteLater()
        self.pages = []
        self.column.hide()                  # une seule mise en place à la fin, pas une par page (PDF de 2 000 pages : 6 s)
        for page in self.nb.pages:
            self._add_widget(page)
        self.column.show()
        self._fit()

    def _add_widget(self, page, index=None):
        w = PageWidget(self.nb, page, self.tools, self.history, self.pdf_cache)
        w.changed.connect(self._page_changee)
        w.stylet_arrive.connect(self._stylet_arrive)
        w.notice.connect(lambda texte: self.statusBar().showMessage(texte, 4000))
        # en différé : la fenêtre de saisie ne s'ouvre pas au milieu de l'événement du stylet
        w.formula_requested.connect(self.edit_formula, Qt.QueuedConnection)
        w.set_zoom(self.zoom)
        if index is None:
            self.col_layout.addWidget(w, 0, Qt.AlignHCenter)
            self.pages.append(w)
        else:
            self.col_layout.insertWidget(index, w, 0, Qt.AlignHCenter)
            self.pages.insert(index, w)
        w.show()                            # tout de suite : sa place dans la colonne est connue avant l'affichage
        return w

    def _page_changee(self, page):
        self.vignettes.oublier(page)
        self.schedule_save()

    # ------------------------------------------------------------ vue des pages
    def basculer_vue(self):
        self.fermer_vue() if not self.vue.isHidden() else self.ouvrir_vue()

    def position(self):
        """(page au milieu de l'écran, fraction de sa hauteur en haut de l'écran) : de quoi revenir au même endroit,
        même si la fenêtre a changé de taille entre-temps."""
        y = self.scroll.verticalScrollBar().value()
        milieu = y + self.scroll.viewport().height() / 2
        i = max(0, bisect.bisect_right([w.y() for w in self.pages], milieu) - 1)
        return self.pages[i].page, (y - self.pages[i].y()) / max(1, self.pages[i].height())

    def ouvrir_vue(self):
        if not self.pages:
            return
        for w in self.pages:
            w.clear_selection()
        self._retour = self.position()
        self.scroll.hide()
        self.vue.show()
        self._mode_vue(True)
        self._remplir_vue()
        self.vue.grille.setFocus(Qt.OtherFocusReason)

    def _mode_vue(self, vue):
        """Dans la vue des pages, les outils d'écriture n'agissent sur rien : ils sont grisés."""
        self.pages_btn.setChecked(vue)
        for w in (self.tb_outils, self.suppr_btn, self.formula_btn, self.finger_btn):
            w.setEnabled(not vue)

    def _remplir_vue(self, selection=None):
        """Grille à jour ; si la page où on écrivait n'est plus là, la courante devient la première de la vue."""
        if not any(p is self._retour[0] for p in self.nb.pages):
            self._retour = (selection or self.nb.pages[0], 0.0)
        self.vue.montrer(self.nb.pages, self._retour[0], selection)

    def fermer_vue(self):
        self._montrer_ecriture(*self._retour)

    def aller_page(self, rang):
        self._reprise = None                        # page demandée (--ouvrir, recherche) : elle passe avant la reprise
        page = self.nb.pages[max(0, min(rang, len(self.nb.pages) - 1))]
        self._montrer_ecriture(page, None)

    def _montrer_ecriture(self, page, fraction, colonne=None):
        """Zone d'écriture, sur `page` : son haut (fraction None), ou l'endroit où on en était. `colonne` : unités page
        entre le bord gauche de la page et celui de l'écran (page agrandie) ; None : on n'y touche pas."""
        if not self.vue.isHidden():
            self.vignettes.arreter()
            self.vue.taire()
            self.vue.hide()
            self.scroll.show()
            self._mode_vue(False)
            self.centralWidget().layout().activate()
            self._fit()
        voulue = self.col_layout.sizeHint()
        self.column.resize(self.column.width() if colonne is None else max(self.scroll.viewport().width(), voulue.width()),
                           max(self.column.height(), voulue.height()))
        self.col_layout.activate()
        w = next((w for w in self.pages if w.page is page), None)
        if w is not None:
            y = w.y() - 12 if fraction is None else w.y() + round(fraction * w.height())
            barre = self.scroll.verticalScrollBar()
            barre.setMaximum(max(barre.maximum(), self.column.height() - self.scroll.viewport().height()))
            QScroller.scroller(self.scroll.viewport()).stop()
            barre.setValue(y)
            if colonne is not None:
                barre = self.scroll.horizontalScrollBar()
                barre.setMaximum(max(barre.maximum(), self.column.width() - self.scroll.viewport().width()))
                barre.setValue(w.x() + round(colonne * self.zoom))

    def _ranger_pages(self):
        """Feuilles à l'écran dans l'ordre du cahier : chaque feuille est gardée (son rendu aussi), seules celles qui
        ont changé de place bougent ; une page supprimée perd la sienne, une page remise en reçoit une neuve."""
        feuilles = {w.page.id: w for w in self.pages}
        gardees = {p.id for p in self.nb.pages}
        for w in self.pages:
            if w.page.id not in gardees:
                self.col_layout.removeWidget(w)
                w.invalidate()
                w.setParent(None)
                w.deleteLater()
        self.pages = [w for w in self.pages if w.page.id in gardees]
        for i, page in enumerate(self.nb.pages):
            w = feuilles.get(page.id)
            if w is None:
                self._add_widget(page, i)
            elif self.pages[i] is not w:
                self.pages = [x for x in self.pages if x is not w]
                self.pages.insert(i, w)
                self.col_layout.removeWidget(w)
                self.col_layout.insertWidget(i, w, 0, Qt.AlignHCenter)

    def deplacer_page(self, de, vers):
        page = self.nb.pages[de]
        action = ("page_deplace", page, self.nb, de, vers)
        m.History._apply(action, False)
        self.history.push(action)
        self._ranger_pages()
        self._remplir_vue(page)
        self.vue.dire(f"Page {de + 1} déplacée au numéro {vers + 1}")
        self.schedule_save()

    def supprimer_page(self, rang):
        if len(self.nb.pages) < 2:
            self.vue.dire("Un cahier garde toujours au moins une page", annulable=False)
            return
        page = self.nb.pages[rang]
        action = ("page_suppr", page, self.nb, rang)
        m.History._apply(action, False)
        self.history.push(action)
        self._ranger_pages()
        voisine = self.nb.pages[min(rang, len(self.nb.pages) - 1)]
        if not self.vue.isHidden():
            self._remplir_vue(voisine)
            self.vue.dire(f"Page {rang + 1} supprimée")
        self.schedule_save()

    def add_page(self, kind, infinite=False):
        page = self.nb.add_page(kind, infinite=infinite)
        w = self._add_widget(page)
        self.schedule_save()
        if not self.vue.isHidden():
            self._remplir_vue(page)
            return
        # la page peut avoir été retirée entre-temps (« Supprimer la dernière page vide »)
        QTimer.singleShot(50, lambda: any(x is w for x in self.pages) and self.scroll.ensureWidgetVisible(w, 0, 40))

    def remove_last_empty_page(self):
        if len(self.nb.pages) > 1 and self.nb.pages[-1].empty:
            self.supprimer_page(len(self.nb.pages) - 1)          # « Annuler » la remet

    def import_pdf(self):
        if QPdfDocument is None:
            return
        f, _ = QFileDialog.getOpenFileName(self, "Importer un PDF", str(Path.home()), "PDF (*.pdf)")
        if f:
            self.annoter_pdf(Path(f))

    def annoter_pdf(self, f: Path) -> bool:
        """Ouvre `f` comme cahier à annoter : celui qui l'annote déjà, sinon un nouveau. Notes travaille sur une copie :
        le PDF d'origine n'est jamais modifié."""
        f, nb = Path(f), None
        try:
            doc = charger_pdf(f)
            deja = m.cahier_du_pdf(f)
            if deja is None:
                pris = {b[1] for b in m.list_notebooks()}
                nom, n = f.stem or "PDF", 2
                while nom in pris:                       # nouvelle version du même cours : un autre cahier, reconnaissable
                    nom, n = f"{f.stem} ({n})", n + 1
                nb = m.Notebook.create(nom)
                nb.import_pdf_file(f, doc.pageCount(), tailles=tailles_pdf(doc))
                nb.save()
                nb.purger()
        except PdfIllisible as e:
            self._avertir(f"« {f.name} »\n\n{e}")
            return False
        except OSError as e:
            if nb is not None:
                shutil.rmtree(nb.path, ignore_errors=True)       # créé à l'instant : rien d'autre que cet import
            self._avis_disque("Ce PDF n'a pas pu être importé", e)
            return False
        if deja is not None:
            if self.nb is None or deja != self.nb.path:
                self.open_notebook(deja)
            if self.nb.path != deja:
                return False                             # disque plein : le cahier d'avant garde ses traits
            self.statusBar().showMessage("Ce PDF a déjà son cahier : le voici, avec tes annotations", 6000)
        else:
            self.open_notebook(nb.path, reprendre=False)
            if self.nb.path != nb.path:
                return False
            self.statusBar().showMessage("Prêt à annoter. Tout s'enregistre ici ; le PDF d'origine ne change pas", 6000)
        return True

    def _avertir(self, texte):
        q = QMessageBox(QMessageBox.Warning, APP_NAME, "", QMessageBox.Ok, self)
        q.setTextFormat(Qt.PlainText)                    # un nom de fichier peut contenir des balises
        q.setText(texte)
        q.exec()

    def occupee(self) -> bool:
        """Trait, fenêtre de saisie ou menu en cours : ne pas changer de cahier sous la main."""
        return bool(QApplication.activeModalWidget() or QApplication.activePopupWidget()
                    or any(w._live_tool is not None for w in self.pages))

    def recevoir_pdf(self, chemin: str):
        """PDF demandé par un autre lancement (« Annoter dans Notes ») ; saisie en cours : ouvert dès qu'elle est finie."""
        if self.occupee():
            self._pdf_attendu = chemin
            self.statusBar().showMessage("Le PDF s'ouvrira dès que la saisie en cours sera finie", 4000)
            QTimer.singleShot(700, lambda: self._pdf_attendu == chemin and self.recevoir_pdf(chemin))
            return
        self._pdf_attendu = None
        self.annoter_pdf(Path(chemin))

    def _export_propose(self) -> Path:
        """À côté du PDF d'origine s'il y est encore, sinon dans Documents."""
        origine = next((Path(s["chemin"]) for s in self.nb.sources.values() if s["chemin"]), None)
        if origine is not None and origine.parent.is_dir() and os.access(origine.parent, os.W_OK):
            return origine.with_name(f"{origine.stem} (annoté).pdf")
        return Path.home() / "Documents" / f"{self.nb.name.replace('/', '-')}.pdf"

    def _est_un_original(self, f: Path) -> bool:
        """`f` est-il un PDF importé dans ce cahier (l'original, ou sa copie de travail) ? L'export ne l'écrase jamais."""
        if f.resolve().parent == self.nb.path.resolve():
            return True
        try:
            return f.is_file() and any(f.resolve() == Path(self.nb.sources.get(s.name, {}).get("chemin", "")).resolve()
                                       or f.stat().st_size == s.stat().st_size and filecmp.cmp(f, s, shallow=False)
                                       for s in self.nb.path.glob("source-*.pdf"))
        except OSError:
            return False

    def export(self):
        if not self.nb:
            return
        if self._export is not None:
            self.statusBar().showMessage("Un export est déjà en cours", 4000)
            return
        self.save()
        f, _ = QFileDialog.getSaveFileName(self, "Exporter en PDF", str(self._export_propose()), "PDF (*.pdf)")
        if f:
            if not f.lower().endswith(".pdf"):
                f += ".pdf"
            if self._est_un_original(Path(f)):
                self._avertir("Ce fichier est le PDF d'origine : Notes ne l'écrase jamais.\nChoisis un autre nom.")
                return
            try:
                self._export = export_fond.Export(self.nb, Path(f), self)
            except OSError as e:
                self._avis_disque("Ce cahier n'a pas pu être exporté", e)
                return
            self._export.avance.connect(self.export_avance.setValue)
            self._export.fini.connect(lambda net: self._export_fini(
                f"Exporté : {f}" + ("" if net else " (fond du PDF en image)")))
            self._export.annule.connect(lambda: self._export_fini("Export annulé"))
            self._export.echec.connect(self._export_rate)
            self.export_nom.setFullText(f"Export de « {Path(f).name} »")
            self.export_avance.setValue(0)
            self.export_bandeau.show()

    def _bandeau_export(self):
        """Sous les pages, le temps de l'export seulement : son avancement et « Annuler »."""
        self.export_bandeau = QFrame(objectName="export")
        lay = QHBoxLayout(self.export_bandeau)
        lay.setContentsMargins(16, 6, 8, 6)
        lay.setSpacing(12)
        self.export_nom = ElidedLabel()
        self.export_nom.setProperty("libre", True)          # nom du fichier : peut s'élider
        self.export_nom.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        lay.addWidget(self.export_nom)
        self.export_avance = QProgressBar(textVisible=False)
        self.export_avance.setFixedHeight(6)
        self.export_avance.setAccessibleName("Avancement de l'export")
        lay.addWidget(self.export_avance, 1)
        b = QToolButton(text="Annuler", objectName="confirmer", toolTip="Annuler l'export ; aucun fichier n'est créé ni changé")
        b.setMinimumHeight(44)
        b.clicked.connect(lambda: self._export and self._export.annuler())
        self.export_annuler = b
        lay.addWidget(b)
        self.export_bandeau.hide()
        return self.export_bandeau

    def _export_fini(self, message):
        self.export_bandeau.hide()
        self._export.deleteLater()
        self._export = None
        if message:
            self.statusBar().showMessage(message, 6000)

    def _export_rate(self, e: OSError):
        self._export_fini("")
        self._avis_disque("Ce cahier n'a pas pu être exporté", e)

    def _abandonner_l_export(self) -> bool:
        """Fermeture pendant un export : vrai s'il n'y en a pas, ou s'il est abandonné."""
        if self._export is None:
            return True
        q = QMessageBox(QMessageBox.Question, APP_NAME, "Un export est en cours.", QMessageBox.NoButton, self)
        fermer = q.addButton("Fermer sans exporter", QMessageBox.DestructiveRole)
        attendre = q.addButton("Continuer l'export", QMessageBox.RejectRole)
        q.setDefaultButton(attendre)
        q.setEscapeButton(attendre)
        q.exec()
        if q.clickedButton() is not fermer:
            return False
        if self._export is not None:                         # il a pu finir pendant la question
            self._export.annuler(attendre=True)
        return True

    # ------------------------------------------------------------ formules
    def ask_formula(self, source, size, editing):
        """Fenêtre de saisie ; renvoie None (annulé), "supprimer" ou (source, taille)."""
        dlg = DialogueFormule(theme_tokens(), source, size, editing, self)
        dlg.exec()
        return dlg.resultat

    def edit_formula(self, widget, x, y, index):
        page = widget.page
        if widget not in self.pages or page not in self.nb.pages:
            return                                     # cahier changé entre l'appui et l'ouverture
        old = page.formulas[index] if 0 <= index < len(page.formulas) else None
        res = self.ask_formula(old.source if old else "", old.size if old else self.tools.formula_size,
                               old is not None)
        if res is None:
            return
        if res == "supprimer":
            if old is None:
                return
            action = ("suppr_f", page, [(index, old)])
        else:
            source, size = res
            self.tools.formula_size = size
            if old is not None:
                if (source, size) == (old.source, old.size):
                    return
                action = ("modif_f", page, index, old, m.Formula(source, old.x, old.y, size, old.color))
            else:
                # le point touché devient le milieu du bord gauche de la formule (elle s'écrit « ici »)
                h = fm.dimensions(source, size)[1]
                fx = max(0.0, min(x, page.width - 40))
                fy = max(0.0, min(y - h / 2, page.height - h))
                action = ("ajout_f", page, m.Formula(source, fx, fy, size, self.tools.color))
        m.History._apply(action, False)
        self.history.push(action)
        widget.invalidate()
        widget.grow()                       # page infinie : une formule posée près du bord l'agrandit
        self._page_changee(page)

    # ------------------------------------------------------------ zoom et gestes
    def _fit(self):
        if self.fit_width:
            sb = self.scroll.verticalScrollBar().sizeHint().width()
            avail = max(300, self.scroll.width() - 48 - sb - 6)
            self.set_zoom(min(1.6, avail / m.PAGE_W), True)

    def set_zoom(self, z, fit):
        self.fit_width = fit
        z = max(0.4, min(3.0, z))
        if abs(z - self.zoom) < 1e-3 and self.pages and self.pages[0].zoom == z:
            return
        ici = self.position() if self.pages and not self.scroll.isHidden() else None
        self.zoom = z
        self.position_timer.start()
        for w in self.pages:
            w.set_zoom(z)
        if ici is not None:
            self._montrer_ecriture(*ici)       # fenêtre tournée ou passée en demi-écran : on reste à la même ligne

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._adapter()
        QTimer.singleShot(0, self._fit)

    def showEvent(self, e):
        super().showEvent(e)
        if self.windowHandle() is not None:
            self.windowHandle().installEventFilter(self)          # une seule fois : Qt remplace un filtre déjà posé
        QTimer.singleShot(0, self._reprendre)

    # -- paume : le stylet d'abord
    def _stylet_arrive(self):
        """Le stylet s'approche. Un geste de la main en cours sur une page (paume posée avant la pointe) est oublié,
        et le défilement qu'elle avait commencé s'arrête : la page ne bouge plus sous la pointe."""
        self._pincement_ignore = True
        for w in self.pages:
            w.annuler_geste_main()
        sc = QScroller.scroller(self.scroll.viewport())
        if sc.state() != QScroller.State.Inactive:
            sc.stop()

    def _filtrer_touche(self, ev):
        """Contacts arrivant à la fenêtre. Une suite de contacts qui commence sur la page quand le stylet est là, ou
        n'importe où quand sa pointe écrit (paume sur le volet, la barre de défilement), est la paume : rien n'en est
        transmis jusqu'à ce que la main se lève. Le stylet seulement en survol, les boutons répondent à l'autre main."""
        t = ev.type()
        if t == QEvent.TouchBegin:
            page = not self.scroll.isHidden() and any(
                self.scroll.viewport().rect().contains(self.scroll.viewport().mapFrom(self, p.position().toPoint()))
                for p in ev.points())
            self._touche_ignoree = self.tools.stylet_ecrit() or (page and self.tools.stylet_la())
        ignoree = self._touche_ignoree
        if t in (QEvent.TouchEnd, QEvent.TouchCancel):
            self._touche_ignoree = False
        if ignoree:
            ev.accept()                 # accepté : Qt n'en fait pas non plus un clic imité
        return ignoree

    TOUCHES = (QEvent.TouchBegin, QEvent.TouchUpdate, QEvent.TouchEnd, QEvent.TouchCancel)

    def eventFilter(self, obj, ev):
        if obj is self.windowHandle():
            return ev.type() in self.TOUCHES and self._filtrer_touche(ev)
        if obj is self.recherche:
            if ev.type() == QEvent.KeyPress and ev.key() == Qt.Key_Down and self.list.count():
                self.list.setCurrentRow(max(0, self.list.currentRow()))
                self.list.setFocus(Qt.TabFocusReason)
                return True
            return False
        if obj is self.list.viewport() and ev.type() == QEvent.Gesture:
            hold = ev.gesture(Qt.TapAndHoldGesture)
            if hold is not None and hold.state() == Qt.GestureFinished:
                self.notebook_menu(self.list.viewport().mapFromGlobal(hold.position().toPoint()))
            return hold is not None
        if obj is self.list.viewport():
            return super().eventFilter(obj, ev)
        if ev.type() == QEvent.ScrollPrepare:
            # la page ne défile pas sous la paume, ni sous le doigt qui dessine (« Dessiner au doigt »)
            feuille = isinstance(self.scroll.viewport().childAt(ev.startPos().toPoint()), PageWidget)
            if self.tools.stylet_la() or (self.tools.finger_draws and feuille):
                ev.ignore()
                return True
        if ev.type() == QEvent.Gesture:
            pinch = ev.gesture(Qt.PinchGesture)
            if pinch is not None:
                if pinch.state() == Qt.GestureStarted:
                    self._pincement_ignore = False
                    for w in self.pages:
                        w.annuler_geste_main()              # « Dessiner au doigt » : le 1er doigt avait commencé un trait
                self._pincement_ignore = self._pincement_ignore or self.tools.stylet_la()
                f = pinch.scaleFactor()
                if f > 0 and not self._pincement_ignore:
                    self.set_zoom(self.zoom * f, False)
                return True
        if ev.type() == QEvent.Wheel and ev.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * (1.1 if ev.angleDelta().y() > 0 else 1 / 1.1), False)
            return True
        return super().eventFilter(obj, ev)

    # ------------------------------------------------------------ sauvegarde automatique
    ATTENTE_MAX = 4.0             # secondes : écrire sans s'arrêter ne repousse pas l'enregistrement plus loin

    def schedule_save(self):
        """Enregistre à la première pause, ou au lever du stylet quand le premier changement a ATTENTE_MAX secondes."""
        if self._non_ecrit is None:
            self._non_ecrit = time.monotonic()
        self.save_timer.start()
        if time.monotonic() - self._non_ecrit >= self.ATTENTE_MAX:
            self._sauver_bientot()

    def _sauver_bientot(self):
        trait_en_cours = any(w._live for w in self.pages)
        if trait_en_cours and self._non_ecrit is not None and time.monotonic() - self._non_ecrit < self.ATTENTE_MAX:
            self.save_timer.start()                 # pas d'à-coup sous le stylet : au lever, ou à la limite
            return
        self.save_timer.stop()
        self.save()

    def save(self) -> bool:
        """Enregistre ce qui a changé ; faux si le disque a refusé (rien n'est alors effacé)."""
        if self.nb is not None:
            try:
                changed = any(p.dirty for p in self.nb.pages)
                n_before = getattr(self, "_listed_pages", None)
                self.nb.save()
                self._non_ecrit = None
                pages = [p.id for p in self.nb.pages]            # l'ordre aussi : la recherche donne des numéros de page
                if changed or n_before != pages:
                    self._listed_pages = pages
                    if self.recherche.text().strip():
                        self._chercher_bientot.start()       # une formule a pu changer : la recherche est refaite
                    else:
                        self.refresh_list()
            except OSError as e:
                self.statusBar().showMessage(f"Enregistrement impossible : {e}", 8000)
                return False
        return True

    def _perdre_les_traits(self) -> bool:
        """Fermeture alors que l'enregistrement a échoué : vrai seulement si on choisit de fermer quand même."""
        q = QMessageBox(QMessageBox.Warning, APP_NAME, "Le cahier n'a pas pu être enregistré : ce qui vient d'être écrit "
                        "serait perdu.\nLibère de la place sur le disque, puis ferme à nouveau.", QMessageBox.NoButton, self)
        fermer = q.addButton("Fermer sans enregistrer", QMessageBox.DestructiveRole)
        rester = q.addButton("Rester", QMessageBox.RejectRole)
        q.setDefaultButton(rester)
        q.setEscapeButton(rester)
        q.exec()
        return q.clickedButton() is fermer

    def closeEvent(self, e):
        if not self._abandonner_l_export():
            e.ignore()
            return
        if self.save():
            if self.nb is not None:
                self.nb.purger()
        elif not self._perdre_les_traits():
            e.ignore()
            return
        self.position_timer.stop()
        self._noter_position()
        self.positions.enregistrer()
        if self._claude is not None:
            self._claude.fermer()
        super().closeEvent(e)



def single_instance(key, message=b"show"):
    """Une seule fenêtre par appli : si elle tourne déjà, on la réveille et on s'arrête.
    Renvoie le serveur local (à brancher sur la fenêtre) ou None si une autre instance a répondu."""
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    if os.environ.get("SMOKY_MULTI_INSTANCE"):      # tests : plusieurs fenêtres autorisées
        return False
    name = f"{key}-{os.getuid()}"
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):
        sock.write(message)
        sock.waitForBytesWritten(500)
        sock.disconnectFromServer()
        return None
    QLocalServer.removeServer(name)                 # socket orphelin d'un plantage
    server = QLocalServer()
    server.listen(name)
    return server


def pdf_demande(argv) -> str:
    """Chemin absolu du fichier donné en argument (« smoky-notes cours.pdf », ou une adresse file://), sinon « »."""
    args, i = list(argv[1:]), 0
    while i < len(args):
        a = args[i]
        if a == "--ouvrir":
            i += 2
            continue
        if a == "--":
            a = args[i + 1] if i + 1 < len(args) else ""
        elif a.startswith("-"):
            i += 1
            continue
        if a.lower().startswith("file:"):
            a = QUrl(a).toLocalFile()
        return os.path.abspath(a) if a else ""
    return ""


def avec_pdf(message: bytes, chemin: str) -> bytes:
    """Message de l'instance unique, plus une 4e ligne : le PDF à annoter. Une version plus ancienne ne fait que se montrer."""
    return message + b"\n" + quote(os.fsencode(chemin)).encode() if chemin else message


def separer_pdf(texte):
    """Message reçu -> (message de smoky_ui.ouvrir, chemin absolu du PDF ou « »)."""
    lignes = (texte or "").split("\n")
    if len(lignes) != 4:
        return texte, ""
    chemin = os.fsdecode(unquote_to_bytes(lignes[3]))
    return "\n".join(lignes[:3]), chemin if chemin.startswith("/") and "\0" not in chemin else ""


def wake_on(server, window, montrer, annoter=None):
    """Ramène la fenêtre au premier plan quand une autre instance frappe à la porte ; `montrer` reçoit l'élément
    qu'elle demande (--ouvrir), `annoter` le PDF qu'elle apporte."""
    if not server:
        return
    def incoming():
        ouvrir = _smoky_ui("ouvrir")
        texte = ouvrir.recevoir(server.nextPendingConnection())
        if texte is None:
            return
        texte, pdf = separer_pdf(texte)
        element, jeton = ouvrir.comprendre(texte)
        ouvrir.devant(window() if callable(window) else window, jeton)   # fenêtre cherchée au dernier moment
        if element:
            montrer(element)
        if pdf and not jeton:                             # « Annoter dans Notes » de Fichiers, qui ne peut pas en donner
            devant.bientot()
        if pdf and annoter:
            # hors du signal : une fenêtre d'avertissement ne doit pas retenir la prise locale
            QTimer.singleShot(0, lambda: annoter(pdf))
    server.newConnection.connect(incoming)

def _smoky_ui(module="capture"):
    """Module partagé smoky_ui.<module> (capture : tests ; ouvrir : --ouvrir ; positions) : dossier smoky-ui voisin, comme le QML."""
    ici = Path(__file__).resolve().parents[2]
    for d in (os.environ.get("SMOKY_UI_DIR"), ici / "smoky-ui", ici / "lib/smoky-ui", "/usr/lib/smoky-ui"):
        if d and Path(d, "smoky_ui/capture.py").is_file():
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))
            break
    return importlib.import_module("smoky_ui." + module)


def enregistrer_a_l_arret(app, win):
    """Fin de session (extinction, batterie critique) : Plasma ferme les fenêtres, mais une question ouverte dans Notes l'en
    empêche ; systemd envoie alors SIGTERM. On écrit le cahier et on s'arrête, sans rien demander."""
    import signal
    import socket
    from PySide6.QtCore import QSocketNotifier
    lire, ecrire = socket.socketpair()                    # Python ne voit le signal qu'une fois réveillé : Qt lit cette prise
    lire.setblocking(False)
    ecrire.setblocking(False)
    signal.set_wakeup_fd(ecrire.fileno(), warn_on_full_buffer=False)
    signal.signal(signal.SIGTERM, lambda *_: None)
    veilleur = QSocketNotifier(lire.fileno(), QSocketNotifier.Read, win)

    def arret():
        if signal.SIGTERM not in lire.recv(64):
            return
        win.save()
        if win._export is not None:
            win._export.annuler(attendre=True)
        app.exit(0)
    veilleur.activated.connect(arret)
    win._arret = (lire, ecrire, veilleur)                 # gardés ouverts autant que la fenêtre


def main():
    app = QApplication(sys.argv)
    ouvrir = _smoky_ui("ouvrir")
    element = ouvrir.demande(sys.argv)
    pdf = pdf_demande(sys.argv)
    message = avec_pdf(ouvrir.message(element), pdf)
    if len(message) > ouvrir.MAXI:
        QMessageBox.warning(None, APP_NAME, "Le chemin de ce fichier est trop long : range-le dans un dossier plus proche.")
        return 1
    _server = single_instance("smoky-notes", message)
    if _server is None:
        return 0
    # Typo SMOKY : Inter (texte) et Unbounded (titres), comme la maquette ; Nunito en « classique »
    from PySide6.QtGui import QFont, QFontDatabase
    for _f in sorted(Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(_f))
    # police système choisie dans Helper (« maquette » ou « classique », ~/.config/smoky/police)
    _choix = os.environ.get("SMOKY_POLICE") or ((lambda f: f.read_text().strip() if f.is_file() else "")(
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky/police"))
    _font = QFont({"classique": "Nunito"}.get(_choix, "Inter"))
    _font.setPointSizeF(max(10.0, app.font().pointSizeF()))
    app.setFont(_font)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName("smoky-notes")
    app.setStyleSheet(build_style(theme_tokens()))
    win = NotesWindow()
    enregistrer_a_l_arret(app, win)
    wake_on(_server, win, win.montrer_element, win.recevoir_pdf)
    win.show()
    if element:
        QTimer.singleShot(0, lambda: win.montrer_element(element))
    if pdf:
        QTimer.singleShot(0, lambda: win.recevoir_pdf(pdf))
    shot = os.environ.get("SMOKY_NOTES_SCREENSHOT")
    if shot:
        capture_ui = _smoky_ui()
        if os.environ.get("SMOKY_NOTES_WIDTH"):
            win.resize(int(os.environ["SMOKY_NOTES_WIDTH"]), win.height())

        def capture():
            try:
                # largeur obtenue (la fenêtre ne descend pas sous la largeur minimale de sa barre d'outils)
                print(f"fenêtre : {win.width()}×{win.height()}", file=sys.stderr)
                print(f"volet : {'oui' if win.side.isVisible() else 'non'}", file=sys.stderr)
                print(f"barre : {win._lignes} ligne(s)", file=sys.stderr)
                capture_ui.defauts_widgets(win)       # tronqué, déborde, cible < 44 (tests v0.97)
                win.grab().save(shot)
            finally:
                app.quit()
        QTimer.singleShot(int(os.environ.get("SMOKY_NOTES_SHOT_DELAY", "600")), capture)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
