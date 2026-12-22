"""SMOKY FICHIERS — boîte « Propriétés » : type, emplacement, taille, dates, droits. Lecture seule : rien ici n'écrit
sur le disque. La taille d'un dossier est comptée dans un fil à part, qu'on arrête en fermant la boîte."""
from __future__ import annotations

import os
import stat
import threading
from collections import Counter
from datetime import datetime

from PySide6.QtCore import Property, QDateTime, QFileInfo, QMimeDatabase, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication

from . import core

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
        "décembre"]
SPECIAUX = ((stat.S_ISFIFO, "Tube nommé"), (stat.S_ISSOCK, "Socket"), (stat.S_ISBLK, "Périphérique (disque)"),
            (stat.S_ISCHR, "Périphérique"))


def pluriel(n: int, un: str, plusieurs: str) -> str:
    return f"{milliers(n)} {plusieurs if n > 1 else un}"


def milliers(n: int) -> str:
    return f"{n:,}".replace(",", "\u202f")                 # espace fine insécable


def taille_exacte(n: int) -> str:
    return core.human_size(n) if n < 1024 else f"{core.human_size(n)} ({milliers(n)} octets)"


def date_longue(ts: float) -> str:
    d = datetime.fromtimestamp(ts)
    return f"{JOURS[d.weekday()]} {'1er' if d.day == 1 else d.day} {MOIS[d.month - 1]} {d.year} à {d:%H:%M}"


def droits(mode: int, dossier: bool) -> list[tuple[str, str]]:
    """Droits Unix en toutes lettres : [("Propriétaire", "lire et modifier"), ("Groupe", "lire"), …]"""
    out = []
    for qui, decalage in (("Propriétaire", 6), ("Groupe", 3), ("Les autres", 0)):
        b = mode >> decalage & 7
        if dossier:
            # sans « x », un dossier ne s'ouvre pas, même si on peut en lire la liste
            mots = [m for ok, m in ((b & 4 and b & 1, "voir le contenu"), (b & 1 and not b & 4, "traverser sans voir"),
                                    (b & 4 and not b & 1, "voir les noms seulement"),
                                    (b & 2 and b & 1, "ajouter"), (b & 2 and b & 1, "supprimer")) if ok]
        else:
            mots = [m for ok, m in ((b & 4, "lire"), (b & 2, "modifier"), (b & 1, "exécuter")) if ok]
        out.append((qui, " et ".join([", ".join(mots[:-1])] * (len(mots) > 1) + mots[-1:]) if mots else "aucun accès"))
    return out


def _nom_de(uid: int, gid: int) -> tuple[str, str]:
    import grp
    import pwd
    try:
        u = pwd.getpwuid(uid).pw_name
    except KeyError:
        u = f"n° {uid}"
    try:
        g = grp.getgrgid(gid).gr_name
    except KeyError:
        g = f"n° {gid}"
    return u, g


def proprietes(path: str) -> list[dict]:
    """Lignes {nom, valeur, copie} d'un seul élément. Lève OSError s'il n'existe plus. « copie » : texte à copier."""
    st = os.lstat(path)
    lien = stat.S_ISLNK(st.st_mode)
    cible_ok = True
    out = []

    def ligne(nom, valeur, copie=""):
        out.append({"nom": nom, "valeur": core.nom_visible(valeur), "copie": copie})

    if lien:
        try:
            st = os.stat(path)
        except OSError:
            cible_ok = False
    dossier = stat.S_ISDIR(st.st_mode)
    if not cible_ok:
        genre = "Lien cassé"
    elif dossier:
        genre = "Dossier"
    else:
        genre = next((nom for test, nom in SPECIAUX if test(st.st_mode)), "")
        if not genre:
            mt = QMimeDatabase().mimeTypeForFile(path)
            genre = mt.name() if mt.comment() in ("", mt.name()) else f"{mt.comment()} ({mt.name()})"
    ligne("Type", f"Lien vers : {genre}" if lien and cible_ok else genre)
    ligne("Emplacement", path, path)
    if lien:
        ligne("Cible du lien", os.readlink(path))
    if cible_ok and stat.S_ISREG(st.st_mode):
        ligne("Taille", taille_exacte(st.st_size))
    ligne("Modifié", date_longue(st.st_mtime))
    ne = QFileInfo(path).birthTime()                       # date de création : pas donnée par tous les disques
    if cible_ok and isinstance(ne, QDateTime) and ne.isValid():
        ligne("Créé", date_longue(ne.toSecsSinceEpoch()))
    if cible_ok:
        ligne("Consulté", date_longue(st.st_atime))
        u, g = _nom_de(st.st_uid, st.st_gid)
        noms = {"Propriétaire": f" ({u})", "Groupe": f" ({g})", "Les autres": ""}
        for qui, quoi in droits(st.st_mode, dossier):
            ligne(qui + noms[qui], quoi)
        if not os.access(path, os.W_OK):                   # disque en lecture seule, fichier du système…
            ligne("Pour toi", "lecture seule" if os.access(path, os.R_OK) else "aucun accès")
    return out


class Compte:
    """Résultat (partiel, puis final) du comptage : lu par l'interface pendant que le fil avance."""
    def __init__(self):
        self.octets = self.fichiers = self.dossiers = self.refuses = self.ailleurs = 0


