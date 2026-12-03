#!/usr/bin/env bash
# SMOKY OS — réglages appliqués pendant la construction de l'image (jamais sur le PC lui-même).
set -euxo pipefail

FEDORA=$(rpm -E %fedora)
SMOKY_VERSION=${SMOKY_VERSION:-locale}

# 1. Outils ASUS (asusctl : profils et ventilateurs ; supergfxctl : cartes graphiques et XG Mobile)
#    Dépôt COPR officiel du projet asus-linux.
curl -fsSL --retry 3 -o /etc/yum.repos.d/asus-linux.repo \
  "https://copr.fedorainfracloud.org/coprs/lukenukem/asus-linux/repo/fedora-${FEDORA}/lukenukem-asus-linux-fedora-${FEDORA}.repo"
dnf5 -y install asusctl supergfxctl

# 2. Thème de démarrage (module script de Plymouth), clavier à l'écran, mesure d'énergie.
#    --skip-unavailable : un paquet absent de cette version de Fedora ne casse pas la construction.
dnf5 -y install --skip-unavailable plymouth-plugin-script maliit-keyboard powertop

# 3. Services : smokyd (modes SMOKY), supergfxd (cartes graphiques), asusd (fonctions ASUS)
systemctl enable smokyd.service supergfxd.service
systemctl enable asusd.service || true

# 4. Nom du système : le menu de démarrage et « À propos » afficheront SMOKY OS.
#    ID=fedora est gardé exprès : les outils de Fedora en dépendent.
sed -i \
  -e 's/^NAME=.*/NAME="SMOKY OS"/' \
  -e "s/^PRETTY_NAME=.*/PRETTY_NAME=\"SMOKY OS 0.1 (Fedora ${FEDORA})\"/" \
  -e '/^VARIANT=/d' -e '/^VARIANT_ID=/d' \
  /usr/lib/os-release
{
  echo 'VARIANT="SMOKY"'
  echo 'VARIANT_ID=smoky'
  echo "SMOKY_VERSION=\"${SMOKY_VERSION}\""
} >> /usr/lib/os-release

# 5. Écran de connexion (SDDM, thème Breeze) sur le fond SMOKY, si SDDM est présent
if [[ -d /usr/share/sddm/themes/breeze ]]; then
  printf '[General]\nbackground=/usr/share/wallpapers/Smoky/contents/images/2576x1438.jpg\n' \
    > /usr/share/sddm/themes/breeze/theme.conf.user
fi

# 6. Écran de démarrage SMOKY, puis image de démarrage (initramfs) refaite pour l'inclure
plymouth-set-default-theme smoky
# Dans une image bootc, /root pointe vers /var/roothome, qui n'existe pas pendant la
# construction : sans ce dossier, dracut échoue en silence et le thème n'est pas inclus.
mkdir -p /var/roothome
noyaux=0
for vmlinuz in /usr/lib/modules/*/vmlinuz; do
  [[ -f "$vmlinuz" ]] || continue
  kver=$(basename "$(dirname "$vmlinuz")")
  DRACUT_NO_XATTR=1 dracut --no-hostonly --kver "$kver" --reproducible --zstd --add "ostree plymouth" \
    -f "/usr/lib/modules/$kver/initramfs.img"
  # Liste complète d'abord (un « grep -q » en direct coupe lsinitrd, et pipefail le compte en échec)
  contenu=$(lsinitrd "/usr/lib/modules/$kver/initramfs.img")
  grep "plymouth/themes/smoky" <<<"$contenu" || true
  grep -q "plymouth/themes/smoky/smoky.script" <<<"$contenu" \
    || { echo "ERREUR : thème SMOKY absent de l'image de démarrage ($kver)"; exit 1; }
  chmod 0600 "/usr/lib/modules/$kver/initramfs.img"
  noyaux=$((noyaux + 1))
done
[[ "$noyaux" -ge 1 ]] || { echo "ERREUR : aucun noyau trouvé"; exit 1; }

# 7. Ménage
dnf5 clean all
rm -rf /var/cache/* /var/log/* /var/tmp/* /tmp/* || true
