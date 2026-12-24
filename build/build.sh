#!/usr/bin/env bash
# SMOKY OS — réglages appliqués pendant la construction de l'image (jamais sur le PC lui-même).
set -euxo pipefail

FEDORA=$(rpm -E %fedora)
SMOKY_VERSION=${SMOKY_VERSION:-locale}

# 1. Pas d'asusctl ni de supergfxctl : SMOKY Helper (smokyd + fenêtre) parle directement au
#    noyau, comme G-Helper sous Windows. PySide6 sert à la fenêtre SMOKY Helper.
#    --skip-unavailable seulement pour les paquets facultatifs.
#    La base Universal Blue fournit déjà supergfxctl : on le retire, sinon son service
#    se battrait avec smoky-boot pour piloter les cartes graphiques.
for pkg in supergfxctl asusctl; do
  if rpm -q "$pkg" >/dev/null 2>&1; then dnf5 -y remove "$pkg"; fi
done
systemctl mask supergfxd.service asusd.service 2>/dev/null || true
dnf5 -y install python3-pyside6 plymouth-plugin-script
# v1.17 : recherche SMOKY (greffon KRunner) : PyGObject, la bibliothèque D-Bus la plus légère. PySide6 ne sait pas
# renvoyer a(sssida{sv})
dnf5 -y install python3-gobject-base
# Pas de maliit-keyboard : KWin lance plasma-keyboard (kwinrc, InputMethod), SDDM Qt Virtual Keyboard ; il amenait
# environ 85 autres paquets Qt5/KF5 (≈ 186 Mio) dans la couche SMOKY, téléchargés à chaque version pour rien.
dnf5 -y install --skip-unavailable powertop grub2-tools-extra efibootmgr usbutils pciutils qt6-qtvirtualkeyboard poppler-utils qt6-qtpdf
# v1.01 : dictionnaire français du clavier tactile de Plasma (plasma-keyboard : « Hunspell dictionary is missing
# for fr_FR » mesuré sur le Z13 le 20 déc.) → suggestions de mots en français en mode tablette
dnf5 -y install --skip-unavailable hunspell-fr
dnf5 -y install --skip-unavailable kdialog   # boîtes « choisir un fichier » d'Ounce2NX (sinon chemins à taper)
# v1.20 : VPN d'université (Cisco AnyConnect, GlobalProtect, Fortinet : openconnect ; et OpenVPN) dans les réglages réseau de
# Plasma : un greffon NetworkManager ne peut pas venir de Flathub. Environ 10 Mo installés (paquets équivalents d'Ubuntu 24.04),
# rien si la base les a déjà (la ligne « rpm -q » le dit dans le journal). WireGuard est déjà dans NetworkManager.
rpm -q plasma-nm-openconnect plasma-nm-openvpn || true
dnf5 -y install --skip-unavailable --setopt=install_weak_deps=False plasma-nm-openconnect plasma-nm-openvpn \
  || echo "AVERTISSEMENT : greffons VPN absents de l'image"
# v1.14 : police à empattements des formules de SMOKY Notes (Noto Serif d'abord, repli DejaVu/Liberation)
dnf5 -y install --skip-unavailable google-noto-serif-vf-fonts
python3 -c "import PySide6.QtQuick" # la fenêtre ne s'ouvrirait pas sans ça

# Applis tierces
#   - rclone + secret-tool : SMOKY NAS (synchro avec un NAS UGREEN en SMB, mot de passe dans le trousseau)
#   - Steam : paquet RPM Fusion (le mieux avec le pilote NVIDIA et le XG Mobile). Si ça échoue ici,
#     l'image se construit quand même et Steam vient de Flathub au premier démarrage (smoky-applis).
#   - Epic Games Launcher : AppImage officielle d'Epic, téléchargée au 1er lancement (smoky-epic) ; le Flatpak est retiré. Claude Code : installateur
#     officiel d'Anthropic, pour le compte, au premier lancement (smoky-claude).
dnf5 -y install --skip-unavailable rclone libsecret samba-client fuse fuse-libs gdisk   # fuse : AppImage officielle d'Epic ; gdisk : retrait de Bazzite
if dnf5 -y install "https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-${FEDORA}.noarch.rpm" \
                   "https://mirrors.rpmfusion.org/nonfree/fedora/rpmfusion-nonfree-release-${FEDORA}.noarch.rpm" \
   && dnf5 -y install steam steam-devices; then
  echo "SMOKY : Steam (RPM Fusion) inclus"
  # Steam s'ouvre par smoky-jeu, qui prépare les jeux pour le préréglage choisi dans Helper (v1.22), puis lance /usr/bin/steam
  sed -i -E 's#^Exec=(/usr/bin/)?steam( |$)#Exec=/usr/bin/smoky-jeu steam\2#' /usr/share/applications/steam.desktop
