"""SMOKY NOTES — vue des pages : la grille des vignettes du cahier, à la place de la zone d'écriture.

- toucher une page (ou Entrée) : y aller ;
- la glisser (à la souris), ou appui long puis glisser (au doigt, au stylet) : la déplacer ;
- « ⋮ » sous la vignette, clic droit, appui long sans bouger, ou touche Menu : tous les déplacements et Supprimer ;
- clavier : flèches, Entrée, Suppr, Alt + flèches pour déplacer la page, Échap pour revenir à l'écriture.

La vue ne modifie rien elle-même : elle demande (signaux), la fenêtre agit et garde de quoi annuler.
"""

from __future__ import annotations

from PySide6.QtCore import (QAbstractListModel, QEvent, QModelIndex, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer,
                            Signal)
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPointingDevice
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QInputDialog, QLabel, QListView, QMenu, QScroller,
                               QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget)

from .canvas import DARK_PAPER, LIGHT_PAPER, is_light_page

FONDS = {"lignes": "lignée", "quadrillage": "quadrillée", "points": "à points", "blanc": "blanche"}


def decrire(page, rang, courante) -> str:
    """Ce qu'annonce le lecteur d'écran pour une vignette."""
    morceaux = [f"Page {rang + 1}", "PDF" if page.pdf_source else FONDS.get(page.background, "")]
    if page.infinite:
        morceaux.append("infinie")
    if page.empty and not page.pdf_source:
        morceaux.append("vide")
    if page.formulas:
        n = len(page.formulas)
        morceaux.append(f"{n} formule{'s' if n > 1 else ''}")
    if courante:
        morceaux.append("page courante")
    return ", ".join(x for x in morceaux if x)


class ModelePages(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.pages, self.courante = [], None

    def remplir(self, pages, courante):
        self.beginResetModel()
        self.pages, self.courante = list(pages), courante
        self.endResetModel()

    def rang(self, page):
        return next((i for i, p in enumerate(self.pages) if p is page), -1)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.pages)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.pages):
            return None
        page = self.pages[index.row()]
        if role == Qt.DisplayRole:
            return f"Page {index.row() + 1}"
        if role == Qt.AccessibleTextRole:
            return decrire(page, index.row(), page is self.courante)
        return None


class DessinVignette(QStyledItemDelegate):
    """Une case : la vignette, puis une ligne de 44 px avec le numéro et le bouton « ⋮ »."""
    PIED = 44
    MARGE = 8

    def __init__(self, vignettes, jetons, icone_menu: QIcon, parent):
        super().__init__(parent)
        self.vignettes, self.j, self.icone_menu = vignettes, jetons, icone_menu
        self.grille = parent

    def cadre(self, case: QRect) -> QRect:
        t = self.vignettes.taille
        return QRect(case.center().x() - t.width() // 2, case.top() + self.MARGE, t.width(), t.height())

    def zone_menu(self, case: QRect) -> QRect:
        c = self.cadre(case)
        return QRect(c.right() + 1 - self.PIED + 6, c.bottom() + 1, self.PIED, self.PIED)

    def sizeHint(self, _option, _index):
        return self.grille.gridSize()

    def paint(self, p, option, index):
        page = index.model().pages[index.row()]
        j = self.j
        courante = page is index.model().courante
        c = self.cadre(option.rect)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if self.grille.saisie == index.row():
            p.setOpacity(0.35)                   # la page qu'on déplace : sa place d'origine, estompée
        img = self.vignettes.image(page)
        if img is not None:
            t = img.deviceIndependentSize()             # page de PDF en paysage : centrée dans sa case
            p.drawImage(QPointF(c.left() + (c.width() - t.width()) / 2, c.top() + (c.height() - t.height()) / 2), img)
        else:
            p.fillRect(c, LIGHT_PAPER if is_light_page(page, self.vignettes.dark) else DARK_PAPER)
        bord = QRectF(c).adjusted(-1.5, -1.5, 1.5, 1.5)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(j["glacier"]), 3) if courante else QPen(QColor(j["strokeStrong"]), 1))
        p.drawRoundedRect(bord, 4, 4)
        if option.state & QStyle.State_HasFocus and self.grille.clavier:
            p.setPen(QPen(QColor(j["ink"]), 2))
            p.drawRoundedRect(bord.adjusted(-4, -4, 4, 4), 8, 8)
        menu = self.zone_menu(option.rect)
        texte = QRect(c.left(), c.bottom() + 1, menu.left() - c.left(), self.PIED)
        p.setPen(QColor(j["ink"] if courante else j["dim"]))
        if courante:
            f = p.font()
            f.setWeight(f.Weight.DemiBold)
            p.setFont(f)
        nom = f"{index.row() + 1}" + (" · infinie" if page.infinite else "")
        p.drawText(texte, Qt.AlignVCenter | Qt.AlignLeft, nom)
        self.icone_menu.paint(p, menu.adjusted(11, 11, -11, -11))
        p.restore()


