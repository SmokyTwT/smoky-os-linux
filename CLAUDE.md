# SMOKY OS — reprise du développement (Claude Code)

Tu reprends le développement de **SMOKY OS**, un système Linux sur mesure pour l'**ASUS ROG Flow Z13 GZ301ZE**
(i9-12900H, RTX 3050 Ti interne, écran tactile 1920×1200 à 125 %, stylet) et son **XG Mobile RTX 3080**.
L'utilisateur s'appelle **Smoky**, il est étudiant, francophone. **Réponds toujours en français.**

## Brief de Smoky (19 déc. 2026) — fait foi pour les priorités

Ce brief a été écrit par Smoky. **Ses priorités (§ 6) passent avant la liste « À faire » en bas de ce fichier.**
Les deux points suivants sont des pistes à vérifier par la mesure, pas des faits établis :
- `mode: SECTEUR` avec `battery.status: Discharging` et `watts: 0.1` peut être normal : la limite de charge est à 60 %
  et la batterie était à 59 % (le chargeur ne recharge pas, la batterie « se décharge » de 0,1 W). À confirmer avant
  de corriger.
- `gpu_fan` est le libellé ASUS du second ventilateur ; sur le Z13 il peut refroidir le même dissipateur que le
  processeur, même RTX 3050 Ti coupée. À confirmer avant de corriger.

<!-- début du brief de Smoky, recopié tel quel -->
Tu es mon ingénieur principal et directeur technique sur **SMOKY OS** (`ghcr.io/smokytwt/smoky-os-linux:latest`, base Fedora 44 ostree, noyau `7.2.15-200.fc44.x86_64`, KDE Plasma Wayland).

Tu es une équipe complète : architecte systèmes Linux, ingénieur noyau/matériel ASUS, spécialiste GPU NVIDIA/XG Mobile, designer UX/UI et développeur d’applications natives légères.

### 1. OBJECTIF & MATÉRIEL CIBLE
Construire un système d’exploitation **100 % Linux dédié (AUCUN double boot Windows — Windows est entièrement retiré)**, fluide, économe sur batterie et surpuissant sur secteur/eGPU, conçu exclusivement pour :
- **Machine :** ASUS ROG Flow Z13 (2022, Intel Core i9-12900H, RTX 3050 Ti embarquée, écran tactile 16:10 60/120 Hz, stylet, clavier détachable, batterie).
- **Extension graphique :** ASUS XG Mobile RTX 3080 (détection, bascule **SMOKY BEAST**, et déconnexion sécurisée).
- **Stockage externe :** NAS UGREEN (synchro via `smoky-nas-sync.timer`).

### 2. IDENTITÉ VISUELLE & ERGONOMIE (« CHROME LIQUIDE SOMBRE »)
L’interface doit avoir le niveau de finition d’Apple/macOS avec une signature originale métallique et futuriste :
- **Palette & matières :** Noir profond (`#070709`), anthracite fumé (`#111216`), verre dépoli sombre translucide (`backdrop-blur`), bordures spéculaires fines (`1px solid rgba(255,255,255,0.12)`), reflets chrome liquide argenté, thème `Smoky`, curseur `Smoky-cursors`, icônes minimalistes monochromes/argentées, fond **SmokyLiquide** (déclinaison calme pour SILENT, plus contrastée pour BEAST).
- **Bureau :** Barre supérieure minimaliste (logo SMOKY, menus, pilule centrale de statut `SILENT / SECTEUR / BEAST`, autonomie/CPU/réseau/heure, centre de contrôle), dock flottant en verre dépoli, **SMOKY DASHBOARD** (télémétrie temps réel).
- **Ergonomie hybride :** Mode portable (clavier/souris) et mode tablette (cibles tactiles ≥ 44×44 px, rotation écran, priorité au stylet).
- **Zéro troncature UI :** Aucun texte coupé, débordant ou mal aligné dans les fenêtres (`SMOKY Helper`, `SMOKY Budget`, etc.).

### 3. DEUX MODES DE FONCTIONNEMENT
- **SMOKY SILENT (sur batterie, XG Mobile débranché) :** Autonomie maximale sans sacrifier la fluidité. RTX 3050 Ti coupée (`dgpu_disable: 1`, `eco`), 60 Hz auto sur batterie, limitation processus de fond, télémétrie précise (%, W, temps restant, °C, GHz).
- **SMOKY BEAST (XG Mobile RTX 3080 connecté) :** Activation contrôlée du RTX 3080, 120 Hz, profils CPU/GPU/ventilateurs hautes performances, gestion écrans externes, animation de transition fluide et procédure de déconnexion sécurisée.

### 4. APPLICATIONS NATIVES (MÊME DESIGN SYSTEM, FAIBLE EMPREINTE)
1. **SMOKY BUDGET** : Revenus/dépenses, catégories, multi-comptes, épargne, objectifs, budgets mensuels, graphiques épurés, export.
2. **SMOKY PLANNER** : Emploi du temps semaine tactile (CM, TD, TP, examens, salles, enseignants), rappels avant cours, devoirs/échéances, import universitaire.
3. **SMOKY NOTES** : Écriture manuscrite basse latence au stylet (pression, pages infinies ou A4, cahiers/dossiers, stylos/surligneurs/gomme/lasso, formules math, import/annotation/export PDF, sauvegarde auto).
4. **SMOKY CAMPUS** : Connexion sécurisée Moodle (API quand disponible, jamais de mot de passe en clair), cours, devoirs, échéances, notes, PDF hors ligne.
5. **SMOKY Helper & SMOKY Fichiers** : Contrôle matériel/profils/limites de charge et explorateur cohérent.

### 5. ÉTAT ACTUEL (SMOKY OS 0.87 — À CONSERVER)
Ne casse jamais ce qui est déjà validé (11/12 essais OK : BEAST/XG Mobile, retour Éco, veille/réveil, stylet dans SMOKY Notes, rotation tablette, 60/120 Hz, curseur/icônes, import Planner, synchro NAS, jeu Steam/Epic sur RTX 3080, essai chaleur, ainsi que les 8 vérifications noyau EAC v2 pour Fortnite).

### 6. PRIORITÉS IMMÉDIATES (PROCÈDE DANS CET ORDRE)
1. **Thermique, ventilateurs & `smokyd` :** Investiguer les pics à 96 °C / bridages CPU et `gpu_fan` à 5700 tr/min avec RTX 3050 Ti désactivée. Corriger l’incohérence de télémétrie (`mode: SECTEUR` avec `battery.status: Discharging` et `watts: 0.1`). Calibrer les courbes `asus-armoury` / `pwm1` / `pwm2`.
2. **Propreté Plasma/KWin & UI :** Corriger `KWin injoignable` au démarrage de `smoky-notify`, nettoyer l’empilement des scripts `smoky-z*.js`, investiguer les `signal 6` (`gmenudbusmenuproxy`, `kaccess`, `xembedsniproxy`, `xwaylandvideobridge`, `WebKitWebProcess`), corriger les textes tronqués dans `SMOKY Helper` / `SMOKY Budget`, et finaliser la config `smoky-nas-sync`.
3. **Fortnite (EAC v2) :** Les 8 checks noyau sont OK ; diagnostiquer uniquement la cause exacte côté AppImage Epic / Wine / Proton / anti-cheat via logs réels.
4. **Hygiène ostree :** Réduire le bruit des unités connues (`bootloader-update.service`, `systemd-remount-fs.service`) sans casser les snapshots/rollback ostree.

