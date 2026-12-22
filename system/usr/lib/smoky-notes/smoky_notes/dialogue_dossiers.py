"""SMOKY NOTES — fenêtre « Dossiers » : créer, renommer, supprimer des dossiers et y ranger le cahier ouvert.

Tout se fait au doigt (cibles de 44 px, noms modifiés directement dans leur champ). Supprimer un dossier
ne supprime jamais de cahier : ses cahiers reviennent dans « Sans dossier ».
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QToolButton,
                               QVBoxLayout, QWidget)

from . import model as m


class BoutonConfirmation(QToolButton):
    """Équivalent Widgets du ConfirmButton de la charte : un premier toucher arme, un second dans les 4 s
    exécute. Pas de boîte de dialogue en plus : adapté au tactile, impossible par erreur."""
    confirmed = Signal()
    DELAI = 4000

    def __init__(self, texte, texte_confirmation="Toucher pour confirmer", parent=None):
        super().__init__(parent)
        self.setObjectName("confirmer")
        self.texte, self.texte_confirmation = texte, texte_confirmation
        self.armed = False
        self._minuteur = QTimer(self, singleShot=True, interval=self.DELAI, timeout=self.desarmer)
        self.clicked.connect(self._toucher)
        self.setFocusPolicy(Qt.NoFocus)
        # largeur du plus long des deux textes : le bouton ne bouge pas et n'est jamais coupé en « … »
        larg = 0
        for t in (texte, texte_confirmation):
            self.setText(t)
            larg = max(larg, self.sizeHint().width())
        self.setText(texte)
        self.setFixedSize(max(96, larg + 8), 44)

    def _toucher(self):
        if self.armed:
            self.desarmer()
            self.confirmed.emit()
        else:
            self.armed = True
            self.setText(self.texte_confirmation)
            self.setAccessibleDescription(self.texte_confirmation)
            self._restyle()
            self._minuteur.start()

    def desarmer(self):
        self._minuteur.stop()
        self.armed = False
        self.setText(self.texte)
        self.setAccessibleDescription("")
        self._restyle()

    def _restyle(self):
        self.setProperty("arme", self.armed)
        self.style().unpolish(self)
        self.style().polish(self)


class DialogueDossiers(QDialog):
    """`folders` (m.Folders) est modifié et enregistré à chaque geste ; `on_change()` rafraîchit le volet."""

    def __init__(self, folders: m.Folders, notebook_path: Path | None, notebook_name: str, on_change=None,
                 parent=None):
        super().__init__(parent)
        self.setObjectName("dialogueDossiers")
        self.setWindowTitle("Dossiers")
        self.folders, self.nb_path, self.on_change = folders, notebook_path, on_change or (lambda: None)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)
        lay.addWidget(QLabel("Dossiers", objectName="titre"))
        aide = QLabel(f"Cahier ouvert : « {notebook_name} ». Touchez « Ranger ici » pour le mettre dans un dossier ; "
                      "touchez un nom pour le modifier.", objectName="aide")
        aide.setTextFormat(Qt.PlainText)         # le nom du cahier peut venir d'un PDF importé
        aide.setWordWrap(True)
        lay.addWidget(aide)

        self.zone = QScrollArea()
        self.zone.setWidgetResizable(True)
        self.zone.setFrameShape(QFrame.NoFrame)
        self.contenu = QWidget(objectName="listeDossiers")
        self.lignes = QVBoxLayout(self.contenu)
        self.lignes.setContentsMargins(0, 0, 0, 0)
        self.lignes.setSpacing(6)
        self.zone.setWidget(self.contenu)
        lay.addWidget(self.zone, 1)

        self.message = QLabel(objectName="aide")
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)
        self.message.hide()
        lay.addWidget(self.message)

        bas = QHBoxLayout()
        bas.setSpacing(8)
        nouveau = QToolButton(text="Nouveau dossier", objectName="principal")
        nouveau.setMinimumSize(max(96, nouveau.sizeHint().width()), 44)
        nouveau.clicked.connect(self.nouveau)
        bas.addWidget(nouveau)
        bas.addStretch(1)
        fermer = QToolButton(text="Fermer")
        fermer.setMinimumSize(max(96, fermer.sizeHint().width()), 44)
        fermer.clicked.connect(self.accept)
        bas.addWidget(fermer)
        lay.addLayout(bas)
        self.champs = {}
        self.reconstruire()
        self.resize(640, 460)

    # -- lignes
    def _bouton_ranger(self, folder_id):
        ici = self.nb_path is not None and self.folders.folder_of(self.nb_path) == folder_id
        b = QToolButton(checkable=True, objectName="ranger")
        larg = 0
        for t in ("Ranger ici", "Rangé ici"):
            b.setText(t)
            larg = max(larg, b.sizeHint().width())
        b.setText("Rangé ici" if ici else "Ranger ici")
        b.setChecked(ici)
        b.setEnabled(self.nb_path is not None and not ici)
        b.setFixedSize(max(96, larg + 8), 44)
        b.setFocusPolicy(Qt.NoFocus)
        b.clicked.connect(lambda _=False, f=folder_id: self.ranger(f))
        return b

    def reconstruire(self):
        while self.lignes.count():
            it = self.lignes.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.champs = {}
        books = m.list_notebooks(self.folders.root)
        for folder, contenu in self.folders.tree(books):
            ligne = QWidget()
            h = QHBoxLayout(ligne)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(6)
            if folder is None:
                nom = QLabel(f"Sans dossier · {len(contenu)} cahier{'s' if len(contenu) > 1 else ''}")
                nom.setMinimumHeight(44)
                h.addWidget(nom, 1)
                h.addWidget(self._bouton_ranger(None))
            else:
                champ = QLineEdit(folder["nom"])
                champ.setCursorPosition(0)              # un nom long se lit depuis son début
                champ.setMinimumHeight(44)
                champ.setAccessibleName(f"Nom du dossier {folder['nom']}")
                champ.setToolTip(f"{len(contenu)} cahier{'s' if len(contenu) > 1 else ''}")
                champ.editingFinished.connect(lambda c=champ, f=folder["id"]: self.renommer(f, c.text()))
                self.champs[folder["id"]] = champ
                h.addWidget(champ, 1)
                h.addWidget(self._bouton_ranger(folder["id"]))
                suppr = BoutonConfirmation("Supprimer")
                suppr.setToolTip("Supprime le dossier ; ses cahiers reviennent dans « Sans dossier »")
                suppr.confirmed.connect(lambda f=folder["id"]: self.supprimer(f))
                h.addWidget(suppr)
            self.lignes.addWidget(ligne)
        self.lignes.addStretch(1)

    def _changement(self, message=None):
        self.folders.save()
        self.on_change()
        if message:
            self.message.setText(message)
            self.message.show()

    # -- actions
    def nouveau(self):
        n = 1 + len(self.folders.folders)
        fid = self.folders.create(f"Dossier {n}")
        self._changement()
        self.reconstruire()
        champ = self.champs[fid]
        champ.setFocus()
        champ.selectAll()
        return fid

    def renommer(self, folder_id, name):
        d = self.folders.get(folder_id)
        if d is not None and name.strip() and name.strip() != d["nom"]:
            self.folders.rename(folder_id, name)
            self._changement()

    def ranger(self, folder_id):
        if self.nb_path is None:
            return
        self.folders.place(self.nb_path, folder_id)
        d = self.folders.get(folder_id)
        self._changement(f"Cahier rangé dans « {d['nom']} »." if d else "Cahier remis dans « Sans dossier ».")
        self.reconstruire()

    def supprimer(self, folder_id):
        d = self.folders.get(folder_id)
        if d is None:
            return
        revenus = self.folders.delete(folder_id)
        n = len(revenus)
        self._changement(f"Dossier « {d['nom']} » supprimé. "
                         + (f"Ses {n} cahiers sont dans « Sans dossier »." if n > 1 else
                            "Son cahier est dans « Sans dossier »." if n else "Il était vide."))
        self.reconstruire()
