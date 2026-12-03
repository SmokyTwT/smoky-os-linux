#!/usr/bin/env bash
# SMOKY OS — vérifications lancées DANS l'image construite, avant toute publication.
# Si une seule échoue, l'image n'est pas publiée et le PC garde sa version.
set -uo pipefail
echec=0
ok()   { echo "  ok    $1"; }
ko()   { echo "  ÉCHEC $1"; echec=1; }
check() { local nom=$1; shift; if "$@" >/dev/null 2>&1; then ok "$nom"; else ko "$nom"; fi; }

echo "== Vérification de l'image SMOKY OS =="
check "smokyd présent et exécutable"        test -x /usr/bin/smokyd
check "smokyctl répond"                      /usr/bin/smokyctl --help
check "service smokyd activé"                test -L /etc/systemd/system/multi-user.target.wants/smokyd.service
check "service supergfxd activé"             systemctl is-enabled supergfxd.service
check "supergfxctl installé"                 command -v supergfxctl
check "asusctl installé"                     command -v asusctl
check "pilote NVIDIA présent"                bash -c 'ls /usr/lib/modules/*/extra/nvidia*/nvidia*.ko* /usr/lib/modules/*/kernel/drivers/video/nvidia*.ko* 2>/dev/null | grep -q . || modinfo -k "$(ls /usr/lib/modules | sort -V | tail -1)" nvidia'
check "thème Plymouth SMOKY par défaut"      bash -c 'grep -q "Theme=smoky" /etc/plymouth/plymouthd.conf || plymouth-set-default-theme | grep -qx smoky'
check "fond d'écran SMOKY"                   test -s /usr/share/wallpapers/Smoky/contents/images/2576x1438.jpg
check "script de fond Plasma"                test -s /usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-fond.js
check "nom SMOKY OS dans os-release"         grep -q '^NAME="SMOKY OS"' /usr/lib/os-release
check "ID fedora conservé"                   grep -q '^ID=fedora' /usr/lib/os-release
check "KWin (Wayland) présent"               bash -c 'command -v kwin_wayland'
check "bootc présent (mises à jour, retour)" command -v bootc

# smokyd lancé une fois sur un faux /sys : il doit produire un état SILENT valide
tmp=$(mktemp -d)
mkdir -p "$tmp/sys/class/power_supply/BAT0" "$tmp/run"
echo Battery > "$tmp/sys/class/power_supply/BAT0/type"
echo Discharging > "$tmp/sys/class/power_supply/BAT0/status"
echo 50 > "$tmp/sys/class/power_supply/BAT0/capacity"
sortie=$(SMOKY_SYSFS_ROOT="$tmp" SMOKY_RUN_DIR="$tmp/run" /usr/bin/smokyd --once 2>/dev/null)
if grep -q '"mode":"SILENT"' <<<"$sortie"; then
  ok "smokyd calcule le mode SILENT"
else
  ko "smokyd calcule le mode SILENT"
fi
rm -rf "$tmp"

if [[ $echec -eq 0 ]]; then echo "RÉSULTAT : image valide"; else echo "RÉSULTAT : image REFUSÉE"; fi
exit $echec
