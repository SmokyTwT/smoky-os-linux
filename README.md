# SMOKY OS

Système d'exploitation personnel pour **ASUS ROG Flow Z13 (GZ301ZE)** et **XG Mobile RTX 3080 (GC31S)**.
Image Fedora atomique (bootc) avec KDE Plasma / KWin, pilote NVIDIA et SMOKY Helper.

> Version 0.85 : l'icône KDE Connect quitte la barre du haut (Wi-Fi seul, comme la maquette), et le diagnostic dit qui pilote les ventilateurs, avec une alerte s'ils restent à 0 tr/min au-delà de 85 °C.

> Version 0.84 : le logo « smoky » et la pastille de mode réapparaissent dans la barre du haut (Plasma récent n'affichait plus un widget sans vue complète), et la zone de notification se réduit au Wi-Fi avec la nouvelle façon dont Plasma la range.

> Version 0.83 : le widget Énergie tient dans son cadre (la rangée de modes débordait), boutons de mode de 44 px, et sur secteur il affiche la puissance du processeur au lieu de « 0,0 W » (Helper aussi). Le diagnostic montre le fond du bureau.

> Version 0.82 : nouveau fond par défaut « chrome liquide sombre », avec une version BEAST plus vive qui s'affiche toute seule en mode BEAST (bureau et écran de verrouillage). Un fond personnel n'est jamais remplacé.

> Version 0.81 : barre du haut identique à la maquette (script Plasma v2), son dans le centre de contrôle.
> Version 0.80 : retrait de Bazzite : détection ciblée (os-release dans le déploiement ostree, sous-volumes), refus explicite.
> Version 0.79 : smoky-retirer-bazzite (simulation par défaut, vérifications, confirmation tapée, btrfs device add) ; initrd vérifié pour un btrfs sur plusieurs partitions.
> Version 0.78 : smoky-chaleur dure 3 × la fenêtre de PL1 ; fenêtre, activation et limite MMIO du micrologiciel dans le rapport.
> Version 0.77 : PL1 du processeur à 35 W en SECTEUR (mesure : 49 W, 96 °C, bridé), réglable par mode dans smokyd.conf, réaffirmée par smokyd ; Prism (téléchargements) installé.
> Version 0.76 : essai de chaleur normalisé (smoky-chaleur), puissance du processeur publiée par smokyd (RAPL), raison des limites ASUS illisibles.
> Version 0.75 : mesure thermique de base (/usr/libexec/smoky/thermique, lecture seule) dans le diagnostic.
> Version 0.74 : retour arrière plus déclenché à tort après une mise à jour remplacée ; Rotation et Écran visent l'écran du Z13 quand un écran externe est branché.
> Version 0.73 : retour à la maquette du 3 déc. : Inter + Unbounded, verre fumé, icônes au trait, fond de la maquette ; fin du chrome.
> Version 0.72 : Epic Games sans fenêtre noire (WEBKIT_DISABLE_DMABUF_RENDERER=1) ; OmniRCM (Switch, mode RCM) installé avec sa règle udev.
> Version 0.71 : fond fumée recadré comme la maquette (lettres en grand, vignette, pénombre sous le dock), braise et connexion compris.
> Version 0.70 : bouton Rotation dans le centre de contrôle (le mode tablette du Z13 n'est pas vu par le noyau, la rotation auto ne se déclenche pas).
> Version 0.69 : Epic Games en AppImage officielle (Flatpak retiré) ; réglages noyau pour Easy Anti-Cheat Linux v2 (Fortnite) et vérifications dans le diagnostic ; groupe plugdev.
> Version 0.68 : clavier virtuel de l'écran de connexion réparé (module transmis à SDDM), en AZERTY ; test réel du clavier.
> Version 0.67 : SMOKY NAS — sauvegarde des données SMOKY (Documents, Planner, Budget) proposée d'un bouton.
> Version 0.66 : parcours « À essayer » dans Helper (OK / problème, repris par le diagnostic) ; sur batterie, Baloo en pause et synchro NAS toutes les 2 h.
> Version 0.65 : diagnostic — état du menu de démarrage lu dans le journal (/boot/grub2 réservé à root).
> Version 0.64 : rapport de diagnostic — section « Vérifications » qui contrôle d'un coup chaque changement récent (démarrage, menu, Bluetooth, curseur, thèmes, animations, Planner, NAS).
> Version 0.63 : icônes chrome pour Kate, Spectacle, Discover, KDE Connect, Okular et KCalc ; écran de verrouillage braise en BEAST.
> Version 0.62 : icônes de la barre (Wi-Fi, Bluetooth, son, batterie, notifications) en chrome, cuivrées en BEAST, générées depuis les icônes Breeze de l'image.
> Version 0.61 : toutes les cibles tactiles à 44 px minimum (vérifié par test).
> Version 0.60 : option « Animations réduites » dans Helper ; texte discret relevé à 4,5:1 de contraste (vérifié par test).
> Version 0.59 : curseur SMOKY chromé (flèche, main, texte, attente animée braise) ; image signée avec Sigstore à chaque publication.
> Version 0.58 : Planner ouvert sur le cours du moment ; CI — tests de toutes les applis en 3 min avant la construction, captures de chaque appli à chaque version.
> Version 0.57 : SMOKY NAS — alerte si aucune synchro réussie depuis 7 jours (notification une fois par jour, retard affiché dans l'appli).
> Version 0.56 : Planner — prochain partiel en compte à rebours, rappels J-7 / J-3 / veille / matin, emploi du temps en ligne réimporté toutes les 12 h avec alerte « nouveau partiel ».
> Version 0.55 : Bluetooth allumé à chaque session (bug KDE qui le coupait) ; initrd sans amdgpu (étape pre-udev de 5 s, logo affiché plus tôt).
> Version 0.54 : diagnostic — preuve du correctif Inateck (taille du descripteur), journal du chargement ; construction — liste des étapes de l'initrd pour trouver les 5 s de dracut-pre-udev.
> Version 0.53 : barre et dock à liseré braise en BEAST (thème Plasma « SMOKY Braise » appliqué selon le mode).
> Version 0.52 : écran de démarrage « Activation de la RTX 3080 » (braise) pendant le passage en BEAST, « Mise en veille » au retour en Éco.
> Version 0.51 : fenêtre SMOKY « XG Mobile détecté » (Passer en BEAST → redémarrer), à la place de la notification.
> Version 0.50 : carte « Nouveautés » dans Helper (ce qui a changé, en mots simples, après chaque mise à jour) ; construction CI 3,5× plus rapide.
> Version 0.49 : construction plus rapide (podman --layers=false : plus de couche intermédiaire de 10 Go comparée à chaque étape). 0.48 : bureau plus léger : plus d'animation sans fin dans la barre (le point du widget Mode pulsait en permanence XG branché), lectures des widgets espacées (état 5 s, mesures 10 s), flou et contraste coupés en SILENT sur batterie (désactivable : « non » dans ~/.config/smoky/effets-auto). 0.47 : démarrage sans barre figée (compte à rebours retiré du menu), un seul clavier virtuel à l'écran de connexion (maliit n'y est plus lancé), plus d'écran de chargement KDE avant le bureau. 0.46 : le rapport montre la durée du changement de mode graphique au démarrage (BEAST, Éco…). 0.45 : nouvelle police des titres « Smoky Fumée » tirée des planches dessinées de Smoky (majuscules, minuscules, chiffres, accents, symboles ; fumée en 7 couches translucides). 0.44 : démarrage plus propre : plus de rectangle gris ni de barre figée entre le menu et le logo (console GRUB plein écran), points de progression en image (plus de « ▯▯▯ »), invite de mot de passe en image. 0.43 : pavé tactile du clavier Inateck en mode souris (son pavé « de précision » est incomplet dans la description coupée ; la partie souris, complète, prend le relais : curseur, clics, molette). 0.42 : correctif du clavier Inateck enfin chargé (la règle udev donnait un faux chemin, « /sys_path »). 0.41 : menu de démarrage adapté au démarrage sécurisé (GRUB y refuse les polices : plus de tentative ni de message, compte à rebours en barre fine sans texte, menu propre avec la police intégrée). 0.40 : retour du fond fumée d'origine (plein écran 16:10, version braise en BEAST ; le chrome reste au choix), nouvelles polices « Smoky Fumée » (titres, volutes de fumée) et « Smoky Fumée Texte » (système, au choix dans Helper), menu de démarrage refait (logo fumée, police Fumée, accents, résolution fixée) et testé en CI avec le shim et GRUB signés de Fedora sous Secure Boot ; correctif Inateck validé par le vérificateur du noyau (264 instructions). 0.39 : clavier Bluetooth Inateck KB01105 réparé (son descripteur HID arrive coupé à 512 octets ; un correctif HID-BPF le répare avant que le noyau le lise), lecteur microSD : remise à zéro au réveil corrigée (le lecteur disparu est recherché au lieu d'être retiré deux fois), rapport : messages du lecteur et de la carte. 0.38 : rapport plus utile (nom des programmes plantés, veilles des 7 derniers jours, état du lecteur microSD, ce que fait le noyau pendant les 5 s de dracut-pre-udev), Moniteur KDE caché au profit de SMOKY Moniteur. 0.37 : SMOKY Moniteur (processeur, mémoire, watts, autonomie, températures, ventilateurs, RTX endormie ou réveillée, programmes les plus actifs ; ne réveille jamais la RTX). 0.36 : lecteur microSD remis en marche au réveil (remise à zéro PCI si besoin), rapport : programmes plantés et veilles. 0.35 : persistance NVIDIA vraiment coupée (condition), consommation du rapport = moyenne de 30 relevés (la jauge avance par paliers). 0.34 : la limite de charge choisie est réappliquée dès que le micrologiciel la remet à 100 %, rapport avec une rubrique Bluetooth/HID (appareils sans pilote, descripteur). 0.33 : démarrage plus court (pilote NVIDIA hors de l'initrd), veille fiable (lecteur SD déchargé avant la veille), mises à jour Flatpak seulement sur secteur, rapport avec consommation mesurée sur 30 s. 0.32 : écran Auto (60 Hz sur batterie, 120 Hz sur secteur) qui suit vraiment le branchement, choix « Auto » dans Helper → Écran. 0.31 : services NVIDIA calmes en mode Éco (persistenced désactivé, CDI seulement avec une carte), rapport plus complet (processus actifs, journal des services en échec, pilotes de l'initrd). 0.30 : corrections tirées du 1er rapport de diagnostic du Z13 (écran 60 Hz sur batterie, veille du GPU NVIDIA visible, applis tierces sans échec hors ligne, plus de réglages NVIDIA X11 au démarrage). 0.29 : rapport de diagnostic (Helper → Système → Créer un rapport de diagnostic), 1re étape du plan d'amélioration. 0.28 : Heroic retiré automatiquement (Epic officiel suffit). 0.27 : le vrai Epic Games Launcher pour Linux remplace Heroic. 0.26 : SMOKY NAS (synchro NAS UGREEN), Steam, Epic Games (Heroic) et Claude Code, avec icônes chrome. 0.25 : « smoky » centré sur le fond, icônes des applis en chrome liquide, barre du haut chromée (logo « smoky » en police chrome, menu des applis au début du dock). 0.24 : chrome miroir qui brille (ligne d'horizon, liserés blancs éclatants, halo doux, étoiles d'éclat dans la police). 0.23 : la police elle-même est en chrome liquide (COLRv1 : dégradé, liserés, reflets dessinés dans chaque lettre), lettres grasses et gouttes comme l'affiche de référence. 0.22 : police système liquide partout (« Smoky Liquide Texte »), réglable dans Helper (Liquide / Classique). 0.21 : nom de chaque appli écrit en chrome liquide (Notes, Planner, Budget, Campus, Fichiers, Helper). 0.20 : tout en chrome liquide (police « Smoky Liquide », fond d'écran, écran de connexion, titres chromés). 0.19 : bureau fidèle à la maquette (barre, centre de contrôle, panneau Performance, dock). 0.18 : SMOKY VISIONNEUSE (photos et PDF). 0.17 : fenêtres aux coins arrondis (effet KWin compilé par SMOKY OS). 0.16 : SMOKY FICHIERS remplace Dolphin, tri des applis de base. 0.15 : widgets qui se commandent au doigt (mode, limite de charge, devoirs à cocher), interface plus arrondie, une seule fenêtre par appli, pastille réparée. 0.14 : système de design partagé (module QML « Smoky »). 0.13 : démarrage surveillé avec retour arrière automatique après une mise à jour ratée. 0.12 : menu de démarrage chrome liquide, débranchement guidé du XG Mobile. 0.11 : identité « chrome liquide » (logo, typo Nunito + Fredoka). 0.10 : écran de connexion SMOKY. 0.9 : SMOKY BUDGET et mises à jour automatiques. Depuis la 0.8 : bureau façon maquette (verre fumé, widgets Énergie et Aujourd'hui, fenêtres à boutons à gauche),
> SMOKY Helper, NOTES, PLANNER, CAMPUS, BUDGET. Installé et démarré sur le vrai Z13 ; la détection du XG Mobile reste à corriger.

## Aperçu

| SMOKY NOTES | SMOKY PLANNER |
| --- | --- |
| ![SMOKY NOTES](docs/captures/smoky-notes.png) | ![SMOKY PLANNER](docs/captures/smoky-planner.png) |

| SMOKY Helper (SILENT / BEAST) | Menu de démarrage (aperçu de mise en page) |
| --- | --- |
| ![SMOKY Helper](docs/captures/smoky-helper.png) | ![Menu de démarrage](docs/captures/menu-demarrage-apercu.png) |

| SMOKY BUDGET |
| --- |
| ![SMOKY BUDGET](docs/captures/smoky-budget.png) |

| Bureau v0.8 (aperçu composé à partir des captures de test) |
| --- |
| ![Bureau](docs/captures/bureau-apercu.png) |

Captures faites sans écran pendant les tests, avec des données d'exemple.
Architecture détaillée : [docs/architecture.md](docs/architecture.md) · maquette du bureau : [docs/maquette/](docs/maquette/).

## Ce qu'il y a dedans

| Partie | Rôle |
| --- | --- |
| `Containerfile` | Recette de l'image : base Kinoite + NVIDIA, puis smokyd et l'identité SMOKY |
| `build/build.sh` | PySide6, services, nom « SMOKY OS », thème de démarrage |
| `smokyd/` | Moteur Rust de SMOKY Helper : batterie, GPU, XG Mobile, ventilateurs, charge |
| `system/` | Fichiers copiés tels quels : Plymouth SMOKY, fond d'écran, réglages KDE, service |
| `tests/verifier-image.sh` | Vérifications lancées dans l'image avant chaque publication |
| `iso.toml`, `.github/workflows/iso.yml` | ISO d'installation (clé USB) |

## SMOKY Helper (l'équivalent de G-Helper)

> v0.12 : en BEAST, bouton « Débrancher le XG Mobile… » (deux touches) qui repasse en Standard au prochain redémarrage,
> avec le rappel de ne pas ouvrir le verrou du câble tant que la RTX 3080 est active.


Pas d'asusctl ni de supergfxctl : comme G-Helper sous Windows, SMOKY Helper parle directement au
firmware ASUS par le noyau (pilote `asus-armoury`, ou `asus-nb-wmi` sur les noyaux plus anciens).

| Réglage | Choix | Effet |
| --- | --- | --- |
| Mode | Auto · Silent · Équilibré · Beast | profil d'énergie (Auto : selon la prise et le XG Mobile) |
| Carte graphique | Éco · Standard · Ultimate (si MUX) · XG Mobile | appliqué au **prochain redémarrage**, avant l'écran de connexion |
| Écran | 60 Hz · 120 Hz | via KDE (kscreen-doctor) |
| Limite de charge | 60 · 80 · 100 % | réappliquée à chaque démarrage |
| Ventilateurs | Auto · Silencieux · Perf | courbes à 8 points, CPU et GPU |

- `smokyd` : service root, seul à toucher au matériel. Reçoit les commandes sur
  `/run/smoky/control.sock` (comptes administrateurs = groupe wheel), publie `/run/smoky/state.json`.
- `smokyd boot` (service `smoky-boot`) : au démarrage, détache la carte NVIDIA, applique le mode
  graphique, puis la limite de charge. Si le XG Mobile a été débranché pendant l'arrêt, repasse en Standard.
- Fenêtre : menu des applications → **SMOKY Helper** (PySide6 / QML).

```
smokyctl                              état complet
smokyctl profil <auto|silent|secteur|beast>
smokyctl gpu <eco|standard|ultimate|xg>   au prochain redémarrage
smokyctl beast | retirer              XG Mobile : activer / préparer le débranchement
smokyctl charge <20-100>
smokyctl ventilos <auto|silencieux|perf>
```

Journal : `journalctl -u smokyd -u smoky-boot` · choix enregistrés : `/etc/smoky/helper.conf`.

## Bureau SMOKY (v0.3)

- **Barre du haut** : lanceur, menu de l'application, pastille **Mode SMOKY** (bleu glacier =
  SILENT, braise = BEAST, batterie ; clic = SMOKY Helper), icônes système, date et heure.
- **Dock** centré et flottant en bas : Fichiers, Firefox, SMOKY Helper, Terminal, Paramètres.
- **Couleurs SmokyDark** : noirs profonds, accent bleu glacier, alertes couleur braise.
- **Notifications** : XG Mobile branché → « Passer en BEAST » / « Plus tard », puis « Redémarrer maintenant ».
- La disposition n'est posée qu'une fois par compte : si tu la modifies, elle n'est jamais écrasée.

## Bureau façon maquette (v0.8)

- **Thème global « SMOKY »** (`org.smoky.desktop`) : couleurs SmokyDark, thème Plasma `smoky`, icônes `Smoky`.
  Il remplace Breeze sombre, qui imposait ses couleurs gris-bleu aux barres de titre.
- **Verre fumé** : barre du haut, dock, menus et widgets en noir translucide flouté avec un liseré chromé
  (`tools/gen-theme.py` génère les SVG).
- **Fenêtres** : fermer / réduire / agrandir à gauche, titre centré, sans trait sous le titre.
- **Icônes Smoky** : tuiles de verre pour Fichiers, Terminal, Paramètres, navigateur et le lanceur (le reste vient de Breeze sombre).
- **Widgets de bureau** : *Énergie* (batterie, autonomie, watts, processeur, carte graphique ; devient *Performance* en BEAST)
  et *Aujourd'hui* (prochains cours et devoirs de SMOKY PLANNER). Un clic ouvre l'appli correspondante.
- **Comptes existants** : le thème est appliqué une seule fois à l'ouverture de session
  (`/usr/libexec/smoky/appliquer-theme`, repère `~/.config/smoky/theme-v1`), les widgets et la pastille Mode SMOKY
  sont ajoutés une seule fois par `smoky-widgets.js`. Tout reste modifiable ensuite dans Paramètres.

## Démarrage double (v0.4)

- **Menu de démarrage SMOKY** : fond noir avec le logo, SMOKY OS par défaut, **Windows 11** ajouté
  automatiquement si son chargeur est trouvé, démarrage automatique au bout de 3 s.
  Installé dans `/boot/grub2` par `smoky-grub` (fichiers copiés à côté puis mis en place d'un coup).
- **Redémarrer sous Windows sans clavier** : SMOKY Helper → Démarrage → « Redémarrer sous Windows »
  (toucher deux fois), ou `smokyctl windows`. Utilise la consigne UEFI BootNext : une seule fois,
  le démarrage suivant revient sur SMOKY OS.
- Pour revenir de Windows : redémarrer, SMOKY OS démarre tout seul.

## SMOKY NOTES (v0.5)

Notes manuscrites au stylet, dans le menu des applis et le dock.

- **Stylo** sensible à la pression (4 couleurs, 3 épaisseurs), **surligneur** (toujours sous l'encre),
  **gomme** (outil ou bout gomme du stylet), **lasso** pour entourer puis déplacer ou supprimer.
- **Annuler / rétablir** (Ctrl+Z, Ctrl+Maj+Z), zoom (pincement, Ctrl+molette, boutons).
- **Doigt = défiler / zoomer** : la main peut se poser sur l'écran sans tracer
  (bouton main pour dessiner au doigt si besoin). Les clics imités juste après le stylet sont ignorés.
- **Papier** ligné, quadrillé, à points ou blanc ; pages A4 ; **cahiers** dans `~/Documents/SMOKY Notes/`.
- **Importer un PDF** : chaque page devient une page à annoter (PDF copié dans le cahier).
- **Exporter en PDF** (Ctrl+E) : vectoriel, papier clair et encre foncée pour imprimer ou partager.
- **Sauvegarde automatique** 1 s après chaque trait, fichiers écrits en entier puis remplacés,
  avec une copie de secours relue si un fichier est abîmé.

Pas encore : reconnaissance d'écriture, formules mathématiques, pages infinies.

## SMOKY PLANNER (v0.6)

Emploi du temps étudiant, dans le menu des applis et le dock.

- **Vue semaine** (lundi–vendredi, samedi/dimanche s'il y a cours) et **vue jour**, pensées pour le doigt :
  toucher une case vide = nouveau cours à cette heure, toucher un cours = sa fiche.
- **CM, TD, TP, Examen** (couleurs différentes), salle, enseignant, répétition chaque semaine,
  suppression d'une seule date (vacances) ou de toute la série. Ligne rouge = maintenant.
- **Import** d'un fichier `.ics` ou d'une adresse (ADE « Exporter l'agenda », Google Agenda « adresse
  secrète iCal ») : fuseaux, répétitions, exceptions, cours annulés ; remis à jour à chaque ouverture,
  sans toucher aux cours ajoutés à la main.
- **Devoirs** avec échéance (en retard en rouge), **prochain cours** toujours visible.
- **Rappels** : notification 15 min avant chaque cours, et à 18 h pour les devoirs du lendemain
  (service `smoky-planner-rappels`, sans doublon).
- Données : `~/.local/share/smoky-planner/planner.json` (écrit en entier, copie de secours).

## SMOKY CAMPUS (v0.7)

La Moodle de l'université, dans le menu des applis et le dock.

- **Connexion** par identifiant ou par la **page de l'université** (CAS, Shibboleth… : le navigateur s'ouvre,
  puis l'adresse `smokycampus://` ramène dans l'appli, retour signé et à usage unique).
- **Le mot de passe n'est jamais enregistré** : seul le jeton Moodle est gardé, dans le trousseau chiffré
  (Secret Service / KWallet). Sans trousseau, connexion le temps de la session seulement.
- **Cours et ressources**, téléchargement des fichiers dans `~/Documents/SMOKY Campus/<cours>/`,
  ouverture **hors ligne** des documents déjà téléchargés ; tout le contenu est consultable sans réseau.
- **À rendre** : devoirs de tous les cours (proches en orange, en retard en rouge), bouton **→ Planner**
  qui les ajoute aux devoirs de SMOKY PLANNER (et donc à ses rappels).
- **Mes notes** du cours affiché.
- Utilise le service web « appli mobile » de Moodle : il doit être activé par l'université
  (c'est le cas si l'appli Moodle officielle fonctionne).

Pas encore : notifications Moodle, dépôt de devoirs, forums.

## ISO d'installation

Construite par `.github/workflows/iso.yml` avec **image-builder** (type `bootc-installer`) : l'installateur
Anaconda vient d'un conteneur Fedora 44 (`build/installer/Containerfile`) et installe l'image SMOKY OS
(« rechunkée »). L'ancien type `anaconda-iso` échouait : le RPM 4.19 de l'outil (CentOS) ne lit pas les paquets
Fedora 44. Publiée en morceaux dans la Release « iso » (assemblage : `assembler-iso.bat` ou `cat`).

## Bureau fidèle à la maquette (v0.19)

Écarts relevés entre `docs/maquette/Main.dc.html` et le bureau réel, et comblés :
- **Barre du haut** : « smoky » à gauche (bouton du menu), pastille du mode + mesure (`CPU 46 °C`, ou `GPU 62 °C · 148 W`
  en BEAST) + batterie (`78 % · 6 h 40` / `Secteur · 100 %`), date `jeu. 3 déc. 01:42`, bouton du **centre de contrôle**.
- **Centre de contrôle** (nouveau) : tuiles Wi-Fi, Bluetooth (touchées = allumer/éteindre), Mode (→ SMOKY Helper),
  Écran (60 ↔ 120 Hz), luminosité au doigt (logind, sans droits admin), limite de charge, et en BEAST
  **« Retirer le XG Mobile en sécurité »** (repasse sur la 3050 Ti au redémarrage).
- **Panneau Énergie / Performance** : vraies mesures. En BEAST : watts, fréquence, température et VRAM de la RTX 3080,
  « CHARGE GPU » (applis sur la carte, via nvidia-smi). En SILENT : « LES PLUS GOURMANDES » (part de processeur :
  Linux ne mesure pas les watts par appli). Le GPU n'est interrogé qu'en BEAST (l'interroger le réveille).
- **Aujourd'hui** : mise en page de la maquette (`08:00  CM · Matière / salle`, `23:59  Devoir · …` en braise).
- **Dock** : tuiles de verre clair et icônes au trait blanc de la maquette, ordre Notes, Planner, Budget, Campus,
  Fichiers, Navigateur, Terminal, Paramètres (les épingles personnelles sont gardées après).
Typo : Fredoka / Nunito (choisies après la maquette, avec le style chrome liquide) au lieu d'Unbounded / Inter.

## SMOKY VISIONNEUSE (v0.18)

SMOKY OS n'avait aucune visionneuse (ni Gwenview, ni Okular). SMOKY VISIONNEUSE ouvre par défaut **photos et PDF** :
- photos : zoom à deux doigts ou double toucher, **glisser** pour la suivante (photos du même dossier), pivoter, plein écran ;
- PDF (cours, sujets, polycopiés) : pages rendues nettes à la taille de l'écran par QtPdf (secours : poppler),
  défilement vertical, zoom à deux doigts, « Aller à la page » ;
- « Dossier » ouvre SMOKY FICHIERS au bon endroit ; « Corbeille » (second toucher) utilise la même corbeille restaurable ;
- les barres s'effacent au toucher pour laisser toute la place à l'image.

## Fenêtres aux coins arrondis (v0.17)

Toutes les fenêtres (KDE comme SMOKY) ont des coins arrondis (14 px) avec un liseré fin, grâce à l'effet KWin
[KDE-Rounded-Corners](https://github.com/matinlotfali/KDE-Rounded-Corners) (GPL-3.0), **compilé par SMOKY OS** :
- étape `coins` du `Containerfile` → `build/coins-arrondis.sh` : code source au commit figé de la v0.11.0
  (`66d7ce91…`, vérifié), compilé contre le **KWin exact de l'image** (`kwin-devel` de la même version) ;
- aucun binaire ni dépôt tiers dans l'image ; si KWin change pendant la construction, l'effet est retiré
  (un effet compilé pour un autre KWin ne se chargerait pas) ; s'il ne peut pas être compilé, l'image se construit sans ;
- réglable dans Paramètres → Effets de bureau → Rounded Corners.

## SMOKY FICHIERS (v0.16)

Gestionnaire de fichiers SMOKY, pensé pour le doigt : **toucher = ouvrir, appui long = sélectionner**, barre d'actions
en bas (Copier, Couper, Renommer, Favori, Corbeille), grille avec aperçu des images ou liste, fil d'Ariane, recherche
dans le dossier et ses sous-dossiers, favoris, raccourcis clavier habituels (Suppr, F2, Ctrl+C/X/V, Ctrl+H…).
- **Corbeille freedesktop** écrite à la main (compatible Dolphin), avec **Restaurer** ; « Vider » demande un second toucher.
- **Jamais d'écrasement** : coller sur un nom pris donne « nom (2).ext » ; copier un dossier dans lui-même est refusé.
- **Disques** : clés USB et **partition Windows ouverte en lecture seule** (udisks, mot de passe demandé si besoin).
- Copie en tâche de fond ; le dossier se met à jour tout seul. Ouvre les dossiers par défaut (`inode/directory`).

## Applis de base triées (v0.16)

D'après l'inventaire de l'image (`tests/inventaire-apps.sh`, publié à chaque construction), `build/apps.py` :
- **retire** les doublons et outils inutiles ou risqués (accueil et aide KDE, KWrite, KFind, KCharSelect, réglages de
  débogage, **krfb = serveur de bureau à distance**) — seulement si aucun autre paquet n'en dépend, sinon il les cache ;
- **cache** les outils techniques (Dolphin en secours, journaux, partitions, réglages NVIDIA X11 sans effet sous Wayland…) ;
- **renomme** en français les applis du quotidien : Terminal, Paramètres, Éditeur de texte, Capture d'écran,
  Moniteur système, Logithèque, Téléphone (KDE Connect).

## Widgets du bureau qui se commandent (v0.15)

- **Énergie** : touche **Auto / Silent / Équilibré / Beast** et la **limite de charge 60 / 80 / 100 %** directement sur le bureau
  (via `smokyctl`, retour immédiat au toucher, erreur de smokyd affichée sous les boutons). Le badge du mode ouvre SMOKY Helper.
- **Aujourd'hui** : un rond à côté de chaque devoir le marque comme fait, avec **Annuler** pendant 5 s.
  Écrit par `smoky-planner fait <id>` sous verrou de fichier ; SMOKY PLANNER ouvert relit le fichier tout seul.
- **Une seule fenêtre par appli** : relancer Helper, Notes, Planner ou Budget ramène la fenêtre déjà ouverte.
- **Cache QML vidé à chaque nouvelle version** (`smoky-qmlcache.service`) : dans une image ostree, tous les fichiers gardent la
  même date ; Qt pouvait donc exécuter l'ancien code compilé d'un widget (cause probable de la pastille absente).

## Système de design SMOKY (v0.14)

Toutes les applis SMOKY importent le même module QML `Smoky` (`/usr/lib/smoky-ui/qml/Smoky`) :
- **Theme** : jetons uniques — couleurs (fond, verre, contours, encre, et trois accents porteurs de sens :
  glacier = information / SILENT, braise = alerte / BEAST / destructif, menthe = succès / revenus), typo
  (Fredoka titres, Nunito texte), rayons, grille de 4 px, cible tactile de 44 px, durées d'animation ;
- **Glass, Caption, Chip, Field** : panneau de verre, titre de section, puce/bouton, champ de saisie ;
- **ConfirmButton** : action à confirmer par un second toucher (supprimer, redémarrer sous Windows,
  débrancher le XG Mobile), sans boîte de dialogue, désarmée au bout de 4 s.
Changer une couleur dans `Theme.qml` la change partout.

## Identité chrome liquide (v0.11)

![Logo chrome liquide](docs/captures/logo-chrome-liquide.png)

- **Logo « smoky » en chrome liquide** : lettres dessinées en traits, fusionnées comme du métal fondu, éclairées comme du chrome
  (reflets, liseré lumineux, éclats). Généré par `tools/gen-wordmark.py`, sans police ni image extérieure.
  Utilisé au démarrage (Plymouth), dans l'en-tête des applis SMOKY et sur l'écran de connexion.
- **Fond d'écran « Smoky Liquide »** disponible dans Paramètres → Fond d'écran (le fond fumée reste celui par défaut).
- **Typo** : Nunito (texte de tout le bureau et des applis, arrondie et lisible) et Fredoka (titres, gros chiffres, horloge,
  barres de titre), polices libres (OFL) dans `/usr/share/fonts/smoky`.

## Écran de connexion (v0.10)

Thème SDDM `smoky` (remplace le Breeze bleu de Fedora) : fond de fumée argentée, grande horloge fine,
carte de verre fumé flouté avec avatar dans un anneau chromé, mot de passe et bouton chromé,
« Mot de passe incorrect » avec petite secousse, Veille / Redémarrer / Éteindre en bulles de verre.
Toucher l'écran ouvre le clavier virtuel (le clavier détachable n'est pas nécessaire) et la carte remonte au-dessus.
Si le thème ne se chargeait pas, SDDM affiche son écran de secours : la connexion reste possible.

![Écran de connexion](system/usr/share/sddm/themes/smoky/apercu.png)

## SMOKY BUDGET (v0.9)

- **Ce qu'il te reste** : selon tes budgets (ou tes revenus du mois), moins ce qui est dépensé et les dépenses fixes encore à venir,
  avec le montant **par jour** jusqu'à la fin du mois.
- **Ajout rapide** au doigt : Dépense / Revenu, montant (« 12,50 »), catégorie étudiante (Loyer, Courses, Resto & CROUS,
  Transport, Sorties…, Bourse, APL / CAF, Job, Parents), libellé. Toucher deux fois une opération pour la supprimer.
- **Fixes** : loyer, forfait, bourse, APL… ajoutés automatiquement chaque mois au jour prévu (rattrapage si l'appli n'a pas été ouverte).
- **Budgets** : un plafond par poste ; la barre passe en braise en cas de dépassement.
- **Exporter** : le mois en CSV pour LibreOffice / Excel (`~/Documents/budget-AAAA-MM.csv`).
- Données : `~/.local/share/smoky-budget/budget.json` (montants en centimes, copie de secours `.bak`).

## Applis ajoutées (v0.26)

- **SMOKY Moniteur** (`smoky-moniteur`) : ce que fait le Z13 en direct, en chrome : processeur, mémoire, watts
  (moyenne sur 10 s) et autonomie, températures, ventilateurs, cartes graphiques, programmes les plus actifs,
  courbes sur 2 min. Lit seulement /proc et /sys : la RTX endormie n'est jamais réveillée. `smoky-moniteur --texte`
  donne le même relevé dans un terminal.
- **SMOKY NAS** (`smoky-nas`) : UGREEN ne fait pas de client NAS pour Linux, donc SMOKY a le sien, dans le style SMOKY.
  Connexion en SMB (activer SMB dans UGOS Pro), mot de passe dans le trousseau chiffré (secret-tool, jamais dans
  un fichier), transferts avec rclone. Synchros « sauvegarde » (PC → NAS, ne supprime jamais rien sur le NAS)
  ou « deux sens » (rclone bisync). Minuteur `smoky-nas-sync.timer` toutes les 15 min. Boutons Parcourir
  (le NAS dans Fichiers, smb://) et UGOS web.
- **Steam** : paquet RPM Fusion dans l'image (le mieux avec NVIDIA/XG Mobile) ; sinon Flathub au 1er démarrage.
- **Epic Games** : depuis la 0.27, le lanceur officiel d'Epic pour Linux (Epic Games Launcher Preview, sorti le
  14 octobre 2026) via Flathub (`com.epicgames.launcher`, paquet communautaire), installé au 1er démarrage par
  `smoky-applis` (réessaie toutes les heures tant que ce n'est pas fait). En 0.26 c'était Heroic ; depuis la 0.28,
  `smoky-applis` le désinstalle (le programme seulement : les données du compte restent).
- **Claude Code** : lanceur `smoky-claude` (terminal + `claude`) ; au premier lancement, installateur natif officiel
  d'Anthropic pour le compte (`~/.local/bin/claude`, mises à jour automatiques). Compte payant Claude nécessaire.
- Icônes : pictogrammes SMOKY en chrome liquide (manette, trophée, NAS, `</>`), pas les logos des marques.

## Icônes et barre en chrome (v0.25)

- **Icônes des applis** (`tools/gen-icones-chrome.py`, lancé par `gen-theme.py`) : chaque pictogramme devient un
  tube de métal fondu avec le même éclairage que le logo (liserés blancs, reflets, halo, étoile d'éclat),
  sur une tuile de verre sombre au liseré chromé. Le menu des applis a un « s » liquide.
- **Barre du haut** : liseré chrome (arête blanche en haut, acier autour) ; à gauche, « smoky » écrit dans la
  police chromée (applet `org.smoky.logo`) ; un clic ouvre le menu des applications, qui est désormais la
  première icône du dock. Menus, bulles et widgets ont le même liseré chrome.
- Fond d'écran : « smoky » centré.

## Police chromée (v0.23)

- Les deux polices SMOKY sont des **polices couleur COLRv1** : chaque lettre porte son propre chrome
  (dégradé métal, cœur de verre fumé, liseré blanc en haut à gauche, liseré doux en bas, reflet fin).
  Depuis la 0.24 : chrome miroir (ciel blanc, horizon noir coupé d'une ligne de reflet), halo en anneaux
  autour de chaque lettre et étoiles d'éclat à 4 branches sur certaines lettres.
  Le chrome suit donc le texte partout, sans code dans les applis.
- Lettres plus grasses, plus fondues, gouttes plus grosses (comme l'affiche « smoky favori »).
- Lu par Chrome/Chromium, Firefox, Cairo/Pango (GTK) et les Qt récents. Un moteur sans couleur dessine les
  mêmes lettres en uni : jamais de texte manquant. L'image vérifie au build si son Qt dessine le chrome.
- Une police couleur ignore la couleur du texte : tout le texte devient argent (thème sombre, contraste gardé).

## Police système liquide (v0.22)

- Deuxième style tiré du même alphabet : **« Smoky Liquide Texte »**, réglé pour être lisible en petit
  (trait fin, grand œil, lettres droites, approche large, majuscules plus hautes). ASCII complet, accents,
  guillemets français, « … », flèches, ‹ › : rien ne retombe sur une autre police dans les menus.
- Par défaut, toute l'interface l'utilise : menus, fenêtres (titres en « Smoky Liquide »), barre, widgets,
  applis SMOKY, applis GTK et Firefox (règle fontconfig du compte), écran de connexion, menu GRUB.
- **Helper → Police du système : Liquide / Classique** (script `/usr/libexec/smoky/police`), puis déconnexion.
  Classique remet Nunito/Fredoka. Le Terminal et le code gardent toujours leur police à chasse fixe.

## Chrome liquide partout (v0.20)

- **Police « Smoky Liquide »** : un vrai fichier TTF (lettres a–z, chiffres, accents français, € et ponctuation),
  dessiné par calcul dans `tools/liquid_alphabet.py` (traits épais, gouttes aux extrémités, métal fondu)
  et vectorisé par `tools/gen-font.py`. Les majuscules sont des minuscules agrandies, comme sur l'affiche de référence.
- **Texte chromé** : composant QML `ChromeText` (module `Smoky`) qui remplit la police d'un dégradé métal,
  avec liseré clair et halo. Dessiné en Canvas, sans shader : marche dans Plasma, les applis et SDDM.
  Utilisé pour les grands chiffres (Énergie/Performance, batterie de Helper, reste du Budget), l'horloge de connexion
  et, depuis la 0.21, le nom de chaque appli à côté du logo (Notes, en Qt Widgets, a son équivalent `ChromeLabel`).
  Le texte courant reste en Nunito : la police liquide n'est faite que pour les grandes tailles (≥ 22 px).
- **Fonds d'écran** générés par `tools/gen-wordmark.py` (verre chromé : corps fumé, liseré blanc, caustique, éclats) :
  « Smoky » (par défaut, 1920×1200 / 2560×1600 / 3840×2400), « Smoky Braise » (reflets braise) et l'ancien « Smoky Fumée ».
  Le fond suit le mode : Smoky en SILENT, Smoky Braise en BEAST, **seulement** si tu as gardé un fond SMOKY.
- Accent « chrome glacé » (#C8D2E8) à la place du bleu ; icônes du dock au trait chromé.

## Mises à jour automatiques (v0.9)

- `smoky-maj-auto.timer` cherche une nouvelle image 20 min après le démarrage puis toutes les 6 h, **seulement sur secteur**.
- Elle est téléchargée et préparée, **jamais installée de force** : une notification propose « Redémarrer maintenant » ou « Plus tard ».
  `bootc-fetch-apply-updates.timer` (qui redémarre sans prévenir) est désactivé.
- SMOKY Helper → carte **Système** : version, état, « Chercher une mise à jour ». En ligne de commande : `smokyctl maj`.
- Retour arrière : l'ancienne version reste dans le menu de démarrage (`sudo bootc rollback`).
- **Démarrage surveillé (v0.13)** : si la nouvelle version ne démarre pas deux fois de suite (écran de connexion jamais
  affiché), le menu de démarrage revient **tout seul** à la version précédente ; SMOKY Helper propose ensuite
  « Garder cette version » ou « Réessayer la mise à jour ». Détails : `docs/architecture.md`.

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

- Mise à jour : automatique (voir plus haut), ou `sudo bootc upgrade` puis redémarrer.
- Retour à la version précédente : la choisir dans le menu au démarrage, ou `sudo bootc rollback`.
- Une mise à jour ne touche jamais à ton dossier personnel.

## À valider sur le vrai Z13

Le plus simple : **Helper → Système → Créer un rapport de diagnostic** (ou `/usr/libexec/smoky/diag`).
Le rapport (lecture seule, sans adresse IP/MAC ni nom de compte) arrive dans `~/Documents/smoky-diag-*.txt`
et couvre démarrage, services, matériel ASUS, GPU, énergie, écran, disque, Secure Boot, applis, erreurs.

- [ ] Démarrage, écran SMOKY, connexion, tactile, rotation, stylet
- [ ] `smokyctl` : batterie, autonomie, température cohérentes
- [ ] SILENT appliqué sur batterie (`powerprofilesctl get` → power-saver)
- [ ] `egpu_connected` présent : `cat /sys/devices/platform/asus-nb-wmi/egpu_connected`
- [ ] Attributs présents : `ls /sys/class/firmware-attributes/asus-armoury/attributes/`
- [ ] Courbes ventilateurs : `grep -l asus_custom_fan_curve /sys/class/hwmon/*/name`
- [ ] SMOKY Helper → Éco, redémarrage : RTX 3050 Ti absente de `lspci`, autonomie en hausse
- [ ] SMOKY Helper → XG Mobile, redémarrage : `nvidia-smi` voit la RTX 3080
- [ ] `smokyctl retirer`, redémarrage, débranchement sans plantage
- [ ] Veille / réveil sur batterie