else
  echo "SMOKY : Steam RPM indisponible ici → installé depuis Flathub au premier démarrage"
fi
# Langues de glibc : français et anglais suffisent (C.UTF-8 est dans glibc-common). « glibc-all-langpacks »
# (227 Mio, toutes les langues du monde) est ensuite retiré par apps.py, seulement si ces deux paquets sont bien là.
dnf5 -y install glibc-langpack-fr glibc-langpack-en || echo "AVERTISSEMENT : langues fr/en absentes → toutes les langues gardées"
command -v rclone >/dev/null   # SMOKY NAS n'a pas de sens sans rclone
# OmniRCM (github.com/DefenderOfHyrule/OmniRCM, GPL-3.0) : injecteur de payloads pour Nintendo Switch en mode RCM.
# Binaire Linux x64 autonome publié par l'auteur ; la règle udev et le groupe sont fournis par SMOKY (le bouton
# « Setup udev » de l'appli n'est donc pas nécessaire : il passerait par sudo pour écrire dans /etc).
# Sécurité (chaîne d'approvisionnement) : version ET empreinte SHA-256 figées, comme les coins arrondis. Un binaire
# remplacé en amont (compte de l'auteur piraté, fichier republié) fait échouer la construction au lieu d'entrer
# dans l'image signée. Empreinte relevée le 19 déc. 2026 sur la release v1.1.1. Nouvelle version : changer les
# deux lignes ensemble (sha256sum du fichier téléchargé depuis la page de release de l'auteur).
OMNIRCM_VERSION=1.1.1
OMNIRCM_SHA256=66c6a0295db8525e8bee045e9a63467cddca297812cd1539de8b03acfe592d39
mkdir -p /usr/lib/omnircm
curl -fL --proto =https --proto-redir =https --tlsv1.2 --retry 3 --connect-timeout 30 -o /usr/lib/omnircm/OmniRCM \
  "https://github.com/DefenderOfHyrule/OmniRCM/releases/download/v${OMNIRCM_VERSION}/OmniRCM-linux-x64"
echo "${OMNIRCM_SHA256}  /usr/lib/omnircm/OmniRCM" | sha256sum -c -
chmod 0755 /usr/lib/omnircm/OmniRCM
ln -sf /usr/lib/omnircm/OmniRCM /usr/bin/omnircm
# Empreintes gardées dans l'image : « sha256sum -c /usr/share/smoky/tiers.sha256 » les revérifie sur le PC.
mkdir -p /usr/share/smoky
echo "${OMNIRCM_SHA256}  /usr/lib/omnircm/OmniRCM" > /usr/share/smoky/tiers.sha256
# Prism (github.com/FortoGraphy/prism-download-manager, MIT) : gestionnaire de téléchargements (connexions
# multiples, reprise, torrents, vidéos via yt-dlp). RPM officiel de l'auteur, version fixée : une nouvelle
# version passe par une nouvelle image (rollback possible), pas par l'auto-mise à jour de l'appli.
# Sécurité : RPM installé hors dépôt (dnf ne contrôle aucune signature) et ses scripts d'installation tournent
# en root pendant la construction → empreinte SHA-256 figée (relevée le 19 déc. 2026), vérifiée AVANT dnf.
PRISM_VERSION=1.3.4
PRISM_SHA256=238d47da3f0513f08914ebe55afdb8c51789953e68de6b380e9f14a4fcc41387
curl -fL --proto =https --proto-redir =https --tlsv1.2 --retry 3 --connect-timeout 30 -o /tmp/prism.rpm \
  "https://github.com/FortoGraphy/prism-download-manager/releases/download/v${PRISM_VERSION}/Prism-${PRISM_VERSION}-1.x86_64.rpm"
