#!/usr/bin/env bash
# SMOKY OS — correctifs de Fedora dans la base « maison », et contrôle que l'ensemble reste cohérent.
#   maj-paquets.sh installer   met à jour les paquets (Containerfile.base), sans noyau, pilote ni chaîne de démarrage
#   maj-paquets.sh verifier    contrôle seulement : aussi lancé à la fin de build.sh, après les derniers paquets ajoutés
# Au moindre doute la construction s'arrête : le Z13 garde sa version.
set -euo pipefail
RACINE=${SMOKY_RACINE:-}                 # vide dans l'image ; un dossier pendant les tests
arret() { echo "ERREUR : $*" >&2; exit 1; }
version() { rpm -q --qf '%{VERSION}\n' "$1" 2>/dev/null | sort -u; }      # deux lignes si 32 et 64 bits diffèrent

# Jamais mis à jour ici :
#   noyau et pilote NVIDIA : signés ensemble par Universal Blue ; ceux de Fedora n'ont pas la clé du Z13 ;
#   shim, GRUB, bootupd : chaîne de Secure Boot, on n'y touche pas ;
#   filesystem : ses dossiers sont remplacés par des liens dans une image ostree.
EXCLUS="kernel,kernel-core,kernel-modules*,kernel-devel*,kernel-uki*,kmod-*,nvidia-driver*,nvidia-kmod*,nvidia-modprobe"
EXCLUS+=",nvidia-persistenced,nvidia-settings,nvidia-xconfig,xorg-x11-nvidia,libnvidia-*,nvidia-libXNVCtrl"
EXCLUS+=",shim*,grub2*,bootupd,filesystem"
# Seulement les dépôts signés d'origine de la base ; injoignable = échec (sinon dnf continuerait sans lui)
DNF=(dnf5 -y "--repo=fedora,updates,fedora-multimedia" "--setopt=*.skip_if_unavailable=false" "--exclude=$EXCLUS")
# Un correctif encore en attente pour l'un d'eux après la mise à jour = échec
ESSENTIELS=(firefox openssl-libs glibc systemd qt6-qtbase kwin plasma-workspace webkit2gtk4.1)

# Fichiers de paquets que la base a modifiés ou retirés (hors configuration, que rpm préserve lui-même)
adaptes() { rpm -Va --nodeps --noscripts 2>/dev/null | awk '$2 != "c" && (/^missing/ || $1 ~ /^..5/) { print $NF }' | sort -u || true; }

# Fichiers de réglage adaptés par ostree ou Universal Blue, remis tels quels après la mise à jour :
#   subs_dist : ostree y écrit « /home /var/home » ; le paquet dit l'inverse, et le dossier personnel (/var/home) perdrait
#               ses étiquettes SELinux au premier restorecon (rpm-ostree, rust/src/composepost.rs, postprocess_subs_dist) ;
#   os-release, preset : identité et services choisis par la base.
SUBS=/etc/selinux/targeted/contexts/files/file_contexts.subs_dist
GARDES=("$SUBS" /usr/lib/os-release /usr/lib/systemd/system-preset/81-atomic-desktop.preset)
# Étiquettes de quelques chemins vitaux, telles que le PC les calculerait : les mêmes avant et après la mise à jour
etiquettes() { matchpathcon /var/home /var/home/x /home/x /var/home/x/.ssh/id /var/home/x/y /etc/shadow /usr/bin/bash /var/lib/flatpak 2>&1 || true; }
# Sans effet dans une image : /var et /run (remplis au démarrage), .pyc (recalculés)
SANS_EFFET='^/(var|run)/|/__pycache__/'

