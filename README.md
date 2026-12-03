# SMOKY OS

Système d'exploitation personnel pour **ASUS ROG Flow Z13 (GZ301ZE)** et **XG Mobile RTX 3080 (GC31S)**.
Image Fedora atomique (bootc) avec KDE Plasma / KWin, pilote NVIDIA, outils ASUS et smokyd.

> Version 0.1 : base démarrable + modes SILENT / SECTEUR / BEAST + identité au démarrage.
> Le bureau SMOKY (smoky-shell) et les applications SMOKY arrivent dans les versions suivantes.
> **Rien n'est encore testé sur le vrai Z13.**

## Ce qu'il y a dedans

| Partie | Rôle |
| --- | --- |
| `Containerfile` | Recette de l'image : base Kinoite + NVIDIA, puis smokyd et l'identité SMOKY |
| `build/build.sh` | asusctl, supergfxctl, services, nom « SMOKY OS », thème de démarrage |
| `smokyd/` | Service Rust : lit batterie, secteur, XG Mobile, CPU ; applique le profil d'énergie |
| `system/` | Fichiers copiés tels quels : Plymouth SMOKY, fond d'écran, réglages KDE, service |
| `tests/verifier-image.sh` | Vérifications lancées dans l'image avant chaque publication |
| `iso.toml`, `.github/workflows/iso.yml` | ISO d'installation (clé USB) |

## Les modes

| Mode | Quand | Profil d'énergie |
| --- | --- | --- |
| **SILENT** | sur batterie | power-saver |
| **SECTEUR** | sur secteur, sans XG Mobile | balanced |
| **BEAST** | XG Mobile activé | performance |

smokyd ne change **jamais** tout seul de carte graphique : il faut fermer la session pour ça,
donc c'est toujours toi qui décides.

```
smokyctl                 état : mode, batterie, autonomie, XG Mobile
smokyctl beast           activer le XG Mobile (puis Déconnexion → reconnexion)
smokyctl retirer         avant de débrancher le XG Mobile
smokyctl eco             couper la RTX 3050 Ti (autonomie maximale)
smokyctl hybride         RTX 3050 Ti à la demande
sudo smokyctl profil <auto|silent|secteur|beast>   forcer un profil
```

État lisible par les futures applis : `/run/smoky/state.json`. Journal : `journalctl -u smokyd`.

## Construire

GitHub Actions construit, vérifie et publie l'image à chaque envoi sur `main`
(`ghcr.io/smokytwt/smoky-os-linux:latest`), et chaque lundi. L'ISO se lance à la main :
Actions → iso → Run workflow.

En local : `podman build -t smoky-os .` · tests de smokyd : `cd smokyd && cargo test`.

## Installer

1. Télécharger l'ISO (artefact du workflow `iso`) et l'écrire sur une clé avec Fedora Media Writer.
2. Démarrer le Z13 sur la clé (Échap ou F2 au démarrage → menu de démarrage).
3. Dans l'installateur : choisir le disque, créer le compte. **Installer sur tout le disque efface Windows.**

## Mettre à jour, revenir en arrière

- Mise à jour : `sudo bootc upgrade` puis redémarrer.
- Retour à la version précédente : la choisir dans le menu au démarrage, ou `sudo bootc rollback`.
- Une mise à jour ne touche jamais à ton dossier personnel.

## À valider sur le vrai Z13

- [ ] Démarrage, écran SMOKY, connexion, tactile, rotation, stylet
- [ ] `smokyctl` : batterie, autonomie, température cohérentes
- [ ] SILENT appliqué sur batterie (`powerprofilesctl get` → power-saver)
- [ ] `egpu_connected` présent : `cat /sys/devices/platform/asus-nb-wmi/egpu_connected`
- [ ] `smokyctl beast` puis reconnexion : `nvidia-smi` voit la RTX 3080
- [ ] `smokyctl retirer`, reconnexion, débranchement sans plantage
- [ ] Veille / réveil sur batterie
