"""Ouvrir un élément précis d'une appli SMOKY : « smoky-notes --ouvrir cahier:<id>[:page] » (v1.17, recherche unique).

Lecture seule : un élément désigne ce qu'il faut MONTRER, jamais une action ni un réglage. Il est lu à l'une des formes
de FORME, puis comparé à ce que l'appli a déjà en mémoire : aucun chemin n'est construit à partir de lui.

Appli déjà ouverte : le second lancement envoie à la première fenêtre, par la prise locale de l'instance unique,
    show\\n<élément ou rien>\\n<jeton d'activation Wayland ou rien>
Une version plus ancienne n'y lit que « show » et montre sa fenêtre. À la réception : 4 Ko au plus, même utilisateur
(SO_PEERCRED), formes exactes ; tout le reste est ignoré.

Jeton d'activation : Qt n'a pas de fonction publique pour l'appliquer. QWindow::requestActivate() prend celui de la
variable XDG_ACTIVATION_TOKEN puis l'efface (qtbase, qwaylandxdgshell.cpp, QWaylandXdgSurface::requestActivate, lu en
6.8 et 6.11) ; KDBusService de KDE fait de même (kdbusaddons, kdbusservice.cpp).
"""
from __future__ import annotations

import os
import re
import struct

MAXI = 4096
SURS = frozenset(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._~-")
# genre:identifiant[:page], ou un mot seul (carte de Helper)
FORME = re.compile(r"(?:([a-z]{1,12}):([A-Za-z0-9._~=-]{1,800})(?::([1-9][0-9]{0,4}))?|([a-z]{1,20}))", re.ASCII)
JETON = re.compile(r"[\x21-\x7e]{1,256}")


def etiquette(brut) -> str:
    """Identifiant quelconque (nom de répertoire, numéro Moodle…) en caractères sûrs partout : les autres octets
    s'écrivent =C3. On compare toujours deux étiquettes ; on ne revient jamais de l'étiquette au texte."""
    return "".join(chr(o) if o in SURS else f"={o:02X}" for o in str(brut).encode("utf-8", "surrogatepass"))


def lire(texte):
    """« cahier:Maths:3 » → ("cahier", "Maths", 3) ; « ventilateurs » → ("ventilateurs", "", 0) ; None sinon."""
    f = FORME.fullmatch(texte or "")
    return None if f is None else (f[1] or f[4], f[2] or "", int(f[3] or 0))


def demande(argv) -> str:
    """Ce qui suit --ouvrir s'il en a la forme, sinon « » : l'appli s'ouvre alors normalement."""
    texte = next((b for a, b in zip(argv, argv[1:]) if a == "--ouvrir"), "")
    return texte if lire(texte) else ""


# ---------------------------------------------------------------- d'un lancement à l'autre

def meme_utilisateur(prise) -> bool:
    """L'autre bout de la QLocalSocket appartient-il au même utilisateur ? (la prise est dans /tmp)"""
    import socket
    try:
        with socket.socket(fileno=os.dup(int(prise.socketDescriptor()))) as s:
            pair = s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    except (OSError, ValueError):
        return False
    return struct.unpack("3i", pair)[1] == os.getuid()


def message(element="") -> bytes:
    """Ce que le second lancement envoie à la fenêtre déjà ouverte."""
    jeton = os.environ.get("XDG_ACTIVATION_TOKEN", "")
    return f"show\n{element}\n{jeton if JETON.fullmatch(jeton) else ''}".encode("ascii")


def recevoir(prise, attente=300):
    """Texte envoyé par un autre lancement ; None s'il vient d'un autre utilisateur ou s'il est trop long."""
    if prise is None:
        return None
    if not meme_utilisateur(prise):         # avant d'attendre : l'autre bout raccroche aussitôt
        prise.close()
        return None
    prise.waitForReadyRead(attente)
    brut = bytes(prise.read(MAXI + 1))
    prise.close()
    return brut.decode("utf-8", "replace") if len(brut) <= MAXI else None


def comprendre(texte):
    """Message reçu → (élément ou « », jeton ou « »)."""
    lignes = (texte or "").split("\n")
    if len(lignes) != 3 or lignes[0] != "show":
        return "", ""
    return lignes[1] if lire(lignes[1]) else "", lignes[2] if JETON.fullmatch(lignes[2]) else ""


def devant(fenetre, jeton=""):
    """Montre la fenêtre et demande à passer devant, avec le jeton du lancement qui vient d'arriver."""
    if jeton:
        os.environ["XDG_ACTIVATION_TOKEN"] = jeton
    if not fenetre.isVisible():
        fenetre.show()                  # déjà visible : show() ferait perdre l'état « agrandie » à une fenêtre QML
    fenetre.raise_()
    fenetre.requestActivate() if hasattr(fenetre, "requestActivate") else fenetre.activateWindow()
    if jeton:
        os.environ.pop("XDG_ACTIVATION_TOKEN", None)     # à usage unique, et pas pour les programmes lancés ensuite
