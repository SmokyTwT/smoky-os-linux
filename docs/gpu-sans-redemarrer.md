# Changer de carte graphique sans redémarrer

État au 23 décembre 2026 : **construit et testé sur un faux matériel, jamais essayé sur le Z13.**

## En bref

| Changement | Sans redémarrer ? | Pourquoi |
| --- | --- | --- |
| **Éco → Standard** (allumer la RTX 3050 Ti) | **Oui, à essayer** : `smokyctl gpu standard --maintenant` | On ajoute une carte que personne n'utilise encore. Ce sont les deux écritures que SMOKY fait déjà au démarrage. |
| **Standard → Éco** (couper la RTX 3050 Ti) | **Non, refusé** | Si un seul programme tient la carte, le pilote NVIDIA attend sans fin et même un redémarrage normal reste bloqué. |
| **XG Mobile**, brancher ou retirer | **Non, refusé** | Gels et redémarrages brutaux constatés sur d'autres ROG Flow. La seule méthode qui marche ailleurs est interdite par Secure Boot. |
| **Ultimate** | Non | C'est le micrologiciel ASUS qui change l'écran de carte, au démarrage seulement. |

**Le plus simple est de rester en Standard tout le temps.** La RTX 3050 Ti s'y endort toute seule, et il n'y a
alors plus rien à changer entre les cours et les jeux. La seule raison de garder Éco serait la batterie, et cet écart
n'a jamais été mesuré : l'essai ci-dessous le mesure.

Le chemin normal (`smokyctl gpu …` puis redémarrer) n'a pas changé et reste celui par défaut.

## L'essai sur le Z13, pas à pas

Prévois 30 minutes, sans rien d'important ouvert. Garde le clavier attaché.

### 1. Préparer

1. Mets le PC à jour, puis passe en Éco si ce n'est pas déjà fait : `smokyctl gpu eco`, puis redémarre.
2. Débranche le XG Mobile et tout écran externe. Ferme les jeux, Steam et Epic.
3. Débranche le chargeur, avec au moins 50 % de batterie.

### 2. Relever l'état d'avant (ne change rien)

```bash
sudo smokyctl gpu diagnostic
```

Avec `sudo`, elle voit aussi les programmes du système qui tiennent la carte. La fin doit dire « Éco → Standard maintenant : possible ». Sinon, la raison est écrite juste en dessous.

### 3. Mesurer la consommation en Éco (ne change rien, 10 minutes)

Lance cette commande, puis ne touche plus à rien. Elle lit l'énergie de la batterie deux fois et affiche la puissance
moyenne :

```bash
a=$(cat /sys/class/power_supply/BAT*/energy_now); sleep 600; b=$(cat /sys/class/power_supply/BAT*/energy_now); echo "Éco : $(( (a - b) * 6 / 1000 )) mW"
```

### 4. Changer de carte

**Enregistre et ferme tes documents** : si l'écran se fige, ce qui n'est pas enregistré est perdu.

```bash
smokyctl gpu standard --maintenant
```

La commande demande de taper « oui », puis affiche chaque étape. SMOKY vérifie tout une seconde fois, allume la carte,
la fait détecter et attend son pilote. Compte 5 à 30 secondes en temps normal, 2 minutes et demie au maximum. L'écran
peut clignoter une fois.

- **« FIN ok »** : c'est réussi. Rouvre les jeux et lanceurs déjà ouverts pour qu'ils voient la carte.
- **« FIN échec : rien n'a changé »** : une condition manquait. Corrige-la, puis réessaie. Le choix Standard est
  quand même enregistré pour le prochain démarrage ; pour l'annuler : `smokyctl gpu eco`.
- **« FIN échec … redémarre »** : enregistre ton travail et redémarre. SMOKY refuse un deuxième essai avant.

### 5. Vérifier

```bash
sudo smokyctl gpu diagnostic
```

Relance-la une minute après, sans rien ouvrir : la carte doit être en « veille suspended ». Si elle reste « active »,
elle use la batterie (4,4 W mesurés carte allumée au repos) : redémarre et envoie-moi le résultat.

