"""Mode capture des applis SMOKY : relevé des défauts d'ergonomie avant la capture d'écran (tests).

Chaque défaut est écrit sur stderr, une ligne par défaut, avec un préfixe fixe (DEFAUTS) :
  « tronqué : »     texte élidé par « … » (bouton, puce ou tuile trop étroite pour son texte) ;
  « déborde : »     texte plus large que sa propre boîte, ou boîte à la taille du texte collée au bord
                    (à moins de 4 px) du bouton qui la contient ;
  « hors cadre : »  texte qui sort, d'un côté ou par le haut ou le bas, de la fenêtre, de la carte ou de la tuile qui
                    le porte (Rectangle, Glass, StatTile…) ou du cadre qui le découpe (clip) ; ou vue qui défile
                    écrasée à moins d'une ligne de haut ;
  « cible < 44 : »  bouton actif de moins de 44 px de côté (doigt sur la tablette).

Exemptés : les libellés saisis par l'utilisateur (objectName « libelleLibre ») ont le droit de s'élider ;
les barres de défilement ne sont pas des cibles ; un cadre qui défile ne coupe rien dans le sens où il défile.
On parcourt l'arbre VISUEL (childItems) : les éléments créés par un Repeater ou une ListView n'ont pas
forcément la fenêtre pour parent QObject, findChildren() ne les voit pas (leçon v0.93).

On reconnaît les éléments par inherits() et property(), jamais par leur « meta-objet » : PySide en rend une enveloppe
temporaire, recyclée aussitôt ; appelée en boucle, elle prenait parfois la place d'un élément (échecs au hasard).
Et le nom de classe trompe : une carte Glass s'appelle « Glass_QMLTYPE_12 », mais elle hérite de QQuickRectangle.

Les applis l'importent seulement en mode capture (SMOKY_<APPLI>_SCREENSHOT), depuis le dossier smoky-ui voisin
du leur (/usr/lib/smoky-ui dans l'image, system/usr/lib/smoky-ui dans le dépôt).
"""
from __future__ import annotations

import os
import sys

DEFAUTS = ("tronqué :", "déborde :", "hors cadre :", "cible < 44 :")
LIBRE = "libelleLibre"
CIBLE = 44
MARGE = 4
LISSAGE = 1              # en hauteur, moins d'un pixel de lettre rogné se confond avec le lissage
LISTE_MARGES = 30        # QListWidget::item de la charte : padding 12 + 12, liseré 3, et un peu d'air


def _texte(it):
    return it.inherits("QQuickText")                                 # Text, Label


def _bouton(it):
    """Contrôle qu'on presse : bouton, puce, case, curseur, liste déroulante. Pas une barre de défilement."""
    return (it.inherits("QQuickControl") and it.property("pressed") is not None
            and not it.inherits("QQuickScrollBar"))


def _tous(item):
    for c in item.childItems():
        yield c
        yield from _tous(c)


def fenetre(root):
    """La QQuickWindow d'un objet racine QML (ApplicationWindow) ou d'une fenêtre déjà enveloppée.
    Si l'appli a obtenu la fenêtre avant d'importer PySide6.QtQuick, Shiboken l'a enveloppée en simple QWindow
    et rend cette même enveloppe à chaque demande (pas de grabWindow ni de contentItem) : on l'invalide pour
    en obtenir une typée QQuickWindow (mode capture seulement : l'appli se ferme juste après)."""
    from PySide6.QtQuick import QQuickWindow
    from shiboken6 import Shiboken
    if isinstance(root, QQuickWindow):
        return root
    ptr = Shiboken.getCppPointer(root)[0]
    w = Shiboken.wrapInstance(ptr, QQuickWindow)
    if not isinstance(w, QQuickWindow):
        Shiboken.invalidate(w)
        w = Shiboken.wrapInstance(ptr, QQuickWindow)
    return w


def tailles(root, prefixe):
    """Largeur / hauteur imposées par SMOKY_<PREFIXE>_WIDTH / _HEIGHT (tests aux largeurs du Z13)."""
    for var, prop in ((f"SMOKY_{prefixe}_WIDTH", "width"), (f"SMOKY_{prefixe}_HEIGHT", "height")):
        if os.environ.get(var):
            root.setProperty(prop, int(os.environ[var]))


