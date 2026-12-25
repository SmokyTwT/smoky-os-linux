# Bureau léger : ce que KDE fournit, ce qui le remplace

Objectif de Smoky (24 déc. 2026) : un système très allégé, sans KDE à terme, atteint par étapes. La session Plasma reste
installée, intacte et par défaut tant que « SMOKY (léger) » n'a pas été validée sur le Z13.

## Mesures de départ

**Sur le Z13 (v1.26, deux écrans à 120 Hz, Firefox ouvert)** : plasmashell 256 Mo propres et 391 réveils/s, kwin_wayland 243 Mo
et 1 446 réveils/s, kded6 19 Mo, tuned 20 Mo, firewalld 29 Mo.

**Dans le conteneur** (KWin et Plasma 6.8.4 de nixpkgs ; écran virtuel, bureau vide, réglages d'origine, sans bus système ;
mémoire = PSS ; réveils = changements de contexte volontaires en 60 s). Le conteneur n'a pas de carte graphique : KWin y répond mais
**n'affiche rien** (« Compositing is not active »). Ces chiffres sont donc des minimums, pas l'usage réel :

| Programme | Mémoire | Réveils / 60 s |
|---|---|---|
| plasmashell | 87 Mo | 1 |
| krunner (resté ouvert) | 62 Mo | 6 |
| kwin_wayland | 43 Mo | 0 |
| kded6 | 31 Mo | 0 |
| org_kde_powerdevil | 18 Mo | 600 |
| xdg-desktop-portal-kde | 17 Mo | 12 |
| kactivitymanagerd | 12 Mo | 0 |
| ksmserver | 9 Mo | 1 |

Les 391 réveils/s de plasmashell sur le Z13 viennent de l'usage réel (widgets, deux écrans), pas reproduits ici. xembedsniproxy, gmenudbusmenuproxy et kaccess s'arrêtent sans serveur X : non mesurés.

**`smoky-bureau`** (barre, fond, dock, avis, lanceur fermé), dans sway 1.9 sans écran, 1920×1200 à 125 % : 45 Mo de PSS en
construction de développement, dont 36 Mo pour le programme lui-même (59 Mo sur le disque, non optimisé), 5 Mo d'images partagées et
≈ 4 Mo de données ; 12 réveils en 60 s, essais de connexion au réseau et au son compris (absents du conteneur). La version finale sera
plus petite ; **à mesurer sur le Z13** (diag, « Coût du bureau », les mêmes mesures dans les deux sessions).

## La session « SMOKY (léger) »

- Un choix de plus sur l'écran de connexion ; **Plasma reste présélectionné à chaque connexion** (`RememberLastSession=false`).
- `smoky-bureau --session` prépare l'environnement et lance `smoky-leger.target` : KWin, `smoky-bureau`, kded6, powerdevil, l'agent
  polkit, le trousseau, les démarrages automatiques (moins kdeconnectd et discover-notifier). Une veille, un verrouillage ou un arrêt
  passent par logind et KWin, comme dans Plasma.
- **Panne** : la barre est relancée ; cinq arrêts en deux minutes, et les fenêtres sont priées de se fermer avant de revenir à l'écran de
  connexion. Une session qui tient moins d'une minute compte comme un échec ; après deux de suite, la choisir ouvre Plasma, qui
  l'explique. Seul fichier écrit : `~/.local/state/smoky/leger-echecs`.
- **Réglages de Plasma** : `smoky-bureau` n'en écrit aucun. Le raccourci du lanceur est repris de celui de Plasma sans modifier
  `kglobalshortcutsrc` (vérifié octet pour octet avec KWin 6.8.4) ; `smoky-session` ne change ni fond, ni thème, ni écran de
  verrouillage dans cette session. KWin, kded6 et powerdevil gardent, eux, leurs propres fichiers, communs aux deux sessions.
- **Revenir en arrière** : choisir Plasma à la connexion ; rien à défaire.

### Ce qui manque par rapport à Plasma

Menu d'une appli dans la barre ; widgets et icônes sur le bureau ; recherche de fichiers et calcul dans le lanceur ; reprise des
fenêtres à la connexion ; question « enregistrer ? » des applis X11 à la fermeture ; lecteur d'écran sur la barre et le dock ; vidéos
et images dans les avis ; aperçu des fenêtres dans le dock ; icônes des vieilles applis X11 et de Wine (XEmbed : xembedsniproxy n'est
pas lancé) ; images dans l'historique du presse-papiers.

### Volets de la barre (v1.31)

- **Applis en fond** (`zone.rs`) : icônes et menus `StatusNotifierItem` / `dbusmenu`. kded6 garde la liste ; la barre s'y branche et
  ne prend sa place que si personne ne l'a au bout de dix secondes. Une tâche par appli : celle qui ne répond pas n'arrête ni la barre
  ni les autres. Icônes (512 px, 1 Mo), textes et menus (100 lignes) sont bornés, les images lues sans rien exécuter.
