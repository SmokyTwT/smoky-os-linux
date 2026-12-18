# SMOKY OS — reprise du développement (Claude Code)

Tu reprends le développement de **SMOKY OS**, un système Linux sur mesure pour l'**ASUS ROG Flow Z13 GZ301ZE**
(i9-12900H, RTX 3050 Ti interne, écran tactile 1920×1200 à 125 %, stylet) et son **XG Mobile RTX 3080**.
L'utilisateur s'appelle **Smoky**, il est étudiant, francophone. **Réponds toujours en français.**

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
- Applis tierces : Epic (AppImage officielle, `smoky-epic`), Steam, Prism (torrents), OmniRCM, Claude Code.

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
  `ConfirmButton`, `ChromeText`. **Jamais de couleur en dur** dans les applis (test `tests/contraste`).
- Fonds : `SmokyLiquide` (SILENT/SECTEUR) et `SmokyLiquideBeast` (BEAST), changés automatiquement par
  `smoky_notify` (jamais un fond personnel).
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
- **Epic** : fenêtre noire réglée avec `WEBKIT_DISABLE_DMABUF_RENDERER=1` (dans `smoky-epic`). Les 8 vérifications
  d'Easy Anti-Cheat passent.
- **Disque** : Bazzite retiré le 18 déc. ; sa place (p4, 803 Go) a été ajoutée au btrfs de SMOKY
  (`btrfs device add`) → `/var` = 951 Go sur **deux partitions** (p6 + p4). Le démarrage à deux partitions a été
  **vérifié sur le Z13** (v0.87). Leçon : sur un disque en service, `partx -u` n'ajoute pas une nouvelle partition,
  il faut `partx -d --nr N` puis `partx -a --nr N` (corrigé dans `retirer-bazzite`).
- Erreurs **connues et sans effet** : `systemd-remount-fs` (composefs en lecture seule), `bootloader-update`
  (certificat Microsoft UEFI CA 2023 absent du micrologiciel), `systemd-tmpfiles /home /srv /root`, erreurs ACPI
  du BIOS ASUS.

## État au 19 déc. 2026, 00:26

- Dernière version publiée : **v0.88** (toutes les applis à la charte), construite, contrôles verts.
- Sur le Z13 : **v0.87** installée et vérifiée (disque fusionné OK, courbes de ventilateurs actives, ménage OK).
  Smoky doit faire `sudo bootc upgrade` + redémarrer pour la v0.88.

## À faire, dans l'ordre

1. **Vérifier la v0.88 sur le Z13** : captures de Budget, Helper, Planner, Campus (page des cours une fois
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
5. Garder les anciens scripts Plasma de la barre (Smoky a choisi de ne pas les supprimer).

Commence par lire `README.md`, ce fichier, `git log --oneline -30`, puis demande à Smoky le dernier rapport diag.
