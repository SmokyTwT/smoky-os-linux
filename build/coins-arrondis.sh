#!/bin/bash
# SMOKY OS — compile l'effet KWin « coins arrondis » (KDE-Rounded-Corners, GPL-3.0) depuis son code source.
# Pourquoi le compiler nous-mêmes : un effet KWin doit être construit pour la version EXACTE de KWin ;
# ici il l'est contre le KWin de l'image de base, à un commit figé et vérifié (pas de binaire tiers).
# En cas d'impossibilité (kwin-devel de cette version introuvable…), l'image se construit sans l'effet.
set -euo pipefail
REPO=https://github.com/matinlotfali/KDE-Rounded-Corners
COMMIT=66d7ce91a4f26062bba91bc7274ba85b6211391f      # étiquette v0.11.0
mkdir -p /out/usr/share/smoky

kwin_ver=$(rpm -q --qf '%{VERSION}-%{RELEASE}' kwin 2>/dev/null || true)
if [[ -z "$kwin_ver" ]]; then echo "SMOKY coins : KWin absent de la base"; exit 0; fi
echo "SMOKY coins : compilation pour KWin $kwin_ver"

# kwin-devel de la MÊME version que le KWin installé (sinon dnf mettrait KWin à jour → effet incompatible)
if ! dnf5 -y install "kwin-devel-$kwin_ver" git cmake gcc-c++ extra-cmake-modules kf6-kconfigwidgets-devel \
      libepoxy-devel kf6-kcmutils-devel kf6-ki18n-devel qt6-qtbase-private-devel wayland-devel libdrm-devel; then
  echo "SMOKY coins : outils de compilation indisponibles pour KWin $kwin_ver → image sans coins arrondis"
  exit 0
fi
dnf5 -y install --skip-unavailable vulkan-headers
[[ "$(rpm -q --qf '%{VERSION}-%{RELEASE}' kwin)" == "$kwin_ver" ]] || { echo "SMOKY coins : KWin a changé pendant l'installation"; exit 0; }

git clone --quiet "$REPO" /src || { echo "SMOKY coins : code source injoignable → image sans coins arrondis"; exit 0; }
cd /src
git checkout --quiet "$COMMIT"
[[ "$(git rev-parse HEAD)" == "$COMMIT" ]] || { echo "SMOKY coins : commit inattendu"; exit 1; }

if cmake -S . -B build -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF \
   && cmake --build build -j"$(nproc)" \
   && DESTDIR=/out cmake --install build; then
  echo "$kwin_ver" > /out/usr/share/smoky/coins-arrondis.kwin
  echo "$COMMIT" > /out/usr/share/smoky/coins-arrondis.commit
  find /out -name '*.so' -print
else
  echo "SMOKY coins : échec de compilation → image sans coins arrondis"
  rm -rf /out/usr/lib* /out/usr/share/kservices* 2>/dev/null || true
fi
