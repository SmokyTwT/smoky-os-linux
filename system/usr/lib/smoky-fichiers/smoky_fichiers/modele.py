"""SMOKY FICHIERS — modèle de la liste de fichiers (grille et liste de main.qml).

La liste était donnée à QML d'un bloc (QVariantList) : au moindre changement (un téléchargement qui avance, un
fichier ajouté), toutes les tuiles étaient refaites, la liste revenait en haut et le focus du clavier se perdait ;
et chaque lecture de « files.entries[i] » recalculait tout le dossier (400 fichiers : 14 s, fenêtre figée).
Ici, seules les lignes qui changent sont annoncées, et une fiche (type, icône, date) n'est calculée que pour les
lignes affichées.
"""
from __future__ import annotations

import unicodedata

from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt, Slot

MORCEAUX_MAX = 100        # au-delà, repartir de zéro coûte moins cher que d'annoncer chaque morceau


def _suites(rangs) -> list[tuple[int, int]]:
    """[1, 2, 3, 7] → [(1, 3), (7, 7)]"""
    out: list[tuple[int, int]] = []
    for r in rangs:
        if out and out[-1][1] == r - 1:
            out[-1] = (out[-1][0], r)
        else:
            out.append((r, r))
    return out


def simplifier(texte: str) -> str:
    """« Éléments » → « elements » : ni accents ni majuscules, pour trouver un nom en tapant ses premières lettres."""
    t = unicodedata.normalize("NFKD", texte.casefold().replace("œ", "oe").replace("æ", "ae"))
    return "".join(c for c in t if not unicodedata.combining(c) and unicodedata.category(c) != "Cf")


class Modele(QAbstractListModel):
    ROLE = Qt.UserRole + 1

    def __init__(self, fiche, parent=None):
        super().__init__(parent)
        self._fiche = fiche                  # Entry → dictionnaire lu par main.qml (modelData)
        self._lignes: list = []
        self._cle = None

    def roleNames(self):
        return {self.ROLE: b"modelData"}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._lignes)

    def data(self, index, role=Qt.DisplayRole):
        if role != self.ROLE or not 0 <= index.row() < len(self._lignes):
            return None
        return self._fiche(self._lignes[index.row()])

    # ------------------------------------------------------------------ mise à jour
    def suivre(self, entrees, cle):
        """Affiche `entrees`. `cle` dit ce qu'on regarde (dossier, recherche, tri) : si elle change, on repart
        de zéro ; sinon seules les lignes retirées, ajoutées ou modifiées sont annoncées."""
        nouv = list(entrees)
        if cle != self._cle or not self._differences(nouv):
            self.beginResetModel()
            self._cle, self._lignes = cle, nouv
            self.endResetModel()

    def _differences(self, nouv) -> bool:
        avant = {e.path for e in self._lignes}
        apres = {e.path for e in nouv}
        partis = _suites(i for i, e in enumerate(self._lignes) if e.path not in apres)
        venus = _suites(i for i, e in enumerate(nouv) if e.path not in avant)
        if len(partis) + len(venus) > MORCEAUX_MAX or len(apres) != len(nouv):
            return False
        if [e.path for e in self._lignes if e.path in apres] != [e.path for e in nouv if e.path in avant]:
            return False                     # l'ordre a changé (tri par date ou par taille)
        for a, b in reversed(partis):
            self.beginRemoveRows(QModelIndex(), a, b)
            del self._lignes[a:b + 1]
            self.endRemoveRows()
        for a, b in venus:
            self.beginInsertRows(QModelIndex(), a, b)
            self._lignes[a:a] = nouv[a:b + 1]
            self.endInsertRows()
        modifiees = [i for i, (x, y) in enumerate(zip(self._lignes, nouv)) if x != y]
        self._lignes = nouv
        for a, b in _suites(modifiees):
            self.dataChanged.emit(self.index(a), self.index(b), [self.ROLE])
        return True

    # ------------------------------------------------------------------ lecture par l'interface
    @Slot(str, result=int)
    def indexDe(self, chemin):
        """Rang d'un fichier affiché, -1 s'il n'y est pas."""
        return next((i for i, e in enumerate(self._lignes) if e.path == chemin), -1)

    @Slot(str, result=int)
    def indexContenant(self, chemin):
        """Rang du dossier affiché qui contient `chemin` (ou qui est `chemin`), -1 s'il n'y en a pas."""
        return next((i for i, e in enumerate(self._lignes)
                     if e.path == chemin or e.is_dir and chemin.startswith(e.path + "/")), -1)

    @Slot(int, result=str)
    def cheminDe(self, rang):
        return self._lignes[rang].path if 0 <= rang < len(self._lignes) else ""

    @Slot(result="QVariantList")
    def chemins(self):
        return [e.path for e in self._lignes]

    @Slot(int, int, result="QVariantList")
    def entre(self, a, b):
        """Chemins du rang a au rang b compris, dans n'importe quel sens."""
        return [e.path for e in self._lignes[max(0, min(a, b)):max(a, b) + 1]]

    @Slot(str, int, result=int)
    def commencantPar(self, debut, depuis):
        """Premier rang, à partir de `depuis` puis en repartant du haut, dont le nom commence par `debut` ; sinon -1."""
        debut, n = simplifier(debut), len(self._lignes)
        if not debut:
            return -1
        return next((i % n for i in range(depuis, depuis + n)
                     if simplifier(self._lignes[i % n].name).startswith(debut)), -1)

    @Slot("QVariantList", result="QVariantList")
    def presents(self, chemins):
        """Ceux de ces chemins qui sont encore affichés."""
        la = {e.path for e in self._lignes}
        return [c for c in chemins if c in la]

    @Slot(str, result="QVariant")
    def fiche(self, chemin):
        i = self.indexDe(chemin)
        return self._fiche(self._lignes[i]) if i >= 0 else None
