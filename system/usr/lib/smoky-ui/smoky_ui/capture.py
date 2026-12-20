"""Mode capture des applis SMOKY : relevé des défauts d'ergonomie avant la capture d'écran (tests).

Chaque défaut est écrit sur stderr, une ligne par défaut, avec un préfixe fixe (DEFAUTS) :
  « tronqué : »     texte élidé par « … » (bouton, puce ou tuile trop étroite pour son texte) ;
  « déborde : »     texte plus large que sa propre boîte, ou boîte à la taille du texte collée au bord
                    (à moins de 4 px) du bouton qui la contient ;
  « hors cadre : »  texte qui sort, à gauche ou à droite, de la fenêtre ou du cadre qui le découpe (clip) ;
  « cible < 44 : »  bouton actif de moins de 44 px de côté (doigt sur la tablette).

Exemptés : les libellés saisis par l'utilisateur (objectName « libelleLibre ») ont le droit de s'élider ;
les barres de défilement ne sont pas des cibles ; un cadre qui défile horizontalement ne coupe rien.
On parcourt l'arbre VISUEL (childItems) : les éléments créés par un Repeater ou une ListView n'ont pas
forcément la fenêtre pour parent QObject, findChildren() ne les voit pas (leçon v0.93).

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
LISTE_MARGES = 30        # QListWidget::item de la charte : padding 12 + 12, liseré 3, et un peu d'air


def _a(it, nom):
    return it.metaObject().indexOfProperty(nom) >= 0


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


def _etendue_du_texte(it):
    """Abscisses (scène) occupées par les lettres, selon l'alignement horizontal."""
    from PySide6.QtCore import QPointF
    w, cw = it.width(), min(it.property("contentWidth") or 0.0, it.width())
    al = 1
    if _a(it, "effectiveHorizontalAlignment"):
        # PySide ne sait pas convertir l'énumération QQuickText::HAlignment : on la lit par une expression QML
        from PySide6.QtQml import QQmlEngine, QQmlExpression
        ctx = QQmlEngine.contextForObject(it)
        if ctx is not None:
            v, indefini = QQmlExpression(ctx, it, "effectiveHorizontalAlignment").evaluate()
            al = 1 if indefini or v is None else int(v)
    if al & 2:                          # AlignRight
        x0 = w - cw
    elif al & 4:                        # AlignHCenter
        x0 = (w - cw) / 2
    else:                               # AlignLeft, AlignJustify
        x0 = 0.0
    a = it.mapToScene(QPointF(x0, 0)).x()
    b = it.mapToScene(QPointF(x0 + cw, 0)).x()
    return min(a, b), max(a, b)


def _cadre(it, largeur_fenetre):
    """Abscisses (scène) visibles pour cet élément : la fenêtre, réduite par chaque ancêtre qui découpe (clip).
    Dans un cadre qui défile horizontalement (fil d'Ariane…), ce qui dépasse s'atteint en faisant défiler : on
    renvoie alors seulement la largeur de ce cadre (un texte plus large que lui ne se voit jamais en entier)."""
    from PySide6.QtCore import QPointF
    g, d = 0.0, float(largeur_fenetre)
    p = it.parentItem()
    boite = True
    while p is not None:
        if boite and p.width() > 0 and "QQuickRectangle" in p.metaObject().className():
            # le premier rectangle qui l'entoure (carte, tuile, bouton) : un texte n'en sort pas, même sans clip
            # (v0.97 : « ÉNERGIE · BATTERIE » débordait sur la tuile voisine du Moniteur)
            boite = False
            g = max(g, p.mapToScene(QPointF(0, 0)).x())
            d = min(d, p.mapToScene(QPointF(p.width(), 0)).x())
        if p.clip() and p.width() > 0:
            if (_a(p, "contentWidth") and _a(p, "flickableDirection")
                    and (p.property("contentWidth") or 0) > p.width() + 1):
                return None, p.width()
            g = max(g, p.mapToScene(QPointF(0, 0)).x())
            d = min(d, p.mapToScene(QPointF(p.width(), 0)).x())
        p = p.parentItem()
    return g, d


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

    largeur = qw.width()
    for it in _tous(qw.contentItem()):
        if not it.isVisible() or it.width() <= 0 or not _opaque(it):
            continue
        if _a(it, "truncated") and _a(it, "contentWidth"):          # Text, Label
            t = it.property("text") or ""
            if not t.strip() or it.objectName() == LIBRE:
                continue
            if it.property("truncated"):
                dire("tronqué :", t)
                continue
            cw = it.property("contentWidth")
            p = it.parentItem()
            while p is not None and not (_a(p, "availableWidth") and _a(p, "pressed")):   # le bouton qui le porte
                p = p.parentItem()
            if cw > it.width() + 0.5:                                # le texte dépasse sa propre boîte
                dire("déborde :", t)
            elif p is not None and p.width() > 0 and it.width() - cw < 1:
                r = it.mapRectToItem(p, QRectF(0, 0, it.width(), it.height()))
                if r.left() < MARGE or r.right() > p.width() - MARGE:
                    dire("déborde :", t)                             # boîte à la taille du texte, collée au bord
                    continue
            a, b = _etendue_du_texte(it)
            g, d = _cadre(it, largeur)
            if g is None:                                            # cadre qui défile : la largeur suffit-elle ?
                if b - a > d + 0.5:
                    dire("hors cadre :", t, f"{b - a:.0f} px dans un cadre de {d:.0f} px")
            elif a < g - 0.5 or b > d + 0.5:
                dire("hors cadre :", t, f"[{a:.0f}–{b:.0f}] dans [{g:.0f}–{d:.0f}]")
        elif (_a(it, "pressed") and _a(it, "availableWidth")
              and "ScrollBar" not in it.metaObject().className()     # barre de défilement : pas une cible
              and it.isEnabled() and min(it.width(), it.height()) < CIBLE):
            dire("cible < 44 :", it.property("text") or it.objectName() or it.metaObject().className(),
                 f"{it.width():.0f}×{it.height():.0f}")
        elif it.isEnabled():
            # Zones tactiles faites main : MouseArea, ou TapHandler posé sur un rectangle (case à cocher…)
            zones = []
            if "QQuickMouseArea" in it.metaObject().className():
                zones.append((it.width(), it.height()))
            for h in it.children():
                if "QQuickTapHandler" in h.metaObject().className() and h.property("enabled"):
                    m = 2 * float(h.property("margin") or 0)
                    zones.append((it.width() + m, it.height() + m))
            for w, h in zones:
                if min(w, h) < CIBLE:
                    dire("cible < 44 :", _nom(it), f"{w:.0f}×{h:.0f}")
    return lignes


def _nom(it):
    """Un nom lisible pour une zone tactile : le premier texte qu'elle contient (ou son voisinage)."""
    for base in (it, it.parentItem()):
        if base is None:
            continue
        for c in [base, *_tous(base)]:
            if _a(c, "truncated") and (c.property("text") or "").strip():
                return c.property("text")[:40]
    return it.objectName() or it.metaObject().className()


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
