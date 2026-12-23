"""Recherche SMOKY — réglages de Helper. Un résultat OUVRE Helper sur la carte (« smoky-helper --ouvrir <clé> »), il
ne change jamais un mode ni un réglage.

(clé, titre de la carte dans Helper, autres mots qui y mènent). Un test vérifie que chaque clé et chaque titre
existent toujours dans la fenêtre de Helper."""

REGLAGES = (
    ("mode", "Mode", "profil silent silencieux secteur equilibre beast performances puissance autonomie"),
    ("gpu", "Carte graphique", "gpu nvidia rtx 3050 3080 eco standard ultimate mux xg mobile debrancher egpu"),
    ("ecran", "Écran", "frequence hz 60 120 rafraichissement taux affichage"),
    ("clavier", "Clavier", "retroeclairage lumiere eclairage touches"),
    ("charge", "Limite de charge", "batterie chargeur 60 80 100 pourcent"),
    ("automatique", "Automatique", "jeu cours silence notifications ne pas deranger automatismes concentration"),
    ("jeux", "Réglage des jeux", "prereglage qualite equilibre perf fps images seconde latence input lag graphismes textures steam epic"),
    ("ventilateurs", "Ventilateurs", "ventilos ventilation courbe bruit chaleur temperature silencieux usine"),
    ("police", "Police du système", "caracteres texte typo inter unbounded nunito"),
    ("animations", "Animations", "effets mouvements fluidite"),
    ("essais", "À essayer", "essai tests verifications"),
    ("systeme", "Système", "mise a jour maj version rapport diagnostic"),
    ("sauvegarde", "Sauvegarde", "sauvegarder restaurer restauration copie archive cle usb"),
    ("nouveautes", "Nouveautés", "version changements"),
)

# Mots sans poids dans « limite de la batterie », « régler le clavier »…
MOTS_VIDES = frozenset("a au aux d de des du en et l la le les ma mes mon pour sur un une "
                       "changer helper ouvrir regler reglage reglages smoky".split())