### 7. TES RÈGLES D’INGÉNIERIE
- **Approche chirurgicale :** Un seul problème à la fois. Ne réécris pas tout le dépôt ni les composants déjà fonctionnels.
- **Preuve avant affirmation :** Ne prétends jamais qu’un correctif matériel ou logiciel fonctionne tant qu’il n’a pas été vérifié par une commande ou un test réel sur le Flow Z13.
- **Pour chaque changement :** Explique la cause racine, liste les fichiers modifiés, donne le code complet et propre, la commande exacte de test, le critère de succès et la procédure de rollback ostree.
- **Sécurité & fiabilité :** Jamais de mots de passe en clair, jamais de perte de fiabilité ou d’autonomie pour un simple effet visuel.

Commence immédiatement par inspecter le dépôt pour la **priorité 1 (thermique, ventilateurs et télémétrie `on_ac`/`battery` dans `smokyd`)** et propose-moi le premier correctif ciblé.
<!-- fin du brief de Smoky -->

## Façon de travailler avec Smoky (obligatoire)

- **Une étape à la fois**, et **explique chaque commande** (ce qu'elle fait, si elle modifie quelque chose).
- Smoky teste sur le vrai Z13 et t'envoie des **rapports de diagnostic** (`/usr/libexec/smoky/diag`, ou
  Helper → Système → Créer un rapport) et des captures. Lis-les en entier avant de conclure.
- Tu ne peux pas toucher au Z13 : tout passe par le dépôt, la CI qui construit l'image, puis
  `sudo bootc upgrade` + redémarrage chez Smoky.
- **Mets à jour le plan** (doc « Où en est SMOKY OS », tableau des rapports) à chaque version.

## Contraintes absolues (verbatim, toujours en vigueur)

- « Ne jamais stocker les mots de passe en clair. »
- « Ne jamais modifier ou supprimer les partitions Windows sans autorisation explicite. » (Il n'y a plus de Windows.)
- « Aucune modification risquée du système ne doit être effectuée sans mécanisme de récupération. »
- « Ne prétends jamais qu'une fonctionnalité fonctionne si elle n'a pas été testée sur le matériel réel. »

## Règles d'ingénierie

- **Mesurer avant d'optimiser** (le diag a des sections thermique, ventilateurs, barre du haut… ; enrichis-le
  plutôt que de deviner). Quand tu ne sais pas, demande une mesure à Smoky.
- Méthode : **diagnostic → plan minimal et réversible → implémentation → vérification** (tests + captures).
- **Zéro régression de construction**, code complet avec tests, pas de TODO.
- Secure Boot actif, retour arrière GRUB/ostree toujours possible : ne casse jamais ça.
- Contraste du texte **≥ 4,5:1**, cibles tactiles **≥ 44 px** (des tests le vérifient).
- Ne jamais dire « ça marche » : dire « construit, tests verts, **pas encore vu sur le Z13** » tant que Smoky
  ne l'a pas confirmé.

- **Demande de Smoky (24 déc.) : « à chaque fois tu refais en Rust ».** Tout nouveau composant s'écrit en Rust (interface : Slint, comme
  `musique/`), et l'existant y passe morceau par morceau, jamais au prix d'une fonction perdue. Restent officiels, car non remplaçables :
  le client Steam (DRM, Proton, jeu en ligne) et le lanceur Epic (Easy Anti-Cheat de Fortnite) ; SMOKY les pilote.

## Le dépôt

