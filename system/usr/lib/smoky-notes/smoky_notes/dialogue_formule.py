"""SMOKY NOTES — fenêtre « Formule » : saisie en LaTeX simple, palette tactile, aperçu en direct."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QButtonGroup, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from . import formule as fm

# (libellé du bouton, texte inséré, bulle) ; « ¦ » = place du curseur après l'insertion
PALETTE = (
    ("a/b", "\\frac{¦}{}", "Fraction \\frac{a}{b}"),
    ("x²", "^{¦}", "Exposant x^{2}"),
    ("xᵢ", "_{¦}", "Indice x_{i}"),
    ("√", "\\sqrt{¦}", "Racine \\sqrt{x}"),
    ("∑", "\\sum_{i=1}^{n} ¦", "Somme \\sum_{i=1}^{n}"),
    ("∫", "\\int_{a}^{b} ¦\\,dx", "Intégrale \\int_{a}^{b}"),
    ("lim", "\\lim_{x \\to ¦} ", "Limite \\lim_{x \\to 0}"),
    ("( )", "\\left( ¦ \\right)", "Parenthèses à la hauteur du contenu"),
    ("vec", "\\vec{¦}", "Vecteur \\vec{u}"),
    ("mat", "\\begin{pmatrix} ¦ & \\\\  & \\end{pmatrix}", "Matrice 2 × 2 (& sépare les colonnes, \\\\ les lignes)"),
    ("α", "\\alpha ", "\\alpha"),
    ("β", "\\beta ", "\\beta"),
    ("π", "\\pi ", "\\pi"),
    ("θ", "\\theta ", "\\theta"),
    ("λ", "\\lambda ", "\\lambda"),
    ("Δ", "\\Delta ", "\\Delta"),
    ("→", "\\to ", "\\to (flèche)"),
    ("⇒", "\\Rightarrow ", "\\Rightarrow (implique)"),
    ("≤", "\\leq ", "\\leq"),
    ("≠", "\\neq ", "\\neq"),
    ("∞", "\\infty ", "\\infty"),
    ("±", "\\pm ", "\\pm"),
    ("∈", "\\in ", "\\in (appartient)"),
    ("ℝ", "\\mathbb{R}", "\\mathbb{R}"),
)
COLONNES = 8


class Apercu(QWidget):
    """Aperçu de la formule, réduit si elle est plus large que la place (jamais coupé)."""

    def __init__(self, jetons, parent=None):
        super().__init__(parent)
        self.setObjectName("apercu")
        self.jetons = jetons
        self.source, self.taille = "", fm.TAILLE_DEFAUT
        self.setMinimumHeight(132)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.echelle = 1.0

    def regler(self, source, taille):
        self.source, self.taille = source, taille
        self.update()

    def sizeHint(self):
        return QSize(520, 150)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QColor(self.jetons["stroke"]))
        p.setBrush(QColor(self.jetons["raised"]))
        p.drawRoundedRect(r, 16, 16)
        if self.source.strip():
            f = fm.formule(self.source, self.taille)
            place_w, place_h = r.width() - 32, r.height() - 24
            self.echelle = min(1.4, place_w / max(1.0, f.largeur), place_h / max(1.0, f.hauteur))
            x = r.left() + (r.width() - f.largeur * self.echelle) / 2
            y = r.top() + (r.height() - f.hauteur * self.echelle) / 2
            f.dessiner(p, x / self.echelle, y / self.echelle, self.echelle, QColor(self.jetons["ink"]))
        else:
            p.setPen(QColor(self.jetons["faint"]))
            p.drawText(r, Qt.AlignCenter, "Aperçu de la formule")
        p.end()


class DialogueFormule(QDialog):
    """Saisie d'une formule. Après exec() : `resultat` = None (annulé), "supprimer", ou (source, taille)."""

    def __init__(self, jetons, source="", taille=fm.TAILLE_DEFAUT, modification=False, parent=None):
        super().__init__(parent)
        self.setObjectName("dialogueFormule")
        self.setWindowTitle("Formule")
        self.resultat = None
        self.jetons = jetons
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)

        titre = QLabel("Modifier la formule" if modification else "Nouvelle formule", objectName="titre")
        lay.addWidget(titre)
        aide = QLabel("Tapez en LaTeX simple : \\frac{a}{b}, x^{2}, x_{i}, \\sqrt{x}, \\alpha, \\sum_{i=1}^{n}, "
                      "\\int_{0}^{1}, \\to, \\leq… ou utilisez les boutons.", objectName="aide")
        aide.setWordWrap(True)
        lay.addWidget(aide)

        self.champ = QLineEdit(source, objectName="champFormule")
        self.champ.setPlaceholderText("Ex. : \\frac{-b \\pm \\sqrt{\\Delta}}{2a}")
        self.champ.setMinimumHeight(44)
        self.champ.setAccessibleName("Formule en LaTeX")
        self.champ.setClearButtonEnabled(False)
        lay.addWidget(self.champ)

        grille = QGridLayout()
        grille.setSpacing(4)
        self.boutons_palette = []
        for k, (libelle, texte, bulle) in enumerate(PALETTE):
            b = QToolButton(text=libelle, objectName="palette")
            b.setToolTip(bulle)
            b.setAccessibleName(bulle)
            b.setMinimumSize(52, 44)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.setFocusPolicy(Qt.NoFocus)                # le curseur reste dans le champ
            b.clicked.connect(lambda _=False, t=texte: self.inserer(t))
            grille.addWidget(b, k // COLONNES, k % COLONNES)
            self.boutons_palette.append(b)
        lay.addLayout(grille)

        self.apercu = Apercu(jetons)
        lay.addWidget(self.apercu, 1)
        self.alerte = QLabel(objectName="alerte")
        self.alerte.setWordWrap(True)
        self.alerte.hide()
        lay.addWidget(self.alerte)

        ligne = QHBoxLayout()
        ligne.setSpacing(4)
        lab = QLabel("Taille", objectName="aide")
        ligne.addWidget(lab)
        ligne.addSpacing(6)
        self.groupe_taille = QButtonGroup(self)
        self.boutons_taille = {}
        for valeur, libelle in fm.TAILLES:
            b = QToolButton(text=libelle, checkable=True)
            b.setMinimumHeight(44)
            b.setMinimumWidth(max(64, b.sizeHint().width()))
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, v=valeur: self.regler_taille(v))
            self.groupe_taille.addButton(b)
            self.boutons_taille[valeur] = b
            ligne.addWidget(b)
        ligne.addStretch(1)
        lay.addLayout(ligne)

        bas = QHBoxLayout()
        bas.setSpacing(8)
        if modification:
            suppr = QToolButton(text="Supprimer", objectName="danger")
            suppr.setMinimumSize(max(96, suppr.sizeHint().width()), 44)
            suppr.clicked.connect(self.supprimer)
            bas.addWidget(suppr)
        bas.addStretch(1)
        annuler = QToolButton(text="Annuler")
        annuler.setMinimumSize(max(96, annuler.sizeHint().width()), 44)
        annuler.clicked.connect(self.reject)
        bas.addWidget(annuler)
        self.valider_btn = QToolButton(text="Valider" if modification else "Insérer", objectName="principal")
        self.valider_btn.setMinimumSize(max(96, self.valider_btn.sizeHint().width()), 44)
        self.valider_btn.clicked.connect(self.valider)
        bas.addWidget(self.valider_btn)
        lay.addLayout(bas)

        # taille exacte gardée (une formule agrandie au lasso n'est pas ramenée à Petit / Moyen / Grand) ;
        # le bouton le plus proche est seulement mis en évidence
        self.taille = float(taille)
        self.boutons_taille[min((v for v, _ in fm.TAILLES), key=lambda v: abs(v - taille))].setChecked(True)
        self.champ.textChanged.connect(self.actualiser)
        self.champ.returnPressed.connect(self.valider)
        self.actualiser()
        self.resize(620, 470)
        self.champ.setFocus()
        self.champ.deselect()
        self.champ.setCursorPosition(len(source))      # on corrige souvent la fin : curseur au bout, rien d'écrasé

    def inserer(self, texte):
        avant, _, apres = texte.partition("¦")
        self.champ.insert(avant + apres)
        self.champ.setCursorPosition(self.champ.cursorPosition() - len(apres))
        self.champ.setFocus()

    def regler_taille(self, valeur):
        self.taille = valeur
        self.actualiser()

    def actualiser(self):
        source = self.champ.text()
        self.apercu.regler(source, self.taille)
        _elements, avert = fm.analyser(source)
        self.alerte.setText("À vérifier : " + " · ".join(avert) if avert else "")
        self.alerte.setVisible(bool(avert))
        self.valider_btn.setEnabled(bool(source.strip()))

    def valider(self):
        if self.champ.text().strip():
            self.resultat = (self.champ.text().strip(), self.taille)
            self.accept()

    def supprimer(self):
        self.resultat = "supprimer"
        self.accept()