echo "${PRISM_SHA256}  /tmp/prism.rpm" | sha256sum -c -
dnf5 -y install /tmp/prism.rpm
rm -f /tmp/prism.rpm
command -v prism >/dev/null
# udev-hid-bpf : charge les correctifs HID-BPF (clavier Inateck KB01105 au descripteur coupé)
dnf5 -y install udev-hid-bpf
command -v udev-hid-bpf >/dev/null

# Démarrage de session : « NVIDIA X Server Settings » (réglages X11) échoue à chaque connexion sous Wayland
# (vu dans le rapport de diagnostic du Z13) → retiré du démarrage automatique ; l'appli reste installée.
rm -f /etc/xdg/autostart/nvidia-settings-load.desktop /usr/share/autostart/nvidia-settings-load.desktop
# NVIDIA Persistence Daemon : fait pour les serveurs de calcul. Sur un portable il garde le pilote ouvert
# (la carte dort moins) et, en mode Éco, il échoue 6 fois par démarrage (diagnostic du Z13) → désactivé.
systemctl disable nvidia-persistenced.service 2>/dev/null || true

# 1b. Polices du menu de démarrage SMOKY (GRUB ne lit que son propre format .pf2).
#     Sans elles, custom.cfg garde le menu texte habituel : jamais de menu cassé.
police=/usr/share/fonts/smoky/Inter-Medium.ttf    # typo SMOKY : Inter, comme la maquette
[[ -f "$police" ]] || police=/usr/share/fonts/smoky/Nunito-SemiBold.ttf
[[ -f "$police" ]] || police=$(fc-match -f '%{file}' 'Noto Sans:style=Regular' 2>/dev/null || true)
if command -v grub2-mkfont >/dev/null && [[ -f "$police" ]]; then
  for taille in 16 20; do
    grub2-mkfont -n Smoky -s "$taille" -o "/usr/share/smoky/grub/themes/smoky/smoky-$taille.pf2" "$police"
  done
else
  echo "AVERTISSEMENT : polices du menu de démarrage non générées (menu texte)"
fi
chmod 0755 /usr/libexec/smoky/grub-sync /usr/libexec/smoky/animations /usr/libexec/smoky/appliquer-theme /usr/libexec/smoky/police /usr/libexec/smoky/maj /usr/libexec/smoky/sante /usr/libexec/smoky/purger-qmlcache /usr/libexec/smoky/thermique /usr/libexec/smoky/retirer-bazzite /usr/libexec/smoky/applis /usr/libexec/smoky/diag /usr/libexec/smoky/reveils /usr/libexec/smoky/unites-connues /usr/libexec/smoky/autonomie

# 2. Droits : la fenêtre et le lanceur sont exécutables
chmod 0755 /usr/bin/smoky-eduroam /usr/bin/smoky-sauvegarde /usr/libexec/smoky/recherche
chmod 0755 /usr/bin/smoky-visionneuse /usr/bin/smoky-fichiers /usr/bin/smoky-campus /usr/bin/smoky-planner /usr/bin/smoky-notes /usr/bin/smoky-nas /usr/bin/smoky-helper /usr/libexec/smoky-helper/smoky_helper.py
gtk-update-icon-cache -f /usr/share/icons/hicolor 2>/dev/null || true
gtk-update-icon-cache -f /usr/share/icons/Smoky 2>/dev/null || true
fc-cache -f /usr/share/fonts/smoky   # typo SMOKY : Inter + Unbounded (maquette), Nunito (classique), OFL
# Module QML « Smoky » visible aussi par Plasma (widgets du bureau)
qmldir=$(qtpaths6 --query QT_INSTALL_QML 2>/dev/null || echo /usr/lib64/qt6/qml)
ln -sfn /usr/lib/smoky-ui/qml/Smoky "$qmldir/Smoky"
update-desktop-database /usr/share/applications 2>/dev/null || true
update-mime-database /usr/share/mime 2>/dev/null || true      # v1.20 : fichiers .eap-config (Wi-Fi eduroam)