installer() {
  local noyau pilote f avant sauve rc perdus
  noyau=$(rpm -q kernel-core); pilote=$(version nvidia-driver || true)
  sauve=$(mktemp -d); avant=$(adaptes)
  etiquettes > "$sauve/etiquettes"; cat "$sauve/etiquettes"
  # Adaptations d'Universal Blue qu'une mise à jour effacerait : le service qui ajoute Flathub (celui de Fedora ajouterait
  # le dépôt Flatpak de Fedora), et chsh/lchsh retirés exprès
  local flatpak=$RACINE/usr/lib/systemd/system/flatpak-add-fedora-repos.service
  if [[ -f $flatpak ]]; then cp -p "$flatpak" "$sauve/flatpak"; fi
  for f in "${GARDES[@]}"; do
    if grep -qxF "$f" <<<"$avant" && [[ -f $RACINE$f ]]; then mkdir -p "$sauve$(dirname "$f")"; cp -p "$RACINE$f" "$sauve$f"; fi
  done
  local retires=(); for f in chsh lchsh; do [[ -e $RACINE/usr/bin/$f ]] || retires+=("$RACINE/usr/bin/$f"); done

  "${DNF[@]}" --refresh upgrade || arret "mise à jour impossible (dépôt injoignable ou paquets incompatibles) : rien n'est construit"

  if [[ -f $sauve/flatpak ]]; then cp -p "$sauve/flatpak" "$flatpak"; fi
  if [[ ${#retires[@]} -gt 0 ]]; then rm -f "${retires[@]}"; fi
  for f in "${GARDES[@]}"; do
    [[ -f $sauve$f ]] || continue
    diff -u "$RACINE$f" "$sauve$f" | sed "s|^|  $(basename "$f") : |" || true
    cp -p "$sauve$f" "$RACINE$f"; echo "SMOKY : adaptation de la base gardée : $f"
  done
  if [[ -f $RACINE$SUBS ]] && { grep -qE '^/var/home[[:space:]]' "$RACINE$SUBS" || ! grep -qE '^/home[[:space:]]+/var/home$' "$RACINE$SUBS"; }; then
    arret "étiquettes SELinux de /var/home : règle d'ostree absente de $SUBS"
  fi
  diff "$sauve/etiquettes" <(etiquettes) || arret "étiquettes SELinux changées par la mise à jour (voir ci-dessus)"
  # ostree range le magasin SELinux dans /etc/selinux ; la copie que le paquet remet dans /var n'est lue par personne
  if grep -qE '^store-root *= */etc/selinux' "$RACINE/etc/selinux/semanage.conf" 2>/dev/null; then rm -rf "$RACINE/var/lib/selinux"; fi
  perdus=$(comm -23 <(printf '%s\n' "$avant") <(adaptes) | grep -vE "$SANS_EFFET" | sed '/^$/d' || true)
  [[ -z $perdus ]] || arret "adapté par la base et revenu à la version du paquet (à ajouter à GARDES ou à justifier) : $(xargs <<<"$perdus")"

  "${DNF[@]}" install python3-pyside6 || arret "PySide6 introuvable pour cette version de Qt"      # déjà là d'habitude
  local presents=(); for f in "${ESSENTIELS[@]}"; do if rpm -q "$f" >/dev/null; then presents+=("$f"); fi; done
  rc=0; "${DNF[@]}" check-upgrade "${presents[@]}" || rc=$?         # 0 : rien en attente, 100 : il en reste
  [[ $rc -eq 0 ]] || arret "correctifs non appliqués pour des paquets essentiels (voir la liste ci-dessus, code $rc)"
  [[ "$(rpm -q kernel-core)" == "$noyau" ]] || arret "le noyau a changé pendant la mise à jour : $noyau → $(rpm -q kernel-core | xargs)"
  [[ "$(version nvidia-driver || true)" == "$pilote" ]] || arret "le pilote NVIDIA a changé pendant la mise à jour"
  verifier
  trace
}

verifier() {
  local p v qt="" plasma="" lie
  # Qt : KWin, Plasma et PySide6 (toutes les applis SMOKY) dépendent de la même série (6.11 par exemple)
  for p in qt6-qtbase qt6-qtdeclarative qt6-qtwayland python3-pyside6; do
    v=$(version "$p" || true); [[ -n $v && $v != *$'\n'* ]] || arret "$p : version introuvable ou double (${v:-absent})"
    v=$(cut -d. -f1,2 <<<"$v"); qt=${qt:-$v}
    [[ $v == "$qt" ]] || arret "Qt incohérent : $p en $v, qt6-qtbase en $qt ; attendre que Fedora les publie ensemble"
  done
  lie=$(python3 -c 'from PySide6 import QtCore, QtQuick, QtWidgets; print(QtCore.__version__, QtCore.qVersion())') \
    || arret "PySide6 ne se charge plus : aucune appli SMOKY ne s'ouvrirait"
  read -r p v <<<"$lie"
  [[ ${p%.*} == "${v%.*}" ]] || arret "PySide6 fait pour Qt $p, Qt installé $v"
  for p in kwin plasma-workspace plasma-desktop libplasma kscreenlocker; do
    v=$(version "$p" || true); [[ -n $v ]] || arret "$p absent"
    v=$(cut -d. -f1-3 <<<"$v"); plasma=${plasma:-$v}
    [[ $v == "$plasma" ]] || arret "Plasma incohérent : $p en $v, kwin en $plasma ; renouveler la base ou attendre Fedora"
  done
  [[ $(rpm -q kernel-core | wc -l) -eq 1 ]] || arret "plusieurs noyaux installés : $(rpm -q kernel-core | xargs)"
  if v=$(version nvidia-driver) && [[ -n $v ]]; then
    for p in kmod-nvidia nvidia-driver-libs; do
      [[ "$(version "$p" || true)" == "$v" ]] || arret "$p en $(version "$p" | xargs), nvidia-driver en $v"
    done
  fi
  echo "SMOKY : ensemble cohérent (Qt $qt, Plasma $plasma, pilote NVIDIA ${v:-absent})"
}

# Versions relevées dans l'image : ce qui permet de comparer deux bases, et de savoir ce que le Z13 a vraiment
trace() {
  local d=$RACINE/usr/share/smoky
  mkdir -p "$d"
  rpm -qa --qf '%{NAME}-%|EPOCH?{%{EPOCH}:}|%{VERSION}-%{RELEASE}.%{ARCH}\n' | LC_ALL=C sort > "$d/base-paquets.txt"
  python3 - "$d/base.json" "$(rpm -q --qf '%{VERSION}-%{RELEASE}.%{ARCH}' kernel-core)" "$(version nvidia-driver || true)" \
    "$(version qt6-qtbase)" "$(version kwin)" "$(version firefox)" "$(version openssl-libs)" <<'PY'
import json, os, sys
noms = ("noyau", "nvidia", "qt", "kwin", "firefox", "openssl")
bilan = {k.lower(): os.environ.get(k, "") for k in ("BASE", "AKMODS", "RENOUVELEE")} | dict(zip(noms, sys.argv[2:]))
with open(sys.argv[1], "w") as f:
    f.write(json.dumps(bilan, indent=1) + "\n")
PY
}

case "${1:-}" in
  installer|verifier|trace) "$1" ;;
  *) arret "usage : $0 installer|verifier" ;;
esac