Refais ensuite la mesure de l'étape 3, en remplaçant « Éco » par « Standard » dans le texte affiché. **Si les deux
nombres sont proches, Éco ne sert plus à rien et tu peux rester en Standard.** Ouvre enfin un jeu, puis mets le PC en
veille et réveille-le : les deux doivent marcher comme d'habitude.

### 6. M'envoyer

- les deux relevés `sudo smokyctl gpu diagnostic` et les deux consommations ;
- `sudo cat /var/lib/smoky/gpu-chaud.log` (les étapes et leur durée) ;
- `journalctl -k -b --since "1 hour ago" | grep -iE "nvrm|nvidia|pci|aer"` (messages du noyau).

### Revenir en Éco

`smokyctl gpu eco`, puis redémarre.

## Si l'écran reste noir ou figé

1. **Attends 3 minutes.** Toutes les étapes ont une durée maximale.
2. Appuie sur **Ctrl + Alt + F3**. Si un écran de texte apparaît, connecte-toi et tape `sudo systemctl reboot`.
3. Sinon, **garde le bouton d'alimentation appuyé** jusqu'à l'extinction (10 à 15 secondes), attends 10 secondes et
   rallume. Le PC démarre en mode Standard, par le chemin habituel.
4. Si l'écran reste noir **après** ce redémarrage, appuie sur **Ctrl + Alt + F3**, connecte-toi, tape
   `smokyctl gpu eco`, puis `sudo systemctl reboot`.
5. Envoie-moi `sudo cat /var/lib/smoky/gpu-chaud.log` : sa dernière ligne dit où ça s'est arrêté.

Choisir l'ancienne version dans le menu de démarrage n'aide pas ici : le mode de la carte est gardé par le
micrologiciel ASUS, pas par SMOKY OS.

## L'étude

### Ce que font les réglages ASUS (noyau 7.2.15, `asus-armoury.c`)

- **`dgpu_disable`** : le noyau refuse de couper la carte si l'écran est en Ultimate, puis appelle le micrologiciel.
  Il ne vérifie pas si la carte est utilisée et ne relance pas la détection PCI. Une version plus récente refuse
  aussi quand la carte est allumée (« Cannot disable dGPU when it is in use »).
- **`egpu_enable`** : le noyau exige que le câble soit détecté et que l'écran ne soit pas en Ultimate, appelle le
  micrologiciel, puis relance la détection. Le code prévient que, sur certains modèles, activer le XG Mobile avec la
  carte interne encore active, ou coupée sans avoir redémarré, met **les deux cartes en panne** avec des erreurs PCI
  irrécupérables. Il prévoit aussi une activation partielle, avec un redémarrage « fortement conseillé ».

### Éco → Standard : défendable, à la demande

- Pour : personne ne tient la carte ; la même suite (réglage, puis détection PCI) marche déjà sur le Z13 au démarrage.
  KWin 6.8 sait ajouter une carte en cours de session (`DrmBackend::handleUdevEvent`).
- Contre : au démarrage, aucune session n'est ouverte. Un blocage de KWin à l'ajout d'une carte a été signalé avec le
  pilote nouveau, et sur un Flow X16 le pilote NVIDIA s'est bloqué 2 fois sur 3 quand il se chargeait juste après une
  bascule du XG Mobile. SMOKY attend donc 2 secondes avant la détection. C'est une marge de prudence, pas une mesure.
- Garde-fous : toutes les conditions vérifiées deux fois, fichiers forcés sur le disque avant, durée maximale à chaque
  étape, une seule tentative par démarrage, service séparé de `smokyd` pour que ventilateurs et modes continuent.
- SMOKY **ne sait pas** si un document n'est pas enregistré : il demande seulement une confirmation.
- Après un échec, SMOKY ne recoupe pas la carte : ce serait un retrait, la partie dangereuse.

### Standard → Éco : refusé

- Le pilote NVIDIA attend dans `nv_pci_remove` tant que la carte est ouverte (« We can't return from this function
  without corrupting state »), avec le verrou PCI du noyau. Un processus dans cet état ne peut pas être arrêté. C'est
  arrivé à un utilisateur de KDE sur un TUF A16 : arrêt impossible, il a fallu couper le courant.
- KWin peut garder la carte ouverte (bugs KDE 496738 et 521814), et vérifier avant ne suffit pas : un programme peut
  l'ouvrir entre la vérification et le retrait.