# 3. Services : smoky-boot (mode graphique au démarrage) et smokyd (moteur de SMOKY Helper)
systemctl enable smoky-boot.service smokyd.service smoky-grub.service smoky-veille-calme.service
# Mises à jour : SMOKY télécharge et prépare (smoky-maj-auto.timer), mais ne redémarre jamais tout seul.
# bootc-fetch-apply-updates redémarre le PC sans prévenir : désactivé.
systemctl enable smoky-maj-auto.timer
# Démarrage surveillé : retour automatique à la version précédente si une mise à jour ne démarre pas
systemctl enable smoky-sante.timer
# Contrôle du disque (btrfs scrub), une fois par mois, chargeur branché et hors jeu
systemctl enable smoky-scrub.timer
systemctl mask bootc-fetch-apply-updates.timer 2>/dev/null || true
# Notifications (XG Mobile détecté → BEAST), lancées dans chaque session graphique
systemctl --global enable smoky-notify.service smoky-qmlcache.service smoky-nas-sync.timer
systemctl enable smoky-applis.timer      # lance smoky-applis.service 2 min après le démarrage
# v1.18 : pare-feu, zone « Smoky » par défaut (celle de Fedora laisse entrer les ports 1025 à 65535). Dans /etc : ostree garde
# un choix de Smoky (firewall-cmd --set-default-zone=…) et n'applique cette valeur que si le fichier n'a jamais été changé.
sed -i 's/^DefaultZone=.*/DefaultZone=Smoky/' /etc/firewalld/firewalld.conf

# v1.28 : tuned (profils d'énergie) garde une boucle qui se réveille chaque seconde pour rien. Son fichier de réglages le dit : « higher number means
# lower overhead but longer response time ». Cette attente ne sert qu'aux réglages dynamiques, coupés par défaut
# (dynamic_tuning = 0) : un changement de profil l'interrompt tout de suite. Dans /etc : un choix de Smoky y est gardé.
if [[ -f /etc/tuned/tuned-main.conf ]]; then
  sed -i -E 's/^(sleep_interval|update_interval)[[:space:]]*=.*/\1 = 60/' /etc/tuned/tuned-main.conf
fi

# 4. Nom du système : le menu de démarrage et « À propos » afficheront SMOKY OS.
#    ID=fedora est gardé exprès : les outils de Fedora en dépendent.
sed -i \
  -e 's/^NAME=.*/NAME="SMOKY OS"/' \
  -e "s/^PRETTY_NAME=.*/PRETTY_NAME=\"SMOKY OS 1.27 (Fedora ${FEDORA})\"/" \
  -e '/^VARIANT=/d' -e '/^VARIANT_ID=/d' \
  /usr/lib/os-release
{
  echo 'VARIANT="SMOKY"'
  echo 'VARIANT_ID=smoky'
  echo "SMOKY_VERSION=\"${SMOKY_VERSION}\""
} >> /usr/lib/os-release

# 5. Écran de connexion SMOKY : SDDM + thème « smoky » (/etc/sddm.conf.d/zz-smoky.conf).
#    Fedora 44 utilise Plasma Login Manager, figé sur Breeze : on le garde installé (secours) mais
#    c'est SDDM qui devient le gestionnaire de connexion. Retour arrière : version précédente au démarrage.
dnf5 -y install sddm qt6-qtvirtualkeyboard
dnf5 -y install --skip-unavailable sddm-wayland-plasma
if [[ -f /etc/sddm.conf ]]; then sed -i '/^Current=/d' /etc/sddm.conf; fi
systemctl disable plasmalogin.service 2>/dev/null || true
systemctl enable --force sddm.service