- GitHub `SmokyTwT/smoky-os-linux`, image `ghcr.io/smokytwt/smoky-os-linux:latest`.
- Image **Fedora atomic bootc** (base ublue kinoite-nvidia, Fedora 44), KDE Plasma 6 (version récente).
- `build/build.sh` (construction), `Containerfile`, `system/` (fichiers copiés dans l'image),
  `smokyd/` (démon Rust : modes, GPU, PL1, ventilateurs, charge ; `smokyctl` en ligne de commande),
  `tools/` (générateurs : `gen-chrome-liquide.py` fonds, `gen-logo.py` logo, `gen-plymouth.py`, `gen-theme.py`…),
  `tests/` (un dossier par sujet, `python3 -m unittest discover -s tests/<sujet>` ; `cd smokyd && cargo test`),
  `tests/verifier-image.sh` (contrôles lancés dans l'image construite).
- **CI** : job `tests` puis `build` (podman build → `verifier-image.sh` → publication → cosign).
  Un nouveau push **annule** la construction en cours : attends la fin avant de pousser autre chose.
  Logs : `gh run list`, `gh run view <id>`, `gh api repos/SmokyTwT/smoky-os-linux/actions/jobs/<job>/logs`.
  ghcr.io peut expirer : `gh run rerun --failed`.

### À chaque version (convention)

1. `sed -i 's/SMOKY OS 0.X (Fedora/SMOKY OS 0.Y (Fedora/' build/build.sh`
2. README : une ligne `> Version 0.Y : …` avant la précédente.
3. `system/usr/share/smoky/nouveautes.json` : nouvelle entrée en tête, chaque point **< 200 caractères** (testé).
4. Ajouter un contrôle dans `tests/verifier-image.sh` pour ce qui est nouveau.
5. Lancer **toutes** les suites concernées avant de pousser ; vérifier la CI jusqu'à « RÉSULTAT : image valide ».

## Les modes et les applis

- Modes **SILENT** (batterie), **SECTEUR** (branché, PL1 35 W), **BEAST** (XG Mobile ou forcé, braise).
- Applis SMOKY : Helper (réglages, équivalent G-Helper), Notes (Qt Widgets, stylet), Planner, Campus (Moodle,
  jeton dans le trousseau), Budget, Fichiers, Visionneuse, NAS (UGREEN), Moniteur. Smoky les **utilise toutes**.
- Widgets Plasma `org.smoky.*` : logo, mode (pastille), centre (contrôle), energie, aujourdhui.
- Applis tierces : Epic (AppImage officielle, `smoky-epic`), Steam, Prism (torrents), OmniRCM, Claude Code,
  **Ounce2NX** (v1.09, `smoky-ounce2nx`), **Horizon** (v1.03, Minecraft en Rust : `smoky-horizon`, archive officielle épinglée par SHA-256 après vérification
  de la signature Ed25519 de son `SHA256SUMS` ; pour changer de version : nouveau tag + SHA-256 vérifié de la même façon).

## Charte graphique « Chrome liquide sombre » (v0.88)

Source de vérité : `system/usr/lib/smoky-ui/qml/Smoky/Theme.qml` (Notes la relit aussi).
- Couleurs : fond `#070709`, barre `#0E0F12`, surface `#111216`, raised `#1A1C22`, encre `#F2F2F4`,
  argent `#D1D5DB`, dim `#A4A8B2`, faint `#8E95A2`, **glacier `#9FB8FF`** (info, SILENT, sélection),
  **braise `#FF6A45`** (alerte, BEAST, destructif), menthe `#6FD3A0` (succès).
- Typo : **Inter** (texte) et **Unbounded** (titres, grands chiffres en Light), chiffres tabulaires ; option
  « classique » = Nunito. Les polices chrome/fumée et Fredoka ont été **retirées** (v0.86).
- Rayons 12/16/22/26, grille 4 px, barre de titre 44 px, navigation 168 px,
  courbe `cubic-bezier(0.22, 1, 0.36, 1)`, 150/250/900 ms.
- Composants QML : `TitleBar`, `SideNav`, `NavItem`, `StatTile`, `Meter`, `Glass`, `Caption`, `Chip`, `Field`,
  `ConfirmButton`, `ChromeText`, `Toast` (messages passagers, jamais de pied de fenêtre). **Jamais de couleur en dur** dans les applis (test `tests/contraste`).
- Fonds : `SmokyLiquide` (SILENT/SECTEUR) et `SmokyLiquideBeast` (BEAST), changés automatiquement par
  `smoky-session` (jamais un fond personnel).
- Maquettes : page de design « SMOKY OS — Chrome liquide sombre » (planches bureau SILENT/BEAST, 4 applis).

## Ce qu'on a appris sur ce matériel / ce Plasma (ne pas réapprendre)

- **Plasma récent** : un widget sans `fullRepresentation` n'affiche plus sa petite vue → tout widget doit avoir les
  deux (test). La **zone de notification est rangée dans la barre** (widget systemtray = conteneur,
  `[Containments][25][Applets][30][General]`), plus de `SystrayContainmentId`. KDE Connect s'appelle `kdeconnectd`.
- Les scripts de mise à jour Plasma ne passent **qu'une fois par compte** : pour réappliquer, nouveau nom de script.
- **Ventilateurs** : avec la courbe d'usine ASUS, 0 tr/min à 90 °C en SECTEUR (mesuré). v0.87 : préréglage « auto » =
  courbes SMOKY par mode (SILENT arrêtés < 55 °C, SECTEUR dès 50 °C, BEAST 20 %→100 % à 86 °C), « usine » = retour
  arrière. Mesuré ensuite : 5 300 / 5 700 tr/min à 84 °C en SECTEUR. Compteur fiable (6 400 tr/min en BEAST).
- **PL1** : la fenêtre de la limite longue fait 56 s → un essai de chaleur doit durer ≥ 3× la fenêtre (`smoky-chaleur`).
- **Priorité 1 mesurée (19 déc., v0.90, chronologie seconde par seconde)** :
  - Télémétrie : `SECTEUR` + `Discharging` = micro-décharge de 0,015–0,047 W à la limite de 60 %, `AC0=1` en continu ;
    smokyd décide sur le chargeur → **normal, rien à corriger**.
  - **Ventilateur 2 (`gpu_fan`) : l'EC l'ignore quand la RTX 3050 Ti est coupée (Éco)** : 0 tr/min à 96 °C, et encore
    0 avec sa courbe forcée à 100 %. En SILENT/SECTEUR, seul `cpu_fan` refroidit (6 600 tr/min max, atteint en 12–31 s).
  - Régime établi SECTEUR : 35 W, 85–89 °C, 2,07 GHz, **0 bridage**, peu de bruit (Smoky).
  - Pics 94–96 °C et bridages : seulement pendant la pointe PL2 (≈ 53 s, 64→50 W). PL2 à 50 W (essai temporaire) :
    1er bridage à 27 s au lieu de 0 s, mais toujours 96 °C et pointe plus longue (67 s) → **pas de gain net, PL2
    d'usine (115 W) gardé**. Le boost qui se bride à 96 °C est le fonctionnement normal d'Intel avec un seul ventilateur.
- **RTX 3050 Ti (mesuré le 20 déc., `gpu-1.txt`/`gpu-2.txt`)** : limite 35 W (usine), **maximum de la carte 40 W**,
  « SW Power Cap » actif à 34 W / 77 °C. Dynamic Boost d'ASUS inopérant sous Linux : `asus_armoury: No matching power
  limits found for this system` (nv_dynamic_boost, nv_temp_target, ppt_* → ENODEV), NVRM « failed to get target temp
  from SBIOS », nvidia-powerd « Dynamic Boost DC controller » désactivé (12 s de CPU / 15 min). v1.04 : `nvidia-smi -pl`
  au maximum en BEAST (`smokyd/src/gpu.rs`). Le Z13 **a un MUX** (`gpu_mux_mode`) ; `gpu_mux_mode` se relit à sa
  valeur ACTIVE, pas en attente. Liaison PCIe 16 GT/s x8. Proton choisit déjà la carte dédiée en Standard.
- **Epic** : fenêtre noire réglée avec `WEBKIT_DISABLE_DMABUF_RENDERER=1` (dans `smoky-epic`). Les 8 vérifications
  d'Easy Anti-Cheat passent.
- **Disque** : Bazzite retiré le 18 déc. ; sa place (p4, 803 Go) a été ajoutée au btrfs de SMOKY
  (`btrfs device add`) → `/var` = 951 Go sur **deux partitions** (p6 + p4). Le démarrage à deux partitions a été
  **vérifié sur le Z13** (v0.87). Leçon : sur un disque en service, `partx -u` n'ajoute pas une nouvelle partition,
  il faut `partx -d --nr N` puis `partx -a --nr N` (corrigé dans `retirer-bazzite`).
- **Signal 6 (mesuré le 19 déc., v0.91, `coredumpctl` sur 7 jours)** : `xembedsniproxy`, `gmenudbusmenuproxy`, `kaccess`,
  `xwaylandvideobridge` = **une seule rafale le 14 déc. à 14:05:51–52** (clients X11 `libqxcb` qui s'arrêtent quand
  Xwayland disparaît, relancés plusieurs fois par systemd), rien depuis ; `WebKitWebProcess` (Epic) = le 16 déc. seulement,
  avant `WEBKIT_DISABLE_DMABUF_RENDERER`. **Rien à corriger** ; le diag (« Plantages suivis ») montre s'ils reviennent.
- **Hygiène ostree (v1.00)** : `systemd-remount-fs` échoue car fstab contient `/ btrfs … ro` et la racine est composefs
  (« overlay: No changes allowed in reconfigure ») ; `bootloader-update` = bootupd refuse le shim (db du micrologiciel :
  « Microsoft Corporation UEFI CA 2011 » + « Third Party Marketplace Root », **pas de CA 2023**). Les deux sont sautés par
  `ExecCondition=/usr/libexec/smoky/unites-connues …` seulement si toutes les preuves sont là. Ajouter le certificat 2023
  au micrologiciel = décision de Smoky (mise à jour BIOS/fwupd), jamais faite sans son accord. Le shim de l'image est
  **double signé 2011+2023** et bootupd le refuse quand même (mesuré) : la condition suit cette règle (signature 2023,
  seule ou non). Dans l'image, `bootloader-update.service.d/` contient aussi un drop-in de la base Fedora.
- smokyd : v0.91 **7 réveils/s** → v0.97 **≈ 1,5 réveil/s** (Condvar de la v0.96, mesuré sur le Z13 le 20 déc. :
  `voluntary_ctxt_switches` sur 10 s).
- **kdedefaults** : appliquer un thème global recopie ses `defaults` dans `~/.config/kdedefaults/` (ksplashrc, kwinrc…),
  qui passent **avant** `/etc/xdg`. Ex. : `/etc/xdg/ksplashrc Engine=none` était ignoré (kdedefaults : `KSplashQML`,
  `org.smoky.desktop`). Corriger `defaults` ne répare pas les comptes existants : il faut une réparation ciblée
  (`appliquer-theme`). Sélecteurs Alt+Tab de Plasma 6.8 : `/usr/share/kwin/tabbox/` (`thumbnail_grid` par défaut).
- `/usr/local` du Z13 : recouvert par l'extension **systemd-sysext `easyanticheat_eos`** (installateur officiel d'Epic,
  `sudo easyanticheat_eos_setup install standalone` le 15 déc., service socket-activé) : elle apporte `/usr/local/bin`
  et cache le lien `../var/usrlocal` de l'image → avertissements `systemd-tmpfiles` « Read-only file system », sans
  effet. **Ne jamais la retirer** (Fortnite) ; le diag l'explique (v1.01).
- Erreurs **connues et sans effet** : `systemd-remount-fs` (composefs en lecture seule), `bootloader-update`
  (certificat Microsoft UEFI CA 2023 absent du micrologiciel), `systemd-tmpfiles /home /srv /root`, erreurs ACPI
  du BIOS ASUS.

## État au 20 déc. 2026

- Dernière version publiée : voir `git log origin/main`. v0.97 démarrée sur le Z13 le 20 déc. (smoky-sante ok).
  v0.98 → v1.14 construites (**v1.11 vue sur le Z13 le 21 déc. 16 h 51**) (v1.09 démarrée sur le Z13 le 21 déc. vers 2 h) (v1.07 démarrée sur le Z13 le 20 déc. à 23 h) (v1.05 démarrée sur le Z13 le 20 déc. au soir) (signées cosign), **pas encore vues sur le Z13**. Smoky doit `sudo bootc upgrade` + redémarrer.
- v0.92 barre (un seul script), v0.93 textes tronqués Helper/Budget, v0.94 diag signal 6 + journaux Epic,
  v0.95 sécurité (SHA-256 OmniRCM/Prism, socket smokyd borné, jeton Campus à l'hôte exact), v0.96 autonomie
  (smokyd sur Condvar, `reveils`), v0.97 ergonomie des 9 applis (détecteur `smoky_ui.capture` + un test par appli),
  v0.98 Notes en demi-écran (barre 1 à 3 lignes, volet repliable sous 1 000 px), v0.99 noms de cahiers élidés,
  v1.00 unités connues (remount-fs, bootupd) + dictionnaire `hunspell-fr` du clavier tactile, v1.01 écran de
  chargement SMOKY + Alt+Tab, v1.02 composant `Toast` (Budget, Fichiers : plus de pied de 30 px),
  v1.03 Horizon (`smoky-horizon`) + `Toast` dans Planner/Campus/Visionneuse + `grub-sync` sans tube.
- v1.04 (reprise demandée le 20 déc.) : ménage d'après `inventaire-1.txt` (groupes `MENAGE` de `build/apps.py`,
  retirés seulement si `rpm -e --test` passe), minuteurs Fedora sous condition (countme, dnf-makecache,
  rpm-ostreed-automatic → smoky-maj-auto seul), RTX 3050 Ti à 40 W en BEAST, annulation du MUX Ultimate en attente.
  Résultat du ménage (CI) : VM, fonds KDE, émulation ARM retirés ; **gardés exprès** ModemManager (requis par
  NetworkManager-bluetooth) et docs KIO (requises par kio-core). v1.05 : MariaDB d'Akonadi retirée (il manquait
  `mariadb-cracklib-password-check` au groupe). À mesurer après mise à jour : la limite 40 W survit-elle au D3 de la
  carte (`nvidia-smi --query-gpu=enforced.power.limit`), et nvidia-powerd (12 s de CPU / 15 min, inutile ici).
  **Vu sur le Z13 (v1.05, `rtx-104.txt`)** : « limite de puissance 40 W en BEAST » dans le journal, `enforced` 39,24 W.
  Ménage confirmé. Mais le GPU était en **Ultimate** : un Ultimate demandé à 17:57 sous v1.03 (bug corrigé en v1.04)
  s'est appliqué à ce redémarrage ; Standard est en attente du suivant.
- v1.06 : `stats` (barre 10 s, panneau ≈ 3 s, en BEAST) lançait `nvidia-smi` et gardait la 3050 Ti en D0 au repos
  (P8, 4,4 W, mesuré en v1.03, BEAST forcé + Standard). Il lit `power/runtime_status` et n'interroge que les cartes
  éveillées (`-i`). **À mesurer** en Standard : la carte s'endort-elle (`runtime_status` = suspended) ? Sinon, suspect
  suivant : nvidia-powerd (lancé alors que « disabled », ≈ 10 réveils/s, `Before=` de smoky-boot ne le lance pas).
- v1.07 : nvidia-powerd sous condition (`/etc/smoky/nvidia-powerd`). Mesuré (`rtx-veille.txt`, v1.05, Ultimate) :
  lancé par **`/usr/lib/udev/rules.d/60-nvidia-powerd.rules`** (SYSTEMD_WANTS dès qu'une carte NVIDIA apparaît),
  68 ticks CPU + 604 réveils / min. En **Ultimate**, la RTX reste en D0 (elle affiche l'écran) : mesurer la veille
  seulement en Standard. Smoky n'avait pas encore redémarré vers Standard (21 h 00).
- **Vu sur le Z13 (v1.07, Standard, BEAST, `rtx-107.txt`)** : la RTX s'endort en **D3cold** ≈ 10 s après le
  démarrage (49 s sur 60 endormie, mémoire vidéo « Off »), nvidia-powerd ne tourne plus, la barre reçoit
  « RTX en veille ». Mais **après un réveil la limite était revenue à 35 W** → v1.08 : smokyd suit
  `runtime_status`, rend 40 W à chaque réveil, ne lance jamais nvidia-smi pendant la veille (test `tests/rtx.rs`).
  Firefox (« RDD Process ») ouvre /dev/nvidia* via EGL (glvnd charge libEGL_nvidia) mais décode sur Intel (iHD)
  et **n'empêche pas la veille** (mesuré, `firefox-rdd.txt`) : rien à corriger.
- v1.09 : **Ounce2NX** (demandé par Smoky, github.com/traumzip/Ounce2NX, MIT) : `smoky-ounce2nx` télécharge
  l'AppImage officielle épinglée (v0.1.6.3, SHA-256 = celui du `SHA256SUMS` publié, non signé) dans
  `~/.local/share/smoky/ounce2nx` ; l'appli range ses outils dans `~/.local/share/ounce2nx`. Pour changer de
  version : nouveau tag + SHA-256 recoupé avec son SHA256SUMS. `kdialog` ajouté (boîtes de fichiers).
- **Vu sur le Z13 (v1.09, `rtx-109.txt`, `rtx-reveil.txt`, essai root de Smoky le 21 déc.)** : en mode GPU
  **Standard**, `nvidia-smi -pl 40` répond « Changing power management limit is not supported … Treating as warning »
  **avec le code 0**, `power.limit` = [N/A], `enforced` reste 35 W (« Requested Power Limit » 35 W). smokyd
  journalisait « 40 W » à tort. **Les 40 W ne marchent qu'en Ultimate** (39,24 W relus, v1.05). v1.11 : smokyd relit
  la limite, note le refus (`/run/smoky/rtx_refusee`, diag) et ne réessaie plus avant le redémarrage.
  La carte s'endort ≈ 15 s après la dernière question nvidia-smi ; la barre et le panneau Énergie l'interrogeaient
  toutes les 10 s → v1.10 : 30 s quand la dernière lecture la montre au repos (utilisation < 1 %), 2,5 s en jeu.
- **Vu sur le Z13 (v1.11, `rtx-111.txt`, BEAST forcé sur batterie, Standard)** : smokyd a noté le refus une fois
  (« relue : 16.00 W » : sur batterie le pilote abaisse encore la limite), `rtx_relevee` absent ; la RTX est restée
  **endormie 120 s sur 120** avec la barre et les widgets (actif +0 ms) ; personne ne tient /dev/nvidia*.
- v1.12 : **un BEAST choisi ne suit plus sur batterie** (vu le 21 déc. : BEAST choisi resté actif à 24 %, 28 W,
  ≈ 31 min, PL1 60 W). `relacher_beast` (lib.rs) : au débranchement ou au démarrage de smokyd sur batterie, sans XG
  actif, profil remis à auto + avis `beast_released` (notification de `smoky-session`, infobulle de
  la pastille). Choisi de nouveau sur batterie : respecté jusqu'au prochain débranchement. Commande : `smokyctl
  profil <auto|silent|secteur|beast>` (pas « mode »). Pas encore vu sur le Z13.
- v1.13 (publiée sur main, pas encore vue sur le Z13) : chaque veille est mesurée (`system-sleep/smoky-veille`, lecture seule, diag « Veille ») et
  Budget a une page Épargne. **Mesuré sur le Z13 (21-22 déc., `veille-nuit.txt`)** : veille en SILENT = 100 % de veille
  matérielle (S0ix), les deux en BEAST ≈ 7 % (batterie 24 % → 10 %). Cause inconnue : lire `journalctl -t smoky-veille`
  avant de toucher à un réglage.
- v1.14 (pas encore vue sur le Z13) : Budget comptes et virements, Notes formules / dossiers / lasso, Planner cours simultanés,
  Campus échéances et « Tout télécharger », Fichiers éjection / recherche en fond / annuler, Moniteur sobre, Visionneuse à
  décodage borné, centre de contrôle et widgets au doigt, lanceurs tiers en HTTPS strict (plus de `curl | bash`).
- v1.15 (pas encore vue sur le Z13) : Notes pages infinies, Budget Graphiques, rétroéclairage du clavier, connexion au doigt,
  accessibilité smoky-ui, NAS et panneau Énergie plus sobres. **LED mesurée (`clavier.txt`, 22 déc.)** :
  `asus::kbd_backlight` 0-3 vient de `asus-nb-wmi`, donc présente même clavier détaché : ne pas s'en servir pour savoir s'il
  est branché. L'effet réel sur la lumière reste à voir. Verr. maj jamais signalé par SDDM sous Wayland (limite de SDDM 0.21).
- v1.16 (contient v1.14 et v1.15, jamais publiées seules ; pas encore vue sur le Z13) : smokyd relit `pwmN_enable` et remet
  la courbe si le noyau la coupe (asus-wmi le fait à chaque changement de profil). **À mesurer** : après une veille en
  SECTEUR, `fan1_input` et `pwm1_enable` (courbe perdue par l'EC ?) ; PL1 en SILENT après SECTEUR → débranché.
  Texte externe : tout `Text` QML porte `textFormat: Text.PlainText` (test `tests/securite`). Dans les tests PySide, pas de
  `obj.metaObject()` en boucle (échecs aléatoires) ; `SMOKY_MULTI_INSTANCE=1` pour lancer une appli.
- v1.17 (pas encore vue sur le Z13) : recherche KRunner `org.smoky.recherche` (`/usr/lib/smoky-recherche`, PyGObject, s'arrête
  après 60 s ; PySide6.QtDBus plante sur `a(sssida{sv})`), option commune `--ouvrir` des applis (`smoky_ui/ouvrir.py`, lecture seule), `smoky-sauvegarde` (`/usr/lib/smoky-sauvegarde`, jamais de secret, minuteur utilisateur
  désactivé par défaut), Notes vue des pages, Fichiers « Ouvrir avec » (liste d'arguments, jamais de shell). La tuile Écran
  du centre ne touche plus `~/.config/smoky/hz-auto` (choix provisoire dans `$XDG_RUNTIME_DIR/smoky-notify/hz`) ; si ce
  fichier dit « non » sur le Z13, l'ancienne tuile a pu le couper : remettre « Auto » dans Helper → Écran.
- **Décision de Smoky (23 déc.) : « le système d'abord, l'esthétique ensuite »** : complet, léger, sûr, automatique (cours / jeu)
  sans redémarrer. La refonte visuelle « Coulée » est en pause (branches locales `refonte-esthetique` et travaux « EN COURS »).
- v1.18 (publiée le 23 déc., pas encore vue sur le Z13) : jeu reconnu par smokyd (`jeu.rs` : groupes du noyau des lanceurs, jamais tout /proc ; `mode`
  reste SECTEUR, clé `game` de state.json, `GAME`/`GAME_BOOST`), session en jeu / en cours (`smoky_auto.py`), pare-feu `Smoky` /
  `Smoky-public`. **À vérifier** : `smokyctl` pendant un jeu ; noms réels des processus Epic et Horizon (hypothèses).
- **Carte graphique à chaud** (`docs/gpu-sans-redemarrer.md`) : Éco → Standard seulement, sur commande explicite. Standard → Éco et
  XG Mobile à chaud **refusés** (gels et redémarrages constatés ailleurs, méthode `setpci` interdite par Secure Boot). Rester en
  Standard : la carte dort en D3cold.
- **Bases figées** : `ublue-os/kinoite-nvidia` (7 nov. 2026) et `kinoite-main:44` (4 déc.) ne sont plus mises à jour. **BlueBuild signe
  avec une autre clé : le Z13 ne démarrerait pas.** `build/signatures.py` refuse l'image si la clé « ublue kernel » manque. Depuis la
  v1.19 : base « maison » (`build/base/`, `dnf5 upgrade` sans noyau, pilote ni GRUB, renouvelée par `RENOUVELEE`) et image
  redécoupée en 201 couches (`build/decouper.sh`) : ce que `build/apps.py` retire disparaît du disque et du téléchargement.
- v1.19 (validée le 23 déc., pas encore vue sur le Z13), deux pièges trouvés avant publication :
  - **`dnf upgrade` efface les adaptations d'ostree** (`file_contexts.subs_dist` : /var/home) : `maj-paquets.sh` les garde
    (`GARDES`), compare les étiquettes et s'arrête sur toute adaptation perdue inconnue.
  - **ostree met les dates à zéro : un `.pyc` daté est refusé** et Python recompile tout à chaque lancement. `build.sh` les passe en
    « sans contrôle de date » (6 238 convertis). Tout paquet Python ajouté doit l'être AVANT ce passage.
- v1.20 (pas encore vue sur le Z13) : **`latest` n'est posée que par `build/publier.sh`**, sur l'empreinte signée et vérifiée (Sigstore en
  panne : `gh run rerun --failed`, rien n'est publié). `maj` : minuteur de 30 min, une vérification aboutie vaut 6 h, pause sur
  batterie / réseau limité (NetworkManager `Metered`) / jeu. `smoky-appli` et `smoky-eduroam` ; PDF annotés (`pdf_vecteur.py` :
  au moindre doute `NonPris`, fond en image ; `pdf.json` à part). `cosign` n'est plus dans l'image (`skopeo` signe et vérifie).
  **À vérifier** : `Metered` sur le partage du téléphone (`u 1` ou `u 3`), eduroam réel, fenêtre Notes qui passe devant.
- Tests lancés dans l'image : les vraies commandes sont dans /usr/bin ; ne jamais supposer qu'une commande est absente.
  Pour simuler une absence : un `PATH` qui ne contient que les programmes du test. Et une machine de CI peut se figer plus d'une
  seconde : un test ne compte pas sur la vitesse de frappe ni sur la durée d'un message.
- **Double signature (mesuré en CI, v1.18)** : les modules NVIDIA d'Universal Blue portent deux signataires dans un même PKCS#7 ;
  le noyau en accepte un seul valide, `openssl cms -verify` les veut tous. `build/signatures.py` cherche « ublue kernel » parmi eux
  et vérifie SA signature. Un refus affiche tous les signataires : chercher la clé, ne jamais assouplir le contrôle.
- **Pare-feu (v1.18)** : zones `Smoky` (maison : mDNS, KDE Connect) et `Smoky-public` (réseaux ouverts ou de la fac), choisies par
  `dispatcher.d/50-smoky-parefeu`. `smoky-appli` installe LibreOffice/Haruna/Okular (Flatpak) à la première ouverture.
- **`tools/tests.sh [suites]`** : toutes les suites du dépôt, trois à la fois, comme la CI (≈ 10 min). La CI les lance **sans être
  root**, l'image **en root** : un test doit passer dans les deux cas. smokyd écrit `state.json` puis `state.env` : un test qui lit
  le second doit l'attendre.
- **Vu sur le Z13 (v1.18, diag du 23 déc. 16 h 50, BEAST forcé, Ultimate, écran externe, Path of Exile 2)** : le mode jeu marche
  (notifications coupées, NAS en pause, mise à jour repoussée à la fin de la partie : unité « 1 h 30 », normal). Connexion au doigt,
  lumière du clavier et zoom à deux doigts : OK. « Fn+F5 » en PROBLÈME, mais `fans` = **usine** (choisi dans Helper) : smokyd ne
  touche alors à rien ; à refaire sur Auto. **40 W refusés aussi en Ultimate** (relue 35 W), contrairement à la v1.05. Mémoire vidéo
  pleine à 16 h 43 (rafale `nv_drm_dumb_create`, curseur de KWin). Limite MMIO du micrologiciel : 35 W sur 56 s, sous les 60 W de
  BEAST. Mémoire vive : 3,4 Go relus du zram, 12 s d'attente en 2 h. Les 3 veilles du 22 déc. n'ont **aucune ligne smoky-veille**.
- **`tests/lancer.py`** (v1.20) remplace `python3 -m unittest` dans la CI et l'image : le ramasse-miettes ne passe qu'entre deux tests.
  Sinon il détruit des fenêtres Qt depuis un fil de travail : plantage ou blocage au hasard (« Timers cannot be stopped from
  another thread », prouvé). Une suite qui plante parfois : la lancer par lui.
- **Qt de Fedora** : sans terminal il écrit au journal ; `QT_FORCE_STDERR_LOGGING=1` (posé par verifier-image.sh depuis la v1.19)
  pour qu'un test voie les erreurs QML dans l'image.
- v1.21 (contient v1.19 et v1.20, jamais publiées seules ; pas encore vue sur le Z13) : Visionneuse « Présenter » (F5, écran
  externe), silence si les notifications iraient sur l'écran externe, Notes enregistré au plus toutes les 4 s et export dans un
  autre processus, Campus hors ligne (`telechargements.json` : places et versions), restauration complète avec rappels et
  relecture hebdomadaire, diag des veilles non mesurées et `reveils` par script Python. **À mesurer** : 554 réveils/s de python3
  (rapport du 23 déc., cause non prouvée) avec `/usr/libexec/smoky/reveils 10`, Moniteur ouvert puis fermé.
- v1.22 (pas encore vue sur le Z13) :
  - **Régulateur thermique** (`smokyd/src/regul.rs`) : en SECTEUR et BEAST, la PL2 descend juste assez au-dessus de `temp_max`
    (90 °C dans `smokyd.conf`, 0 = coupé), jamais sous 28 W, la PL1 la suit, puis l'usine est rendue ; jamais en SILENT. La limite MMIO du
    micrologiciel (35 W / 56 s) n'est pas touchée. **À mesurer** : `smoky-chaleur` en SECTEUR puis BEAST, `journalctl -u smokyd`,
    clé `thermal_limit_w` de state.json. Un premier pic au-dessus de 90 °C reste possible (pas de 1 s).
  - **Réglage des jeux** (`smoky-jeu`, Rust ; `~/.config/smoky/jeu.conf`) : jeu / qualite (60) / equilibre (120) / perf. Agit par
    DXVK, VKD3D-Proton et les fichiers Unreal, jamais dans un jeu ouvert. Défaut `jeu` = rien changé. L'option Steam
    `$(command -v smoky-jeu) %command%` reste valable après un retour arrière. **Limite** : un jeu Vulkan natif n'est pas plafonné.
    **À vérifier** : effet réel dans Fortnite (lanceur Epic) et un jeu Steam.
  - **Claude dans les 9 applis** (`smoky_ui/assistant.py`, `Regard.qml`, `PanneauClaude.qml`) : Claude Code en `-p`, compte de
    l'utilisateur, jamais de clé d'API (retirée de l'environnement), aucun outil. La fenêtre (texte et image, en mémoire, sans les
    mots de passe) ne part qu'à l'envoi. Essayé avec le vrai Claude Code dans le conteneur, pas sur le Z13.
- v1.23 : `smokyctl carte` (`smokyd/src/carte.rs`) remplace le script Python `stats` (supprimé) pour la barre et le panneau Énergie :
  2 ms au lieu de 79 ms par relevé (mesuré dans le conteneur, sans carte NVIDIA). Diag : régulateur thermique et réglage des jeux.
  Portage en Rust, `smoky_notify` et les rappels de Planner : portés en v1.27.
- v1.24 : contient la v1.23 (**jamais publiée seule** : la construction de main a échoué). **Découpage** : rpm-ostree 2026.3 ne
  sait pas reprendre le plan d'une image qui contient des paquets en 64 et 32 bits ; `decouper.sh` refait donc un plan à chaque fois.
  À réexaminer quand rpm-ostree contiendra le correctif d'ostree-ext (`name_to_components`). Leçon : une construction de branche
  ne prouve pas celle de main si `latest` a changé entre-temps.
- v1.25 (pas encore vue sur le Z13) : `/etc/xdg/powerdevilrc` (critique 5 % → éteindre, l'hibernation étant bloquée), `documents.py`
  (copie **non chiffrée** de Documents / Images / Bureau, dossier « Mes dossiers », format des archives inchangé), `smoky-scrub`
  (détecte sans réparer : données en un exemplaire), `smokyctl centre` (`centre.rs`, `json.rs`). Le jeton de Campus est lu dans un
  fil : `online` n'attend jamais, `token` attend. **À mesurer** : `thermald` / `intel_lpmd` et limites MMIO (rubrique Énergie du diag).
- v1.26 (**vue sur le Z13 le 24 déc.**) : espace de travail Rust à la racine (`socle/`, `musique/`, `jeux/`, Slint 1.19 en rendu logiciel ;
  `AboutSlint` obligatoire par sa licence ; `cargo test --workspace --locked`, job CI `applis-rust`) ; smokyd reste à part, sans
  dépendance. `smoky-lanceur` : le nom d'appel choisit le lanceur (`/usr/bin/smoky-epic`… sont des liens) ; sans argument il
  affiche versions et empreintes. **À vérifier** : `smoky-jeux --liste` (format d'Epic déduit de projets tiers), Fortnite par le lien
  Epic, `-silent` de Steam, adresses `steam://` de gestion ; Musique : le son sort-il avec ce compte (librespot n° 1649), sinon
  Spotify officiel (`smoky-appli spotify`). Réglage par jeu : `~/.config/smoky/jeu-par-jeu.conf`.
- v1.27 (pas encore vue sur le Z13) :
  - **`session/` (`smoky-session --service`, unité `smoky-notify.service` gardée)** remplace `smoky_notify.py` et les rappels de Planner :
    1 Mo au lieu de 20, 3 réveils par minute au lieu de 6 (conteneur) ; gain surtout en mémoire. Jamais résidents, lancés par lui :
    `smoky-planner-actualiser` et `smoky-campus-echeances` (code 0/1/3/4 lu par `ExecMainStatus`, vérifié avec un vrai systemd
    utilisateur). Sources v1.26 figées dans `tests/session/anciens/` pour l'équivalence.
  - `moniteur/` et `budget/` (Slint). `smoky_budget/model.py` reste pour la sauvegarde et la recherche : toute règle changée d'un
    côté l'est de l'autre (`budget/tests/croise.rs`). Panneau Claude, `--ouvrir`, instance unique : dans `socle/`.
  - Relecture de la v1.26 : 13 défauts corrigés (Musique, Jeux, Steam, « Mes documents »). **À vérifier** : `steam://uninstall`, lien
    Epic, `installations.jsonl` d'Epic (aucune source publique trouvée).
- **Vu sur le Z13 (v1.26, diag du 24 déc. 17 h 33, SECTEUR, Standard, écran externe par un hub USB-C)** : santé ok, aucun service en
  échec, jeux visibles dans SMOKY Jeux (dit par Smoky). Veille : 99 % de S0ix en SECTEUR (deux fois), **8 % en BEAST**. Régulateur
  déclenché 3 fois en 15 min pour 16,7-23 W (un cœur à 4,9 GHz, 94 °C) : limite de 28 W sans effet. RTX éveillée 97 % du temps, cause
  inconnue (écran du hub ?). **SMOKY Helper (Python) ouvert : 618 réveils/s, 7,3 % d'un cœur** (la piste des 554/s du 23 déc.).
  Relevé ASUS : ≈ 5 ms par fichier. plasmashell 256 Mo propres, kwin 243 Mo. Signature d'image pas exigée.
- v1.28 (pas encore vue sur le Z13) :
  - `planner/`, `fichiers/`, `nas/`, `visionneuse/` en Rust. Restent en Python : Notes, Campus (Helper jusqu'à la v1.29), et des modèles sans fenêtre
    (`smoky_budget`, `smoky_planner`, `smoky_fichiers/core.py`, celui-ci seulement référence des tests). **Toute appli portée dont les
    données sont sauvegardées s'ajoute à `PROGRAMMES` de `sources.py`** (oublié pour Budget en v1.27 : restauration possible par-dessus).
  - **Fichiers** : tout ce qui écrit passe par `fichiers/src/appels.rs` (pannes provoquées avant chaque geste dans les tests).
    PDF : hayro, poppler en secours (surligneurs) ; `qt6-qtpdf` reste pour Notes. Slint 1.19 exagère le pincement (×8), winit garde
    un écran débranché : contournés dans `visionneuse/`.
  - **Veille en BEAST** : `smoky-veille-calme.service` → `smokyctl veille avant|apres` ; `veille_calme=0` pour comparer. **À mesurer** :
    20 min de veille en BEAST, `journalctl -t smoky-veille` (≥ 90 %, « balanced/powersave »). Autres mesures : `docs/autonomie-et-jeu.md`.
- v1.29 (pas encore vue sur le Z13) : `helper/` remplace `smoky_helper.py` et `smoky_xg.py` (`smoky-helper --xg`, lancé par
  smoky-session). Restent `essais.py` et `smoky_auto.py`. Ancienne fenêtre figée dans `tests/helper/anciens/v1_27/` (937 appuis comparés).
  **Demande de Smoky (25 déc.) : « allégé Helper, ya trop de trucs dedans »** → accueil court (batterie, mode, carte graphique, ventilateurs,
  charge) sans défiler, quatre pages derrière (`Pont.page`), une phrase courte au plus par réglage. Garder cette règle : un nouveau
  réglage va dans une page, pas à l'accueil. `page=tout` : tout à la suite, pour les tests seulement.
  **618 réveils/s : cause probable, pas prouvée** = souris sur la fenêtre (471/s aussi si le % de batterie bouge ; jauges de
  température sans animation). **À mesurer** : `sudo /usr/libexec/smoky/reveils 10`, Helper ouvert, sans puis avec la souris.
- v1.30 (pas encore vue sur le Z13) : `bureau/` (`smoky-bureau`, session « SMOKY (léger) ») remplace plasmashell seul ; KWin, kded6,
  powerdevil, polkit et le trousseau sont gardés. Plasma reste présélectionné (`RememberLastSession=false`) : ne pas changer avant l'accord de
  Smoky. Tout ce qui est propre à KWin est dans `bureau/src/kwin.rs`. Vu seulement dans sway et KWin sans écran, jamais dans une vraie
  session. **À mesurer** : diag « Coût du bureau » dans les deux sessions. Manques et chemin complet : `docs/bureau-leger.md`.
- v1.31 (pas encore vue sur le Z13), dans `bureau/` : `zone.rs` (kded6 garde `org.kde.StatusNotifierWatcher`, la barre ne le prend que s'il
  manque), `wifi.rs` (bus système ouvert seulement avec le volet, `psk-flags=1` → KWallet), `centre.rs` (`smokyctl centre`), `copies.rs`
  (`ext-data-control`, mémoire seulement), `saisie.rs` (`text-input-v3`, au toucher). Les essais demandent `dbus-daemon`. **À vérifier** :
  icônes réelles de Steam et d'Epic, volume, KWallet après redémarrage, clavier tactile par-dessus le volet. XEmbed (vieilles applis X11) absent.
- v1.32 (pas encore vue sur le Z13) : SMOKY Campus en Rust (`campus/`), mêmes fichiers dans les deux sens ; ancien moteur figé dans
  `tests/campus/anciens`, comparé par `campus/tests/croise.rs`. `smoky-campus --actualiser` remplace `smoky_campus.auto`. Reste en Python : Notes,
  `smoky_notify`, la recherche et la sauvegarde. **Verrou `flock`** : un programme lancé au même instant (fork) en hérite et le garde après
  `drop` : le rendre par `Unlock` (81 échecs sur 300 en le provoquant, 0 sur 1 000 ensuite). Compiler tout l'espace en débogage remplit le
  disque du conteneur : `CARGO_PROFILE_DEV_DEBUG=0 CARGO_INCREMENTAL=0`.
- **Noyau et pilote figés (audit du 24 déc.)** : 7.2.15 n'est plus maintenu. Remplaçant possible : `ghcr.io/ublue-os/akmods` et
  `akmods-nvidia-open` (`main-44`, 7.3.x, même clé publique que `build/cles/`). Refuser un noyau ≥ 7.3 avec un pilote < 620.85.02
  (veille profonde de la RTX perdue). Image de test d'abord, accord de Smoky obligatoire.
- **Réveils (554/s, rapport du 23 déc.)** : non reproduits avec aucune appli SMOKY (v1.18 et v1.23, conteneur). « Moniteur ouvert puis
  fermé » écarté. Il faut une mesure `reveils 10` chez Smoky, en jeu. Son disque **n'est pas chiffré** (`disques.txt`).
- `/boot` en lecture seule : ne jamais lire `findmnt -no OPTIONS` (une ligne par montage empilé), demander au noyau (`statvfs`).
- **`sudo tools/simuler-image.sh [suites]`** (et `--controles v1.N`, ou `v` pour tous) : lance ici les suites de `verifier-image.sh` comme dans
  l'image. À passer avant de pousser. La CI n'a que DejaVu : un test qui mesure du texte charge les polices du dépôt.
- **Règle des données (retour arrière ostree)** : une ancienne appli réécrit son fichier sans les clés qu'elle ne connaît
  pas. Toute donnée nouvelle va dans un **fichier à part** (écriture atomique + `.bak`) : `epargne.json`, `comptes.json`,
  `echeances.json`, `formules-<id>.json`, `dossiers.json`.
- Mesures du Z13 : sessions Remote Control « smoky-jaunty-newell » (récente) et « smoky-goofy-firefly » ; elles
  répondent par `send_message` et des artefacts PRIVÉS « SMOKY mesures Z13 » (lecture seule, jamais de sudo).
- `verifier-image.sh` : un contrôle en échec affiche la fin de sa sortie (lignes `| …`).
- NAS UGREEN : en pause (pas encore branché).
- Leçon CI : les tests lancés dans l'image n'ont pas `system/` à côté (`/tests` monté en lecture seule) : prendre les
  chemins installés (`/usr/...`, variables de `verifier-image.sh`) ; ne pas dépendre des disques/matériel de la machine
  qui teste (faux `lsblk`).

## À faire (après les priorités du brief de Smoky)

1. **Vérifier la v0.98 sur le Z13** : captures de Budget, Helper, Planner, Campus (page des cours une fois
   connecté : jamais vue en capture), Notes, Fichiers. Corriger ce qui s'écarte de la charte.
2. **Fortnite** : erreur « UE::IoStore::SignatureError (Pak is invalid) » (ESP-INST), fichiers abîmés par un
   téléchargement interrompu. Étapes données à Smoky : `rm -rf /home/smoky/Games/Fortnite/FortniteGame/Content/Paks`
   puis Epic → Bibliothèque → Fortnite → … → Gérer → Vérifier. Pas encore confirmé. Puis cocher l'essai
   « Fortnite avec le lanceur Epic officiel » (actuellement PROBLÈME).
3. **Epic, bande blanche** : le contenu ne remplit pas la fenêtre à 125 %. À tester chez Smoky :
   `WEBKIT_DISABLE_COMPOSITING_MODE=1 smoky-epic`, sinon `GDK_BACKEND=x11 smoky-epic` ; intégrer le bon réglage
   dans `system/usr/bin/smoky-epic` (avec un test).
4. **Ventilateurs** : mesurer les nouvelles courbes à charge stable (`smoky-chaleur` en SECTEUR, 3× la fenêtre PL1)
   et ajuster si le processeur se bride encore ; demander à Smoky si le bruit est acceptable en cours.
5. Barre : v0.92, les 4 scripts `smoky-z*.js` sont fusionnés en un seul, gardé sous le nom `smoky-zzzzzz-zone-v4.js` (déjà passé sur les comptes existants, donc pas relancé) ; les anciens sont figés dans `tests/barre/anciens/` pour le test d'équivalence. Pour réappliquer la barre un jour : nouveau nom de script.

Commence par lire `README.md`, ce fichier, `git log --oneline -30`, puis demande à Smoky le dernier rapport diag.
