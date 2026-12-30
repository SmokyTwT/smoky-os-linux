# SMOKY OS

Système d'exploitation personnel pour **ASUS ROG Flow Z13 (GZ301ZE)** et **XG Mobile RTX 3080 (GC31S)**.
Image Fedora atomique (bootc) avec KDE Plasma / KWin, pilote NVIDIA et SMOKY Helper.

> Version 1.32 : **SMOKY Campus** est réécrit en Rust : il s'ouvre presque aussitôt et prend environ dix fois moins de mémoire, avec les mêmes cours, échéances et fichiers hors ligne.
> Version 1.31 : le **bureau léger** (à l'essai) gagne les icônes des applis en fond, le Wi-Fi dans la barre, un centre de contrôle, l'historique du presse-papiers (en mémoire seulement) et le clavier tactile dans la recherche. Plasma reste la session par défaut.
> Version 1.30 : **bureau léger, à l'essai** (`bureau/`, `smoky-bureau`) : barre, dock, fond, lanceur et notifications en Rust, sans plasmashell, dans une session de plus à l'écran de connexion. Plasma reste intact et proposé d'office. Étude et suite : `docs/bureau-leger.md`.
> Version 1.29 : **SMOKY Helper en Rust** (`helper/`, avec la fenêtre XG Mobile `--xg`) : mêmes commandes que l'ancien, vérifiées appui par appui, une image par relevé au lieu d'une animation continue. Fenêtre allégée : un accueil court et quatre pages.
> Version 1.28 : **Planner, Fichiers, NAS et Visionneuse en Rust** (`planner/`, `fichiers/`, `nas/`, `visionneuse/`, mêmes fichiers dans les deux sens), veille en BEAST avec les réglages de SECTEUR, régulateur thermique qui ne limite plus pour un seul cœur en turbo, smokyd qui relit moins souvent les réglages ASUS, tâches de fond derrière les jeux.
> Version 1.27 : **la session en Rust**. Service de session (`session/` : avis, fonds, fréquence d'écran, mode jeu, mode cours, rappels de Planner) à la place des deux Python résidents, SMOKY Moniteur (`moniteur/`) et SMOKY Budget (`budget/`, mêmes fichiers dans les deux sens), panneau Claude commun aux applis Rust, relecture de la v1.26 (Musique, Jeux, Steam, sauvegarde de documents).
> Version 1.26 : **applis en Rust**. SMOKY Jeux (`jeux/` : Steam et Epic dans une seule bibliothèque, réglage par jeu), SMOKY Musique (`musique/` : lecteur Spotify Premium, librespot), socle graphique commun (`socle/`, Slint), tous les lanceurs dans `smoky-lanceur`, Spotify officiel à la demande.
> Version 1.25 : **sûreté et vitesse**. Extinction propre à 5 % de batterie (au lieu de la veille), sauvegarde de Documents / Images / Bureau et rappel, contrôle mensuel du disque (`smoky-scrub`), centre de contrôle en Rust (`smokyctl centre`), Notes / Campus / Planner / Helper plus rapides à ouvrir, KeePassXC à la demande, rapport : micrologiciel, certificats et toutes les limites de puissance.
> Version 1.24 : construction réparée (le découpage de la version d'avant n'est plus repris : paquets 32 bits), relecture des v1.22 et v1.23 (limites d'usine rendues à l'arrêt de smokyd, capteur tardif ou en panne, Epic s'ouvre toujours, réponse de Claude coupée signalée), Fichiers ne lance plus `lsblk` toutes les 4 s. Contient la v1.23, jamais publiée seule.
> Version 1.23 : carte NVIDIA lue par `smokyctl carte` (Rust, 2 ms au lieu de 79 ms ; le script Python `stats` disparaît), diag : régulateur thermique et réglage des jeux.
> Version 1.22 : régulateur thermique du processeur (90 °C tenus hors batterie, puissance ajustée chaque seconde), préréglages de jeu Qualité / Équilibré / Perf max, Claude dans chaque appli (sans clé d'API).
> Version 1.21 : présenter un PDF (vidéoprojecteur, télécommande), Notes plus réactif et enregistré toutes les 4 s, export en arrière-plan, Campus hors ligne avec reprise.
> Version 1.20 : **outils de la fac, PDF et sobriété**. Applis au premier besoin (`smoky-appli` : scanner, caméra, calculatrice, dictaphone…), eduroam (`smoky-eduroam`) et VPN de l'université ; PDF annotés dans Notes, exportés avec leurs pages d'origine (`pdf_vecteur.py`) ; mises à jour en pause sur batterie, partage du téléphone ou jeu (`maj`) ; `latest` posée seulement sur l'empreinte signée et vérifiée (`build/publier.sh`) ; son coupé en cours ; valeurs par défaut de Firefox et éclairage nocturne ; ménage de paquets (`build/apps.py`) ; `python3 -P` dans tous les lanceurs. Pas encore vue sur le Z13.
> Version 1.19 : **correctifs de sécurité et mises à jour plus légères**. Base « maison » (`Containerfile.base`, `build/maison.sh`) : correctifs de Fedora 44 sur la base figée, noyau, pilote NVIDIA et chaîne de démarrage inchangés, renouvelée en changeant `RENOUVELEE` ; image redécoupée en couches par paquets (`build/decouper.sh`, interrupteur : variable `DECOUPER=non`), relue fichier par fichier avant publication. Premier téléchargement complet (≈ 4,3 Go). Construite et signée, pas encore vue sur le Z13.
> Version 1.18 : **le système d'abord**. Détection des jeux dans `smokyd` (`jeu.rs`, `jeu_auto`, `pl1_jeu`) et session qui s'adapte en jeu et en cours (`smoky_auto.py`, `~/.config/smoky/auto.json`) ; pare-feu en zone `Smoky` (KDE Connect, mDNS) et `Smoky-public` posée par NetworkManager sur les réseaux partagés ; widgets prévenus par `smokyctl suivre` ; smokyd confiné ; base figée par empreinte sans repli et image refusée si noyau ou pilote NVIDIA n'ont pas la clé Universal Blue (`build/signatures.py`) ; image allégée (maliit, langues) ; fichiers des applis jamais écrasés s'ils sont abîmés, copies et synchros coupées reprises ; Office, vidéos et PDF à remplir installés à la demande (`smoky-appli`) ; à l'essai, `smokyctl gpu standard --maintenant` (`docs/gpu-sans-redemarrer.md`). Construit, tests verts, pas encore vu sur le Z13.
> Version 1.17 : **recherche SMOKY** (greffon KRunner `org.smoky.recherche`, lancé à la demande), **sauvegarde locale** (`smoky-sauvegarde`, carte dans Helper : archive vérifiée, sans secret, restauration annulable, minuteur facultatif), **Notes** (vue des pages, recherche, paume ignorée au stylet), **Fichiers** (Propriétés, Ouvrir avec sans shell, confirmation des programmes), **centre de contrôle** (échecs dits, retrait du XG annoncé seulement après accord), tuile Écran provisoire, avis non répétés, Planner sans gel, Moniteur plus sobre.
> Version 1.16 : **smokyd plus robuste** (`smokyd/tests/robustesse.rs`, faux /sys abîmé : courbe remise si le noyau la coupe, lectures ratées ignorées 3 relevés, outils bornés à 10 s, `helper.conf.bak`), **Fichiers** au clavier et sans gel (modèle stable, `modele.py`), **Budget** fiche d'une opération et export CSV complet, **Planner** délai de rappel, notes, devoir modifiable, **Visionneuse** gestes ancrés, rotation d'affichage, diaporama, **sécurité** (`textFormat: Text.PlainText` partout où le texte vient de l'extérieur, `tests/securite`), **Campus** au clavier, Python des applis précompilé. Contient la v1.15, refusée par un contrôle d'image devenu faux (nom de variable de Notes) et jamais publiée seule.

> Version 1.15 : **Notes, pages infinies** (taille dans `infinies.json`, rendu par tuiles de 512 px au cache borné, export coupé en A4 entre deux lignes), **Budget, page Graphiques** (lecture seule), **rétroéclairage du clavier** (`smokyctl clavier <0-3>`, liste blanche `asus::kbd_backlight*` ; LED mesurée sur le Z13 : 0 à 3, présente même clavier détaché), **connexion au doigt** (le clavier suit ce qui est affiché, `KeyboardSecours.qml` si le panneau est en erreur), **accessibilité** des composants smoky-ui (Entrée/Espace, `FocusRing`, noms et annonces pour Orca), **autonomie** (synchro NAS sous `ConditionPathExists`, panneau Énergie à 10 s sur batterie). `tools/simuler-image.sh` lance ici les suites de `verifier-image.sh` comme dans l'image. La v1.14 n'a pas été publiée seule : un test échouait en CI faute de la police Inter.

> Version 1.14 : **applis, une vague d'agents** : Budget multi-comptes (`comptes.json`, virements), Notes (formules LaTeX simples rendues sans TeX dans `formules-<id>.json`, police Noto Serif ; dossiers dans `dossiers.json` ; lasso dupliquer/copier/redimensionner), Planner (cours qui se chevauchent côte à côte, titres coupés aux mots, bug de modification d'une série corrigé), Campus (échéances avec l'état du dépôt dans `echeances.json`, « Tout télécharger », cache écrit sûrement), Fichiers (éjection ⏏ par udisks, second membre du btrfs système masqué, recherche en fond, « Annuler » la corbeille), Moniteur (RTX interrogée toutes les 30 s au repos et jamais quand elle dort, pause fenêtre cachée, carte smokyd), centre de contrôle au doigt (44 px, tuile Son). Widgets Aujourd'hui, Énergie, pastille et logo : 44 px, avis de smokyd visibles sans survol, plus aucune couleur en dur. Visionneuse : décodage en fond borné à la taille de l'écran (`image://photo`). Sécurité des lanceurs tiers : `smoky-claude` sans `curl | bash`, téléchargements en `--proto =https --proto-redir =https --tlsv1.2`, fichiers partiels en `mktemp` retirés. Toutes les nouvelles données sont dans des fichiers à part : un retour arrière ostree ne les efface pas.

> Version 1.13 : **veille mesurée** : sur le Z13 (21-22 déc.), 19 h de veille s2idle mais seulement 2,07 h de vraie veille matérielle (S0ix) : la veille faite en SILENT l'était à 100 %, les deux faites en BEAST à 7 % (batterie 24 % → 10 %). Avant de toucher à un réglage, le crochet `smoky-veille` (lecture seule) note pour chaque veille sa durée, sa part de veille matérielle (`suspend_stats/total_hw_sleep`), le mode SMOKY et la prise ; le diag les affiche (rubrique « Veille »). **SMOKY Budget** : page « Épargne » (objectifs avec montant visé, date limite facultative, versements et retraits, mensualité conseillée), rangée dans `epargne.json` à part de `budget.json` pour qu'un retour arrière vers une ancienne version ne l'efface jamais.
> Version 1.12 : **BEAST ne suit plus sur batterie** : vu sur le Z13 le 21 déc., un BEAST choisi sur secteur était resté actif sur batterie (24 %, 28 W, ≈ 31 min restantes, PL1 60 W). Au débranchement du chargeur, ou quand smokyd démarre sur batterie, un BEAST choisi est relâché (mode automatique, donc SILENT), sauf avec le XG Mobile actif ; une notification le dit, avec `smokyctl profil beast` pour le reprendre. Un BEAST choisi ensuite sur batterie est respecté jusqu'au prochain débranchement ; SMOKY Helper l'explique sous le choix du mode.
> Version 1.11 : **limite de la RTX vérifiée** : sur le Z13 (root, mode GPU Standard), `nvidia-smi -pl 40` répond « Changing power management limit is not supported » mais sort avec le code 0, et la limite relue reste 35 W ; smokyd annonçait donc « 40 W » à tort à chaque réveil. Il relit maintenant la limite après chaque réglage ; en cas de refus il le note une fois (journal, `/run/smoky/rtx_refusee`, diag) et ne réessaie plus avant le redémarrage, ce qui évite aussi de réveiller la carte. Les 40 W s'appliquent en mode GPU Ultimate (39,24 W relus le 20 déc.).
> Version 1.10 : **la RTX se rendort** : mesuré sur le Z13 (v1.09), elle s'endort ≈ 15 s après la dernière question de `nvidia-smi` ; la barre et le panneau Énergie l'interrogeaient toutes les 10 s dès qu'elle était éveillée, de quoi la tenir éveillée indéfiniment. Quand la dernière lecture la montre au repos (charge 0 %), `stats` attend 30 s avant de la réinterroger ; en jeu, elle reste suivie toutes les 2,5 s.

> Version 1.09 : **Ounce2NX** (demandé par Smoky) : jeux Switch 2 sur une Switch 1 à partir de ses propres copies (github.com/traumzip/Ounce2NX, MIT ; aucun jeu, clé ni code Nintendo dedans). `smoky-ounce2nx` télécharge au premier lancement l'AppImage officielle v0.1.6.3, gardée seulement si son SHA-256 est celui relevé (identique au `SHA256SUMS` de la version), puis la lance (sans FUSE : extraction). Entrée « Ounce2NX » dans le menu, pictogramme SMOKY, `kdialog` pour ses boîtes de choix de fichier.

> Version 1.08 : **RTX 3050 Ti à 40 W après sa veille** : vu sur le Z13 (v1.07, Standard) : la carte s'endort enfin (D3cold, mémoire vidéo coupée, ≈ 49 s sur 60 au repos) et nvidia-powerd ne tourne plus ; mais à son réveil la limite était revenue à 35 W. smokyd suit `power/runtime_status` (lu dans `/sys`, ce qui ne réveille rien), ne l'interroge jamais pendant sa veille et lui rend sa limite de BEAST à chaque réveil. Firefox ouvre la carte (EGL) sans l'empêcher de dormir : rien à changer.

> Version 1.07 : **nvidia-powerd arrêté** : mesuré sur le Z13, ce démon du « Dynamic Boost » NVIDIA tournait en permanence (lancé par une règle udev malgré « disabled ») pour 1,1 % d'un cœur et 10 réveils par seconde, alors que son propre journal dit que le BIOS lui refuse tout (« DC power limits table is not supported », « disable Dynamic Boost DC controller »). Il ne démarre plus que si `/etc/smoky/nvidia-powerd` existe ; la limite de la RTX en BEAST reste réglée par smokyd. Le diag affiche son état.

> Version 1.06 : **RTX 3050 Ti au repos** : mesuré sur le Z13 en BEAST sans XG Mobile, la carte restait éveillée (D0, P8, 4,4 W pour rien) ; la barre du haut (toutes les 10 s) et le panneau Énergie (≈ 3 s) lançaient `nvidia-smi`, qui réveille la carte. `stats` lit d'abord `power/runtime_status` dans `/sys` (ce qui ne réveille rien) et n'interroge que les cartes déjà éveillées, une par une ; sinon la barre affiche « GPU en veille ». Le Moniteur n'interroge plus que la carte qu'il décrit.

> Version 1.05 : **Ménage terminé** : la base MariaDB d'Akonadi (≈ 135 Mo, inutilisée par les applis SMOKY) restait en v1.04 parce que son greffon `mariadb-cracklib-password-check` n'était pas dans le groupe ; il y est, le groupe part entier (toujours seulement si `rpm -e --test` passe). ModemManager (requis par NetworkManager-bluetooth) et la documentation KIO (requise par kio-core) restent, volontairement.

> Version 1.04 : **RTX 3050 Ti** : mesuré sur le Z13 (nvidia-smi), la carte plafonnait à 35 W (« SW Power Cap ») alors que son VBIOS autorise 40 W ; le Dynamic Boost d'ASUS ne s'active pas sous Linux (pas de table asus-armoury pour ce modèle, tables du BIOS illisibles par le pilote). En BEAST, smokyd donne à la 3050 Ti interne (identifiant `10de:25a0`, jamais le XG Mobile) la limite maximale de sa carte, et rend celle d'usine dans les autres modes, sans réveiller la carte pour rien (`rtx_max_beast` dans `/etc/smoky/smokyd.conf`, volatil). **MUX** : un passage en Ultimate demandé puis annulé avant le redémarrage partait quand même au redémarrage (le firmware le gardait en attente) ; il est maintenant annulé. **Ménage** d'après l'inventaire du Z13 (2 303 paquets) : outils de machines virtuelles, fonds KDE (≈ 300 Mo), MariaDB d'Akonadi, ModemManager, documentation, émulation ARM, retirés seulement si `rpm -e --test` prouve que rien d'autre n'en a besoin ; comptage Fedora (`countme`), cache `dnf` et second téléchargement des mises à jour par Fedora (aussi sur batterie) arrêtés, réversibles (fichier dans `/etc/smoky`).

> Version 1.03 : **Horizon** (Minecraft: Java Edition réécrit en Rust, LGPL) : `smoky-horizon` télécharge au premier lancement l'archive officielle du lanceur `launcher-v0.17.0` depuis les Releases GitHub du projet, en HTTPS seulement, et ne l'installe (dans `~/.local/share/smoky/horizon`) que si son SHA-256 est celui épinglé ; ce SHA-256 vient du `SHA256SUMS` de la version, dont la signature Ed25519 a été vérifiée avec une clé de `release-keys.txt` de Horizon. Seul le binaire est extrait (ni lien ni chemin hors du dossier). Ensuite le lanceur se met à jour seul en vérifiant ses signatures ; les jetons Microsoft vont dans le trousseau. Entrée de menu `horizon-launcher.desktop` (le même nom que celle du lanceur : jamais deux « Horizon ») et icône du thème (cube sur l'horizon, pas le logo). Messages passagers de Planner, Campus et Visionneuse passés au composant partagé `Toast`. Les pilules maison de Planner et de la Visionneuse n'avaient pas de largeur bornée : un long message (nom de fichier, erreur) sortait de la fenêtre. Le `Toast` se borne à la fenêtre, passe sur 2 lignes et s'efface en fondu quand le message est vidé (plus de pilule vide). Tests : un seul composant de message dans les 5 applis QML, message vidé. `grub-sync` : la détection de `/boot` en lecture seule n'utilise plus de tube (avec `pipefail`, `grep -q` pouvait faire échouer le test par course) ; nouveaux tests du menu de démarrage (installation, idempotence, aucun reste de copie, ancien bloc Windows retiré).

> Version 1.02 : messages passagers unifiés. Budget et Fichiers réservaient en bas un pied de fenêtre de 30 px, presque toujours vide, qui coupait la navigation latérale et laissait une bande noire (vu sur les captures). Nouveau composant de la charte `Toast` (module QML `Smoky`) : pilule de verre en bas au centre, 3,5 s, qui flotte sans pousser le contenu ; « Copie en cours… » reste affiché pendant la copie. Tests : composant (apparition, fondu, message long, même message remontré) et bas des fenêtres vérifié au pixel. Notes : « Notes » et « CAHIERS » commencent à 16 px du bord (12 et 20 avant), mesuré au pixel.
> Version 1.01 : thème global SMOKY complété d'après les mesures du Z13. Plasma avait recopié le thème dans `~/.config/kdedefaults` : l'écran de chargement de session pointait vers `org.smoky.desktop`, qui n'en avait pas (Plasma retombait sur celui de Breeze) → **écran de chargement SMOKY** (`contents/splash/Splash.qml` : noir, logo placé comme dans Plymouth, trois points selon l'avancée, aucune animation en boucle). Alt+Tab : le thème nommait le sélecteur `org.kde.breeze.desktop`, absent de Plasma 6.8 (« Could not load window switcher package ») → `thumbnail_grid`, le défaut de KWin, et `appliquer-theme` répare la valeur recopiée sur les comptes existants (un sélecteur choisi n'est jamais touché). Diag : l'extension `systemd-sysext` d'Easy Anti-Cheat (installateur officiel d'Epic) recouvre `/usr/local`, d'où les avertissements `systemd-tmpfiles` « Read-only file system » : expliqués, sans effet, l'extension est gardée.
> Version 1.00 : démarrage propre (priorité 4, d'après les mesures du Z13). `systemd-remount-fs` (racine composefs non remontable, fstab sans autre point) et `bootloader-update` (Secure Boot actif, certificat Microsoft UEFI CA 2023 absent du micrologiciel, shim de l'image signé avec lui, même en double signature 2011+2023 : bootupd refuse, mesuré sur le Z13) sont **sautés** par une condition `ExecCondition` (`/usr/libexec/smoky/unites-connues`) au lieu d'apparaître en échec ; au moindre doute, ils tournent comme dans Fedora. Rien n'est désactivé, le chargeur actuel et le retour arrière ostree sont inchangés ; le diag montre la preuve. Clavier tactile : dictionnaire français (`hunspell-fr`) pour les suggestions de mots en mode tablette.
> Version 0.99 : SMOKY Notes, noms de cahiers longs élidés « … » à la largeur du volet (Qt les coupait net : l'élément était plus large que la liste), nom complet en bulle et pour le lecteur d'écran ; le détecteur d'ergonomie contrôle aussi les lignes des listes Qt Widgets.
> Version 0.98 : SMOKY Notes en demi-écran. La barre d'outils imposait ~1 300 px : elle passe sur 2 ou 3 lignes selon la place (une seule en plein écran, comme avant), le volet des cahiers se replie sous 1 000 px (un appui le rouvre), bouton d'épaisseur à largeur fixe. Fichiers : le détail des disques passe à la ligne (test avec un faux `lsblk`). Le détecteur d'ergonomie voit aussi un bouton Widgets affiché en « … ».
> Version 0.97 : ergonomie de toutes les applis. Détecteur partagé `smoky_ui.capture` (texte élidé, qui déborde ou sort de son cadre, cible < 44 px) branché sur les 9 applis, et un test d'ergonomie par appli aux largeurs du Z13 avec les vraies polices : Planner (horaire et échéance jamais coupés, cases 44 px, largeur min 760), Campus (mode étroit avec « À rendre »), Fichiers (noms sur 2 lignes, ✕ des favoris visible), Moniteur (tableau et tuile batterie, tient dans un demi-écran), NAS (lignes sur 1–2 colonnes), Visionneuse (barre sur 2 lignes), Notes (pastilles 44 px).
> Version 0.96 : autonomie. smokyd attend sur une variable de condition (fin de période ou commande de Helper) au lieu de regarder un drapeau toutes les 200 ms (10 réveils en 2 s → ≤ 2, test d'intégration) et lit le matériel une seule fois par relevé ; widget Énergie : `stats` toutes les 30 s sur batterie ; nouvel outil `/usr/libexec/smoky/reveils` (lecture seule) dans le diag.

> Version 0.95 : audit de sécurité. Binaires tiers (OmniRCM v1.1.1, Prism 1.3.4) figés par version et empreinte SHA-256 vérifiée avant installation (empreintes dans /usr/share/smoky/tiers.sha256) ; socket de smokyd : 256 octets et 2 s au plus par commande (un client au compte-gouttes le bloquait) ; Campus compare schéma, hôte, port et chemin avant d'envoyer le jeton.

> Version 0.94 : le diag gagne deux rubriques en lecture seule pour mesurer avant de corriger : « Plantages suivis » (pile du fil fautif, moment dans le démarrage, unité de lancement et messages des 20 s d'avant pour les 5 programmes en signal 6) et « Epic Games et Fortnite » (erreurs des journaux Epic/EAC/Fortnite, bornées, jetons et mots de passe masqués).

> Version 0.93 : textes tronqués et cibles tactiles (audit d'ergonomie) : tuiles du bilan de Budget sur 2 colonnes (montants entiers), boutons segmentés de Helper qui passent à la ligne ou sur 2 rangées, « Redémarrer », puces et boutons − / + à 44 px. Nouveaux tests : Budget avec des montants réels, fenêtre Helper à 400/460/770 px (SILENT et BEAST, deux polices), cibles en largeur.

> Version 0.92 : les 4 scripts Plasma empilés de la barre (`smoky-z*.js`) sont fusionnés en un seul, sous le nom du dernier (les comptes existants ne le relancent pas) ; un test vérifie que la barre et le dock obtenus sont identiques à ceux des 4 anciens enchaînés.

> Version 0.91 : smoky-notify trouve KWin (Fedora n'a que « qdbus-qt6 », il cherchait « qdbus6 ») : le flou et le contraste derrière les panneaux sont de nouveau coupés en SILENT sur batterie et rétablis sur secteur. Le faux message « KWin injoignable » disparaît.

> Version 0.90 : l'essai de chaleur (smoky-chaleur) note chaque seconde la température, la fréquence, la puissance, les deux ventilateurs et les bridages, et résume qui arrive en premier : la chaleur ou les ventilateurs. Le rapport de diagnostic montre le dernier essai en entier. Mesure seulement, aucun réglage changé.

> Version 0.89 : corrections vues sur le Z13. Planner en demi-écran : la semaine prend toute la largeur et un bouton « Devoirs » ouvre le panneau de droite. Budget : « Dépense » et « Revenu » ne sont plus coupés à 960 px. Fichiers : « Accueil » reconnu (et non « Système / var / home / smoky »). Dossiers argent SMOKY au lieu du bleu de Breeze.

> Version 0.88 : toutes les applis refaites selon la charte « Chrome liquide sombre » : barre de titre commune de 44 px (nom en Unbounded), navigation latérale avec trait glacier, tuiles et chiffres tabulaires, barres de progression argent, palette et rayons de la charte, plus aucune couleur écrite en dur (test).

> Version 0.87 : courbes de ventilateurs SMOKY qui suivent le mode (Helper → Ventilateurs → Auto). Sur batterie, ils restent arrêtés sous 55 °C ; branché, ils démarrent doucement dès 50 °C, au lieu de rester à 0 tr/min à 90 °C comme avec la courbe d'usine ; en BEAST, ils sont forts dès le départ pour les jeux. « Usine » remet la courbe d'ASUS.

> Version 0.86 : grand ménage. Retirés : les anciens fonds (Fumée, Braise, Chrome), tout le look chrome et fumée (polices, logo, générateurs ; le logo « smoky » passe en Unbounded argent partout, du démarrage à la connexion) et tout ce qui concernait Windows (entrée du menu de démarrage, bouton « Redémarrer sous Windows »). Les applis restent toutes.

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

## Menu de démarrage (v0.4)

- **Menu de démarrage SMOKY** : fond noir avec le logo, SMOKY OS par défaut, démarrage automatique au bout de 3 s.
  Installé dans `/boot/grub2` par `smoky-grub` (fichiers copiés à côté puis mis en place d'un coup).
  Depuis la 0.86, plus de Windows sur le Z13 : le menu ne le cherche plus.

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
Typo : Inter / Unbounded, comme la maquette (depuis la 0.73).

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
- **Disques** : clés USB et disques externes ; un disque NTFS s'ouvre toujours en lecture seule (udisks, mot de passe demandé si besoin).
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
  (Unbounded titres, Inter texte), rayons, grille de 4 px, cible tactile de 44 px, durées d'animation ;
- **Glass, Caption, Chip, Field** : panneau de verre, titre de section, puce/bouton, champ de saisie ;
- **ConfirmButton** : action à confirmer par un second toucher (supprimer,
  débrancher le XG Mobile), sans boîte de dialogue, désarmée au bout de 4 s.
Changer une couleur dans `Theme.qml` la change partout.

## Identité « Chrome liquide sombre » (v0.82 à 0.86)

- **Fond d'écran** : chrome liquide sombre, généré par `tools/gen-chrome-liquide.py`. La version BEAST, plus vive,
  s'affiche toute seule en mode BEAST (bureau et écran de verrouillage), seulement si tu as gardé un fond SMOKY.
- **Logo « smoky »** : Unbounded Bold en dégradé argent (`tools/gen-logo.py`), au démarrage (Plymouth),
  dans le menu GRUB, sur l'écran de connexion, dans la barre du haut et l'en-tête des applis SMOKY.
- **Typo** : Inter (texte) et Unbounded (titres, gros chiffres), comme la maquette ; « classique » met Nunito partout
  (Helper → Police du système). Le Terminal garde toujours sa police à chasse fixe.
- v0.86 : l'ancien look chrome et fumée est retiré (polices Smoky Liquide et Smoky Fumée, Fredoka, fonds Fumée,
  Braise et Chrome, générateurs). Un compte resté dessus repasse automatiquement à la maquette.

## Écran de connexion (v0.10)

Thème SDDM `smoky` (remplace le Breeze bleu de Fedora) : fond chrome liquide sombre, logo « smoky », grande horloge fine,
carte de verre flouté avec avatar, mot de passe et bouton,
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
- Icônes : pictogrammes SMOKY au trait, comme la maquette (manette, trophée, NAS, `</>`), pas les logos des marques.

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
3. Dans l'installateur : choisir le disque, créer le compte. **Installer sur tout le disque efface ce qu'il contient.**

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