# 6. Écran de démarrage SMOKY, puis image de démarrage (initramfs) refaite pour l'inclure
plymouth-set-default-theme smoky
# Dans une image bootc, /root pointe vers /var/roothome, qui n'existe pas pendant la
# construction : sans ce dossier, dracut échoue en silence et le thème n'est pas inclus.
mkdir -p /var/roothome
# Pilote NVIDIA chargé après l'initrd, pas dedans : l'écran du Z13 est sur le GPU Intel, et en mode Éco
# la carte est absente → l'initrd perdait ~7 s à essayer (« modprobe nvidia_drm : No such device »,
# diagnostic du Z13). Le pilote se charge ensuite normalement depuis le système (udev).
for f in /usr/lib/dracut/dracut.conf.d/*.conf /etc/dracut.conf.d/*.conf; do
  [[ -f "$f" ]] && grep -q 'force_drivers.*nvidia' "$f" || continue
  echo "SMOKY : pilotes NVIDIA retirés de force_drivers dans $f"
  sed -i -E '/force_drivers/ s/\bnvidia[a-z_]*\b//g' "$f"
done
# amdgpu aussi : chargé de force à l'étape dracut-pre-udev (force_drivers de l'image de base), c'est
# le plus gros module du noyau ; le Z13 n'a pas de carte AMD. Cette étape prenait 5 s (3,4 s de calcul)
# et l'écran de démarrage ne peut s'afficher qu'après elle (diagnostic et vidéo du 14 déc.).
for f in /usr/lib/dracut/dracut.conf.d/*.conf /etc/dracut.conf.d/*.conf; do
  [[ -f "$f" ]] && grep -qE 'force_drivers.*(amdgpu|radeon)|rd\.driver\.pre=(amdgpu|radeon)' "$f" || continue
  echo "SMOKY : amdgpu/radeon retirés du chargement forcé dans $f"
  sed -i -E '/force_drivers|rd\.driver\.pre/ { s/\b(amdgpu|radeon)\b//g; s/rd\.driver\.pre=( |$)/\1/g }' "$f"
done
cat > /usr/lib/dracut/dracut.conf.d/99-smoky-nvidia-tard.conf <<'EOF'
# SMOKY OS : pas de pilote NVIDIA ni nouveau dans l'initrd (chargés plus tard, depuis le système),
# ni amdgpu/radeon (pas de carte AMD sur le Z13 ; chargés depuis le système si un jour il y en a une)
omit_drivers+=" nvidia nvidia_drm nvidia_modeset nvidia_uvm nvidia_peermem nouveau amdgpu radeon "
EOF
noyaux=0
for vmlinuz in /usr/lib/modules/*/vmlinuz; do
  [[ -f "$vmlinuz" ]] || continue
  kver=$(basename "$(dirname "$vmlinuz")")
  DRACUT_NO_XATTR=1 dracut --no-hostonly --kver "$kver" --reproducible --zstd --add "ostree plymouth btrfs" \
    -f "/usr/lib/modules/$kver/initramfs.img"
  # Liste complète d'abord (un « grep -q » en direct coupe lsinitrd, et pipefail le compte en échec)
  contenu=$(lsinitrd "/usr/lib/modules/$kver/initramfs.img")
  grep "plymouth/themes/smoky" <<<"$contenu" || true
  grep -q "plymouth/themes/smoky/smoky.script" <<<"$contenu" \
    || { echo "ERREUR : thème SMOKY absent de l'image de démarrage ($kver)"; exit 1; }
  # disque SMOKY sur plusieurs partitions (après retrait de Bazzite) : l'initrd doit les réunir avant de monter
  grep -q "64-btrfs.rules" <<<"$contenu" && grep -qE "(usr/s?bin/)btrfs$" <<<"$contenu" \
    || { echo "ERREUR : prise en charge btrfs multi-partitions absente de l'image de démarrage ($kver)"; exit 1; }
  grep -E '/nvidia[a-z_-]*\.ko' <<<"$contenu" && echo "ATTENTION : pilote NVIDIA encore dans l'initrd ($kver)" || true
  grep -E '/amdgpu\.ko' <<<"$contenu" && echo "ATTENTION : amdgpu encore dans l'initrd ($kver)" || true
  chmod 0600 "/usr/lib/modules/$kver/initramfs.img"
  noyaux=$((noyaux + 1))
done
[[ "$noyaux" -ge 1 ]] || { echo "ERREUR : aucun noyau trouvé"; exit 1; }

