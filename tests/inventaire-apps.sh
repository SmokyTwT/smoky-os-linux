#!/bin/bash
# Inventaire des applications visibles dans le menu (dans l'image) : nom, fichier .desktop, paquet.
# Sert à décider quoi retirer, cacher ou remplacer par une appli SMOKY.
for f in /usr/share/applications/*.desktop; do
  grep -q '^Type=Application' "$f" || continue
  grep -qi '^NoDisplay=true' "$f" && continue
  grep -qi '^Hidden=true' "$f" && continue
  name=$(grep -m1 '^Name=' "$f" | cut -d= -f2-)
  pkg=$(rpm -qf "$f" --qf '%{NAME}' 2>/dev/null || echo "?")
  printf 'APP | %-38s | %-45s | %s\n' "$name" "$(basename "$f")" "$pkg"
done | sort -t'|' -k4
echo "APPS-FLATPAK-SYSTEME : $(ls /var/lib/flatpak/app 2>/dev/null | tr '\n' ' ')"
for p in plasma-welcome khelpcenter kwrite kfind kcharselect kdebugsettings krfb; do
  if rpm -q "$p" >/dev/null 2>&1; then echo "PAQUET-GARDÉ : $p (requis par : $(rpm -q --whatrequires "$p" 2>/dev/null | tr '\n' ' '))"; else echo "PAQUET-RETIRÉ : $p"; fi
done