- **Wi-Fi** (`wifi.rs`) : NetworkManager par le bus système, ouvert seulement avec le volet (recherche à l'ouverture puis toutes les
  20 s). Le mot de passe ne va qu'à NetworkManager, sans être écrit dans le profil (`psk-flags=1`) : l'agent de kded6 le garde dans
  KWallet, comme Plasma. eduroam ouvre `smoky-eduroam` ; les autres réseaux d'entreprise et le WEP, les Paramètres.
- **Centre de contrôle** (`centre.rs`) : les mêmes réglages que celui de Plasma, par `smokyctl centre`, lus à l'ouverture et après
  chaque action. « Ne pas déranger » dure jusqu'à la fin de la session ; les avis importants passent quand même.
- **Presse-papiers** (`copies.rs`) : `ext-data-control-v1`, protocole standard que KWin 6.8.4 donne à tout programme. Vingt textes, 1 Mo
  en tout, en mémoire seulement. Ce que son appli marque comme mot de passe (`x-kde-passwordManagerHint`) n'est pas lu. Meta+V, le
  raccourci de klipper, est repris sans changer `kglobalshortcutsrc`.
- **Clavier tactile** (`saisie.rs`) : `text-input-v3`. KWin montre le clavier quand la recherche est touchée (pas à l'ouverture du
  lanceur : il cacherait les applis) et pour le mot de passe Wi-Fi.

**Essayé dans le conteneur** : le vrai kded6 et une icône Qt (sway) ; un faux NetworkManager ; KWin 6.8.4 pour le presse-papiers,
Meta+V et un faux clavier tactile. **Pas encore vu sur le Z13** : Steam, Epic, KWallet et le vrai clavier de Plasma.

**Coût** (sway sans écran, 1920×1200 à 125 %, construction finale, barre immobile 60 s) :

| | Mémoire propre | PSS | Réveils / 60 s |
|---|---|---|---|
| v1.30 | 12,0 Mo | 18,7 Mo | 7 |
| v1.31 | 13,1 Mo | 19,3 Mo | 7 |
| v1.31, une appli en fond, volets ouverts puis fermés | 17,2 Mo | 22,7 Mo | 7 |

## Inventaire

« Gardé » veut dire : lancé aussi dans la session légère, pour l'instant.