# 6 ter. Coins arrondis : l'effet n'est gardé que si KWin n'a pas changé depuis sa compilation
if [[ -f /usr/share/smoky/coins-arrondis.kwin ]]; then
  if [[ "$(rpm -q --qf '%{VERSION}-%{RELEASE}' kwin)" != "$(cat /usr/share/smoky/coins-arrondis.kwin)" ]]; then
    echo "SMOKY : KWin a changé depuis la compilation des coins arrondis → effet retiré"
    find /usr/lib64/qt6/plugins -name 'kwin4_effect_shapecorners*' -delete
    rm -f /usr/share/smoky/coins-arrondis.kwin
  fi
fi

# 6 bis. Applications de base : retirer / cacher / renommer (build/apps.py, décisions journalisées)
python3 /tmp/apps.py
update-desktop-database /usr/share/applications 2>/dev/null || true

# 6 ter. Icônes de la barre (Wi-Fi, son, batterie…) : celles de Breeze sombre, blanches et unies comme sur
# la maquette.

# 6 quater. Python des applis SMOKY précompilé : /usr est en lecture seule, donc Python ne peut pas garder ses .pyc et
# recompilait tout à chaque ouverture. « unchecked-hash » : ostree remet les dates à zéro, un .pyc daté serait refusé.
python3 -m compileall -q -f --invalidation-mode unchecked-hash /usr/lib/smoky-* /usr/libexec/smoky-helper
# Même chose pour les paquets ajoutés ou mis à jour par dnf (PySide6, et tout Python quand la base le met à jour) : leur
# .pyc porte la date du .py, qu'ostree remet à zéro ; Python recompilait donc ses bibliothèques à chaque lancement (≈ 0,3 s
# pour importer PySide6, mesuré). Seul le drapeau « sans contrôle de date » change (un octet), et seulement si le .pyc
# correspond bien à son .py (même taille ; même date, ou date déjà mise à zéro par ostree). Déjà à la date zéro : rien à faire.
python3 -I - /usr/lib /usr/lib64 /usr/libexec /usr/share <<'PYC'
import importlib.util, os, sys
n = dict.fromkeys(("convertis", "déjà bons", "périmés", "autres"), 0)
for racine in sys.argv[1:]:
    for dossier, _, noms in os.walk(racine):
        if os.path.basename(dossier) != "__pycache__":
            continue
        for nom in noms:
            if not nom.endswith(".pyc"):
                continue
            pyc = os.path.join(dossier, nom)
            source = os.path.join(os.path.dirname(dossier), nom.split(".")[0] + ".py")
            try:
                with open(pyc, "rb") as f:
                    tete = f.read(16)
                st = os.stat(source)
            except OSError:
                n["autres"] += 1; continue
            if len(tete) < 16 or tete[:4] != importlib.util.MAGIC_NUMBER:
                n["autres"] += 1; continue
            drapeaux, date, taille = (int.from_bytes(tete[i:i + 4], "little") for i in (4, 8, 12))
            if drapeaux or date == 0:
                n["déjà bons"] += 1
            elif taille != st.st_size & 0xFFFFFFFF or int(st.st_mtime) & 0xFFFFFFFF not in (0, date):
                n["périmés"] += 1
            else:
                with open(pyc, "r+b") as f:
                    f.seek(4); f.write(b"\x01")
                n["convertis"] += 1
print("SMOKY : bibliothèques Python précompilées :", ", ".join(f"{v} {k}" for k, v in n.items()))
PYC

# Les paquets ajoutés ci-dessus viennent des dépôts du jour : Qt, PySide6 et Plasma doivent rester d'une même version
bash /tmp/maj-paquets.sh verifier

# 6 quinquies. Secure Boot : noyau et pilote NVIDIA signés par la clé enregistrée dans le Z13, sinon pas d'image.
# En dernier : rien ne touche plus au noyau ni aux modules après ce contrôle.
command -v openssl >/dev/null || dnf5 -y install openssl
python3 -I /tmp/signatures.py --cle /tmp/ublue-noyau.pem --sbverify /tmp/sbverify --trace /usr/share/smoky/noyau-signe.json

# 7. Ménage
dnf5 clean all
rm -rf /var/cache/* /var/log/* /var/tmp/* /tmp/* || true
