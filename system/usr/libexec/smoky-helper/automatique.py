"""SMOKY Helper, carte « Automatique » : les interrupteurs de smoky_auto.py (~/.config/smoky/auto.json) et ce qui se
passe en ce moment. smoky-notify suit le fichier : un choix fait ici s'applique tout de suite.

Le jeu vient de l'état de smokyd, déjà relu par Helper ; les cours sont lus (par un programme à part) quand la carte
arrive à l'écran et au retour dans la fenêtre. Aucun minuteur ici.
"""
import json
import os
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import smoky_auto

RUN_DIR = Path(os.environ.get("SMOKY_RUN_DIR", "/run/smoky"))


def pousse():
    """smokyd a-t-il vraiment passé le matériel en réglage « jeu » ? (GAME_BOOST, seulement dans state.env)"""
    try:
        return "GAME_BOOST=1" in (RUN_DIR / "state.env").read_text().splitlines()
    except OSError:
        return False


def presenter(st, reglages, periodes, n, boost):
    """(ce qui se passe, ce que ça change). Le nom du jeu vient d'un programme : à montrer en texte brut."""
    jeu = st.get("game") if isinstance(st.get("game"), dict) else {}
    titres, details = [], []
    if jeu.get("active") is True:
        nom = jeu.get("name")
        titres.append("Jeu en cours" + (f" : {nom[:80]}" if isinstance(nom, str) and nom else ""))
        if boost:
            ventilos = (st.get("helper") or {}).get("fans") == "auto"
            details.append("Processeur en profil performances" + (", ventilateurs renforcés." if ventilos else "."))
        elif st.get("on_ac") is not True:
            details.append("Sur batterie : la puissance n'est pas augmentée.")
        else:
            details.append(f"Le matériel reste en {st.get('mode') or 'mode choisi'}.")
    fin = next((e for b, e in periodes if b <= n < e), None)
    if fin:
        titres.append(f"Cours jusqu'à {fin.hour} h {fin.minute:02}")
    silence = jeu.get("active") is True and reglages["jeu"] or fin and reglages["cours"]
    if titres and not silence:
        details.append("Interrupteur coupé : SMOKY ne touche pas aux notifications.")
    return "\n".join(titres) or "Rien en ce moment", "\n".join(details)


class Automatique(QObject):
    change = Signal()
    _lus = Signal(list)                 # fil de travail → fil de l'interface

    def __init__(self, parent=None):
        super().__init__(parent)
        self._reglages = self._lus_au_disque()
        self._etat, self._periodes, self._erreur = {}, [], ""
        self._situation = ("Rien en ce moment", "")
        self._lecture = False
        self._cle, self._boost, self._essais = None, False, 0
        self._lus.connect(self._recevoir)

    jeu = Property(bool, lambda self: self._reglages["jeu"], notify=change)
    cours = Property(bool, lambda self: self._reglages["cours"], notify=change)
    son = Property(bool, lambda self: self._reglages["son"], notify=change)
    ecran = Property(bool, lambda self: self._reglages["ecran"], notify=change)
    titre = Property(str, lambda self: self._situation[0], notify=change)
    detail = Property(str, lambda self: self._situation[1], notify=change)
    erreur = Property(str, lambda self: self._erreur, notify=change)

    @staticmethod
    def _lus_au_disque():
        return {**smoky_auto.reglages(), "son": smoky_auto.son_voulu(), "ecran": smoky_auto.ecran_voulu()}

    def suivre(self, etat=None):
        """Appelé par Helper à chaque relecture de l'état de smokyd ; ne redessine que si une phrase change."""
        if etat is not None:
            self._etat = etat
        e = self._etat
        cle = json.dumps([e.get("game"), e.get("mode"), e.get("on_ac"), (e.get("helper") or {}).get("profile")])
        if cle != self._cle:
            self._cle, self._essais, self._boost = cle, 2, False     # state.env est écrit juste après state.json
        if self._essais and '"active": true' in cle:
            self._essais, self._boost = self._essais - 1, pousse()
        s = presenter(e, self._reglages, self._periodes, datetime.now(), self._boost)
        if s != self._situation:
            self._situation = s
            self.change.emit()

    @Slot()
    def lire(self):
        r = self._lus_au_disque()               # modifié à la main ou par la commande
        if r != self._reglages:
            self._reglages = r
            self.change.emit()
        if not self._lecture:
            self._lecture = True
            threading.Thread(target=lambda: self._lus.emit(smoky_auto.periodes(smoky_auto.lire_seances()[1])), daemon=True).start()

    def _recevoir(self, periodes):
        self._lecture, self._periodes = False, periodes
        self.suivre()

    @Slot(str, bool)
    def regler(self, cle, actif):
        if cle not in self._reglages:
            return
        try:
            smoky_auto.regler(**{cle: actif})
            self._reglages = self._lus_au_disque()
            self._erreur = ""
        except OSError:
            self._erreur = "Le réglage n'a pas pu être enregistré."
        self.change.emit()
        self.suivre()