def _opaque(it):
    while it is not None:
        if it.opacity() <= 0.01:
            return False
        it = it.parentItem()
    return True


def _enum(it, expression):
    """Valeur d'une énumération de Text (alignements) : PySide ne sait pas la convertir, une expression QML si."""
    from PySide6.QtQml import QQmlEngine, QQmlExpression
    ctx = QQmlEngine.contextForObject(it)
    if ctx is None:
        return 0
    v, indefini = QQmlExpression(ctx, it, expression).evaluate()
    return 0 if indefini or v is None else int(v)


def _lettres(it):
    """Rectangle (scène) occupé par les lettres : largeur selon l'alignement, hauteur du plus haut au plus bas des
    signes, sans l'interligne vide (qui peut dépasser d'un cadre sans que rien ne soit coupé)."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QFontMetricsF, QPainterPath
    gauche = float(it.property("leftPadding") or 0)
    place = it.width() - gauche - float(it.property("rightPadding") or 0)
    cw = min(it.property("contentWidth") or 0.0, place)
    al = _enum(it, "effectiveHorizontalAlignment")
    x0 = gauche + (place - cw if al & 2 else (place - cw) / 2 if al & 4 else 0.0)     # droite, centre, gauche
    n = max(1, it.property("lineCount") or 1)
    ligne = (it.property("contentHeight") or 0.0) / n
    fm = QFontMetricsF(it.property("font"))
    trace = QPainterPath()                                           # tracé exact (tightBoundingRect arrondit au pixel)
    trace.addText(0, 0, it.property("font"), it.property("text"))
    signes = trace.boundingRect()
    k = min(1.0, ligne / fm.height()) if fm.height() > 0 else 1.0                     # texte rétréci (fontSizeMode)
    base = it.baselineOffset()
    haut = base + signes.top() * k
    # plusieurs lignes : on ne sait pas si la dernière a des jambages, on s'arrête à sa ligne de base
    bas = base + signes.bottom() * k if n == 1 else base + (n - 1) * ligne
    return it.mapRectToScene(QRectF(x0, haut, cw, max(0.0, bas - haut)))


def _peint(it):
    c = it.property("color")
    return c is not None and c.alpha() > 0


def _cadre(it, qw):
    """Limites (scène) que ce texte ne doit pas franchir, [gauche, droite, haut, bas] : la fenêtre, réduite par chaque
    ancêtre qui découpe (clip) et par les rectangles qui le portent : le premier (tuile, bouton) et, au-delà, ceux
    qu'on voit (la carte autour de la tuile). Un texte n'en sort pas, même sans clip : v0.97, « ÉNERGIE · BATTERIE »
    débordait sur la tuile voisine du Moniteur ; v1.15, le grand montant de Budget sortait de sa carte.
    Dans un cadre qui défile (page, fil d'Ariane…), ce qui dépasse s'atteint en faisant défiler : dans ce sens, ni lui
    ni ce qui l'entoure ne compte plus. Renvoie aussi la largeur de ce cadre s'il défile de côté (un texte plus large
    ne se voit jamais en entier), sinon None."""
    from PySide6.QtCore import QRectF
    limites = [None, None, None, None]
    defile_x = defile_y = False
    vue = None
    premier = True

    def reduire(r, x=True, y=True):
        if x and not defile_x:
            limites[0] = r.left() if limites[0] is None else max(limites[0], r.left())
            limites[1] = r.right() if limites[1] is None else min(limites[1], r.right())
        if y and not defile_y:
            limites[2] = r.top() if limites[2] is None else max(limites[2], r.top())
            limites[3] = r.bottom() if limites[3] is None else min(limites[3], r.bottom())

    p = it.parentItem()
    while p is not None:
        if p.width() > 0 and p.height() > 0:
            if p.inherits("QQuickRectangle") and (premier or _peint(p)):
                premier = False
                reduire(p.mapRectToScene(QRectF(0, 0, p.width(), p.height())))
            if p.inherits("QQuickFlickable"):
                if (p.property("contentWidth") or 0) > p.width() + 1 and not defile_x:
                    defile_x, vue = True, p.width()
                if (p.property("contentHeight") or 0) > p.height() + 1:
                    defile_y = True
            if p.clip():
                reduire(p.mapRectToScene(QRectF(0, 0, p.width(), p.height())))
        p = p.parentItem()
    reduire(QRectF(0, 0, qw.width(), qw.height()))
    return limites, vue


def defauts_qml(qw, sortie=None) -> list[str]:
    """Relève les défauts de la fenêtre Qt Quick `qw` (ou de son objet racine) et les écrit sur `sortie`
    (stderr par défaut). Renvoie les lignes écrites."""
    from PySide6.QtCore import QRectF
    qw = fenetre(qw)
    sortie = sys.stderr if sortie is None else sortie
    lignes = []

    def dire(*morceaux):
        ligne = " ".join(str(m) for m in morceaux)
        lignes.append(ligne)
        print(ligne, file=sortie)

    for it in _tous(qw.contentItem()):
        if not it.isVisible() or it.width() <= 0 or not _opaque(it):
            continue
        if _texte(it):
            t = it.property("text") or ""
            if not t.strip() or it.objectName() == LIBRE or _replie(it):
                continue
            if it.property("truncated"):
                dire("tronqué :", t)
                continue
            cw = it.property("contentWidth")
            p = it.parentItem()
            while p is not None and not _bouton(p):                  # le bouton qui le porte
                p = p.parentItem()
            if cw > it.width() + 0.5:                                # le texte dépasse sa propre boîte
                dire("déborde :", t)
            elif p is not None and p.width() > 0 and it.width() - cw < 1:
                r = it.mapRectToItem(p, QRectF(0, 0, it.width(), it.height()))
                if r.left() < MARGE or r.right() > p.width() - MARGE:
                    dire("déborde :", t)                             # boîte à la taille du texte, collée au bord
                    continue
            r = _lettres(it)
            (g, d, h, b), vue = _cadre(it, qw)
            if vue is not None and r.width() > vue + 0.5:            # cadre qui défile : la largeur suffit-elle ?
                dire("hors cadre :", t, f"{r.width():.0f} px dans un cadre de {vue:.0f} px")
            elif g is not None and (r.left() < g - 0.5 or r.right() > d + 0.5):
                dire("hors cadre :", t, f"[{r.left():.0f}–{r.right():.0f}] dans [{g:.0f}–{d:.0f}]")
            elif h is not None and (r.top() < h - LISSAGE or r.bottom() > b + LISSAGE):
                dire("hors cadre :", t, f"en hauteur [{r.top():.0f}–{r.bottom():.0f}] dans [{h:.0f}–{b:.0f}]")
        elif it.inherits("QQuickFlickable"):
            # vue qui défile écrasée par ses voisines (la liste des opérations de Budget dans une fenêtre basse) :
            # moins d'une ligne de haut, on ne peut ni la lire ni la faire défiler
            if (it.clip() and it.isEnabled() and it.height() < CIBLE and not _replie(it)
                    and (it.property("contentHeight") or 0) > max(0, it.height()) + 1):
                dire("hors cadre :", _nom(it), f"vue qui défile écrasée à {max(0, it.height()):.0f} px de haut")
        elif _bouton(it) and it.isEnabled() and min(it.width(), it.height()) < CIBLE:
            dire("cible < 44 :", it.property("text") or it.objectName() or _type(it),
                 f"{it.width():.0f}×{it.height():.0f}")
        elif it.isEnabled():
            # Zones tactiles faites main : MouseArea, ou TapHandler posé sur un rectangle (case à cocher…)
            zones = []
            if it.inherits("QQuickMouseArea"):
                zones.append((it.width(), it.height()))
            for h in it.children():
                if h.inherits("QQuickTapHandler") and h.property("enabled"):
                    m = 2 * float(h.property("margin") or 0)
                    zones.append((it.width() + m, it.height() + m))
            for w, h in zones:
                if min(w, h) < CIBLE:
                    dire("cible < 44 :", _nom(it), f"{w:.0f}×{h:.0f}")
    return lignes


def _replie(it):
    """Vrai si un ancêtre qui découpe n'a plus de hauteur (volet replié, liste écrasée) : rien n'est visible dedans."""
    p = it.parentItem()
    while p is not None:
        if p.clip() and p.height() <= 0:
            return True
        p = p.parentItem()
    return False


def _type(it):
    return next((t for t in ("QQuickMouseArea", "QQuickRectangle", "QQuickAbstractButton", "QQuickControl")
                 if it.inherits(t)), "QQuickItem")


def _nom(it):
    """Un nom lisible pour une zone tactile : le premier texte qu'elle contient (ou son voisinage)."""
    for base in (it, it.parentItem()):
        if base is None:
            continue
        for c in [base, *_tous(base)]:
            if _texte(c) and (c.property("text") or "").strip():
                return c.property("text")[:40]
    return it.objectName() or _type(it)


def defauts_widgets(racine, sortie=None) -> list[str]:
    """Même relevé pour une fenêtre Qt Widgets (SMOKY Notes) : QLabel ou bouton trop étroit pour son
    texte, boutons actifs de moins de 44 px. Les QLabel objectName « libelleLibre » (ou propriété « libre »,
    quand l'objectName sert déjà à la feuille de style) peuvent s'élider."""
    from PySide6.QtWidgets import QAbstractButton, QLabel, QListWidget, QScrollBar, QWidget
    sortie = sys.stderr if sortie is None else sortie
    lignes = []

    def dire(*morceaux):
        ligne = " ".join(str(m) for m in morceaux)
        lignes.append(ligne)
        print(ligne, file=sortie)

    for w in [racine, *racine.findChildren(QWidget)]:
        if not w.isVisibleTo(racine) or w.width() <= 0 or isinstance(w, QScrollBar):
            continue
        if isinstance(w, QLabel):
            t = w.text()
            if (not t.strip() or w.objectName() == LIBRE or w.property("libre") or w.wordWrap()
                    or (w.pixmap() is not None and not w.pixmap().isNull())):
                continue
            if "…" in t and getattr(w, "_full", None) not in (None, t):
                dire("tronqué :", w._full)
            elif w.fontMetrics().horizontalAdvance(t.split("\n")[0]) > w.contentsRect().width() + 0.5:
                dire("déborde :", t)
        elif isinstance(w, QListWidget):
            # lignes d'un élément de liste : Qt les coupe sans « … » quand elles sont trop larges (noms de cahiers
            # de Notes, v0.98). Un nom choisi par l'utilisateur peut s'élider, mais pas être coupé net.
            fm = w.fontMetrics()
            for i in range(w.count()):
                it = w.item(i)
                r = w.visualItemRect(it)              # peut être plus large que la liste : on garde la partie visible
                place = min(r.right(), w.viewport().width()) - max(r.left(), 0) - LISTE_MARGES
                for ligne in (it.text() or "").split("\n"):
                    if ligne.strip() and fm.horizontalAdvance(ligne) > place + 0.5:
                        dire("déborde :", ligne)
        elif isinstance(w, QAbstractButton):
            if w.isEnabled() and min(w.width(), w.height()) < CIBLE:
                dire("cible < 44 :", w.text() or w.toolTip() or w.objectName() or type(w).__name__,
                     f"{w.width()}×{w.height()}")
            t = w.text()
            if t and w.fontMetrics().horizontalAdvance(t) > w.width() - 2:
                dire("déborde :", t)
            elif t and w.sizeHint().width() > w.width() + 0.5:
                # le style demande plus (marges, flèche d'un menu) : Qt affiche le texte en « … » (v0.98, Notes)
                dire("tronqué :", t)
    return lignes


def capturer(root, chemin) -> list[str]:
    """Relève les défauts puis enregistre la capture de la fenêtre QML `root` dans `chemin`."""
    qw = fenetre(root)
    lignes = defauts_qml(qw)
    qw.grabWindow().save(chemin)
    return lignes
