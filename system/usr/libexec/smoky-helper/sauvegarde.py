"""SMOKY Helper, carte « Sauvegarde » : pilote la commande smoky-sauvegarde sans jamais bloquer la fenêtre.

Chaque commande tourne dans un programme à part (une clé lente ou retirée ne fige rien) attendu par un fil ; elle a sa
propre session : fermer Helper n'interrompt ni une sauvegarde ni une restauration.
"""
import json
import os
import subprocess
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

COMMANDE = os.environ.get("SMOKY_SAUVEGARDE_CMD", "/usr/bin/smoky-sauvegarde")
RAPPEL = 7                      # jours pendant lesquels la carte redit ce qu'il reste à faire après une restauration
RETARD = 14                     # jours sans sauvegarde avant de le montrer en ambre
MOIS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")


def taille(octets) -> str:
    for unite, n in (("Go", 1 << 30), ("Mo", 1 << 20), ("ko", 1 << 10)):
        if (octets or 0) >= n:
            return f"{octets / n:.1f} {unite}".replace(".", ",")
    return f"{octets or 0} octets"


def _quand(iso):
    try:
        return datetime.fromisoformat(iso).astimezone()
    except (TypeError, ValueError):
        return None


def date(iso) -> str:
    """« 22 déc. 2026 à 19:27 »"""
    d = _quand(iso)
    return f"{d.day} {MOIS[d.month - 1]} {d.year} à {d:%H:%M}" if d else "date inconnue"


def depuis(iso, maintenant=None) -> str:
    """« Aujourd'hui à 19:27 », « Hier à 08:02 », « Il y a 12 jours »"""
    d = _quand(iso)
    if not d:
        return "Date inconnue"
    j = jours(iso, maintenant)
    return f"Aujourd'hui à {d:%H:%M}" if j <= 0 else f"Hier à {d:%H:%M}" if j == 1 else f"Il y a {j} jours"


def jours(iso, maintenant=None) -> int:
    d = _quand(iso)
    return ((maintenant or datetime.now().astimezone()).date() - d.date()).days if d else 0


def _rappels(ann, auto) -> list:
    """Ce qu'il reste à faire après la dernière restauration ; plus rien une fois annulée, ou passé RAPPEL jours."""
    if ann.get("interrompue") or not 0 <= jours(ann.get("quand")) < RAPPEL:
        return []
    return [str(x) for x in ann.get("rappels") or [] if not (auto and str(x).startswith("Sauvegarde automatique"))]


def presenter(e: dict) -> dict:
    """État de smoky-sauvegarde, avec les textes de la carte."""
    if not isinstance(e.get("dossier"), str):
        return {"pret": False, "sauvegardes": [], "cles": [], "exclus": []}
    der, ech, ann = e.get("derniere"), e.get("echec"), e.get("annulable")
    probleme = e.get("absent") or ""
    if not probleme and ech:
        probleme = f"Le {date(ech.get('quand'))}, la sauvegarde automatique a échoué : {ech.get('message')}"
    if ann and ann.get("interrompue"):
        probleme = "Une restauration a été interrompue : annule-la pour retrouver tes fichiers d'avant."
    archives = [{"nom": a["nom"], "date": date(a["quand"]) if a["bonne"] else a["nom"], "bonne": a["bonne"],
                 "detail": f"{taille(a['taille'])} · {', '.join(a['applis'])}" if a["bonne"]
                 else "inutilisable : " + a.get("erreur", "abîmée")} for a in e.get("sauvegardes", [])]
    dossier = f"{e['cle']} › {Path(e['dossier']).name}" if e.get("cle") else e["dossier"].replace(str(Path.home()) + "/", "~/", 1)
    return {"pret": True, "dossier": dossier, "defaut": e["defaut"],
            "cle": e.get("cle", ""), "cles": e.get("cles", []), "auto": e.get("auto") is True, "garder": e.get("garder", 10),
            "exclus": e.get("exclus", []), "sauvegardes": archives, "probleme": probleme[:1].upper() + probleme[1:],
            "titre": depuis(der["quand"]) if der else "Aucune sauvegarde",
            "detail": f"{date(der['quand'])} · {taille(der['taille'])}" if der else "Tes cours, ton budget et ton emploi du temps "
                      "n'existent qu'à un seul endroit.",
            "retard": not der or jours(der["quand"]) > RETARD,
            "rappels": _rappels(ann, e.get("auto") is True) if ann else [],
            "annuler": f"Annuler la restauration du {date(ann['quand'])}" if ann else ""}