def compter(chemins, compte: Compte, stop=lambda: False, montages=None):
    """Additionne la taille de `chemins` et de tout ce qu'ils contiennent. Ne suit pas les liens, ne compte qu'une fois
    un fichier à plusieurs noms (lien physique), n'entre pas dans un autre disque monté dedans (clé, NAS)."""
    montages = core.points_de_montage() if montages is None else set(montages)
    vus: set = set()

    def fichier(st):
        if st.st_nlink > 1:
            cle = (st.st_dev, st.st_ino)
            if cle in vus:
                return
            vus.add(cle)
        compte.fichiers += 1
        compte.octets += st.st_size

    pile = []
    for c in chemins:
        try:
            st = os.lstat(c)
        except OSError:
            compte.refuses += 1
            continue
        if stat.S_ISDIR(st.st_mode):
            pile.append(c)
        else:
            fichier(st)
    racines = set(pile)
    while pile:
        if stop():
            return False
        dossier = pile.pop()
        try:
            it = os.scandir(dossier)
        except OSError:
            compte.refuses += 1
            continue
        if dossier not in racines:
            compte.dossiers += 1
        with it:
            for e in it:
                if stop():
                    return False
                try:
                    if not e.is_dir(follow_symlinks=False):
                        fichier(e.stat(follow_symlinks=False))
                    elif e.path in montages or e.path in core.PSEUDO_FS:
                        compte.ailleurs += 1
                    else:
                        pile.append(e.path)
                except OSError:
                    compte.refuses += 1
    return True


class Infos(QObject):
    """Ce que montre la boîte « Propriétés » (files.infos dans main.qml)."""
    changed = Signal()                                     # la taille avance (toutes les 150 ms pendant le calcul)
    lignesChanged = Signal()
    _fini = Signal(int, bool)                              # n° du calcul, allé au bout (depuis le fil)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._titre, self._lignes = "", []
        self._compte: Compte | None = None
        self._etat = ""                                    # "" (rien à compter), « calcul », « fini », « arrêté »
        self._n = 0
        self._stop: threading.Event | None = None
        self._suivi = QTimer(self, interval=150, timeout=self.changed.emit)
        self._fini.connect(self._sur_fini)

    @Slot("QVariantList", result=bool)
    def ouvrir(self, chemins):
        self.fermer()
        chemins = [str(c) for c in chemins]
        if not chemins:
            return False
        try:
            if len(chemins) == 1:
                self._titre = os.path.basename(chemins[0]) or chemins[0]
                self._lignes = proprietes(chemins[0])
            else:
                self._titre = pluriel(len(chemins), "élément", "éléments")
                genres = Counter("dossier" if os.path.isdir(c) else "fichier" for c in chemins)
                parents = {os.path.dirname(c) for c in chemins}
                self._lignes = [{"nom": "Sélection", "copie": "", "valeur":
                                 ", ".join(pluriel(n, g, g + "s") for g, n in sorted(genres.items()))}]
                if len(parents) == 1:
                    p = parents.pop()
                    self._lignes.append({"nom": "Emplacement", "valeur": core.nom_visible(p), "copie": p})
        except OSError:
            self._titre, self._lignes = "", []
            self.lignesChanged.emit()
            return False
        if len(chemins) > 1 or (os.path.isdir(chemins[0]) and not os.path.islink(chemins[0])):
            self._compter(chemins)
        self.lignesChanged.emit()
        self.changed.emit()
        return True

    def _compter(self, chemins):
        self._n += 1
        n, stop, compte = self._n, threading.Event(), Compte()
        self._stop, self._compte, self._etat = stop, compte, "calcul"

        def work():
            fini = False
            try:
                fini = compter(chemins, compte, stop.is_set)
            finally:                                       # jamais « en cours » pour toujours
                try:
                    self._fini.emit(n, fini)
                except RuntimeError:                       # fenêtre déjà fermée
                    pass

        self._suivi.start()
        threading.Thread(target=work, daemon=True).start()

    def _sur_fini(self, n, fini):
        if n != self._n or self._etat != "calcul":
            return
        self._etat = "fini" if fini else "arrêté"
        self._suivi.stop()
        self.changed.emit()

    @Slot()
    def arreter(self):
        """Bouton « Arrêter » : garde ce qui est déjà compté, et le dit."""
        if self._etat == "calcul":
            self._stop.set()
            self._etat = "arrêté"
            self._suivi.stop()
            self.changed.emit()

    @Slot()
    def fermer(self):
        if self._stop is not None:
            self._stop.set()
        self._n += 1
        self._stop, self._compte, self._etat = None, None, ""
        self._suivi.stop()

    @Slot(str)
    def copier(self, texte):
        QGuiApplication.clipboard().setText(texte)

    @Property(str, notify=lignesChanged)
    def titre(self):
        return core.nom_visible(self._titre)

    @Property("QVariantList", notify=lignesChanged)
    def lignes(self):
        return self._lignes

    @Property(bool, notify=changed)
    def compte(self):
        return self._etat != ""

    @Property(bool, notify=changed)
    def calcul(self):
        return self._etat == "calcul"

    @Property(str, notify=changed)
    def taille(self):
        c = self._compte
        if c is None:
            return ""
        prefixe = {"calcul": "Calcul… ", "arrêté": "Au moins "}.get(self._etat, "")
        return prefixe + taille_exacte(c.octets)

    @Property(str, notify=changed)
    def contenu(self):
        c = self._compte
        if c is None:
            return ""
        t = pluriel(c.fichiers, "fichier", "fichiers")
        if c.dossiers:
            t += ", " + pluriel(c.dossiers, "sous-dossier", "sous-dossiers")
        if c.refuses:
            t += f" ; {pluriel(c.refuses, 'élément illisible, non compté', 'éléments illisibles, non comptés')}"
        if c.ailleurs:
            t += f" ; {pluriel(c.ailleurs, 'autre disque monté dedans, non compté', 'autres disques montés dedans, non comptés')}"
        return t
