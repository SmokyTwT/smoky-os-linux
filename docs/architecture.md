# SMOKY OS — architecture (état au 9 décembre 2026, v0.13)

Ce document décrit SMOKY OS tel qu'il est construit aujourd'hui. Le dossier de départ du 3 décembre
(5 points du cahier des charges, en ligne : [dossier d'architecture v0.1](https://claude.ai/artifact/Q2rhZgCwDQD1w6TpyUJnVy))
reste la référence pour les choix de fond ; deux décisions ont changé depuis, signalées plus bas.

## Les couches

| Couche | Ce qui est utilisé | Fichiers du dépôt |
| --- | --- | --- |
| Base système | Fedora atomique **bootc** (image `ghcr.io/ublue-os/kinoite-nvidia`, Fedora 44), mises à jour atomiques et retour arrière | `Containerfile`, `build/build.sh` |
| Pilote graphique | NVIDIA (RTX 3050 Ti et RTX 3080 = même génération Ampere, un seul pilote) | fourni par la base |
| Bureau | KDE Plasma 6 / KWin (Wayland) : tactile, rotation, stylet | — |
| Identité SMOKY | logo « smoky » en Unbounded argent (tools/gen-logo.py), typo Inter + Unbounded, Plymouth, menu GRUB, écran de connexion SDDM, thème Plasma verre fumé, icônes, widgets | `system/usr/share/…`, `tools/gen-*.py` |
| Connexion | **SDDM** + thème `smoky` (Fedora 44 livre Plasma Login Manager, figé sur Breeze : gardé en secours) | `system/usr/share/sddm/themes/smoky`, `system/etc/sddm.conf.d` |
| Matériel ASUS | **smokyd** (Rust) : modes, GPU, XG Mobile, charge, ventilateurs, BootNext Windows | `smokyd/` |
| Réglages | **SMOKY Helper** (PySide6 / QML), équivalent de G-Helper | `system/usr/libexec/smoky-helper/` |
| Applications | **NOTES** (Qt Widgets, stylet), **CAMPUS** (Moodle, QML), **PLANNER** et **BUDGET** (Rust, Slint) | `system/usr/lib/smoky-*`, `planner/`, `budget/` |
| Mises à jour | téléchargement sur secteur, jamais de redémarrage forcé, **démarrage surveillé avec retour arrière automatique** | `system/usr/libexec/smoky/{maj,sante}`, `grub/custom.cfg` |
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
| `smoky-maj-auto.timer` (système) | 20 min après l'allumage puis toutes les 6 h, sur secteur | télécharge et prépare la nouvelle image (`bootc upgrade`, sans `--apply`) → `/run/smoky/update.json` |
| `smoky-sante.timer` (système) | 3 min après l'allumage | vérifie que la version attendue a démarré (écran de connexion actif, services SMOKY sans échec) → `/run/smoky/sante.json` |
| `smoky-notify` (utilisateur, `/usr/bin/smoky-session`, Rust) | session graphique, dort entre deux événements | avis (XG Mobile, BEAST, mise à jour, retour arrière, ventilateur, sauvegarde, disque) ; fond, thème, fréquence d'écran et effets selon le mode ; silence, son et tâches de fond en jeu et en cours ; rappels de cours, partiels et devoirs |
| `smoky-planner-actualiser`, `smoky-campus-echeances` (utilisateur) | lancés par `smoky-session`, 12 h au moins entre deux | emplois du temps en ligne et échéances Moodle relus, puis fin |

## Les modes

| Mode | Quand | Profil d'énergie |
| --- | --- | --- |
| SILENT | sur batterie | power-saver |
| SECTEUR | sur secteur, sans XG Mobile | balanced |
| BEAST | XG Mobile activé | performance |

Le profil passe par power-profiles-daemon / tuned-ppd (interface D-Bus commune) ; la courbe de
ventilateurs choisie est réappliquée après chaque changement de profil (le noyau remet celle d'usine).

## Mises à jour et retour arrière automatique

Le système de fichiers est une image : une mise à jour est un **nouveau déploiement** posé à côté de
l'actuel (ostree), choisi au démarrage suivant. L'ancien reste l'entrée 1 du menu. SMOKY OS ajoute la
bascule automatique quand la nouvelle version ne démarre pas (même idée que greenboot, sans dépendance) :

```
maj : nouvelle image prête ──► sante arme : smoky_essais=2 (grubenv), version attendue notée
démarrage : GRUB (custom.cfg)  2 → 1 → 0  et lance l'entrée 0 (nouvelle version)
                               à 0      → lance l'entrée 1 (version précédente)
3 min après : sante verifie
   version attendue + écran de connexion actif + services SMOKY sans échec → compteur effacé (succès)
   version attendue mais démarrage douteux → compteur laissé (encore 1 essai, puis retour)
   version précédente avec compteur à 0 → état « retour » : notification + choix dans SMOKY Helper
      garder     → déploiement raté retiré (ostree admin undeploy), empreinte ignorée ensuite
      réessayer  → compteur remis à 2
```

Garde-fous : rien n'est supprimé sans demande ; tant qu'une décision est en attente, aucune nouvelle
mise à jour n'est armée ; si GRUB ne peut pas écrire `grubenv`, le compteur ne bouge pas et le démarrage
reste normal (pas de bascule intempestive) ; `/boot` en lecture seule est rouvert le temps de l'écriture.

## Vérifications automatiques

Chaque construction lance `tests/verifier-image.sh` **dans l'image** : présence des services et outils,
smokyd sur un faux `/sys`, installation du menu de démarrage sur un faux `/boot`, fenêtre SMOKY Helper
ouverte sans écran, tests de SMOKY NOTES (stylet simulé avec pression, gomme, lasso, export PDF)
et de SMOKY PLANNER (import ICS ADE, répétitions, rappels avec une fausse heure), CAMPUS (faux Moodle),
BUDGET, widgets Plasma et écran de connexion (faux modules Plasma / SDDM), mises à jour et démarrage
surveillé (faux bootc, grub2-editenv, ostree : succès, démarrage douteux, retour, garder, réessayer). Une seule erreur
et l'image n'est pas publiée.

Rien de tout cela ne remplace un essai sur le vrai Z13 : voir la liste « À valider » du README.

## Maquette du bureau

`docs/maquette/` contient la maquette interactive du 3 décembre (format Claude Design :
`Main.dc.html` + `canvas.json` + fond d'écran). Version en ligne :
[SMOKY OS — Maquettes](https://claude.ai/artifact/CXWxaoXDkuue5dPiRnChYM).
