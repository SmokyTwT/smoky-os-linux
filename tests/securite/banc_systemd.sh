#!/bin/bash
# Banc d'essai des unités : démarre un vrai systemd (PID 1) dans des espaces de noms isolés, avec les unités du dépôt
# posées sur /usr et /etc, et un faux /sys. Rien n'est écrit sur la machine : /etc, /var et /boot sont des copies jetables.
#   banc_systemd.sh <dossier de travail> <dossier du dépôt> <smokyd compilé>      (root ; voir test_smokyd_confine.py)
# Le dossier de travail contient, préparés par le test : faux-usr/ (faux outils), faux-etc/ et sys/ (faux /sys).
set -eu
T=$1; DEPOT=$2; SMOKYD=$3
if [ "${SMOKY_BANC:-}" != 1 ]; then
  export SMOKY_BANC=1
  [ -z "${SMOKY_BANC_CGROUP:-}" ] || echo $$ > "$SMOKY_BANC_CGROUP/cgroup.procs"      # tout le banc dans son propre groupe
  exec unshare -m -p -f -C -i -u --kill-child --propagation private "$0" "$@"
fi
mkdir -p "$T"/haut/{etc,etc-w,var,var-w} "$T/construit/bin" "$T/vide"
cp "$SMOKYD" "$T/construit/bin/smokyd"
mount -t overlay banc-usr -o "lowerdir=$T/faux-usr:$T/construit:$DEPOT/system/usr:/usr" /usr
mount -t overlay banc-etc -o "lowerdir=$T/faux-etc:$DEPOT/system/etc:/etc,upperdir=$T/haut/etc,workdir=$T/haut/etc-w" /etc
mount -t overlay banc-var -o "lowerdir=/var,upperdir=$T/haut/var,workdir=$T/haut/var-w" /var
# aucune unité de démarrage de la machine (sysctl, udev, modules… agiraient sur son noyau)
for d in sysinit basic multi-user sockets timers paths local-fs; do
  for p in /usr/lib/systemd/system /etc/systemd/system; do
    [ ! -d "$p/$d.target.wants" ] || mount --bind "$T/vide" "$p/$d.target.wants"
  done
done
umount -l /proc; mount -t proc proc /proc         # remplacés, pas empilés : systemd ne protégerait que celui du dessous
umount -R -l /sys; mount --bind "$T/sys" /sys
mount -t cgroup2 cgroup2 /sys/fs/cgroup
umount -R -l /boot 2>/dev/null || true             # la machine de la CI a le sien, et /boot/efi dessous
mount -t tmpfs tmpfs /boot                         # deux montages empilés : findmnt donne alors deux lignes (v1.21)
mount -t tmpfs tmpfs /boot; mkdir -p /boot/grub2; echo '# GRUB Environment Block' > /boot/grub2/grubenv
mount -o remount,ro /boot                         # comme sur une image ostree : « sante » le rouvre le temps d'écrire
mkdir -p /etc/systemd/system
printf '[Unit]\nDescription=banc SMOKY\nDefaultDependencies=no\nWants=systemd-journald.service dbus.service\n' \
  > /etc/systemd/system/banc.target
mount -t tmpfs tmpfs /run
exec env -i container=oci PATH=/usr/bin:/usr/sbin systemd_unified_cgroup_hierarchy=1 \
  /usr/lib/systemd/systemd --unit=banc.target --log-target=console --show-status=no
