# Autonomie et jeu : ce qui est réglé, ce qui reste à mesurer

État à la v1.28. Aucun gain n'est chiffré ici sans mesure sur le Z13 : « attendu » vient d'une source, « à mesurer » attend Smoky.

## Appliqué en v1.28

| Changement | Cause | Source | Retour arrière |
|---|---|---|---|
| BEAST rend ses réglages (profil d'énergie, ventilateurs, PL1) pendant la veille | trois veilles en BEAST : 7-8 % de S0ix ; SECTEUR 99 %, SILENT 100 % | mesures du Z13 | `veille_calme=0` dans `/etc/smoky/smokyd.conf` |
| Régulateur : pas de limite sous 26 W consommés | 90-94 °C pour 16,7 à 23 W, un cœur à 4,9 GHz : la limite plancher (28 W) n'agissait pas | rapport du 24 déc. | `temp_max=0` coupe tout le régulateur |
| Réglages ASUS relus toutes les 30 s ou après une commande | 5 ms de processeur par lecture, 17 ms par relevé | rapport du 24 déc. | version précédente |
| `vm.swappiness = 100` | tuned met 10 en « performance » : valeur pour un disque, pas pour un zram | noyau, `sysctl/vm.rst` | `/etc/sysctl.d/90-local.conf` avec `vm.swappiness = 60` |
| tuned : boucle de 60 s au lieu de 1 s | réveil inutile, les réglages dynamiques sont coupés | commentaire de `tuned-main.conf` | remettre `sleep_interval = 1` et `update_interval = 10` |
| Synchros, sauvegarde et mises à jour Flatpak dans `background.slice` | elles disputaient le processeur à égalité avec le jeu | `systemd.special(7)`, CPUWeight 30 contre 100 | `systemctl --user edit <service>` |

### Veille : ce que BEAST change par rapport à SECTEUR

| Réglage | SECTEUR | BEAST | Suspect ? |
|---|---|---|---|
| Gouverneur, EPP | powersave, balance_performance | performance, performance | oui |
| `min_perf_pct` | non imposé | 100 | oui |
| Profil de la plateforme (micrologiciel) | balanced | performance | oui |
| Ventilateurs | arrêtés à froid | 20 % au minimum | oui |
| PL1 | 35 W | usine | peu probable |
| Limite de la RTX | usine | maximum, refusée par le pilote | non |

La cause exacte n'est **pas** isolée : le correctif rend tout d'un coup. Réserve : pendant la veille du 23 déc. à 17 h 06, un jeu tournait
un quart d'heure plus tôt. L'écran sur la RTX semble hors de cause : la veille suivante, à 99 %, suit apparemment sans redémarrage.

## Pistes, de la plus utile à la moins utile

Les commandes ne font que lire, sauf mention contraire.

1. **Veille en BEAST.** Choisir BEAST, dormir au moins 20 min, puis `journalctl -t smoky-veille | tail -3`.
   Réussi : au moins 90 % de veille matérielle et « réglages au coucher : balanced/powersave ». Raté avec ces réglages : la cause est ailleurs.
2. **RTX éveillée.** Écran branché sur le hub, puis débranché 5 min : un rapport `/usr/libexec/smoky/diag` à chaque fois, rubrique
   « Cartes graphiques ». Si DP-1 est « NVIDIA », c'est normal : la carte affiche l'écran. Essayer alors l'autre port USB-C du Z13.
3. **« Performance » ou « Équilibré » en jeu.** Même scène, `/usr/libexec/smoky/mesure-jeu 120` avec chaque profil (icône de la batterie).
   En performance, le noyau tient les cœurs actifs au maximum (`pm/intel_pstate.rst`). Garder Équilibré s'il donne autant d'images
   et moins de chaleur.
4. **Plafond de fréquence en SECTEUR.** Le turbo d'un seul cœur (4,9 GHz) fait les pointes à 94 °C. Essai **qui modifie** un réglage,
   perdu au redémarrage : `sudo sh -c 'echo 85 > /sys/devices/system/cpu/intel_pstate/max_perf_pct'` (100 pour revenir), puis
   `/usr/libexec/smoky/thermique 60` avant et après, même page web. Réussi : sous 90 °C, sans bridage ni lenteur ressentie. Non appliqué :
   cela ralentit aussi les tâches courtes, et un jeu limité par un cœur ; il faudrait le lever en jeu et en BEAST.
5. **Mémoire en jeu.** Après 2 h de jeu, rubrique « Poids du système ». zram au plus fort au-dessus de 6 Go : essayer zstd ou un zram plus
   grand. Beaucoup de récupérations directes ou de kswapd rendormi trop tôt : monter `watermark_scale_factor`. Le 24 déc. : 0 octet utilisé.
6. **Autonomie de base.** Sur batterie, en SILENT, PC au repos : `/usr/libexec/smoky/autonomie 15` (15 min). Regarder C10, les réveils
   et les liaisons PCIe sans L1. Beaucoup de `kworker` : essayer `workqueue.power_efficient=1`, option du noyau.
7. **thermald et intel_lpmd.** Actifs en même temps que smokyd et tuned. Rubrique « Énergie » : comparer les limites MMIO avant et après 10 min
   de charge. Si elles ne bougent jamais, les deux sont candidats au retrait. Pas avant : thermald protège aussi de la chaleur.
8. **Standard ou Ultimate en jeu.** En Ultimate, le bureau occupe aussi les 4 Go de mémoire vidéo : comparer `memory.used` dans le rapport.

## Déjà en place

ntsync, cache de shaders NVIDIA de 10 Gio, `max_map_count` à 1048576, THP `madvise`, veille profonde de la RTX, nvidia-powerd et
ModemManager sous condition, mises à jour sur secteur et hors jeu, synchros en pause en jeu, Baloo suspendu sur batterie, décodage vidéo de
Firefox sur Intel, smokyd espacé au repos, 60 Hz sur batterie. Économie d'énergie du Wi-Fi : active par défaut dans Fedora.

## Écarté

- **`rcu_lazy`** : pas compilé dans le noyau de Fedora, et le noyau est figé.
- **Forcer l'ASPM** : le noyau avertit de blocages possibles ; la veille à 99-100 % suggère que les liaisons descendent déjà.
- **`page-cluster`** : sans effet, le noyau saute la lecture anticipée pour un zram.
- **`split_lock_mitigate=0`** : protection contre un déni de service ; aucun programme ralenti au 24 déc.
- **Ordonnanceurs `sched_ext`** : absents de l'image, aucun besoin mesuré.
- **PL2 fixe** : mesurée le 19 déc., pas de gain net.