- Le gain est faible : en Standard, la carte a dormi 120 secondes sur 120 (Z13, v1.11), alimentation coupée (D3cold).

### XG Mobile : refusé

| Méthode | Ce qui est connu |
| --- | --- |
| Fermer la session, décharger les pilotes, basculer (`supergfxctl`) | Gel complet à chaque fois avec le pilote ouvert 615 sur un Flow X16 (dernière ligne : `nvidia-modeset: Unloading`). `supergfxctl` est abandonné. |
| Écrire `egpu_enable` après avoir détaché la carte | Redémarrage brutal immédiat, dans les deux sens (Flow X16). |
| Réinitialiser le bus, couper puis rétablir le lien PCI, basculer (Asus GPU Tray) | Marche sur deux Flow **AMD** (X16 et X13), en 40 secondes. Jamais essayé sur Intel. |

La troisième méthode ne convient pas au Z13 de Smoky :

1. Elle coupe le lien avec `setpci`. **Secure Boot l'interdit** : le noyau verrouillé refuse les écritures dans la
   configuration PCI (`pci_write_config`, `LOCKDOWN_PCI_ACCESS`). Désactiver Secure Boot pour cela est exclu.
2. Pour garder la session ouverte, KWin ne doit jamais utiliser la carte NVIDIA : les écrans branchés sur le XG Mobile
   resteraient noirs, alors que SMOKY les gère aujourd'hui.
3. En fermant la session, on perd l'intérêt : les applications se ferment comme pour un redémarrage, et le
   micrologiciel met toujours environ 25 secondes à basculer (mesuré au démarrage). On ne gagnerait que l'arrêt et le
   démarrage du système.

**Ne jamais ouvrir le verrou du câble pendant que le XG Mobile est actif** : sur le Flow X16, la carte disparaît en
0,1 à 1 seconde, le pilote se bloque et seul un redémarrage forcé la fait revenir.

Ce qui ferait changer d'avis : une procédure dans le noyau lui-même, ou un essai réussi sur un Z13 Intel avec Secure
Boot. `sudo smokyctl gpu diagnostic`, lancé en Standard puis en XG Mobile, relève le port, sa réinitialisation et les
emplacements à chaud nécessaires pour en juger.

### Sources

- Noyau 7.2.15 : [asus-armoury.c](https://github.com/gregkh/linux/blob/v7.2.15/drivers/platform/x86/asus-armoury.c),
  [asus-wmi.c](https://github.com/gregkh/linux/blob/v7.2.15/drivers/platform/x86/asus-wmi.c),
  [pci-sysfs.c](https://github.com/gregkh/linux/blob/v7.2.15/drivers/pci/pci-sysfs.c) ; version en développement :
  [asus-armoury.c](https://github.com/torvalds/linux/blob/master/drivers/platform/x86/asus-armoury.c)
- Pilote NVIDIA ouvert : [nv-pci.c](https://github.com/NVIDIA/open-gpu-kernel-modules/blob/main/kernel-open/nvidia/nv-pci.c)
- KWin 6.8 : [drm_backend.cpp](https://github.com/KDE/kwin/blob/Plasma/6.8/src/backends/drm/drm_backend.cpp)
- [supergfxctl](https://gitlab.com/asus-linux/supergfxctl) (README, `src/actions.rs`)
- Asus GPU Tray : [README](https://github.com/jkocon/Asus_GPU_Tray),
  [explication technique](https://github.com/jkocon/Asus_GPU_Tray/blob/main/docs/how-it-works.md)
- [asusctl, ticket 344](https://github.com/OpenGamingCollective/asusctl/issues/344) : blocage au retrait, avec KDE
- [GHelper-Linux, ticket 1](https://github.com/Bansaidnes/GHelper-Linux/issues/1) : XG Mobile à chaud sur un Flow X13 AMD
- Bugs KDE [496738](https://bugs.kde.org/show_bug.cgi?id=496738), [521814](https://bugs.kde.org/show_bug.cgi?id=521814),
  [511618](https://bugs.kde.org/show_bug.cgi?id=511618) : lus dans des résumés de recherche seulement, pages non ouvertes