class GrillePages(QListView):
    choisie = Signal(int)
    menu_demande = Signal(int, QPoint)
    depot = Signal(int, int)               # (rang de départ, rang d'arrivée)
    supprimer = Signal(int)
    fermer = Signal()

    APPUI_LONG = 450                       # ms
    SEUIL = 12                             # px avant qu'un appui devienne un glissement
    CASE = 172                             # largeur minimale d'une case

    def __init__(self, vignettes, jetons, icone_menu, parent=None):
        super().__init__(parent)
        self.setObjectName("grillePages")
        self.setAccessibleName("Pages du cahier")
        self.vignettes, self.j = vignettes, jetons
        self.saisie = -1                   # rang de la page en train d'être déplacée
        self.clavier = False               # dernier geste au clavier : l'anneau de sélection se voit
        self._appui = None                 # (point, rang, sur « ⋮ », au doigt)
        self._contact = None               # point du dernier contact, tant qu'il n'a pas glissé
        self._point = QPoint()
        self._cible = -1
        self.setViewMode(QListView.IconMode)
        self.setMovement(QListView.Static)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)    # sa largeur ne fait pas varier les colonnes
        self.setFrameShape(QFrame.NoFrame)
        self.setItemDelegate(DessinVignette(vignettes, jetons, icone_menu, self))
        self.setModel(ModelePages(self))
        QScroller.grabGesture(self.viewport(), QScroller.TouchGesture)
        self._long = QTimer(self, singleShot=True, interval=self.APPUI_LONG, timeout=self._appui_long)
        self._bords = QTimer(self, interval=16, timeout=self._defiler_au_bord)
        self._visibles = QTimer(self, singleShot=True, interval=30, timeout=self.demander_visibles)
        self.verticalScrollBar().valueChanged.connect(lambda _v: self._visibles.start())
        vignettes.prete.connect(self._vignette_prete)

    # -- cases et vignettes visibles
    def resizeEvent(self, e):
        self._adapter()
        super().resizeEvent(e)
        self._visibles.start()

    def _adapter(self):
        large = self.viewport().width() - 1
        d = self.itemDelegate()
        colonnes = max(1, large // self.CASE)
        case = QSize(large // colonnes, self.vignettes.taille.height() + d.MARGE + d.PIED + 8)
        if case != self.gridSize():
            self.setGridSize(case)

    def demander_visibles(self):
        if not self.isVisible():
            return
        zone = self.viewport().rect()
        pages = self.model().pages
        # les lignes visibles, puis une hauteur d'écran d'avance de chaque côté
        case, colonnes = self.gridSize(), max(1, zone.width() // max(1, self.gridSize().width()))
        haut = self.verticalScrollBar().value()
        r0 = haut // case.height() * colonnes
        r1 = ((haut + zone.height()) // case.height() + 1) * colonnes
        n = r1 - r0
        ordre = list(range(r0, r1)) + list(range(r1, r1 + n)) + list(range(max(0, r0 - n), r0))
        self.vignettes.demander([pages[i] for i in ordre if i < len(pages)], self.devicePixelRatioF())

    def _vignette_prete(self, pid):
        if self.isVisible():
            for i, p in enumerate(self.model().pages):
                if p.id == pid:
                    self.update(self.model().index(i, 0))
                    return

    # -- souris, stylet et doigt
    def _au_doigt(self, e):
        return e.pointerType() == QPointingDevice.PointerType.Finger

    def viewportEvent(self, e):
        # Deux touchers rapprochés : Qt en fait un double-clic, que le défilement au doigt (QScroller) avale quand la
        # liste défile. Le contact, lui, arrive toujours : il remplace l'appui perdu (voir mouseReleaseEvent).
        if e.type() == QEvent.TouchBegin:
            self._contact = e.points()[0].position().toPoint()
        return super().viewportEvent(e)

    def mousePressEvent(self, e):
        self.clavier = False
        pos = e.position().toPoint()
        index = self.indexAt(pos)
        if not index.isValid() or e.button() != Qt.LeftButton:
            self._appui = None
            return
        d, case = self.itemDelegate(), self.visualRect(index)
        menu = d.zone_menu(case).contains(pos)
        self._appui = (pos, index.row(), menu, self._au_doigt(e))
        self._point = pos
        self.setCurrentIndex(index)
        self.viewport().update()
        if not menu:
            self._long.start()

    def _appui_long(self):
        if self._appui is not None and self.saisie < 0:
            QScroller.scroller(self.viewport()).stop()       # le doigt déplace maintenant la page, plus la liste
            self._saisir()

    def _saisir(self):
        self._long.stop()
        self.saisie = self._appui[1]
        self._cible = -1
        self._bords.start()
        self.viewport().setCursor(Qt.ClosedHandCursor)
        self.viewport().update()

    def _rang_depot(self, pos):
        """Rang où la page irait si on la lâchait en `pos` (compté sans elle), ou -1 si rien ne change."""
        n = self.model().rowCount()
        case = self.gridSize()
        colonnes = max(1, self.viewport().width() // max(1, case.width()))
        x, y = pos.x(), pos.y() + self.verticalScrollBar().value()
        ligne = max(0, y // case.height())
        colonne = max(0, min(colonnes, (x + case.width() // 2) // case.width()))
        avant = min(n, ligne * colonnes + colonne)            # insérée avant cette page
        rang = avant - 1 if avant > self.saisie else avant
        return -1 if rang == self.saisie else rang

    def mouseMoveEvent(self, e):
        if self._contact is not None and (e.position().toPoint() - self._contact).manhattanLength() > self.SEUIL:
            self._contact = None
        if self._appui is None:
            return
        pos = self._point = e.position().toPoint()
        if self.saisie < 0:
            if (pos - self._appui[0]).manhattanLength() <= self.SEUIL:
                return
            self._long.stop()
            if self._appui[3] or self._appui[2]:
                self._appui = None               # au doigt, glisser sans appui long fait défiler
                return
            self._saisir()
        self._cible = self._rang_depot(pos)
        self.viewport().update()

    def mouseReleaseEvent(self, e):
        if self._appui is None and self._contact is not None and self._au_doigt(e):
            self.mousePressEvent(e)
        self._long.stop()
        appui, self._appui, self._contact = self._appui, None, None
        if appui is None:
            return
        if self.saisie >= 0:
            de, vers = self.saisie, self._cible
            bouge = (self._point - appui[0]).manhattanLength() > self.SEUIL
            self.lacher()
            if not bouge:                        # appui long sans bouger : le menu, comme un clic droit
                self.menu_demande.emit(de, self.viewport().mapToGlobal(appui[0]))
            elif vers >= 0:
                self.depot.emit(de, vers)
            return
        if appui[2]:
            self.menu_demande.emit(appui[1], self.viewport().mapToGlobal(appui[0]))
        else:
            self.choisie.emit(appui[1])

    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)                  # deux touchers rapides : deux touchers

    def lacher(self):
        """Fin (ou abandon) d'un déplacement."""
        self._long.stop()
        self._bords.stop()
        self.saisie = self._cible = -1
        self.viewport().unsetCursor()
        self.viewport().update()

    def _defiler_au_bord(self):
        """Page tenue près du haut ou du bas : la liste défile, de plus en plus vite."""
        if self._appui is None or (self._point - self._appui[0]).manhattanLength() <= self.SEUIL:
            return
        y, h, bord = self._point.y(), self.viewport().height(), 56
        pas = -(bord - y) // 4 if y < bord else (y - (h - bord)) // 4 if y > h - bord else 0
        if pas:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + pas)
            self._cible = self._rang_depot(self._point)
            self.viewport().update()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.saisie < 0 or self._appui is None \
                or (self._point - self._appui[0]).manhattanLength() <= self.SEUIL:
            return
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        glacier = QColor(self.j["glacier"])
        if self._cible >= 0:
            # trait vertical là où la page serait insérée
            avant = self._cible + (1 if self._cible >= self.saisie else 0)
            n = self.model().rowCount()
            r = self.visualRect(self.model().index(min(avant, n - 1), 0))
            gauche = avant < n
            if gauche and avant and self._point.y() < r.top():        # fin d'une ligne plutôt que début de la suivante
                r, gauche = self.visualRect(self.model().index(avant - 1, 0)), False
            x = r.left() + 1 if gauche else r.right() - 1
            p.setPen(QPen(glacier, 4, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x, r.top() + 10), QPointF(x, r.top() + 6 + self.vignettes.taille.height()))
        img = self.vignettes.image(self.model().pages[self.saisie])
        t = self.vignettes.taille
        fantome = QRectF(self._point.x() - t.width() * 0.35, self._point.y() - t.height() * 0.35,
                         t.width() * 0.7, t.height() * 0.7)
        p.setOpacity(0.9)
        if img is not None:
            t = img.deviceIndependentSize()
            fantome = QRectF(fantome.center().x() - t.width() * 0.35, fantome.center().y() - t.height() * 0.35,
                             t.width() * 0.7, t.height() * 0.7)
            p.drawImage(fantome, img)
        else:
            p.fillRect(fantome, DARK_PAPER)
        p.setPen(QPen(glacier, 2))
        p.drawRoundedRect(fantome, 4, 4)
        p.end()

    # -- clavier
    def focusInEvent(self, e):
        super().focusInEvent(e)
        if e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason):
            self.clavier = True
            self.viewport().update()

    def keyPressEvent(self, e):
        rang, touche = self.currentIndex().row(), e.key()
        if touche == Qt.Key_Escape:
            if self.saisie >= 0:
                self._appui = None
                self.lacher()
            else:
                self.fermer.emit()
            return
        self.clavier = True
        if rang >= 0:
            if touche in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
                self.choisie.emit(rang)
                return
            if touche == Qt.Key_Delete:
                if not e.isAutoRepeat():        # gardée enfoncée : une page, pas tout le cahier
                    self.supprimer.emit(rang)
                return
            if e.modifiers() & Qt.AltModifier and touche in (Qt.Key_Left, Qt.Key_Up, Qt.Key_Right, Qt.Key_Down):
                vers = rang + (-1 if touche in (Qt.Key_Left, Qt.Key_Up) else 1)
                if 0 <= vers < self.model().rowCount():
                    self.depot.emit(rang, vers)
                return
        super().keyPressEvent(e)
        self.viewport().update()

    def contextMenuEvent(self, e):
        if self.saisie >= 0 or (self._appui is not None and self._appui[3]):
            return
        index = self.currentIndex() if e.reason() == e.Reason.Keyboard else self.indexAt(e.pos())
        if index.isValid():
            self.setCurrentIndex(index)
            point = e.globalPos() if e.reason() != e.Reason.Keyboard else \
                self.viewport().mapToGlobal(self.itemDelegate().zone_menu(self.visualRect(index)).topLeft())
            self.menu_demande.emit(index.row(), point)


class VuePages(QWidget):
    aller = Signal(int)
    deplacer = Signal(int, int)
    supprimer = Signal(int)
    annuler = Signal()
    fermer = Signal()
    DUREE_MESSAGE = 10000        # ms : le temps de lire et de toucher « Annuler » (Ctrl+Z reste possible ensuite)

    def __init__(self, vignettes, jetons, icones, parent=None):
        super().__init__(parent)
        self.setObjectName("fond")
        self.setAttribute(Qt.WA_StyledBackground)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 10, 6, 0)
        lay.setSpacing(6)
        haut = QHBoxLayout()
        haut.setContentsMargins(0, 0, 10, 0)
        haut.addWidget(QLabel("Pages", objectName="titre"))
        haut.addSpacing(8)
        self.compte = QLabel(objectName="aide")
        haut.addWidget(self.compte)
        haut.addStretch(1)
        self.bouton_fermer = QToolButton(text="Revenir à l'écriture", objectName="principal")
        self.bouton_fermer.setMinimumHeight(44)
        self.bouton_fermer.clicked.connect(self.fermer)
        haut.addWidget(self.bouton_fermer)
        lay.addLayout(haut)
        self.grille = GrillePages(vignettes, jetons, icones["menu"], self)
        lay.addWidget(self.grille, 1)
        g = self.grille
        g.choisie.connect(self.aller)
        g.depot.connect(self.deplacer)
        g.supprimer.connect(self.supprimer)
        g.fermer.connect(self.fermer)
        g.menu_demande.connect(self._ouvrir_menu)

        # message passager, posé par-dessus la grille (elle ne bouge pas quand il apparaît)
        self.message = QFrame(self, objectName="message")
        ml = QHBoxLayout(self.message)
        ml.setContentsMargins(16, 4, 4, 4)
        ml.setSpacing(12)
        self.message_texte = QLabel()
        self.message_texte.setTextFormat(Qt.PlainText)
        ml.addWidget(self.message_texte)
        self.message_annuler = QToolButton(text="Annuler", objectName="principal")
        self.message_annuler.setMinimumSize(max(96, self.message_annuler.sizeHint().width()), 44)
        self.message_annuler.clicked.connect(self.annuler)
        ml.addWidget(self.message_annuler)
        self.message.hide()
        self._fin_message = QTimer(self, singleShot=True, interval=self.DUREE_MESSAGE, timeout=self.message.hide)

    # -- contenu
    def montrer(self, pages, courante, selection=None):
        """Pages du cahier, page courante (marquée), et page à garder sous le clavier (sinon la courante)."""
        g = self.grille
        g._appui = None
        g.lacher()
        garde = g.verticalScrollBar().value() if self.isVisible() else None
        g.model().remplir(pages, courante)
        rang = g.model().rang(courante)
        self.compte.setText(f"Page {rang + 1} sur {len(pages)}")
        g._adapter()
        choix = g.model().rang(selection if selection is not None else courante)
        index = g.model().index(max(0, choix), 0)
        g.doItemsLayout()
        if garde is not None:
            g.verticalScrollBar().setValue(garde)
        g.setCurrentIndex(index)
        g.scrollTo(index, QAbstractItemView.EnsureVisible if garde is not None else QAbstractItemView.PositionAtCenter)
        g._visibles.start()

    def dire(self, texte, annulable=True):
        self.message_texte.setText(texte)
        self.message_annuler.setVisible(annulable)
        self.message.adjustSize()
        self._placer_message()
        self.message.show()
        self.message.raise_()
        self._fin_message.start()

    def taire(self):
        self._fin_message.stop()
        self.message.hide()

    def _placer_message(self):
        t = self.message.size()
        self.message.move((self.width() - t.width()) // 2, self.height() - t.height() - 20)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._placer_message()

    # -- menu d'une page
    def construire_menu(self, rang):
        n = self.grille.model().rowCount()
        menu = QMenu(self)
        menu.addAction("Aller à cette page", lambda: self.aller.emit(rang))
        menu.addSeparator()
        for texte, vers in (("Déplacer avant", rang - 1), ("Déplacer après", rang + 1), ("Mettre au début", 0),
                            ("Mettre à la fin", n - 1)):
            a = menu.addAction(texte, lambda v=vers: self.deplacer.emit(rang, v))
            a.setEnabled(0 <= vers < n and vers != rang)
        a = menu.addAction("Déplacer au numéro…", lambda: self._demander_numero(rang))
        a.setEnabled(n > 2)
        menu.addSeparator()
        a = menu.addAction("Supprimer la page", lambda: self.supprimer.emit(rang))
        a.setEnabled(n > 1)                      # un cahier garde toujours une page
        return menu

    def _ouvrir_menu(self, rang, point):
        menu = self.construire_menu(rang)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        menu.popup(point)

    def _demander_numero(self, rang):
        n = self.grille.model().rowCount()
        numero, ok = QInputDialog.getInt(self, "Déplacer la page", f"Nouveau numéro de la page {rang + 1} (1 à {n}) :",
                                         rang + 1, 1, n)
        if ok and numero - 1 != rang:
            self.deplacer.emit(rang, numero - 1)