| Programme KDE | Ce qu'il fait | Utile à Smoky ? | Session légère | Risque |
|---|---|---|---|---|
| plasmashell | barre, dock, fond, notifications, menu, OSD, presse-papiers (klipper), widgets | oui | **remplacé** par `smoky-bureau`, morceau par morceau | moyen |
| kwin_wayland | compositeur, verrouillage, raccourcis (kglobalacceld est dedans depuis Plasma 6), clavier virtuel, éclairage nocturne | oui | **gardé** (voir l'étude plus bas) | — |
| kded6 | modules : mots de passe Wi-Fi (plasma-nm), appairage Bluetooth, touches de volume, zone de notification, pavé tactile | oui | gardé tant que ses modules ne sont pas repris un par un ; sans lui, un Wi-Fi « pour cet utilisateur » ne se connecte plus | fort |
| org_kde_powerdevil | luminosité, veille à la fermeture, batterie critique (5 % → éteindre) | oui | gardé | fort |
| ksmserver | fermeture de session, reprise des applis X11 | peu | non lancé ; la déconnexion ferme les fenêtres puis la session | faible |
| polkit-kde-authentication-agent-1 | fenêtre « mot de passe administrateur » | oui | gardé ; n'a pas besoin de plasmashell | — |
| xdg-desktop-portal-kde | choix de fichier, partage d'écran, captures des Flatpak et de Firefox | oui | gardé, lancé à la demande par D-Bus | — |
| kwalletd6 / ksecretd | trousseau (jeton Campus, NAS, navigateur) | oui | gardé, lancé à la demande | fort si remplacé |
| kscreen (module kded, `kscreen-doctor`) | disposition des écrans | oui | KWin retient les écrans lui-même ; `kscreen-doctor` gardé pour 60/120 Hz et la rotation | — |
| krunner | recherche | oui | non résident ; lanceur SMOKY, le service `org.smoky.recherche` reste réutilisable | faible |
| klipper (dans plasmashell) | historique du presse-papiers | un peu | **remplacé** (v1.31) : textes en mémoire, mots de passe ignorés ; pas d'images | faible |
| kactivitymanagerd | activités, documents récents | non | non lancé | faible |
| baloo_file | index des fichiers | peu | non lancé | faible : recherche de contenu absente |
| xembedsniproxy | icônes de très vieilles applis X11 | peu | non lancé ; Wine et Proton s'en servent parfois | faible |
| gmenudbusmenuproxy | menu global des applis GTK | non | non lancé | nul |
| kaccess | touches rémanentes, lecteur d'écran | non | non lancé | nul ; à rendre si besoin d'accessibilité |
| kdeconnectd | téléphone | peut-être | non lancé d'office | faible |
| geoclue, akonadi | position, agenda KDE | non | non lancés (Planner n'en dépend pas) | nul |
| discover-notifier | mises à jour | non | non lancé (`smoky-maj-auto`) | nul |

### Ce que KWin demande quand plasmashell est absent

- **Rien pour démarrer** : KWin 6.8.4 a tourné seul dans le conteneur, sans plasmashell ni kded6.
- **Fond, barre, dock** : `zwlr_layer_shell_v1`, ouvert à tous les programmes.
- **Liste des fenêtres** : KWin ne propose pas `ext-foreign-toplevel-list`. Il faut `org_kde_plasma_window_management`, réservé aux
  programmes dont le fichier `.desktop` le demande (`X-KDE-Wayland-Interfaces`). C'est la seule dépendance de protocole propre à KWin.
- **Touche Windows** : KWin appelle `org.kde.PlasmaShell.activateLauncherMenu` sur le nom `org.kde.plasmashell`.
- **OSD** (volume, luminosité) : envoyés à `org.kde.osdService` sur ce même nom. Sans lui, les touches agissent, rien ne s'affiche.
- **Verrouillage** : `loginctl lock-session` suffit ; KWin l'écoute. Le mot de passe ne passe jamais par le code de SMOKY.

## Règle de construction

`bureau/` ne parle que des protocoles standard (layer-shell, fractional-scale, viewporter, D-Bus freedesktop, NetworkManager,
logind, PipeWire). Tout ce qui est propre à KWin va dans un seul module, `bureau/src/kwin.rs`, derrière une interface Rust ; un autre
compositeur en fournira une seconde version (`wlr-foreign-toplevel-management` par exemple).

## Le chemin complet pour se passer de KDE

Taille : S = quelques jours de travail d'agent avec essais, M = une à deux versions, L = plusieurs versions, XL = un projet à part.
Les bibliothèques citées sont à revérifier au moment de s'en servir.

| Ordre | Morceau | À écrire, ou bibliothèque | Taille | Risque |
|---|---|---|---|---|
| 1 | Barre, dock, fond, lanceur, notifications, OSD | `bureau/` (Slint, smithay-client-toolkit, zbus) | M | moyen |
| 2 | Capture d'écran | `org.kde.KWin.ScreenShot2` puis `ext-image-copy-capture` ; image avec `png` | S | faible |
| 3 | Terminal | `alacritty_terminal` pour l'émulation, affichage à écrire ; ou Alacritty / foot tels quels | M | faible |
| 4 | Éditeur de texte | `ropey` + Slint ; recherche, annuler, encodages | M | faible ; Kate reste installé en attendant |
| 5 | Réseau : liste Wi-Fi et **mots de passe** | agent `org.freedesktop.NetworkManager.SecretAgent` (zbus) + page de Helper ; eduroam déjà par `smoky-eduroam` | M | fort : sans agent, plus de Wi-Fi |
| 6 | Bluetooth | agent BlueZ `org.bluez.Agent1` (`bluer` ou zbus) + page de Helper | S | moyen (code d'appairage) |
| 7 | Luminosité, veille, batterie critique | logind (`SetBrightness`, inhibiteurs) + UPower, dans `session/` ; remplace powerdevil | M | fort : une batterie vide sans arrêt propre |
| 8 | Panneau Paramètres | pages manquantes dans Helper : écrans, clavier, souris, stylet, langue, comptes, imprimantes | L | moyen |
| 9 | Agent polkit | `polkit-agent-1` (interface C de polkit), fenêtre Slint ; le mot de passe va directement à l'assistant PAM de polkit | S | fort (sécurité) : à relire à part |
| 10 | Sélecteur de fichiers et portails | `xdg-desktop-portal` reste ; écrire `FileChooser` avec SMOKY Fichiers (`ashpd` en modèle) ; ScreenCast dépend du compositeur | M | moyen : Firefox et Flatpak en dépendent |
| 11 | Trousseau `org.freedesktop.secrets` | `oo7` (coffre et service en Rust) plutôt qu'un coffre maison ; migration des secrets de KWallet, ouverture par PAM | M | fort : jamais de secret perdu ni en clair |
| 12 | Écran de connexion | `greetd` + accueil Slint, au lieu de SDDM | M | fort : garder SDDM installé et `smoky-secours` |
| 13 | Verrouillage | `ext-session-lock-v1` + PAM : seulement avec un compositeur qui le propose (KWin 6.8.4 ne l'annonce pas) | M | fort (sécurité) |
| 14 | Compositeur | Smithay, voir ci-dessous | XL | très fort |

Les paquets KDE ne se retirent qu'à la fin de chaque ligne validée sur le Z13, jamais avant : tant qu'une appli Qt/KDE reste
(Kate, Spectacle…), ses bibliothèques restent aussi, et le gain de disque est nul.

## Étude : un compositeur SMOKY en Rust (Smithay)

Étude seulement. KWin fait aujourd'hui tout ce qui suit ; Smithay donne les briques, pas un compositeur fini. COSMIC (`cosmic-comp`)
et niri sont construits dessus : preuve que c'est faisable, et mesure de l'effort (plusieurs années-personnes pour COSMIC).

| Besoin du Z13 | Dans Smithay | Reste à faire | Difficulté |
|---|---|---|---|
| Affichage DRM/KMS, plusieurs écrans | backend DRM, GBM, libinput, udev, libseat | politique d'écrans, mémoire des dispositions | moyenne |
| Écran externe par hub, XG Mobile à chaud | événements udev, rendu multi-cartes (`MultiRenderer`) | ne jamais ouvrir la RTX endormie (D3cold), retrait propre | forte |
| NVIDIA en Standard et Ultimate | EGL/GBM, `linux-drm-syncobj` | copie Intel ↔ RTX, écrans câblés sur la RTX, essais pilote par pilote | forte |
| 60 / 120 Hz, VRR | modes et propriétés DRM | choix par mode SMOKY, cadence par écran | faible |
| Échelle 125 % | `fractional-scale`, viewporter | Xwayland net à 125 % (une seule échelle en X11) | moyenne |
| Rotation | transformations de sortie | matrice du tactile et du stylet | faible |
| Stylet avec pression | `tablet-v2` côté serveur | rejet de la paume, gomme, boutons, étalonnage | moyenne |
| Clavier virtuel | `input-method-v2`, `text-input-v3`, `virtual-keyboard` | le clavier lui-même (français, suggestions) | moyenne |
| Xwayland : Steam, Epic, Proton | module `xwayland` et son gestionnaire de fenêtres X11 | fenêtres surgissantes, focus, plein écran, presse-papiers, glisser-déposer | **très forte** |
| Jeux : balayage direct, déchirure | plans DRM, `tearing-control` | choisir le plan sans saccade, latence mesurée contre KWin | forte |
| Verrouillage sûr | `ext-session-lock` | écran noir si le verrou plante, aucune fuite à la veille ou au branchement d'un écran | forte (sécurité) |
| Partage d'écran | `ext-image-copy-capture`, dmabuf | portail ScreenCast et flux PipeWire | moyenne |
| Fenêtres : déplacer, tuiles, Alt+Tab, animations | types `desktop` (Space, Window) | tout le comportement | moyenne, longue |
| HDR, couleurs, éclairage nocturne | partiel | rampe gamma d'abord | faible à forte |

**Étapes conseillées**, chacune utilisable et mesurée, toujours comme session de plus :
1. Compositeur dans une fenêtre (backend winit) : `smoky-bureau`, applis SMOKY, clavier, souris, tactile.
2. Écran interne en vrai (DRM, GPU Intel seul) : 125 %, 60/120 Hz, rotation, veille et réveil.
3. Stylet et clavier virtuel : SMOKY Notes aussi bien que sous KWin.
4. Verrouillage et partage d'écran ; relecture de sécurité à part.
5. Xwayland : Steam, puis un jeu Proton, puis Epic et Fortnite (Easy Anti-Cheat ne regarde pas le compositeur, à vérifier).
6. RTX 3050 Ti en Standard puis Ultimate, écran externe, enfin XG Mobile.

**Critères sur le Z13 pour remplacer un jour KWin** (tous, mesurés le même jour sur les deux) :
- bureau immobile : moins de 5 réveils/s et moins de mémoire que KWin (243 Mo propres mesurés en v1.26) ;
- consommation en SILENT, écran à 60 Hz : pas plus que KWin à 0,2 W près ; RTX endormie 120 s sur 120 ;
- stylet : latence perçue au moins égale (vidéo à 240 images/s), aucune perte de pression ni de trait sur une page entière ;
- jeu : images par seconde et 1 % les plus lentes à 2 % près, plein écran par balayage direct ;
- 50 veilles et réveils, 20 branchements d'écran, 20 rotations sans écran noir ni plantage ;
- verrouillage : aucune image du bureau au réveil, tuer le verrou ne déverrouille pas ;
- 14 jours d'usage réel sans retour à KWin.

**Avis** : c'est le dernier morceau à faire. KWin coûte surtout quand l'écran bouge ; l'essentiel du gain est dans plasmashell et
les démons, atteignable bien avant.