class Sauvegarde(QObject):
    change = Signal()
    restauree = Signal()
    avisChange = Signal()
    _fini = Signal(str, "QVariantMap")          # fil de travail → fil de l'interface

    def __init__(self, parent=None):
        super().__init__(parent)
        self._etat = presenter({})
        self._occupe = ""                       # commande en cours : faire, restaurer, annuler, dossier, auto, apercu
        self._erreur = ""
        self._avis = ""
        self._apercu = {}
        self._lecture = False
        self._relire = False                    # relecture demandée pendant une commande ou une lecture : faite juste après
        self._fini.connect(self._terminer)

    etat = Property("QVariantMap", lambda self: self._etat, notify=change)
    apercu = Property("QVariantMap", lambda self: self._apercu, notify=change)
    occupe = Property(str, lambda self: self._occupe, notify=change)
    erreur = Property(str, lambda self: self._erreur, notify=change)
    avis = Property(str, lambda self: self._avis, notify=avisChange)

    # ---------------------------------------------------------------- commandes
    def _lancer(self, quoi, *args):
        """Une seule commande à la fois ; la lecture de l'état ne retient pas les boutons."""
        if quoi == "etat":
            self._relire = self._lecture or bool(self._occupe)
            if self._relire:
                return
            self._lecture = True
        else:
            if self._occupe:
                return
            self._occupe, self._erreur = quoi, ""
            self.change.emit()

        def travail():
            try:
                p = subprocess.run([COMMANDE, *args, "--json"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                   start_new_session=True)
                r = json.loads(p.stdout.strip().splitlines()[-1])
                if not isinstance(r, dict):
                    raise ValueError
            except FileNotFoundError:
                r = {"erreur": "outil de sauvegarde introuvable"}
            except (OSError, ValueError, IndexError):
                r = {"erreur": "la sauvegarde s'est arrêtée sans répondre"}
            self._fini.emit(quoi, r)
        threading.Thread(target=travail, daemon=True).start()

    def _terminer(self, quoi, r):
        erreur = r.get("erreur", "")
        if quoi == "etat":
            self._lecture = False
            if erreur:
                self._erreur = self._phrase(erreur)
            self._etat = presenter(r)
            self.change.emit()
            if self._relire:
                self.lire()
            return
        self._occupe = ""
        self._erreur = self._phrase(erreur)
        if quoi == "apercu":
            self._apercu = {} if erreur else {"nom": r["nom"], "date": date(r["quand"]), "change": r["change"],
                                              "lignes": r["lignes"], "ouvertes": r["ouvertes"],
                                              "rappels": r.get("rappels") or []}
        elif not erreur:
            if quoi in ("restaurer", "annuler"):
                self._apercu = {}
                self.restauree.emit()
            self._dire(self._bilan(quoi, r))
        self.change.emit()
        if quoi != "apercu" or self._relire:
            self.lire()

    @staticmethod
    def _phrase(t):
        return t[:1].upper() + t[1:]

    @staticmethod
    def _bilan(quoi, r) -> str:
        if quoi == "faire":
            if r.get("abimes"):
                return "Sauvegarde faite, mais déjà abîmé : " + ", ".join(r["abimes"][:2])
            return f"Sauvegarde faite et relue ({taille(r['taille'])})"
        if quoi == "restaurer":
            if r.get("rappels"):
                return "Restauré. Il reste à faire : c'est écrit dans la carte"
            return "Restauré" if r["change"] else "Tout était déjà identique"
        if quoi == "annuler":
            return "Restauration annulée : tout est comme avant"
        if quoi == "auto":
            return "Sauvegarde automatique activée" if r["auto"] else "Sauvegarde automatique désactivée"
        return "Dossier de sauvegarde changé"

    def _dire(self, texte):
        self._avis = ""
        self.avisChange.emit()                  # le même message deux fois de suite se remontre
        self._avis = texte
        self.avisChange.emit()

    @Slot()
    def lire(self):
        self._lancer("etat", "etat")

    @Slot()
    def faire(self):
        self._lancer("faire", "faire")

    @Slot(str)
    def choisir(self, chemin):
        """Dossier d'une clé ou du sélecteur (adresse file://) ; vide : celui du compte."""
        if chemin.startswith("file:"):
            chemin = QUrl(chemin).toLocalFile()
        self._lancer("dossier", "dossier", chemin or "defaut")

    @Slot(bool)
    def automatique(self, actif):
        self._lancer("auto", "auto", "oui" if actif else "non")

    @Slot(str)
    def voir(self, nom):
        self._lancer("apercu", "restaurer", nom)

    @Slot()
    def fermerApercu(self):
        self._apercu = {}
        self.change.emit()

    @Slot(str)
    def restaurer(self, nom):
        self._lancer("restaurer", "restaurer", nom, "--oui")

    @Slot()
    def annuler(self):
        self._lancer("annuler", "annuler")
