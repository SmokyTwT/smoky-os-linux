# SMOKY OS — architecture (état au 6 décembre 2026, v0.6)

Ce document décrit SMOKY OS tel qu'il est construit aujourd'hui. Le dossier de départ du 3 décembre
(5 points du cahier des charges, en ligne : [dossier d'architecture v0.1](https://claude.ai/artifact/Q2rhZgCwDQD1w6TpyUJnVy))
reste la référence pour les choix de fond ; deux décisions ont changé depuis, signalées plus bas.

## Les couches

| Couche | Ce qui est utilisé | Fichiers du dépôt |
| --- | --- | --- |
| Base système | Fedora atomique **bootc** (image `ghcr.io/ublue-os/kinoite-nvidia`, Fedora 44), mises à jour atomiques et retour arrière | `Containerfile`, `build/build.sh` |
| Pilote graphique | NVIDIA (RTX 3050 Ti et RTX 3080 = même génération Ampere, un seul pilote) | fourni par la base |
| Bureau | KDE Plasma 6 / KWin (Wayland) : tactile, rotation, stylet | — |
| Identité SMOKY | Plymouth, menu GRUB, fond, couleurs SmokyDark, barre + dock, pastille Mode SMOKY | `system/usr/share/…` |
| Matériel ASUS | **smokyd** (Rust) : modes, GPU, XG Mobile, charge, ventilateurs, BootNext Windows | `smokyd/` |
| Réglages | **SMOKY Helper** (PySide6 / QML), équivalent de G-Helper | `system/usr/libexec/smoky-helper/` |
| Applications | **SMOKY NOTES** (Qt Widgets, stylet), **SMOKY PLANNER** (QML) | `system/usr/lib/smoky-*` |
| Construction | GitHub Actions : image vérifiée puis publiée ; ISO publiée en Release | `.github/workflows/` |

## Ce qui a changé depuis le dossier du 3 décembre

1. **asusctl et supergfxctl ont été retirés** (même celui fourni par la base Universal Blue).
   smokyd parle directement au noyau, comme G-Helper sous Windows : pilote `asus-armoury`
   (`/sys/class/firmware-attributes/asus-armoury/attributes/`) ou `asus-nb-wmi` sur les noyaux plus anciens,
   capteur `asus_custom_fan_curve` pour les ventilateurs, `charge_control_end_threshold` pour la batterie.
2. **Le mode graphique change au redémarrage, pas à la fermeture de session.** Le service `smoky-boot`
   s'exécute avant l'écran de connexion et les services NVIDIA : il retire la carte NVIDIA du bus PCI,
   écrit le mode (Éco / Standard / Ultimate / XG Mobile), puis relance la détection PCI.
   C'est plus lent qu'un changement à chaud, mais aucune application ne peut utiliser la carte à ce moment-là.
3. **Le bureau est KDE Plasma aux couleurs SMOKY** (barre, dock, widget, couleurs), en attendant un shell
   écrit de zéro (`smoky-shell`) prévu dans le plan initial.

## Les services

| Service | Moment | Rôle |
| --- | --- | --- |
| `smoky-boot` (système) | démarrage, avant l'affichage | mode graphique choisi, limite de charge, sécurité XG débranché |
| `smokyd` (système) | en permanence | état du matériel → `/run/smoky/state.json` ; commandes sur `/run/smoky/control.sock` (groupe wheel) |
| `smoky-grub` (système) | démarrage | copie l'entrée Windows et le thème dans `/boot/grub2/custom.cfg` (atomique) |
| `smoky-notify` (utilisateur) | session graphique | « XG Mobile détecté → Passer en BEAST », confirmation du mode BEAST |
| `smoky-planner-rappels` (utilisateur) | session graphique | rappel 15 min avant les cours, devoirs du lendemain à 18 h |

## Les modes

| Mode | Quand | Profil d'énergie |
| --- | --- | --- |
| SILENT | sur batterie | power-saver |
| SECTEUR | sur secteur, sans XG Mobile | balanced |
| BEAST | XG Mobile activé | performance |

Le profil passe par power-profiles-daemon / tuned-ppd (interface D-Bus commune) ; la courbe de
ventilateurs choisie est réappliquée après chaque changement de profil (le noyau remet celle d'usine).

## Vérifications automatiques

Chaque construction lance `tests/verifier-image.sh` **dans l'image** : présence des services et outils,
smokyd sur un faux `/sys`, installation du menu de démarrage sur un faux `/boot`, fenêtre SMOKY Helper
ouverte sans écran, tests de SMOKY NOTES (stylet simulé avec pression, gomme, lasso, export PDF)
et de SMOKY PLANNER (import ICS ADE, répétitions, rappels avec une fausse heure). Une seule erreur
et l'image n'est pas publiée.

Rien de tout cela ne remplace un essai sur le vrai Z13 : voir la liste « À valider » du README.

## Maquette du bureau

`docs/maquette/` contient la maquette interactive du 3 décembre (format Claude Design :
`Main.dc.html` + `canvas.json` + fond d'écran). Version en ligne :
[SMOKY OS — Maquettes](https://claude.ai/artifact/CXWxaoXDkuue5dPiRnChYM).
