#!/usr/bin/env bash
# SMOKY OS — vérifications lancées DANS l'image construite, avant toute publication.
# Si une seule échoue, l'image n'est pas publiée et le PC garde sa version.
set -uo pipefail
echec=0
ok()   { echo "  ok    $1"; }
ko()   { echo "  ÉCHEC $1"; echec=1; }
# en cas d'échec, les dernières lignes de la sortie sont affichées (sinon il faut reproduire l'échec à l'aveugle)
check() { local nom=$1 sortie; shift; if sortie=$("$@" 2>&1); then ok "$nom"; else ko "$nom"; printf '%s\n' "$sortie" | tail -n 15 | sed 's/^/        | /'; fi; }

# Le Qt de Fedora écrit au journal quand il n'y a pas de terminal : sans ça, « QML sans erreur » et les suites qui
# cherchent une erreur QML dans la sortie ne verraient rien ici.
export QT_FORCE_STDERR_LOGGING=1

echo "== Vérification de l'image SMOKY OS =="
# En premier, avant que Python (root ici) ne réécrive lui-même les .pyc refusés : sur le Z13, /usr est en lecture seule et les
# dates sont à zéro (ostree). Un .pyc refusé = bibliothèque recompilée à chaque ouverture d'appli.
check "v1.19 : bibliothèques Python précompilées acceptées malgré ostree" bash -c 'm=$(python3 -B -v -c "import PySide6.QtQuick, urllib.request, argparse, json" 2>&1); grep -q "import .argparse" <<<"$m" || { tail -5 <<<"$m"; exit 1; }; ! grep "bytecode is stale" <<<"$m"'
echo "  info  dates des bibliothèques Python : $(stat -c %Y /usr/lib64/python3.*/argparse.py /usr/lib/python3.*/argparse.py 2>/dev/null | xargs)"
check "smokyd présent et exécutable"        test -x /usr/bin/smokyd
check "smokyctl répond"                      /usr/bin/smokyctl --help
check "service smokyd activé"                test -L /etc/systemd/system/multi-user.target.wants/smokyd.service
check "service smoky-boot activé"            systemctl is-enabled smoky-boot.service
check "pas d'asusctl (remplacé)"             bash -c '! command -v asusctl'
check "pas de supergfxctl (remplacé)"        bash -c '! command -v supergfxctl'
check "SMOKY Helper installé"                test -x /usr/bin/smoky-helper
check "raccourci SMOKY Helper"               test -s /usr/share/applications/smoky-helper.desktop
check "kscreen-doctor (écran 60/120 Hz)"     command -v kscreen-doctor
check "widget Mode SMOKY"                    test -s /usr/share/plasma/plasmoids/org.smoky.mode/contents/ui/main.qml
check "moteur de widgets Plasma (exécutable)" bash -c 'find /usr/lib64/qt6/qml /usr/lib/qt6/qml -path "*org/kde/plasma/plasma5support*" 2>/dev/null | grep -q .'
check "disposition SMOKY (barre + dock)"     test -s /usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-disposition.js
check "couleurs SmokyDark"                   test -s /usr/share/color-schemes/SmokyDark.colors
check "notifications activées"               test -L /etc/systemd/user/graphical-session.target.wants/smoky-notify.service
check "notify-send (boutons d'action)"       bash -c 'notify-send --help | grep -q -- --action'
check "efibootmgr (entrées de démarrage, retrait de Bazzite)" command -v efibootmgr
check "service smoky-grub activé"            systemctl is-enabled smoky-grub.service
check "polices du menu de démarrage"         test -s /usr/share/smoky/grub/themes/smoky/smoky-20.pf2
check "menu de démarrage : syntaxe GRUB"     bash -c 'command -v grub2-script-check >/dev/null || exit 0; grub2-script-check /usr/share/smoky/grub/custom.cfg'
check "SMOKY NOTES installé"                  test -x /usr/bin/smoky-notes
check "raccourci SMOKY NOTES"                test -s /usr/share/applications/smoky-notes.desktop
check "QtPdf (import et annotation de PDF)"  python3 -c "import PySide6.QtPdf"
check "QtTest (tests de SMOKY NOTES)"        python3 -c "import PySide6.QtTest"
check "SMOKY PLANNER installé"                test -x /usr/bin/smoky-planner
check "fuseaux horaires (import ICS)"        python3 -c "from zoneinfo import ZoneInfo; ZoneInfo('Europe/Paris')"
check "SMOKY CAMPUS installé"                 test -x /usr/bin/smoky-campus
check "retour de connexion smokycampus://"   grep -q "x-scheme-handler/smokycampus" /usr/share/applications/smoky-campus.desktop
check "trousseau (secret-tool)"              command -v secret-tool
check "QtNetwork (fenêtre unique)"           python3 -c "import PySide6.QtNetwork"
check "pilote NVIDIA présent"                bash -c 'ls /usr/lib/modules/*/extra/nvidia*/nvidia*.ko* /usr/lib/modules/*/kernel/drivers/video/nvidia*.ko* 2>/dev/null | grep -q . || modinfo -k "$(ls /usr/lib/modules | sort -V | tail -1)" nvidia'
check "thème Plymouth SMOKY par défaut"      bash -c 'grep -q "Theme=smoky" /etc/plymouth/plymouthd.conf || plymouth-set-default-theme | grep -qx smoky'
check "fond d'écran SMOKY"                   test -s /usr/share/wallpapers/SmokyLiquide/contents/images/2560x1600.jpg
check "script de fond Plasma"                test -s /usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-fond.js
check "thème Plasma verre fumé"           test -s /usr/share/plasma/desktoptheme/smoky/widgets/panel-background.svg
check "thème global SMOKY par défaut"        grep -q "LookAndFeelPackage=org.smoky.desktop" /etc/xdg/kdeglobals
check "thème d'icônes Smoky"                 test -s /usr/share/icons/Smoky/index.theme
check "fenêtres : boutons à gauche"          grep -q "ButtonsOnLeft=XIA" /etc/xdg/kwinrc
check "contraste du texte (4,5:1)" env SMOKY_RACINE_SYSTEME=/ python3 /tests/lancer.py discover -s /tests/contraste
check "curseur SMOKY installé et choisi par défaut" bash -c 'test -s /usr/share/icons/Smoky-cursors/cursors/left_ptr && grep -q Smoky-cursors /etc/xdg/kcminputrc && grep -q CursorTheme=Smoky-cursors /etc/sddm.conf.d/zz-smoky.conf && test -d /usr/share/icons/breeze_cursors'
check "application du thème (script)"        bash -c 'test -x /usr/libexec/smoky/appliquer-theme && bash -n /usr/libexec/smoky/appliquer-theme'
check "widgets Énergie et Aujourd'hui"       test -s /usr/share/plasma/plasmoids/org.smoky.aujourdhui/contents/ui/main.qml -a -s /usr/share/plasma/plasmoids/org.smoky.energie/contents/ui/main.qml
check "script des widgets du bureau"         test -s /usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-widgets.js
check "écran de connexion SMOKY choisi"        grep -q "Current=smoky" /etc/sddm.conf.d/zz-smoky.conf
check "thème SDDM SMOKY (Qt 6)"              bash -c 'grep -q QtVersion=6 /usr/share/sddm/themes/smoky/metadata.desktop && find /usr/bin /usr/libexec -name "sddm-greeter*" | grep -q .'
check "SDDM gère la connexion"                bash -c 'readlink -f /etc/systemd/system/display-manager.service | grep -q sddm.service'
check "SDDM sous Wayland (sans Xorg)"         bash -c 'grep -q "DisplayServer=wayland" /etc/sddm.conf.d/zz-smoky.conf && command -v kwin_wayland'
check "secours Plasma Login Manager"          bash -c 'test -f /usr/lib/systemd/system/plasmalogin.service || ! rpm -q plasma-login-manager'
check "aucun autre thème SDDM imposé"         bash -c '! grep -rs "^Current=" /etc/sddm.conf | grep -v smoky'
check "lsusb / lspci (diagnostic XG Mobile)"  bash -c 'command -v lsusb && command -v lspci'
check "typo SMOKY : Inter + Unbounded (maquette), Nunito (classique)" bash -c 'for f in Inter Unbounded Nunito; do fc-list : family | grep -q "^$f" || exit 1; done && test -x /usr/libexec/smoky/police && grep -q "^font=Inter," /etc/xdg/kdeglobals && grep -q "^activeFont=Unbounded," /etc/xdg/kdeglobals'
check "look chrome et fumée retiré (polices, fonds, logo)" bash -c '! fc-list : family | grep -qiE "Smoky (Fumée|Liquide)|Fredoka" && ! grep -rqs "Smoky Fumée\|Smoky Liquide Texte" /etc/xdg/kdeglobals /usr/share/sddm/themes/smoky/Main.qml /usr/lib/smoky-ui/qml/Smoky/Theme.qml && test -s /usr/share/plymouth/themes/smoky/logo.png && test -s /usr/share/smoky/barre/smoky.png'
check "titres comme la maquette (ChromeText en Unbounded)" bash -c 'grep -q "ChromeText" /usr/lib/smoky-ui/qml/Smoky/qmldir && grep -q "Unbounded" /usr/lib/smoky-ui/qml/Smoky/ChromeText.qml && cmp -s /usr/lib/smoky-ui/qml/Smoky/ChromeText.qml /usr/share/sddm/themes/smoky/ChromeText.qml'
check "limite PL1 par mode (smokyd.conf : 35 W en SECTEUR)" grep -q "^pl1_secteur=35" /etc/smoky/smokyd.conf
check "ventilateurs : courbes SMOKY selon le mode, retour « usine »" bash -c 'grep -aq "suit le mode" /usr/bin/smoky-helper && grep -aq "courbe ASUS" /usr/bin/smoky-helper && smokyctl --help 2>/dev/null | grep -q "auto|usine|silencieux|perf"'
check "essai de chaleur (smoky-chaleur)" bash -c 'test -x /usr/bin/smoky-chaleur && test -x /usr/libexec/smoky/thermique && grep -aq "/usr/libexec/smoky/thermique" /usr/bin/smoky-chaleur'
check "polices de la maquette (Inter, Unbounded)" bash -c 'fc-list : family | grep -qx Inter && fc-list : family | grep -qx Unbounded && grep -qE "^ *maquette[|)]" /usr/libexec/smoky/police'
check "applis à la charte : barre de titre commune (nomAppli), composants Smoky" bash -c 'for f in /usr/lib/smoky-campus/smoky_campus/main.qml; do grep -q "TitleBar {" "$f" || exit 1; done; grep -q "objectName: \"nomAppli\"" /usr/lib/smoky-ui/qml/Smoky/TitleBar.qml && for c in TitleBar NavItem SideNav StatTile Meter; do grep -q "^$c " /usr/lib/smoky-ui/qml/Smoky/qmldir || exit 1; done; grep -q "class ChromeLabel" /usr/lib/smoky-notes/smoky_notes/main.py'
check "anciens fonds retirés (fumée, braise, chrome)" bash -c 'for d in Smoky SmokyBraise SmokyChrome; do test ! -e /usr/share/wallpapers/$d || exit 1; done'
check "barre du haut : zone rangée dans la barre (v4) et logo/pastille avec vue complète" bash -c 'test -s /usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-zzzzzz-zone-v4.js && for w in logo mode; do grep -q "fullRepresentation: vue" /usr/share/plasma/plasmoids/org.smoky.$w/contents/ui/main.qml || exit 1; done'
check "diagnostic : état de la barre du haut" bash -c 'test -x /usr/libexec/smoky/barre-etat && HOME=$(mktemp -d) /usr/libexec/smoky/barre-etat | grep -q "jamais démarré" && grep -q barre-etat /usr/libexec/smoky/diag'
check "fond par défaut : chrome liquide (SILENT et BEAST)" bash -c 'for d in SmokyLiquide SmokyLiquideBeast; do for t in 1920x1200 2560x1600; do test -s /usr/share/wallpapers/$d/contents/images/$t.jpg || exit 1; done; test -s /usr/share/wallpapers/$d/contents/screenshot.jpg || exit 1; done; grep -q "wallpapers/SmokyLiquide/" /etc/xdg/kscreenlockerrc && grep -q "SmokyLiquide/contents" /usr/share/sddm/themes/smoky/theme.conf && grep -q "wallpapers/SmokyLiquide/" /usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-fond.js'
check "logo de l'écran de connexion"                  test -s /usr/share/sddm/themes/smoky/logo.png
check "système de design SMOKY (QML)"        bash -c 'test -s /usr/lib/smoky-ui/qml/Smoky/qmldir && test -s /usr/lib/smoky-ui/qml/Smoky/Theme.qml'
check "module Smoky visible par Plasma"      bash -c 'test -f "$(qtpaths6 --query QT_INSTALL_QML 2>/dev/null || echo /usr/lib64/qt6/qml)/Smoky/qmldir"'
check "cache QML vidé après mise à jour"     bash -c 'test -x /usr/libexec/smoky/purger-qmlcache && bash -n /usr/libexec/smoky/purger-qmlcache && test -L /etc/systemd/user/graphical-session-pre.target.wants/smoky-qmlcache.service'
check "menu : Dolphin et outils techniques cachés"  bash -c '! bash /tests/inventaire-apps.sh | grep "^APP " | grep -E "org.kde.dolphin|krfb|kdebugsettings|nvidia-settings|plasma-welcome|plasma-systemmonitor"'
check "menu : Terminal, Paramètres en français"     bash -c 'bash /tests/inventaire-apps.sh | grep -q "| Terminal " && bash /tests/inventaire-apps.sh | grep -q "| Paramètres "'
# krfb (bureau à distance) : retiré avec sa bibliothèque ; caché si un autre paquet en dépend
if rpm -q krfb >/dev/null 2>&1; then echo "  info  krfb gardé (dépendance : $(rpm -q --whatrequires krfb 2>/dev/null | head -1)), caché du menu"; fi
if [[ -f /usr/share/smoky/coins-arrondis.kwin ]]; then
  check "coins arrondis : effet compilé"      bash -c 'find /usr/lib64/qt6/plugins -name "kwin4_effect_shapecorners*.so" | grep -q .'
  check "coins arrondis : même KWin"          bash -c '[ "$(rpm -q --qf "%{VERSION}-%{RELEASE}" kwin)" = "$(cat /usr/share/smoky/coins-arrondis.kwin)" ]'
else
  echo "  info  coins arrondis : effet non compilé pour ce KWin (fenêtres non arrondies)"
fi
check "barre façon maquette (centre, mesures)" bash -c 'test -x /usr/bin/smokyctl && test -s /usr/share/plasma/plasmoids/org.smoky.centre/contents/ui/main.qml && test -s /usr/share/smoky/barre/smoky.png'
check "barre du haut identique à la maquette (script unique, son dans le centre)" bash -c 'grep -q "AppletOrder" /usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-zzzzzz-zone-v4.js && grep -q "centre + .son " /usr/share/plasma/plasmoids/org.smoky.centre/contents/ui/main.qml'
check "barre du haut (logo smoky, menu au dock)" bash -c 'grep -q Unbounded /usr/share/plasma/plasmoids/org.smoky.logo/contents/ui/main.qml && grep -q "start-here" /usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-zzzzzz-zone-v4.js'
check "barre : un seul script (plus d'empilement smoky-z*.js)" bash -c 'test "$(ls /usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-z*.js | wc -l)" = 1'
check "icônes du dock comme la maquette (tuile, trait #EDEDF0)" bash -c 'for n in smoky-notes smoky-planner smoky-budget smoky-campus smoky-fichiers firefox utilities-terminal systemsettings start-here; do grep -q "#EDEDF0" /usr/share/icons/Smoky/apps/scalable/$n.svg || exit 1; done'
check "v1.23 : carte NVIDIA lue par smokyctl (plus de Python relancé par la barre)" bash -c 'XDG_RUNTIME_DIR=$(mktemp -d) smokyctl carte | python3 -c "import json,sys; assert \"gpu\" in json.load(sys.stdin)" && test ! -e /usr/libexec/smoky/stats && ! grep -rq "smoky/stats" /usr/share/plasma/plasmoids /usr/libexec/smoky'
check "v1.24 : limites d'usine rendues à l'arrêt de smokyd" bash -c 'grep -q "^ExecStopPost=-/usr/bin/smokyd rendre" /usr/lib/systemd/system/smokyd.service && SMOKY_SYSFS_ROOT=$(mktemp -d) SMOKY_RUN_DIR=$(mktemp -d) timeout 5 smokyd rendre'
check "centre de contrôle : état lu par smokyctl (plus de Python relancé par le panneau)" bash -c 'smokyctl centre etat | python3 -c "import json,sys; d=json.load(sys.stdin); assert set(d) >= {\"wifi\",\"bt\",\"screen\",\"sound\",\"brightness\"}" && test ! -e /usr/libexec/smoky/centre && ! grep -rq "libexec/smoky/centre" /usr/share/plasma/plasmoids /usr/libexec'
check "SMOKY VISIONNEUSE installée"          bash -c 'test -x /usr/bin/smoky-visionneuse && grep -q "application/pdf=smoky-visionneuse" /etc/xdg/mimeapps.list'
check "rendu PDF (QtPdf ou poppler)"         bash -c 'python3 -c "from PySide6 import QtPdf" 2>/dev/null || command -v pdftoppm'
check "SMOKY FICHIERS installé"               bash -c 'test -x /usr/bin/smoky-fichiers && test -s /usr/share/applications/smoky-fichiers.desktop'
check "dossiers ouverts par SMOKY FICHIERS"  grep -q "inode/directory=smoky-fichiers.desktop" /etc/xdg/mimeapps.list
check "udisks (ouvrir clé USB / disque externe)"    bash -c 'command -v udisksctl && command -v lsblk'
check "SMOKY BUDGET installé"                 bash -c 'test -x /usr/bin/smoky-budget && test -s /usr/share/applications/smoky-budget.desktop && test -s /usr/share/icons/hicolor/scalable/apps/smoky-budget.svg'
check "pas de réglages NVIDIA X11 au démarrage" bash -c '! test -e /etc/xdg/autostart/nvidia-settings-load.desktop'
check "initrd sans pilote NVIDIA (démarrage plus court)" bash -c 'for i in /usr/lib/modules/*/initramfs.img; do lsinitrd "$i" 2>/dev/null | grep -qE "/nvidia[a-z_-]*\.ko" && exit 1; done; exit 0'
check "initrd sans amdgpu (étape pre-udev plus courte, écran de démarrage plus tôt)" bash -c '! lsinitrd /usr/lib/modules/*/initramfs.img 2>/dev/null | grep -qE "/amdgpu\.ko"'
check "Bluetooth allumé à l'ouverture de session" grep -qx "launchState=enable" /etc/xdg/bluedevilglobalrc
# Informatif : sécurité telle que livrée par l'image (plan, phase 3)
echo "  info  trousseau à la connexion : $(grep -l pam_kwallet /etc/pam.d/* 2>/dev/null | tr '\n' ' ')"
echo "  info  pare-feu : zone par défaut $(grep -h '^DefaultZone' /etc/firewalld/firewalld.conf /usr/lib/firewalld/firewalld.conf 2>/dev/null | head -1) ; activé : $(systemctl is-enabled firewalld 2>/dev/null)"
echo "  info  zone FedoraWorkstation : $(grep -oE '<(service|port)[^>]*>' /usr/lib/firewalld/zones/FedoraWorkstation.xml 2>/dev/null | tr '\n' ' ')"
# Informatif : ce que fait l'étape dracut-pre-udev (~5 s sur le Z13, 3,4 s de calcul) : ses scripts et les
# pilotes chargés de force (force_drivers est chargé à cette étape, avant udev).
for i in /usr/lib/modules/*/initramfs.img; do
  echo "  info  initrd $(basename "$(dirname "$i")") : scripts pre-udev :" \
    $(lsinitrd "$i" 2>/dev/null | grep -oE 'hooks/pre-udev/[^ ]+' | sed 's|hooks/pre-udev/||' | sort -u | tr '\n' ' ')
  echo "  info  force_drivers :" $(lsinitrd -f etc/cmdline.d/*.conf "$i" 2>/dev/null | tr '\n' ' ' | head -c 300) \
    $(grep -h force_drivers /usr/lib/dracut/dracut.conf.d/*.conf /etc/dracut.conf.d/*.conf 2>/dev/null | tr '\n' ' ')
done
check "veille : lecteur SD déchargé, Flatpak sur secteur" bash -c 'test -x /usr/lib/systemd/system-sleep/smoky-lecteur-sd && grep -q ConditionACPower /usr/lib/systemd/system/flatpak-system-update.service.d/10-smoky.conf'
check "services NVIDIA calmes en mode Éco"    bash -c 'grep -q "ConditionPathExists=/etc/smoky/nvidia-persistenced" /usr/lib/systemd/system/nvidia-persistenced.service.d/10-smoky.conf && grep -q "ConditionPathExistsGlob=/dev/nvidia" /usr/lib/systemd/system/nvidia-cdi-refresh.service.d/10-smoky.conf'
check "SMOKY NAS installé (rclone, trousseau)" bash -c 'test -x /usr/bin/smoky-nas && command -v rclone >/dev/null && command -v secret-tool >/dev/null && test -s /usr/share/applications/smoky-nas.desktop && test -s /usr/lib/systemd/user/smoky-nas-sync.timer'
check "Claude Code (lanceur, install. officielle)" bash -c 'test -x /usr/bin/smoky-claude && grep -aq "https://claude.ai/install.sh" /usr/bin/smoky-claude && test -s /usr/share/applications/smoky-claude.desktop'
check "Epic : AppImage officielle (smoky-epic), Flatpak retiré" bash -c 'test -x /usr/bin/smoky-epic && smoky-lanceur | grep -q "EpicGamesLauncher-x86_64.AppImage" && test -f /usr/share/applications/smoky-epic.desktop && grep -q "com.epicgames.launcher; do" /usr/libexec/smoky/applis && systemctl is-enabled smoky-applis.timer | grep -q enabled'
check "OmniRCM installé (binaire Linux, règle udev, groupe, icône)" bash -c 'test -x /usr/lib/omnircm/OmniRCM && test -L /usr/bin/omnircm && grep -q "nintendo_switch" /etc/udev/rules.d/70-switch.rules && grep -q uaccess /etc/udev/rules.d/70-switch.rules && getent group nintendo_switch >/dev/null && test -f /usr/share/applications/smoky-omnircm.desktop && test -f /usr/share/icons/Smoky/apps/scalable/smoky-omnircm.svg'
check "OmniRCM : empreinte SHA-256 figée vérifiée (tiers.sha256)" bash -c 'grep -q " /usr/lib/omnircm/OmniRCM$" /usr/share/smoky/tiers.sha256 && sha256sum -c /usr/share/smoky/tiers.sha256'
check "Prism installé (RPM officiel, icône de la maquette)" bash -c 'command -v prism >/dev/null && test -f /usr/share/applications/Prism.desktop -o -n "$(grep -l "^Exec=prism" /usr/share/applications/*.desktop)" && grep -q "#EDEDF0" /usr/share/icons/Smoky/apps/scalable/prism.svg'
check "FUSE pour les AppImage" bash -c 'rpm -q fuse-libs >/dev/null || rpm -q fuse3-libs >/dev/null'
check "réglages du noyau pour Easy Anti-Cheat (Fortnite)" grep -q "lockdown=integrity" /usr/lib/bootc/kargs.d/20-smoky-anticheat.toml
check "groupe plugdev (clés de sécurité, claviers programmables)" bash -c 'grep -q "^g plugdev" /usr/lib/sysusers.d/smoky-plugdev.conf'
check "clavier Inateck : correctif HID-BPF prêt"  bash -c 'command -v udev-hid-bpf >/dev/null && test -s /usr/lib/firmware/hid/bpf/smoky-inateck-kb01105.bpf.o && grep -q 3373 /usr/lib/udev/rules.d/82-smoky-inateck.rules && udev-hid-bpf inspect /usr/lib/firmware/hid/bpf/smoky-inateck-kb01105.bpf.o >/dev/null'
check "écran « Activation de la RTX 3080 » au passage en BEAST" bash -c 'd=/usr/share/plymouth/themes/smoky; test -s $d/rtx.png && test -s $d/eco.png && test -s $d/point-braise.png && grep -q "SetUpdateStatusFunction" $d/smoky.script && grep -q "smoky-rtx" $d/smoky.script && grep -aq "smoky-rtx" /usr/bin/smokyd'
check "écran de démarrage sans caractère manquant" bash -c 'd=/usr/share/plymouth/themes/smoky; test -s $d/point.png && test -s $d/puce.png && test -s $d/mot-de-passe.png && ! grep -q "Image.Text(\"•" $d/smoky.script'
check "connexion : un seul clavier virtuel" bash -c '! grep -q "inputmethod maliit" /etc/sddm.conf.d/zz-smoky.conf && grep -q "^InputMethod=qtvirtualkeyboard" /etc/sddm.conf.d/zz-smoky.conf'
check "GRUB : pas de barre figée après le menu" bash -c '! grep -q "progress_bar" /usr/share/smoky/grub/themes/smoky/theme.txt'
check "pas d'\''écran de chargement KDE" grep -q "^Engine=none" /etc/xdg/ksplashrc
check "GRUB : console plein écran (pas de rectangle au chargement)" grep -q '^terminal-width: "100%"' /usr/share/smoky/grub/themes/smoky/theme.txt
check "SMOKY Moniteur installé"            bash -c 'test -x /usr/bin/smoky-moniteur && test -s /usr/share/applications/smoky-moniteur.desktop && smoky-moniteur --texte | grep -q "^Processeur"'
check "icônes Steam, Epic, NAS, Claude, Moniteur, OmniRCM (maquette)" bash -c 'for n in steam com.valvesoftware.Steam com.epicgames.launcher smoky-nas smoky-claude smoky-moniteur smoky-omnircm; do grep -q "#EDEDF0" /usr/share/icons/Smoky/apps/scalable/$n.svg || exit 1; done'
if rpm -q steam >/dev/null 2>&1; then echo "  ok    Steam inclus dans l'image ($(rpm -q steam))"
else echo "  info  Steam pas dans l'image : installé depuis Flathub au premier démarrage"; fi
check "mises à jour automatiques activées"   bash -c 'systemctl is-enabled smoky-maj-auto.timer | grep -q enabled'
check "jamais de redémarrage automatique"    bash -c '! systemctl is-enabled bootc-fetch-apply-updates.timer 2>/dev/null | grep -qx enabled'
check "démarrage surveillé activé"          bash -c 'systemctl is-enabled smoky-sante.timer | grep -q enabled && test -x /usr/libexec/smoky/sante'
check "outils du retour arrière"             bash -c 'command -v grub2-editenv && command -v ostree && command -v rpm-ostree'
check "script de mise à jour"                bash -c 'test -x /usr/libexec/smoky/maj && python3 -m py_compile /usr/libexec/smoky/maj'
check "nom SMOKY OS dans os-release"         grep -q '^NAME="SMOKY OS"' /usr/lib/os-release
check "ID fedora conservé"                   grep -q '^ID=fedora' /usr/lib/os-release
check "KWin (Wayland) présent"               bash -c 'command -v kwin_wayland'
check "bootc présent (mises à jour, retour)" command -v bootc

# smokyd lancé une fois sur un faux /sys : il doit produire un état SILENT valide
tmp=$(mktemp -d)
if (cd "$tmp" && SMOKY_CURSEURS=/usr/share/icons/Smoky-cursors SMOKY_APPLIQUER_THEME=/usr/libexec/smoky/appliquer-theme \
      PYTHONDONTWRITEBYTECODE=1 timeout 60 python3 /tests/lancer.py discover -s /tests/curseurs) >"$tmp/log-curseurs" 2>&1; then
  ok "curseur SMOKY : $(grep -o 'Ran [0-9]* tests' "$tmp/log-curseurs")"
else
  ko "curseur SMOKY : tests"; tail -20 "$tmp/log-curseurs"
fi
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

# Copie du menu de démarrage dans un faux /boot/grub2, deux fois (la 2e ne doit rien changer)
tmp=$(mktemp -d)
mkdir -p "$tmp/grub2"
if SMOKY_GRUB_DIR="$tmp/grub2" /usr/libexec/smoky/grub-sync >/dev/null \
   && test -s "$tmp/grub2/custom.cfg" && test -s "$tmp/grub2/themes/smoky/theme.txt" \
   && SMOKY_GRUB_DIR="$tmp/grub2" /usr/libexec/smoky/grub-sync | grep -q "déjà à jour"; then
  ok "installation du menu de démarrage"
else
  ko "installation du menu de démarrage"
fi
# Plus de Windows (v0.86) : le menu ne cherche jamais bootmgfw.efi (message d'erreur en haut de l'écran sinon)
mkdir -p "$tmp/menu"
if SMOKY_GRUB_DIR="$tmp/menu" /usr/libexec/smoky/grub-sync >/dev/null \
   && ! grep -q bootmgfw "$tmp/menu/custom.cfg" && grep -q smoky_essais "$tmp/menu/custom.cfg"; then
  ok "menu de démarrage sans Windows"
else
  ko "menu de démarrage sans Windows"
fi
rm -rf "$tmp"

# SMOKY NOTES : tests du modèle et de l'interface (stylet simulé, gomme, lasso, export PDF)
tmp=$(mktemp -d)
if [[ -d /tests/notes ]]; then
  if (cd "$tmp" && HOME="$tmp" QT_QPA_PLATFORM=offscreen SMOKY_NOTES_LIB=/usr/lib/smoky-notes \
        PYTHONDONTWRITEBYTECODE=1 SMOKY_NOTES_CAPTURE="${CAPTURE_DIR:+$CAPTURE_DIR/smoky-notes.png}" \
        timeout 300 python3 /tests/lancer.py discover -s /tests/notes) >"$tmp/log" 2>&1; then
    ok "SMOKY NOTES : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "SMOKY NOTES : tests"; grep -v propagateSizeHints "$tmp/log" | tail -25
  fi
fi
rm -rf "$tmp"

# SMOKY PLANNER : rappels et agendas relus (service de session), modèle Python gardé pour Campus et la sauvegarde
tmp=$(mktemp -d)
if [[ -d /tests/planner ]]; then
  if (cd "$tmp" && HOME="$tmp" TZ=Europe/Paris QT_QPA_PLATFORM=offscreen SMOKY_PLANNER_LIB=/usr/lib/smoky-planner \
        PYTHONDONTWRITEBYTECODE=1 \
        timeout 300 python3 /tests/lancer.py discover -s /tests/planner) >"$tmp/log" 2>&1; then
    ok "SMOKY PLANNER : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "SMOKY PLANNER : tests"; grep -v propagateSizeHints "$tmp/log" | tail -25
  fi
fi
rm -rf "$tmp"

# SMOKY CAMPUS : client Moodle contre un faux Moodle, trousseau simulé, fenêtre
tmp=$(mktemp -d)
if [[ -d /tests/campus ]]; then
  if (cd "$tmp" && HOME="$tmp" QT_QPA_PLATFORM=offscreen SMOKY_CAMPUS_LIB=/usr/lib/smoky-campus \
        SMOKY_PLANNER_LIB=/usr/lib/smoky-planner PYTHONDONTWRITEBYTECODE=1 \
        SMOKY_CAMPUS_CAPTURE="${CAPTURE_DIR:+$CAPTURE_DIR/smoky-campus.png}" \
        timeout 300 python3 /tests/lancer.py discover -s /tests/campus) >"$tmp/log" 2>&1; then
    ok "SMOKY CAMPUS : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "SMOKY CAMPUS : tests"; grep -v propagateSizeHints "$tmp/log" | tail -25
  fi
fi
rm -rf "$tmp"

# Écran de connexion (faux objets SDDM) : chargement, connexion, échec
tmp=$(mktemp -d)
if [[ -d /tests/sddm ]]; then
  if (cd "$tmp" && HOME="$tmp" QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 \
        SMOKY_SDDM_THEME=/usr/share/sddm/themes/smoky SMOKY_SDDM_CONF=/etc/sddm.conf.d/zz-smoky.conf SMOKY_WALLPAPER=/usr/share/wallpapers/SmokyLiquide/contents/images/2560x1600.jpg \
        SMOKY_SDDM_CAPTURE="${CAPTURE_DIR:+$CAPTURE_DIR/connexion.png}" \
        timeout 90 python3 /tests/lancer.py discover -s /tests/sddm) >"$tmp/log" 2>&1; then
    ok "écran de connexion : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "écran de connexion : tests"; grep -v propagateSizeHints "$tmp/log" | tail -25
  fi
fi
rm -rf "$tmp"

# SMOKY VISIONNEUSE : photos, PDF, corbeille, fenêtre
tmp=$(mktemp -d)
if [[ -d /tests/nas ]]; then
  if (cd "$tmp" && HOME="$tmp" SMOKY_NAS=/usr/bin/smoky-nas PYTHONDONTWRITEBYTECODE=1 \
        timeout 180 python3 /tests/lancer.py discover -s /tests/nas) >"$tmp/log-nas" 2>&1; then
    ok "SMOKY NAS : $(grep -o 'Ran [0-9]* tests' "$tmp/log-nas")"
  else
    ko "SMOKY NAS : tests"; tail -30 "$tmp/log-nas"
  fi
fi
if [[ -d /tests/clavier ]]; then
  if (cd "$tmp" && SMOKY_REGLE_INATECK=/usr/lib/udev/rules.d/82-smoky-inateck.rules SMOKY_HID_BPF_SRC=/usr/src/smoky-hid-bpf SMOKY_HID_BPF_OBJ=/usr/lib/firmware/hid/bpf/smoky-inateck-kb01105.bpf.o \
        PYTHONDONTWRITEBYTECODE=1 timeout 120 python3 /tests/lancer.py discover -s /tests/clavier) >"$tmp/log-clavier" 2>&1; then
    ok "clavier Inateck : $(grep -o 'Ran [0-9]* tests' "$tmp/log-clavier")$(grep -o 'skipped=[0-9]*' "$tmp/log-clavier" | sed 's/^/, /')"
  else
    ko "clavier Inateck : tests"; tail -30 "$tmp/log-clavier"
  fi
fi
if [[ -d /tests/helper ]]; then
  if (cd "$tmp" && HOME="$tmp" SMOKY_HELPER_DIR=/usr/libexec/smoky-helper SMOKY_NOUVEAUTES=/usr/share/smoky/nouveautes.json SMOKY_ANIMATIONS_CMD=/usr/libexec/smoky/animations SMOKY_ESSAIS=/usr/share/smoky/essais.json \
        QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 timeout 900 python3 /tests/lancer.py discover -s /tests/helper) >"$tmp/log-helper" 2>&1; then
    ok "Helper, Nouveautés et animations : $(grep -o 'Ran [0-9]* tests' "$tmp/log-helper")"
  else
    ko "Helper, carte Nouveautés : tests"; tail -30 "$tmp/log-helper"
  fi
fi
if [[ -d /tests/visionneuse ]]; then
  if (cd "$tmp" && HOME="$tmp" QT_QPA_PLATFORM=offscreen SMOKY_VISIONNEUSE=/usr/bin/smoky-visionneuse PYTHONDONTWRITEBYTECODE=1 \
        timeout 300 python3 /tests/lancer.py discover -s /tests/visionneuse) >"$tmp/log" 2>&1; then
    ok "SMOKY VISIONNEUSE : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "SMOKY VISIONNEUSE : tests"; grep -v propagateSizeHints "$tmp/log" | tail -25
  fi
fi
rm -rf "$tmp"

# SMOKY FICHIERS : opérations, corbeille, disques (NTFS en lecture seule), fenêtre
tmp=$(mktemp -d)
if [[ -d /tests/fichiers ]]; then
  if (cd "$tmp" && HOME="$tmp" SMOKY_FICHIERS_LIB=/usr/lib/smoky-fichiers PYTHONDONTWRITEBYTECODE=1 \
        timeout 300 python3 /tests/lancer.py discover -s /tests/fichiers) >"$tmp/log" 2>&1; then
    ok "SMOKY FICHIERS, corbeille de la Visionneuse : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "SMOKY FICHIERS : tests"; tail -25 "$tmp/log"
  fi
fi
rm -rf "$tmp"

# SMOKY BUDGET : le modèle Python, encore lu par la sauvegarde
tmp=$(mktemp -d)
if [[ -d /tests/budget ]]; then
  if (cd "$tmp" && HOME="$tmp" QT_QPA_PLATFORM=offscreen SMOKY_BUDGET_LIB=/usr/lib/smoky-budget PYTHONDONTWRITEBYTECODE=1 \
        timeout 300 python3 /tests/lancer.py discover -s /tests/budget) >"$tmp/log" 2>&1; then
    ok "SMOKY BUDGET : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "SMOKY BUDGET : tests"; grep -v propagateSizeHints "$tmp/log" | tail -25
  fi
fi
rm -rf "$tmp"

# Démarrage surveillé : compteur GRUB, succès, retour arrière, garder, réessayer (faux outils)
tmp=$(mktemp -d)
if [[ -d /tests/sante ]]; then
  if (cd "$tmp" && SMOKY_SANTE=/usr/libexec/smoky/sante PYTHONDONTWRITEBYTECODE=1 \
        timeout 60 python3 /tests/lancer.py discover -s /tests/sante) >"$tmp/log" 2>&1; then
    ok "démarrage surveillé : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "démarrage surveillé : tests"; tail -25 "$tmp/log"
  fi
fi
rm -rf "$tmp"

# Mises à jour : script avec un faux bootc (prête / à jour / erreur / batterie)
tmp=$(mktemp -d)
if [[ -d /tests/maj ]]; then
  if (cd "$tmp" && SMOKY_MAJ=/usr/libexec/smoky/maj PYTHONDONTWRITEBYTECODE=1 \
        timeout 240 python3 /tests/lancer.py discover -s /tests/maj) >"$tmp/log" 2>&1; then
    ok "mises à jour : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "mises à jour : tests"; tail -25 "$tmp/log"
  fi
fi
rm -rf "$tmp"

# Rapport de diagnostic : toutes les rubriques, rien de privé, jamais bloqué
tmp=$(mktemp -d)
if [[ -d /tests/diag ]]; then
  if (cd "$tmp" && SMOKY_DIAG_SCRIPT=/usr/libexec/smoky/diag PYTHONDONTWRITEBYTECODE=1 \
        timeout 300 python3 /tests/lancer.py discover -s /tests/diag) >"$tmp/log" 2>&1; then
    ok "rapport de diagnostic : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "rapport de diagnostic : tests"; tail -20 "$tmp/log"
  fi
fi
rm -rf "$tmp"

# Veille : lecteur microSD remis en marche au réveil (faux /sys)
tmp=$(mktemp -d)
if [[ -d /tests/veille ]]; then
  if (cd "$tmp" && SMOKY_SD_HOOK=/usr/lib/systemd/system-sleep/smoky-lecteur-sd \
        SMOKY_VEILLE_HOOK=/usr/lib/systemd/system-sleep/smoky-veille PYTHONDONTWRITEBYTECODE=1 \
        timeout 60 python3 /tests/lancer.py discover -s /tests/veille) >"$tmp/log" 2>&1; then
    ok "veille (lecteur microSD, mesure S0ix) : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "lecteur microSD au réveil : tests"; tail -20 "$tmp/log"
  fi
fi
rm -rf "$tmp"

# v0.91 : smoky-notify parle à KWin avec le qdbus présent dans l'image (Fedora : qdbus-qt6)
check "smoky-notify trouve qdbus pour KWin" bash -c 'grep -aq qdbus-qt6 /usr/bin/smoky-session && (command -v qdbus6 || command -v qdbus-qt6 || command -v qdbus) >/dev/null'

# v0.90 : essai de chaleur seconde par seconde (chronologie lue par le diagnostic)
check "thermique : chronologie de l'essai de chaleur" bash -c '/usr/libexec/smoky/thermique --chronologie >/dev/null && grep -q -- "--chronologie" /usr/libexec/smoky/diag'

# v0.89 : corrections vues sur les captures du Z13 (dossiers argent, Planner en demi-écran, Budget, Fichiers)
check "dossiers argent SMOKY (liseré glacier, plus le bleu Breeze)" bash -c 'for n in folder inode-directory user-home folder-documents folder-download folder-pictures; do grep -q "#9FB8FF" /usr/share/icons/Smoky/places/scalable/$n.svg || exit 1; done'

# Retrait de Bazzite : outil, sgdisk, tests sur faux disque
check "retrait de Bazzite (outil + sgdisk + partx)" bash -c 'test -x /usr/bin/smoky-retirer-bazzite && test -x /usr/libexec/smoky/retirer-bazzite && command -v sgdisk >/dev/null && command -v partx >/dev/null && command -v efibootmgr >/dev/null'
tmp=$(mktemp -d)
if [[ -d /tests/retrait ]]; then
  if (cd "$tmp" && SMOKY_RETRAIT_SCRIPT=/usr/libexec/smoky/retirer-bazzite PYTHONDONTWRITEBYTECODE=1 \
        timeout 60 python3 /tests/lancer.py discover -s /tests/retrait) >"$tmp/log" 2>&1; then
    ok "retrait de Bazzite : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "retrait de Bazzite : tests"; tail -20 "$tmp/log"
  fi
fi
rm -rf "$tmp"

# Mesure thermique en lecture seule (base avant tout réglage)
tmp=$(mktemp -d)
if [[ -d /tests/thermique ]]; then
  if (cd "$tmp" && SMOKY_THERMIQUE_SCRIPT=/usr/libexec/smoky/thermique PYTHONDONTWRITEBYTECODE=1 \
        timeout 60 python3 /tests/lancer.py discover -s /tests/thermique) >"$tmp/log" 2>&1; then
    ok "mesure thermique : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "mesure thermique : tests"; tail -20 "$tmp/log"
  fi
fi
rm -rf "$tmp"

# Centre de contrôle : bouton Rotation (quart de tour via kscreen-doctor)
tmp=$(mktemp -d)
if [[ -d /tests/centre ]]; then
  if (cd "$tmp" && PYTHONDONTWRITEBYTECODE=1 \
        timeout 60 python3 /tests/lancer.py discover -s /tests/centre) >"$tmp/log" 2>&1; then
    ok "bouton Rotation : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "bouton Rotation : tests"; tail -20 "$tmp/log"
  fi
fi
rm -rf "$tmp"

# Applis tierces : Epic en AppImage, Horizon (v1.03), Heroic retiré, Steam Flathub seulement sans Steam RPM
tmp=$(mktemp -d)
if [[ -d /tests/applis ]]; then
  if (cd "$tmp" && SMOKY_APPLIS_SCRIPT=/usr/libexec/smoky/applis SMOKY_LANCEUR=/usr/bin/smoky-lanceur PYTHONDONTWRITEBYTECODE=1 \
        timeout 120 python3 /tests/lancer.py discover -s /tests/applis) >"$tmp/log" 2>&1; then
    ok "applis tierces : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "applis tierces : tests"; tail -20 "$tmp/log"
  fi
fi
rm -rf "$tmp"

# Interrupteur de police système (liquide ↔ classique)
tmp=$(mktemp -d)
if [[ -d /tests/police ]]; then
  if (cd "$tmp" && HOME="$tmp" SMOKY_POLICE_SCRIPT=/usr/libexec/smoky/police PYTHONDONTWRITEBYTECODE=1 \
        timeout 60 python3 /tests/lancer.py discover -s /tests/police) >"$tmp/log" 2>&1; then
    ok "police système : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "police système : tests"; tail -25 "$tmp/log"
  fi
fi
rm -rf "$tmp"

# Fond d'écran qui suit le mode (chrome liquide ↔ sa version BEAST), jamais un fond personnel
tmp=$(mktemp -d)
if [[ -d /tests/notify ]]; then
  if (cd "$tmp" && HOME="$tmp" PYTHONDONTWRITEBYTECODE=1 \
        SMOKY_HELPER_DIR=/usr/libexec/smoky-helper QT_QPA_PLATFORM=offscreen SMOKY_DESKTOPTHEMES=/usr/share/plasma/desktoptheme \
        timeout 450 python3 /tests/lancer.py discover -s /tests/notify) >"$tmp/log" 2>&1; then
    ok "fond selon le mode et fenêtre XG Mobile : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "fond selon le mode et fenêtre XG Mobile : tests"; tail -25 "$tmp/log"
  fi
fi
rm -rf "$tmp"

# Widgets Plasma (faux modules Plasma) et thème : chargement QML sans erreur, SVG valides
tmp=$(mktemp -d)
if [[ -d /tests/plasma ]]; then
  if (cd "$tmp" && HOME="$tmp" QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 \
        SMOKY_PLASMOIDS=/usr/share/plasma/plasmoids SMOKY_SHARE=/usr/share SMOKY_APPLIQUER_THEME=/usr/libexec/smoky/appliquer-theme \
        SMOKY_WIDGETS_CAPTURE="${CAPTURE_DIR:-}" \
        timeout 120 python3 /tests/lancer.py discover -s /tests/plasma) >"$tmp/log" 2>&1; then
    ok "widgets et thème : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "widgets et thème : tests"; grep -v propagateSizeHints "$tmp/log" | tail -25
  fi
fi
rm -rf "$tmp"

# La fenêtre SMOKY Helper se dessine vraiment (sans écran), avec un état d'exemple
tmp=$(mktemp -d)
if HOME="$tmp" timeout 60 /usr/bin/smoky-helper --capture "$tmp/fenetre.png" silent >"$tmp/log" 2>&1 && test -s "$tmp/fenetre.png"; then
  ok "fenêtre SMOKY Helper affichée"
  if [[ -n "${CAPTURE_DIR:-}" ]]; then cp "$tmp/fenetre.png" "$CAPTURE_DIR/smoky-helper.png"; fi
else
  ko "fenêtre SMOKY Helper affichée"; tail -20 "$tmp/log"
fi
rm -rf "$tmp"

check "v0.94 : diag avec plantages suivis et journaux Epic masqués" bash -c 'grep -q "Plantages suivis" /usr/libexec/smoky/diag && grep -q "Epic Games et Fortnite" /usr/libexec/smoky/diag && grep -q "^masquer()" /usr/libexec/smoky/diag && bash -n /usr/libexec/smoky/diag'
check "v0.95 : Campus vérifie l'hôte exact avant d'envoyer le jeton" grep -q "def meme_site" /usr/lib/smoky-campus/smoky_campus/moodle.py
check "v0.96 : qui réveille le processeur (sans droits), mesures espacées sur batterie" bash -c '/usr/libexec/smoky/reveils 1 | grep -q "réveillent le plus" && grep -q "reveils 5" /usr/libexec/smoky/diag && grep -q "periodeMesures: st.on_ac === false ? 30000" /usr/share/plasma/plasmoids/org.smoky.energie/contents/ui/main.qml'
check "v0.97 : détecteur d'ergonomie partagé, mode étroit Campus, puces ≥ 44 px" bash -c 'test -s /usr/lib/smoky-ui/smoky_ui/capture.py && grep -q "boutonARendre" /usr/lib/smoky-campus/smoky_campus/main.qml && grep -q "implicitWidth: Math.max(Theme.touch" /usr/lib/smoky-ui/qml/Smoky/Chip.qml'
check "v0.98 : Notes en demi-écran (barre sur plusieurs lignes, volet repliable)" bash -c 'grep -q "def _ranger_barre" /usr/lib/smoky-notes/smoky_notes/main.py && grep -q "REPLI = 1000" /usr/lib/smoky-notes/smoky_notes/main.py'
check "v0.99 : noms de cahiers élidés dans Notes, listes contrôlées par le détecteur" bash -c 'grep -q "fm.elidedText(name, Qt.ElideRight, " /usr/lib/smoky-notes/smoky_notes/main.py && grep -q "LISTE_MARGES" /usr/lib/smoky-ui/smoky_ui/capture.py'
if [[ -d /tests/capture ]]; then
  check "v0.97 : détecteur d'ergonomie (tests)" bash -c 'cd "$(mktemp -d)" && HOME="$PWD" QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 timeout 60 python3 /tests/lancer.py discover -s /tests/capture'
fi
# Hygiène ostree : systemd-remount-fs et bootloader-update sautés seulement quand ils ne peuvent rien faire
check "v1.00 : hygiène ostree : drop-ins des unités connues présents, script exécutable" bash -c 'test -x /usr/libexec/smoky/unites-connues && bash -n /usr/libexec/smoky/unites-connues && grep -qF "exec /usr/libexec/smoky/unites-connues remount-fs" /usr/lib/systemd/system/systemd-remount-fs.service.d/10-smoky.conf && grep -qF "exec /usr/libexec/smoky/unites-connues chargeur" /usr/lib/systemd/system/bootloader-update.service.d/10-smoky.conf'
check "v1.00 : hygiène ostree : systemd-analyze verify sans remarque sur les drop-ins" bash -c 'for u in systemd-remount-fs.service bootloader-update.service; do [ -e /usr/lib/systemd/system/$u ] || continue; ! systemd-analyze verify --man=no $u 2>&1 | grep -E "10-smoky|unites-connues" || exit 1; done'
check "v1.00 : hygiène ostree : tests des conditions (fichiers installés)" env SMOKY_RACINE_SYSTEME=/ PYTHONDONTWRITEBYTECODE=1 timeout 120 python3 /tests/lancer.py discover -s /tests/ostree
# Le shim RÉEL de l'image face au micrologiciel du Z13 (Secure Boot actif, db avec 2011 et sans 2023) : sauté
check "v1.00 : hygiène ostree : bootloader-update sauté avec le shim de l'image et le micrologiciel du Z13" bash -c '
  e=$(mktemp -d); printf "\007\000\000\000\001" > "$e/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"
  { printf "\007\000\000\000"; head -c 120 /dev/zero; printf "Microsoft Corporation UEFI CA 2011 Microsoft Corporation Third Party Marketplace Root"; } > "$e/db-d719b2cb-3d3a-4596-a3bc-dad00e67656f"
  SMOKY_EFIVARS="$e" /usr/libexec/smoky/unites-connues chargeur; r=$?; rm -rf "$e"; [ $r -eq 1 ]'
check "v1.00 : clavier tactile : dictionnaire français" bash -c 'rpm -q hunspell-fr && ls /usr/share/hunspell/fr_FR.dic /usr/share/myspell/fr_FR.dic 2>/dev/null | grep -q .'
check "v1.01 : thème global : écran de chargement SMOKY, sélecteur de fenêtres qui existe" bash -c 'l=/usr/share/plasma/look-and-feel/org.smoky.desktop/contents; test -s $l/splash/Splash.qml && test -s $l/splash/images/logo.png && n=$(sed -n "/WindowSwitcher/,/^\[/s/^LayoutName=//p" $l/defaults) && test -n "$n" && test -d /usr/share/kwin/tabbox/$n -o -d /usr/share/kwin-wayland/tabbox/$n && grep -q "^Theme=org.smoky.desktop" $l/defaults'
check "v1.03 : Campus passe aussi par le Toast partagé" bash -c 'f=/usr/lib/smoky-campus/smoky_campus/main.qml; grep -q "Toast {" $f && ! grep -q toastText $f'
check "v1.03 : Horizon (lanceur officiel épinglé, entrée de menu unique, icône du thème, bibliothèques présentes)" bash -c 'test -x /usr/bin/smoky-horizon && smoky-lanceur | grep -A2 "^smoky-horizon : launcher-v" | grep -Eq "SHA-256  [0-9a-f]{64}$" && grep -q "^Exec=smoky-horizon$" /usr/share/applications/horizon-launcher.desktop && grep -q "#EDEDF0" /usr/share/icons/Smoky/apps/scalable/horizon.svg && for l in libxcb.so.1 libxkbcommon.so.0 libxkbcommon-x11.so.0; do ldconfig -p | grep -q "$l " || { echo "manque $l"; exit 1; }; done'
check "v1.04 : minuteurs Fedora sans objet (countme, cache dnf, 2e téléchargement des mises à jour) sous condition" bash -c 'test "$(systemctl cat rpm-ostree-countme.service rpm-ostreed-automatic.service dnf-makecache.service 2>/dev/null | grep -c "10-smoky.conf")" = 3 && systemctl is-enabled smoky-maj-auto.timer | grep -q enabled'
check "v1.04 : RTX 3050 Ti au maximum en BEAST (option active, nvidia-smi présent)" bash -c 'grep -q "^rtx_max_beast=1" /etc/smoky/smokyd.conf && command -v nvidia-smi >/dev/null && grep -aq "RTX 3050 Ti : limite de puissance" /usr/bin/smokyd'
check "v1.04 : ménage sans casse (fonds SMOKY présents, rien de vital retiré)" bash -c 'test -s /usr/share/wallpapers/SmokyLiquide/contents/images/2560x1600.jpg && test -d /usr/share/wallpapers/SmokyLiquideBeast && rpm -q kernel-core bootc rpm-ostree NetworkManager plasma-workspace kwin sddm firefox pipewire cups >/dev/null'
echo "  info  ménage v1.04, encore présents : $(rpm -q open-vm-tools virtualbox-guest-additions qemu-guest-agent spice-vdagent plasma-workspace-wallpapers mariadb-server ModemManager qemu-user-static-aarch64 kf6-kio-doc 2>/dev/null | grep -v "not installed" | tr '\n' ' ')"
check "v1.05 : MariaDB d'Akonadi retirée (greffon cracklib compris), Akonadi lui-même gardé" bash -c 'for p in mariadb-server mariadb-cracklib-password-check akonadi-server-mysql; do ! rpm -q "$p" >/dev/null 2>&1 || { echo "encore là : $p"; exit 1; }; done; rpm -q akonadi-server'
check "v1.06 : barre et panneau Énergie ne réveillent plus la RTX endormie" env PYTHONDONTWRITEBYTECODE=1 timeout 60 python3 /tests/lancer.py discover -s /tests/gpu
check "v1.07 : nvidia-powerd ne démarre plus (Dynamic Boost refusé par le BIOS du Z13), réactivable" bash -c 'systemctl cat nvidia-powerd.service 2>/dev/null | grep -q "^ConditionPathExists=/etc/smoky/nvidia-powerd" && test ! -e /etc/smoky/nvidia-powerd'
check "v1.08 : smokyd suit la veille de la RTX (limite 40 W rendue à chaque réveil, jamais réveillée)" grep -aq "power/runtime_status" /usr/bin/smokyd
check "v1.09 : Ounce2NX (AppImage officielle épinglée, entrée de menu, icône du thème, kdialog, FUSE)" bash -c 'test -x /usr/bin/smoky-ounce2nx && smoky-lanceur | grep -A2 "^smoky-ounce2nx : v" | grep -Eq "SHA-256  [0-9a-f]{64}$" && grep -q "^Exec=smoky-ounce2nx$" /usr/share/applications/ounce2nx.desktop && grep -q "#EDEDF0" /usr/share/icons/Smoky/apps/scalable/ounce2nx.svg && command -v kdialog >/dev/null && command -v fusermount >/dev/null'
check "v1.11 : smokyd relit la limite de la RTX et note le refus du pilote (diag)" bash -c 'grep -aq "rtx_refusee" /usr/bin/smokyd && grep -aq "not supported" /usr/bin/smokyd && grep -q "rtx_refusee" /usr/libexec/smoky/diag'
check "v1.12 : BEAST choisi relâché sur batterie (smokyd) et annoncé (smoky-session)" bash -c 'grep -aq "beast_released" /usr/bin/smokyd && grep -aq "Mode automatique sur batterie" /usr/bin/smoky-session'
check "v1.13 : chaque veille mesurée (part S0ix, mode SMOKY) et montrée par le diag" bash -c 'test -x /usr/lib/systemd/system-sleep/smoky-veille && grep -q "smoky-veille" /usr/libexec/smoky/diag'
check "v1.13 : Budget, objectifs dans epargne.json, à part (modèle de la sauvegarde)" bash -c 'grep -q "def add_goal" /usr/lib/smoky-budget/smoky_budget/model.py && grep -q "epargne.json" /usr/lib/smoky-budget/smoky_budget/model.py'
check "v1.14 : police à empattements pour les formules de Notes" bash -c 'fc-list : family | grep -qiE "^(Noto Serif|DejaVu Serif|Liberation Serif)" && test -f /usr/lib/smoky-notes/smoky_notes/formule.py'
check "v1.14 : Budget multi-comptes (comptes.json)" bash -c 'grep -q "comptes.json" /usr/lib/smoky-budget/smoky_budget/model.py'
check "v1.14 : Notes, formules et dossiers (fichiers à part)" bash -c 'grep -q "formules-" /usr/lib/smoky-notes/smoky_notes/model.py && grep -q "dossiers.json" /usr/lib/smoky-notes/smoky_notes/model.py && test -f /usr/lib/smoky-notes/smoky_notes/dialogue_dossiers.py'
check "v1.14 : Campus, échéances et Tout télécharger" bash -c 'grep -q "def synchroniser" /usr/lib/smoky-campus/smoky_campus/echeances.py && grep -q "def downloadCourse" /usr/lib/smoky-campus/smoky_campus/app.py'
check "v1.14 : Fichiers, éjection, recherche en fond, annuler la corbeille" bash -c 'grep -q "^def eject" /usr/lib/smoky-fichiers/smoky_fichiers/core.py && grep -q "^def search_iter" /usr/lib/smoky-fichiers/smoky_fichiers/core.py'
check "v1.14 : centre de contrôle, tuile Son" bash -c 'smokyctl centre aide | grep -q "centre muet" && grep -q "muet" /usr/share/plasma/plasmoids/org.smoky.centre/contents/ui/main.qml'
check "v1.14 : lanceurs tiers en HTTPS strict, sans curl | bash" bash -c 'export HOME=$(mktemp -d) J=$(mktemp); mkdir $HOME/bin; printf "#!/bin/sh\necho \"\$@\" >> $J\nexit 6\n" > $HOME/bin/curl; chmod 755 $HOME/bin/curl; export PATH=$HOME/bin:$PATH; for f in smoky-epic smoky-ounce2nx smoky-horizon "smoky-lanceur claude-terminal"; do $f </dev/null >/dev/null 2>&1; test $? -eq 1 || exit 1; done; test $(grep -c -- "--proto =https --proto-redir =https --tlsv1.2 .* https://" $J) -eq 4'
check "v1.15 : Notes, pages infinies (infinies.json)" bash -c 'grep -q "infinies.json" /usr/lib/smoky-notes/smoky_notes/model.py'
check "v1.15 : rétroéclairage du clavier (smokyd, Helper)" bash -c 'grep -aq "KBD_BACKLIGHT_MAX" /usr/bin/smokyd && grep -aq "kbd_backlight" /usr/bin/smoky-helper'
check "v1.15 : anneau de focus au clavier (module Smoky)" bash -c 'grep -q "FocusRing" /usr/lib/smoky-ui/qml/Smoky/qmldir && test -f /usr/lib/smoky-ui/qml/Smoky/FocusRing.qml'
check "v1.15 : connexion, clavier de secours" test -s /usr/share/sddm/themes/smoky/KeyboardSecours.qml
check "v1.15 : synchro NAS sautée sans configuration" bash -c 'grep -q "^ConditionPathExists=%E/smoky/nas.json" /usr/lib/systemd/user/smoky-nas-sync.service'
check "v1.16 : Python des applis précompilé (sans date)" python3 -c '
import glob, sys, importlib.util
src = [p for p in glob.glob("/usr/lib/smoky-*/**/*.py", recursive=True)]
manque = []
for p in src:
    try: tete = open(importlib.util.cache_from_source(p), "rb").read(8)
    except OSError: manque.append(p); continue
    if tete[:4] != importlib.util.MAGIC_NUMBER or int.from_bytes(tete[4:8], "little") != 1: manque.append(p)
print(len(src), "fichiers, sans .pyc valable :", manque); sys.exit(not src or bool(manque))'
check "v1.16 : Budget, fiche d'une opération et export" grep -q "def csv(self, key.*transfers" /usr/lib/smoky-budget/smoky_budget/model.py
# v1.17 : sauvegarde locale (Notes, Budget, Planner, Campus, réglages) : aller-retour, pannes, archives piégées, secrets
tmp=$(mktemp -d)
if [[ -d /tests/sauvegarde ]]; then
  if (cd "$tmp" && HOME="$tmp" SMOKY_HELPER_DIR=/usr/libexec/smoky-helper QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 \
        timeout 420 python3 /tests/lancer.py discover -s /tests/sauvegarde) >"$tmp/log" 2>&1; then
    ok "sauvegarde locale : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "sauvegarde locale : tests"; tail -30 "$tmp/log"
  fi
fi
rm -rf "$tmp"
check "v1.17 : smoky-sauvegarde installé, minuteur désactivé par défaut" bash -c 'test -x /usr/bin/smoky-sauvegarde && HOME=$(mktemp -d) smoky-sauvegarde etat >/dev/null && test -s /usr/lib/systemd/user/smoky-sauvegarde.service && ! systemctl --global is-enabled --quiet smoky-sauvegarde.timer'
check "v1.17 : Notes, vue des pages et recherche" bash -c 'grep -rq "class VuePages\|vue des pages\|Vue des pages" /usr/lib/smoky-notes/smoky_notes/'
# v1.17 : recherche unique (KRunner et menu) : cahiers, formules, cours, devoirs, échéances, réglages
if [[ -d /tests/krunner ]]; then
  tmp=$(mktemp -d)
  if (cd "$tmp" && HOME="$tmp" SMOKY_USR=/usr PYTHONDONTWRITEBYTECODE=1 \
        timeout 180 python3 /tests/lancer.py discover -s /tests/krunner) >"$tmp/log" 2>&1 && { ! command -v dbus-run-session >/dev/null || ! grep -q skipped "$tmp/log"; }; then
    ok "v1.17 : recherche SMOKY : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "v1.17 : recherche SMOKY : tests (sauts permis seulement sans dbus-run-session)"; tail -25 "$tmp/log"
  fi
  rm -rf "$tmp"
fi
check "v1.17 : recherche, greffon et service D-Bus en place" bash -c 'test -x /usr/libexec/smoky/recherche && grep -q "^X-Plasma-DBusRunner-Service=org.smoky.recherche$" /usr/share/krunner/dbusplugins/smoky-recherche.desktop && grep -q "^Exec=/usr/libexec/smoky/recherche$" /usr/share/dbus-1/services/org.smoky.recherche.service'
check "v1.17 : recherche, chaque appli sait ouvrir un élément (--ouvrir)" bash -c 'test -s /usr/lib/smoky-ui/smoky_ui/ouvrir.py && for f in /usr/lib/smoky-notes/smoky_notes/main.py /usr/lib/smoky-campus/smoky_campus/app.py; do grep -q "ouvrir.demande(sys.argv)" "$f" || exit 1; done'
check "v1.17 : recherche, PyGObject présent" /usr/bin/python3 -IBc "from gi.repository import Gio, GLib"
check "v1.17 : verrouillage, écran de KDE présent" test -s /usr/share/plasma/shells/org.kde.plasma.desktop/contents/lockscreen/LockScreen.qml
# v1.18 — le système d'abord
check "v1.18 : widgets prévenus par smokyctl (plus de relecture en boucle)" bash -c 'test "$(SMOKY_RUN_DIR=/nonexistent smokyctl suivre - | head -1)" = absent && ! grep -l "cat /run/smoky" /usr/share/plasma/plasmoids/org.smoky.{mode,energie}/contents/ui/main.qml && test -s /usr/lib/smoky-ui/qml/Smoky/Suivi.qml'
check "v1.18 : pause au verrouillage (module D-Bus de Plasma présent)" bash -c 'test -s "$(qtpaths6 --query QT_INSTALL_QML 2>/dev/null || echo /usr/lib64/qt6/qml)/org/kde/plasma/workspace/dbus/qmldir"'
check "v1.18 : mesure d'autonomie (lecture seule, sans root)" bash -c 'export XDG_STATE_HOME=$(mktemp -d); /usr/libexec/smoky/autonomie 0.02 | grep -q "programmes les plus actifs" && /usr/libexec/smoky/autonomie --resume | grep -q "dernier rapport"'
check "v1.18 : smokyd.service confiné, /sys et /dev/nvidia* laissés ouverts" bash -c 'u=/usr/lib/systemd/system/smokyd.service; grep -q "^RestrictAddressFamilies=AF_UNIX AF_NETLINK$" $u && grep -q "^SystemCallErrorNumber=EPERM$" $u && ! grep -qE "^(ProtectKernelTunables|PrivateDevices|ProtectClock|DevicePolicy|ProtectSystem)=" $u && ! systemd-analyze verify --man=no smokyd.service 2>&1 | grep "smokyd.service"'
check "v1.18 : rappels, sauvegarde et synchro NAS sans droits inutiles" bash -c 'cd /usr/lib/systemd/user && grep -q "^RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK$" smoky-planner-actualiser.service && grep -q "^RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK$" smoky-campus-echeances.service && grep -q "^RestrictAddressFamilies=AF_UNIX$" smoky-sauvegarde.service && grep -q "^RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK$" smoky-nas-sync.service'
check "v1.18 : redirections ICMP ignorées" grep -qF "net.ipv4.conf.*.accept_redirects = 0" /usr/lib/sysctl.d/60-smoky-reseau.conf
check "v1.18 : diag dit si la signature des mises à jour est exigée" grep -q "signature exigée" /usr/libexec/smoky/diag

check "v1.18 : noyau et pilote NVIDIA signés par la clé du Z13 (trace de build/signatures.py)" bash -c 'k=$(ls /usr/lib/modules); grep -q "\"noyau\": \"$k\"" /usr/share/smoky/noyau-signe.json && grep -q 4e5c68474cb133fd8984d9599762cece9100c3e6cd8a9709aeaabd85dd9e70d1 /usr/share/smoky/noyau-signe.json && test "$(modinfo -k "$k" -F signer nvidia)" = "ublue kernel"'
check "v1.18 : Éco → Standard à chaud sur demande seulement (unité jamais activée, autres modes refusés)" bash -c 'u=/usr/lib/systemd/system/smoky-gpu-chaud.service; test -f $u && ! grep -q "^\[Install\]" $u && ! ls /etc/systemd/system/*.wants/smoky-gpu-chaud.service 2>/dev/null && smokyctl --help | grep -q -- "--maintenant" && { smokyd gpu-chaud xg 2>/dev/null; test $? -eq 2; }'
check "v1.18 : réglage « jeu » automatique, publié pour la session" bash -c 'grep -q "^jeu_auto=1" /etc/smoky/smokyd.conf && grep -q "^pl1_jeu=35" /etc/smoky/smokyd.conf && d=$(mktemp -d) && SMOKY_SYSFS_ROOT=$d SMOKY_RUN_DIR=$d/run SMOKY_SETTINGS=$d/h.conf smokyd --once | grep -q "\"game\":{\"active\":false,\"name\":null}"'
check "v1.18 : allègement : maliit absent, clavier tactile de Plasma présent" bash -c '! rpm -q maliit-keyboard >/dev/null 2>&1 && rpm -q plasma-keyboard >/dev/null && test -s /usr/share/applications/org.kde.plasma.keyboard.desktop'
check "v1.18 : langues français et anglais utilisables" bash -c 'for l in fr_FR en_US; do LC_ALL=$l.UTF-8 python3 -c "import locale; locale.setlocale(locale.LC_ALL, \"\")" || exit 1; done'
check "v1.18 : ModemManager et pont vidéo X11 sur demande, journal et plantages bornés" bash -c 'grep -q "^ConditionPathExists=/etc/smoky/modem" /usr/lib/systemd/system/ModemManager.service.d/10-smoky.conf && grep -q pont-video-x11 "/usr/lib/systemd/user/app-org.kde.xwaylandvideobridge@autostart.service.d/10-smoky.conf" && systemd-analyze cat-config systemd/journald.conf | grep "^SystemMaxUse=" | tail -1 | grep -q "=1G" && systemd-analyze cat-config systemd/coredump.conf | grep "^MaxUse=" | tail -1 | grep -q "=1G"'
tmp=$(mktemp -d)
if [[ -d /tests/allegement ]]; then
  if (cd "$tmp" && PYTHONDONTWRITEBYTECODE=1 \
        timeout 60 python3 /tests/lancer.py discover -s /tests/allegement) >"$tmp/log" 2>&1; then
    ok "v1.18 : allègement : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "v1.18 : allègement : tests"; tail -30 "$tmp/log"
  fi
fi
rm -rf "$tmp"

check "v1.18 : session automatique (jeu, cours) importable avec la bibliothèque standard seule" bash -c 'cd /usr/libexec/smoky-helper && python3 -B -S -c "import smoky_auto, ctypes; l = ctypes.CDLL(\"libsystemd.so.0\"); [getattr(l, f) for f in (\"sd_bus_open_user\", \"sd_bus_set_method_call_timeout\", \"sd_bus_call_method\", \"sd_bus_message_read\", \"sd_bus_message_unref\", \"sd_bus_flush_close_unref\")]; assert smoky_auto.reglages()"'
check "v1.18 : sauvegarde et synchro reportées en jeu" bash -c 'for u in smoky-sauvegarde smoky-nas-sync; do grep -qx "ConditionPathExists=!%t/smoky-notify/pause" /usr/lib/systemd/user/$u.service || exit 1; done'

check "v1.18 : pare-feu, zone Smoky minimale par défaut" bash -c 'set -o pipefail; [ "$(firewall-offline-cmd --get-default-zone)" = Smoky ] && firewall-offline-cmd --check-config >/dev/null && [ "$(firewall-offline-cmd --zone=Smoky --list-services | xargs -n1 | sort | xargs)" = "dhcpv6-client kdeconnect mdns" ] && [ -z "$(firewall-offline-cmd --zone=Smoky --list-ports)" ] && [ "$(firewall-offline-cmd --zone=Smoky-public --list-services)" = dhcpv6-client ]'
check "v1.18 : zone publique posée par NetworkManager (script accepté)" bash -c 'f=/usr/lib/NetworkManager/dispatcher.d/50-smoky-parefeu; [ "$(stat -c "%U %a" $f)" = "root 755" ] && bash -n $f && command -v nmcli firewall-cmd >/dev/null'

check "v1.18 : module ntsync présent et signé" bash -c 'k=$(ls /usr/lib/modules | head -1); modinfo -k "$k" -F signer ntsync | grep -q . && grep -qx ntsync /usr/lib/modules-load.d/ntsync.conf'
check "v1.18 : tâches de fond derrière les jeux" bash -c 'for u in smoky-maj-auto smoky-maj smoky-applis; do grep -qx "Slice=smokyfond.slice" /usr/lib/systemd/system/$u.service || exit 1; done; ! systemd-analyze verify --man=no smokyfond.slice 2>&1 | grep smokyfond'
check "v1.18 : mesure-jeu répond" bash -c 'test -x /usr/libexec/smoky/mesure-jeu && /usr/libexec/smoky/mesure-jeu --systeme'
tmp=$(mktemp -d)
if [[ -d /tests/jeu ]]; then
  if (cd "$tmp" && SMOKY_MESURE_JEU=/usr/libexec/smoky/mesure-jeu SMOKY_USR=/usr PYTHONDONTWRITEBYTECODE=1 \
        timeout 120 python3 /tests/lancer.py discover -s /tests/jeu) >"$tmp/log" 2>&1; then
    ok "v1.18 : jeu : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "v1.18 : jeu : tests"; tail -30 "$tmp/log"
  fi
fi
rm -rf "$tmp"

check "v1.18 : Helper, carte Automatique" bash -c 'grep -aq "Automatique en jeu" /usr/bin/smoky-helper && grep -q "\"automatique\"" /usr/lib/smoky-recherche/smoky_recherche/reglages.py'
check "v1.18 : alerte ventilateur arrêté" grep -aq "Le ventilateur ne tourne pas" /usr/bin/smoky-session
# ostree : « /home → /var/home ». À l'envers (paquet selinux-policy mis à jour), le dossier personnel perdrait ses étiquettes.
check "v1.19 : étiquettes SELinux du dossier personnel" bash -c 'e() { local t; t=$(matchpathcon -n "$1"); [[ $t == *":$2:"* ]] || { echo "$1 : $t au lieu de $2"; return 1; }; }
  command -v matchpathcon || exit 1
  e /var/home home_root_t && e /var/home/smoky user_home_dir_t && e /home/smoky user_home_dir_t && e /var/home/smoky/x user_home_t && e /var/home/smoky/.ssh/id ssh_home_t && e /etc/shadow shadow_t && e /usr/bin/bash shell_exec_t'
echo "  info  SELinux : paquet $(rpm -q --qf "%{VERSION}" selinux-policy-targeted), magasin $(sed -n "s/^store-root *= *//p" /etc/selinux/semanage.conf | tail -1), /var/lib/selinux $([ -e /var/lib/selinux ] && echo présent || echo absent)"
check "v1.19 : base maison : versions relevées, noyau inchangé depuis" bash -c 'test -s /usr/share/smoky/base-paquets.txt && k=$(rpm -q --qf "%{VERSION}-%{RELEASE}.%{ARCH}" kernel-core) && grep -q "\"noyau\": \"$k\"" /usr/share/smoky/base.json'

check "v1.18 : applis à la demande installées" bash -c 'test -x /usr/bin/smoky-appli && cd /usr/share/applications && grep -q "^Exec=smoky-appli bureautique %F$" smoky-bureautique.desktop && grep -q "^Exec=smoky-appli lecteur %F$" smoky-lecteur.desktop && grep -q "^Exec=smoky-appli pdf %F$" smoky-pdf.desktop && grep -q "wordprocessingml.document=smoky-bureautique.desktop" /etc/xdg/mimeapps.list && grep -q "^video/mp4=smoky-lecteur.desktop" /etc/xdg/mimeapps.list'
check "v1.18 : flatpak, kdialog, flock et Ark présents" bash -c 'command -v flatpak && command -v kdialog && command -v flock && test -f /usr/share/applications/org.kde.ark.desktop'
check "v1.18 : rclone connaît les options de reprise de bisync" bash -c 'h=$(rclone bisync --help) && for o in --recover --max-lock --resync-mode; do grep -q -- "$o" <<<"$h" || exit 1; done'

check "v1.20 : outils de fac à la demande" bash -c 'cd /usr/share/applications && for x in "numeriser org.kde.skanpage" "camera org.kde.kamoso" "calculatrice org.kde.kcalc" "enregistrer com.obsproject.Studio" "dictaphone org.kde.krecorder"; do set -- $x; grep -qx "Exec=smoky-appli $1" $2.desktop || exit 1; done'
check "v1.20 : Wi-Fi eduroam" bash -c 'test -x /usr/bin/smoky-eduroam && grep -q "application/eap-config:\*.eap-config" /usr/share/mime/globs2'
check "v1.20 : VPN openconnect et OpenVPN" rpm -q plasma-nm-openconnect plasma-nm-openvpn
check "v1.20 : lanceurs sans code du dossier courant" bash -c '! grep -lE "^exec /usr/bin/python3 -m" /usr/bin/smoky-* && grep -q "python3 -P -m" /usr/lib/systemd/user/smoky-campus-echeances.service'
check "v1.20 : lanceurs essayés dans un dossier piégé" python3 -m unittest /tests/securite/test_lanceurs.py
check "v1.20 : son coupé en cours, commande et outil présents" bash -c 'command -v wpctl >/dev/null && HOME=$(mktemp -d) XDG_CONFIG_HOME= python3 -B -S /usr/libexec/smoky-helper/smoky_auto.py | grep -qx "son : oui"'
check "v1.20 : smokyd garde un profil d'énergie choisi à la main" grep -aq "choisi à la main : gardé" /usr/bin/smokyd
check "v1.20 : diag ne réveille pas la RTX, python3 isolé, durée bornée" bash -c 'd=/usr/libexec/smoky/diag; ! grep -qE "cmd [0-9]+ lspci|python3 (-c|- )" $d && grep -q SMOKY_DIAG_DELAI $d && grep -q "mesure-jeu" $d'
check "v1.20 : sauvegarde sans reste après une coupure" grep -q "_sans_restes" /usr/lib/smoky-sauvegarde/smoky_sauvegarde/restauration.py
check "v1.20 : ménage sans casse (vi, podman, skopeo, bootc, flatpak, git, accélération vidéo)" bash -c 'for c in vi podman skopeo bootc flatpak git; do command -v $c >/dev/null || exit 1; done; rpm -q intel-vpl-gpu-rt google-noto-sans-cjk-vf-fonts >/dev/null'
echo "  info  ménage v1.20, encore présents : $(rpm -qa cosign python3-botocore vim-common google-noto-sans-cjk-fonts ibus-typing-booster cldr-emoji-annotation unicode-ucd python3-rapidfuzz libpinyin-data anthy-unicode intel-mediasdk buildah git-core-doc | xargs)"
check "v1.20 : mises à jour automatiques, rien sur batterie, rattrapage toutes les 30 min" bash -c 'grep -qx ConditionACPower=true /usr/lib/systemd/system/smoky-maj-auto.service && grep -qx OnUnitActiveSec=30min /usr/lib/systemd/system/smoky-maj-auto.timer'
check "v1.20 : bootc sait annoncer une mise à jour sans la télécharger" bash -c 'bootc upgrade --help | grep -q -- --check'
check "v1.20 : Notes ouvre un PDF donné, sans devenir le lecteur par défaut" bash -c 'grep -qx "Exec=smoky-notes %f" /usr/share/applications/smoky-notes.desktop && grep -q "^application/pdf=smoky-visionneuse" /etc/xdg/mimeapps.list'
check "v1.20 : export PDF au fond d'origine" bash -c 'PYTHONPATH=/usr/lib/smoky-notes python3 -c "from smoky_notes import pdf_vecteur"'
check "v1.20 : Fichiers n'efface un original qu'une fois la copie écrite, corbeille des clés" bash -c 'f=/usr/lib/smoky-fichiers/smoky_fichiers/core.py; grep -q "syncfs(fd)" $f && grep -q "def corbeille_du_disque" $f'
check "v1.20 : Campus, échéances relues sans fenêtre ni déverrouiller le trousseau" bash -c 'grep -q "SearchItems" /usr/lib/smoky-campus/smoky_campus/auto.py && grep -q "python3 -P -m smoky_campus.auto" /usr/lib/systemd/user/smoky-campus-echeances.service && PYTHONPATH=/usr/lib/smoky-campus python3 -P -c "import smoky_campus.auto"'
check "v1.20 : écritures croisées fusionnées (Planner, Budget), PDF annoté jamais remplacé (Campus)" bash -c 'grep -q "def fusionner" /usr/lib/smoky-planner/smoky_planner/model.py && grep -q "def fusionner" /usr/lib/smoky-budget/smoky_budget/model.py && grep -q "def garder_ancien" /usr/lib/smoky-campus/smoky_campus/moodle.py'
check "v1.20 : corbeille piégée d'une clé refusée, eduroam garde le Wi-Fi de la maison" bash -c 'grep -q "mène ailleurs" /usr/lib/smoky-fichiers/smoky_fichiers/core.py && grep -q "def mot_de_passe_partage" /usr/bin/smoky-eduroam'
check "v1.20 : réponses démesurées bornées (PDF, Moodle)" bash -c 'PYTHONPATH=/usr/lib/smoky-notes python3 -P -c "from smoky_notes import pdf_vecteur as p; assert p.FLUX_MAX == 16 << 20" && grep -q SUIVIS_MAX /usr/lib/smoky-campus/smoky_campus/versplanner.py && grep -q "def date_sure" /usr/lib/smoky-campus/smoky_campus/store.py'
check "v1.20 : panneau Énergie, ventilateurs « Usine » affichés" grep -q '"usine" ? "Usine"' /usr/share/plasma/plasmoids/org.smoky.energie/contents/ui/main.qml
check "v1.21 : silence sur un écran externe" bash -c 'python3 /usr/libexec/smoky-helper/smoky_auto.py | grep -q ecran && grep -aq kwinoutputconfig.json /usr/bin/smoky-session && grep -aq "Sur un vidéoprojecteur" /usr/bin/smoky-helper'
check "v1.21 : Notes, export PDF dans un autre processus" bash -c 'PYTHONPATH=/usr/lib/smoky-notes python3 -P -c "from smoky_notes import export_fond" && grep -q "export_fond.Export(" /usr/lib/smoky-notes/smoky_notes/main.py'
check "v1.21 : Notes, enregistrement borné et synchronisé" bash -c 'grep -q "ATTENTE_MAX = 4.0" /usr/lib/smoky-notes/smoky_notes/main.py && grep -q "_noms_sur_le_disque(self.path)" /usr/lib/smoky-notes/smoky_notes/model.py'
check "v1.21 : « Annoter dans Notes » passe devant (KWin pour KRunner, busctl)" bash -c 'command -v busctl && ls /usr/lib64/qt6/plugins/kwin/plugins/krunnerintegration.so && grep -q "devant.bientot()" /usr/lib/smoky-notes/smoky_notes/main.py'
check "v1.21 : Campus hors ligne (même nom, reprise, nouvelle version), échéance une seule fois dans la recherche" bash -c 'grep -q "def _est_la_suite" /usr/lib/smoky-campus/smoky_campus/moodle.py && grep -q "ranger=" /usr/lib/smoky-campus/smoky_campus/app.py && PYTHONPATH=/usr/lib/smoky-campus python3 -P -c "from smoky_campus.horsligne import identite as i; assert i(\"https://m/webservice/pluginfile.php/14/mod_folder/content/3/a.pdf?token=x\") == \"14/mod_folder/content/a.pdf\"" && grep -q "liens-planner.json" /usr/lib/smoky-recherche/smoky_recherche/index.py'
check "v1.21 : restauration, ce qui reste à reconnecter et relecture hebdomadaire" bash -c 'd=/usr/lib/smoky-sauvegarde/smoky_sauvegarde; grep -q "def relire_une" $d/archive.py && grep -q "def _delier" $d/restauration.py && grep -q "smoky_campus.auto" $d/sources.py && grep -q "def _places_sans_secret" $d/sources.py && grep -aq "Restauré. Il reste à faire" /usr/bin/smoky-helper && ! grep -q "^WakeSystem" /usr/lib/systemd/user/smoky-sauvegarde.timer'
check "v1.21 : réveils des programmes Python séparés, coût des capteurs" bash -c '/usr/libexec/smoky/reveils 1 | grep "réveillent le plus" && grep -q "def cout_capteurs" /usr/libexec/smoky/reveils && grep -q "def nom_python" /usr/libexec/smoky/reveils'
check "v1.21 : le diag explique chaque veille non mesurée" grep -q "le crochet a-t-il été lancé à chaque veille" /usr/libexec/smoky/diag
check "v1.22 : régulateur thermique réglé et publié" bash -c 'grep -q "^temp_max=90" /etc/smoky/smokyd.conf && d=$(mktemp -d) && SMOKY_SYSFS_ROOT=$d SMOKY_RUN_DIR=$d/run SMOKY_SETTINGS=$d/h.conf smokyd --once | grep -q "\"thermal_limit_w\":null"'
check "v1.22 : préréglage de jeu enregistré et donné au jeu" bash -c 'export HOME=$(mktemp -d) XDG_CONFIG_HOME=; smoky-jeu | grep -q "^jeu" && ! smoky-jeu env | grep -q VKD3D && smoky-jeu regler qualite && smoky-jeu env | grep -qx VKD3D_FRAME_RATE=60 && smoky-jeu regler perf && smoky-jeu env | grep -q "maxFrameLatency = 1"'
if [[ -e /usr/share/applications/steam.desktop ]]; then
  check "v1.22 : Steam s'ouvre par smoky-jeu" bash -c 'grep -q "^Exec=/usr/bin/smoky-jeu steam" /usr/share/applications/steam.desktop && ! grep -qE "^Exec=(/usr/bin/)?steam( |$)" /usr/share/applications/steam.desktop'
fi
check "v1.22 : Claude dans chaque appli" bash -c 'for a in campus; do grep -q "_smoky_ui(\"assistant\").brancher" /usr/lib/smoky-$a/smoky_$a/app.py || exit 1; done; grep -q "ouvrir_claude" /usr/lib/smoky-notes/smoky_notes/main.py && test -s /usr/lib/smoky-ui/qml/Smoky/PanneauClaude.qml'
if [[ -d /tests/assistant ]]; then
  if (cd /tmp && SMOKY_UI_DIR=/usr/lib/smoky-ui SMOKY_LIB=/usr/lib QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 timeout 180 \
        python3 /tests/lancer.py discover -s /tests/assistant) >/tmp/assistant.log 2>&1; then
    ok "v1.22 : panneau Claude : $(grep -o 'Ran [0-9]* tests' /tmp/assistant.log)"
  else
    ko "v1.22 : panneau Claude : tests"; tail -30 /tmp/assistant.log
  fi
fi
# v1.25 : batterie critique, sauvegarde des documents, contrôle du disque, diag, mots de passe
check "v1.25 : batterie critique, extinction propre par défaut (le choix du compte l'emporte)" bash -c 'export HOME=$(mktemp -d) XDG_CONFIG_HOME= XDG_CONFIG_DIRS=/etc/xdg:/usr/share/kde-settings/kde-profile/default/xdg; l() { kreadconfig6 --file powerdevilrc --group BatteryManagement --key BatteryCriticalAction; }; test "$(l)" = 8 && mkdir $HOME/.config && printf "[BatteryManagement]\nBatteryCriticalAction=1\n" > $HOME/.config/powerdevilrc && test "$(l)" = 1'
check "v1.25 : Notes enregistre quand la session s'arrête" grep -q "enregistrer_a_l_arret(app, win)" /usr/lib/smoky-notes/smoky_notes/main.py
check "v1.25 : documents dans la sauvegarde, commande et carte de Helper" bash -c 'HOME=$(mktemp -d) smoky-sauvegarde documents | grep -q "Fichiers dont le nom annonce un secret" && grep -aq "Choisir les dossiers à sauvegarder" /usr/bin/smoky-helper && grep -aq "sauvegarde-rappel.json" /usr/bin/smoky-session'
if [[ -d /tests/scrub ]]; then
  tmp=$(mktemp -d)
  if (cd "$tmp" && HOME="$tmp" PYTHONDONTWRITEBYTECODE=1 timeout 120 python3 /tests/lancer.py discover -s /tests/scrub) >"$tmp/log" 2>&1; then
    ok "v1.25 : contrôle du disque : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "v1.25 : contrôle du disque : tests"; tail -20 "$tmp/log"
  fi
  rm -rf "$tmp"
fi
check "v1.25 : contrôle du disque, btrfs présent et minuteur activé" bash -c 'command -v btrfs && btrfs scrub resume --help 2>&1 | grep -q "ioprio" && systemctl is-enabled --quiet smoky-scrub.timer && /usr/libexec/smoky/scrub etat | grep -q "aucun contrôle complet"'
check "v1.25 : mots de passe (KeePassXC) à la demande" bash -c 'grep -qx "Exec=smoky-appli motsdepasse" /usr/share/applications/org.keepassxc.KeePassXC.desktop && smoky-appli liste | grep -q "^motsdepasse"'
# fin v1.25
check "v1.26 : lanceurs en Rust (un seul programme, plus de script shell)" bash -c 'for n in appli chaleur claude epic horizon ounce2nx; do test "$(readlink /usr/bin/smoky-$n)" = smoky-lanceur || exit 1; done; test "$(head -c 4 /usr/bin/smoky-lanceur | od -An -c | tr -d " ")" = 177ELF && test "$(readlink -f /usr/bin/smoky-retirer-bazzite)" = /usr/libexec/smoky/retirer-bazzite && smoky-lanceur | grep -q "variable WEBKIT_DISABLE_DMABUF_RENDERER=1"'
check "v1.26 : commandes appelées par les lanceurs présentes" bash -c 'for c in curl sha256sum tar flatpak kdialog busctl notify-send konsole bash; do command -v $c >/dev/null || { echo "manque $c"; exit 1; }; done'
# Firefox et éclairage nocturne : valeurs par défaut, jamais verrouillées
tmp=$(mktemp -d)
if [[ -d /tests/web ]]; then
  if (cd "$tmp" && HOME="$tmp" SMOKY_FIREFOX=/usr/lib64/firefox SMOKY_XDG=/etc/xdg PYTHONDONTWRITEBYTECODE=1 \
        timeout 120 python3 /tests/lancer.py discover -v -s /tests/web) >"$tmp/log" 2>&1; then
    ok "v1.20 : Firefox et éclairage nocturne : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"; grep skipped "$tmp/log" || true
  else
    ko "v1.20 : Firefox et éclairage nocturne : tests"; tail -20 "$tmp/log"
  fi
fi
rm -rf "$tmp"

# SMOKY Musique (Rust) et Spotify officiel (Flatpak à la demande)
check "v1.26 : SMOKY Musique répond" bash -c '/usr/bin/smoky-musique --version | grep -q "^smoky-musique [0-9]"'
check "v1.26 : SMOKY Musique : bibliothèques présentes" bash -c 'l=$(ldd /usr/bin/smoky-musique) && ! grep "not found" <<<"$l" && grep -q libpulse.so <<<"$l"'
# chargées au moment d'ouvrir la fenêtre : ldd ne les montre pas
check "v1.26 : SMOKY Musique : bibliothèques de la fenêtre" python3 -B -c 'import ctypes; [ctypes.CDLL(l) for l in ("libwayland-client.so.0", "libxkbcommon.so.0", "libfontconfig.so.1")]'
check "v1.26 : SMOKY Musique et Spotify dans le menu, icônes" bash -c 'cd /usr/share/applications && grep -qx "Exec=smoky-musique" smoky-musique.desktop && grep -qx "Exec=smoky-appli spotify" com.spotify.Client.desktop && cd /usr/share/icons && test -s hicolor/scalable/apps/smoky-musique.svg && test -s Smoky/apps/scalable/smoky-musique.svg && test -s Smoky/apps/scalable/com.spotify.Client.svg'
check "v1.26 : SMOKY Musique dessine ses écrans" bash -c 'd=$(mktemp -d) && for e in connexion liste reglages; do for t in 1180x760 500x760; do HOME=$d timeout 60 smoky-musique --capture $d/$e-$t.png $e $t && test $(stat -c %s $d/$e-$t.png) -gt 15000 || exit 1; done; done; rm -rf $d'

# SMOKY Jeux (Rust) : bibliothèque Steam, Epic et menu ; les lanceurs officiels restent derrière
check "v1.26 : SMOKY Jeux répond" bash -c '/usr/bin/smoky-jeux --version | grep -q "^smoky-jeux [0-9]" && l=$(ldd /usr/bin/smoky-jeux) && ! grep "not found" <<<"$l"'
check "v1.26 : SMOKY Jeux dans le menu, icônes, lanceurs qu'il appelle" bash -c 'grep -qx "Exec=smoky-jeux" /usr/share/applications/smoky-jeux.desktop && cd /usr/share/icons && test -s hicolor/scalable/apps/smoky-jeux.svg && test -s Smoky/apps/scalable/smoky-jeux.svg && command -v smoky-jeu smoky-epic systemd-run >/dev/null'
check "v1.26 : SMOKY Jeux dessine ses écrans" bash -c 'd=$(mktemp -d) && for e in accueil bibliotheque fiche reglages; do for t in 1180x800 400x700; do HOME=$d timeout 60 smoky-jeux --capture $d/$e-$t.png $e $t && test $(stat -c %s $d/$e-$t.png) -gt 15000 || exit 1; done; done; rm -rf $d'
check "v1.26 : SMOKY Jeux trouve les jeux Steam" bash -c 'd=$(mktemp -d) && s=$d/.local/share/Steam/steamapps && mkdir -p $s/common/Essai && printf "\"AppState\"\n{\n\"name\" \"Essai\"\n\"StateFlags\" \"4\"\n\"installdir\" \"Essai\"\n}\n" > $s/appmanifest_10.acf && HOME=$d smoky-jeux --liste | grep -q "^Steam.Essai" && rm -rf $d'

# Service de session (Rust) : un seul programme en mémoire à la place de deux Python
check "v1.27 : service de session en Rust, activé, seul résident" bash -c 'grep -qx "ExecStart=/usr/bin/smoky-session --service" /usr/lib/systemd/user/smoky-notify.service && /usr/bin/smoky-session --version | grep -q "^smoky-session [0-9]" && w=/etc/systemd/user/graphical-session.target.wants && test -L $w/smoky-notify.service && ! ls $w | grep -q rappels && ! test -e /usr/libexec/smoky-helper/smoky_notify.py'
check "v1.27 : service de session, bibliothèques présentes" bash -c 'l=$(ldd /usr/bin/smoky-session) && ! grep "not found" <<<"$l"'
check "v1.27 : service de session, cours lus pour Helper" bash -c 'd=$(mktemp -d) && test "$(SMOKY_PLANNER_DIR=$d smoky-session cours)" = "[]" && rm -rf $d'
check "v1.27 : agendas et échéances relus à la demande, jamais activés d'office" bash -c 'cd /usr/lib/systemd/user && grep -qx "Type=oneshot" smoky-planner-actualiser.service && grep -qx "SuccessExitStatus=1 3 4" smoky-campus-echeances.service && grep -qx "RemainAfterExit=yes" smoky-campus-echeances.service && ! grep -q "Install" smoky-planner-actualiser.service smoky-campus-echeances.service'
if [[ -d /tests/session ]]; then
  tmp=$(mktemp -d)
  if (cd "$tmp" && HOME="$tmp" TZ=Europe/Paris QT_QPA_PLATFORM=offscreen SMOKY_SESSION=/usr/bin/smoky-session PYTHONDONTWRITEBYTECODE=1 \
        timeout 450 python3 /tests/lancer.py discover -s /tests/session) >"$tmp/log" 2>&1; then
    ok "v1.27 : service de session, comparé à la v1.26 : $(grep -o 'Ran [0-9]* tests' "$tmp/log")"
  else
    ko "v1.27 : service de session : tests"; tail -30 "$tmp/log"
  fi
  rm -rf "$tmp"
fi

# SMOKY Moniteur en Rust : plus rien de l'ancien, mêmes lectures, RTX endormie jamais interrogée
check "v1.27 : SMOKY Moniteur en Rust, l'ancien est parti" bash -c 'test "$(head -c 4 /usr/bin/smoky-moniteur | od -An -c | tr -d " ")" = 177ELF && test ! -e /usr/lib/smoky-moniteur && l=$(ldd /usr/bin/smoky-moniteur) && ! grep "not found" <<<"$l"'
check "v1.27 : SMOKY Moniteur dessine ses écrans" bash -c 'd=$(mktemp -d) && for e in bureau beast avis sans-smokyd; do for t in 1180x760 768x900 400x420; do HOME=$d timeout 60 smoky-moniteur --capture $d/$e-$t.png $e $t && test $(stat -c %s $d/$e-$t.png) -gt 15000 || exit 1; done; done; rm -rf $d'
check "v1.27 : SMOKY Moniteur ne réveille pas la RTX" bash -c 'd=$(mktemp -d) && p=$d/sys/bus/pci/devices/0000:01:00.0 && mkdir -p $p/power && echo 0x030200 >$p/class && echo 0x10de >$p/vendor && echo suspended >$p/power/runtime_status && printf "#!/bin/sh\ntouch $d/interrogee\n" >$d/smi && chmod +x $d/smi && SMOKY_RACINE=$d SMOKY_NVIDIA_SMI=$d/smi smoky-moniteur --texte | grep -q "RTX (NVIDIA) : endormie" && test ! -e $d/interrogee && rm -rf $d'

# SMOKY Budget en Rust : l'ancienne fenêtre partie, le modèle Python gardé pour la sauvegarde, les deux lisent les mêmes fichiers
# v1.29 : SMOKY Helper en Rust. Ses fenêtres se dessinent, il est seul, et parle à smokyd comme avant (tests/helper, plus haut)
check "v1.29 : SMOKY Helper en Rust, l'ancien est parti" bash -c 'test "$(head -c 4 /usr/bin/smoky-helper | od -An -c | tr -d " ")" = 177ELF && ! ls /usr/libexec/smoky-helper/*.qml /usr/libexec/smoky-helper/smoky_helper.py /usr/libexec/smoky-helper/smoky_xg.py 2>/dev/null | grep -q . && test -s /usr/libexec/smoky-helper/essais.py && test -s /usr/libexec/smoky-helper/smoky_auto.py && l=$(ldd /usr/bin/smoky-helper) && ! grep "not found" <<<"$l"'
check "v1.29 : SMOKY Helper dessine ses écrans" bash -c 'd=$(mktemp -d) && for e in secteur silent beast hors-ligne nouveautes restaurer documents; do for t in 460x860 768x1160 1536x900; do HOME=$d timeout 60 smoky-helper --capture $d/x.png $e $t && test $(stat -c %s $d/x.png) -gt 10000 || exit 1; done; done; for e in xg xg-pret xg-erreur; do HOME=$d timeout 60 smoky-helper --capture $d/x.png $e && test $(stat -c %s $d/x.png) -gt 8000 || exit 1; done; rm -rf $d'
check "v1.29 : fenêtre XG Mobile ouverte par le service de session" bash -c 'grep -aq -- "--xg" /usr/bin/smoky-session && grep -aq "/usr/bin/smoky-helper" /usr/bin/smoky-session'
check "v1.29 : réponses « À essayer » lues par le rapport" bash -c 'HOME=$(mktemp -d) python3 -B /usr/libexec/smoky-helper/essais.py | grep -q "essai(s) sur"'
check "v1.27 : SMOKY Budget en Rust, l'ancienne fenêtre est partie" bash -c 'test "$(head -c 4 /usr/bin/smoky-budget | od -An -c | tr -d " ")" = 177ELF && test ! -e /usr/lib/smoky-budget/smoky_budget/app.py && test ! -e /usr/lib/smoky-budget/smoky_budget/main.qml && test -s /usr/lib/smoky-budget/smoky_budget/model.py && l=$(ldd /usr/bin/smoky-budget) && ! grep "not found" <<<"$l"'
check "v1.27 : SMOKY Budget dessine ses écrans" bash -c 'd=$(mktemp -d) && for e in mois comptes fixes budgets epargne graphiques fiche export; do for t in 1180x820 768x920; do HOME=$d timeout 60 smoky-budget --capture $d/$e-$t.png $e $t && test $(stat -c %s $d/$e-$t.png) -gt 15000 || exit 1; done; done; test ! -e $d/.local; rm -rf $d'
check "v1.27 : SMOKY Budget exporte et relit les fichiers de l'ancien" bash -c 'd=$(mktemp -d) && export HOME=$d SMOKY_BUDGET_DIR=$d/b PYTHONPATH=/usr/lib/smoky-budget PYTHONDONTWRITEBYTECODE=1 && python3 -c "
from smoky_budget import model as m
b = m.Budget.load(); l = b.add_account(\"Livret\", 100); b.add(m.EXPENSE, 1250, \"Courses\", \"Pain ; bio\", \"2026-12-05\"); b.transfer(m.PRINCIPAL, l.id, 500); b.save()
print(b.csv(None, True), end=\"\")" >$d/ancien.csv && smoky-budget --csv >$d/nouveau.csv && test $(wc -l <$d/ancien.csv) -eq 4 && cmp $d/ancien.csv $d/nouveau.csv && rm -rf $d'

# v1.28 : SMOKY Planner en Rust : l'ancienne fenêtre partie, un modèle Python réduit gardé (Campus, sauvegarde), mêmes fichiers
check "v1.28 : SMOKY Planner en Rust, l'ancienne fenêtre est partie" bash -c 'test "$(head -c 4 /usr/bin/smoky-planner | od -An -c | tr -d " ")" = 177ELF && test "$(ls /usr/lib/smoky-planner/smoky_planner | grep -v __pycache__ | tr "\n" " ")" = "__init__.py model.py " && l=$(ldd /usr/bin/smoky-planner) && ! grep "not found" <<<"$l" && command -v curl >/dev/null'
check "v1.28 : SMOKY Planner dessine ses écrans" bash -c 'd=$(mktemp -d) && for e in semaine jour devoirs chargee vide longs fiche fiche-longue cours devoir rappel import choix calme; do for t in 1180x820 768x900; do HOME=$d timeout 60 smoky-planner --capture $d/$e-$t.png $e $t && test $(stat -c %s $d/$e-$t.png) -gt 15000 || exit 1; done; done; test ! -e $d/.local; rm -rf $d'
check "v1.28 : SMOKY Planner et le modèle de Campus écrivent le même fichier" bash -c 'd=$(mktemp -d) && export HOME=$d SMOKY_PLANNER_DIR=$d/p PYTHONPATH=/usr/lib/smoky-planner PYTHONDONTWRITEBYTECODE=1 && smoky-planner devoir "Lire <b>Kant</b>" 2026-12-30 Philo >/dev/null && id=$(python3 -c "
from smoky_planner import model as m
p = m.Planner(); h = p.homework[0]; assert (h.title, h.due, h.course) == (\"Lire <b>Kant</b>\", \"2026-12-30\", \"Philo\")
p.add_homework(\"Compte rendu\", \"\", \"2026-12-31T23:59\"); p.save(); print(h.id)") && cp $d/p/planner.json $d/avant && smoky-planner fait $id >/dev/null && smoky-planner afaire $id >/dev/null && cmp $d/avant $d/p/planner.json && test "$(stat -c %a $d/p/planner.json)" = 600 && test -s $d/p/planner.json.bak && smoky-planner n-importe >/dev/null 2>&1; test $? = 64 && rm -rf $d'
check "v1.28 : agendas en ligne relus par le programme, sans fenêtre" bash -c 'grep -qx "ExecStart=/usr/bin/smoky-planner --actualiser" /usr/lib/systemd/user/smoky-planner-actualiser.service && d=$(mktemp -d) && HOME=$d SMOKY_PLANNER_DIR=$d timeout 20 smoky-planner --actualiser && test ! -e $d/planner.json && rm -rf $d'
# v1.28 : mémoire, tuned, tâches de fond de la session. tuned ne relit que /etc et /run (son code est interrogé ici)
check "v1.28 : mémoire : zram au même prix que le disque" bash -c 'grep -qx "vm.swappiness = 100" /etc/sysctl.d/60-smoky-memoire.conf && test "$(/usr/lib/systemd/systemd-sysctl --cat-config | grep -E "^ *-?vm\.swappiness" | tail -1)" = "vm.swappiness = 100"'
check "v1.28 : mémoire : gardée quand tuned passe en performance" bash -c 'grep -Eq "^reapply_sysctl *= *1" /etc/tuned/tuned-main.conf && python3 -c "import tuned.plugins.plugin_sysctl as p; assert \"/etc/sysctl.d\" in p.SYSCTL_CONFIG_DIRS, p.SYSCTL_CONFIG_DIRS"'
check "v1.28 : tuned : boucle d'une minute, réglages dynamiques coupés" bash -c 'cd /etc/tuned && grep -qx "sleep_interval = 60" tuned-main.conf && grep -qx "update_interval = 60" tuned-main.conf && grep -Eq "^dynamic_tuning *= *0" tuned-main.conf'
check "v1.28 : tâches de fond de la session derrière un jeu" bash -c 'cd /usr/lib/systemd/user && grep -q "^CPUWeight=" background.slice && for u in smoky-nas-sync.service smoky-sauvegarde.service smoky-planner-actualiser.service smoky-campus-echeances.service flatpak-user-update.service.d/20-smoky-fond.conf; do grep -qx "Slice=background.slice" $u || exit 1; done'
check "v1.28 : veille en BEAST avec les réglages de SECTEUR" bash -c 'systemctl is-enabled smoky-veille-calme.service && ! systemd-analyze verify --man=no smoky-veille-calme.service 2>&1 | grep smoky-veille-calme && grep -qx veille_calme=1 /etc/smoky/smokyd.conf && grep -q platform_profile /usr/lib/systemd/system-sleep/smoky-veille'
echo "  info  tuned : performance = $(sed -n 's/^performance *= *//p' /etc/tuned/ppd.conf 2>/dev/null) ; $(cat /usr/lib/tuned/{,profiles/}throughput-performance/tuned.conf 2>/dev/null | grep -E '^(governor|min_perf_pct|vm\.swappiness|dirty_bytes|energy_performance_preference) *=' | xargs)"
echo "  info  zram : $(cat /etc/systemd/zram-generator.conf /usr/lib/systemd/zram-generator.conf 2>/dev/null | grep -v '^#' | xargs) ; noyau : $(cat /usr/lib/modules/*/config 2>/dev/null | grep -E '^CONFIG_(RCU_LAZY|WQ_POWER_EFFICIENT_DEFAULT|CFG80211_DEFAULT_PS|LRU_GEN_ENABLED|ZRAM_DEF_COMP|TRANSPARENT_HUGEPAGE_MADVISE)=' | xargs)"
echo "  info  activés : $(for u in thermald intel_lpmd tuned tuned-ppd cups cups-browsed avahi-daemon smartd mcelog sssd fwupd-refresh.timer systemd-oomd; do printf '%s=%s ' "$u" "$(systemctl is-enabled "$u" 2>/dev/null | head -1)"; done)"
# SMOKY Fichiers en Rust : l'ancienne fenêtre partie, son moteur (core.py) gardé pour la corbeille de la Visionneuse
check "v1.28 : SMOKY Fichiers en Rust, l'ancienne fenêtre est partie" bash -c 'test "$(head -c 4 /usr/bin/smoky-fichiers | od -An -c | tr -d " ")" = 177ELF && test ! -e /usr/lib/smoky-fichiers/smoky_fichiers/app.py && test ! -e /usr/lib/smoky-fichiers/smoky_fichiers/main.qml && test -s /usr/lib/smoky-fichiers/smoky_fichiers/core.py && grep -q "^Exec=smoky-fichiers %U" /usr/share/applications/smoky-fichiers.desktop && l=$(ldd /usr/bin/smoky-fichiers) && ! grep "not found" <<<"$l"'
check "v1.28 : SMOKY Fichiers dessine ses écrans" bash -c 'd=$(mktemp -d) && for e in grille liste selection vide noms recherche corbeille menu renommer proprietes avec lancer disques; do for t in 1200x780 768x900; do HOME=$d TMPDIR=$d timeout 60 smoky-fichiers --capture $d/$e-$t.png $e $t && test $(stat -c %s $d/$e-$t.png) -gt 15000 || exit 1; done; done; ! ls -d $d/smoky-fichiers-demo-* 2>/dev/null && test ! -e $d/.config; r=$?; rm -rf $d; exit $r'
check "v1.28 : la sauvegarde reconnaît Fichiers ouvert" grep -q '"smoky-fichiers": "fichiers"' /usr/lib/smoky-sauvegarde/smoky_sauvegarde/sources.py
# SMOKY NAS en Rust : plus rien de l'ancien ; sa synchro de fond est comparée à l'ancienne par tests/nas
check "v1.28 : SMOKY NAS en Rust, l'ancien est parti" bash -c 'test "$(head -c 4 /usr/bin/smoky-nas | od -An -c | tr -d " ")" = 177ELF && test ! -e /usr/lib/smoky-nas && l=$(ldd /usr/bin/smoky-nas) && ! grep "not found" <<<"$l"'
check "v1.28 : SMOKY NAS dessine ses écrans" bash -c 'd=$(mktemp -d) && for e in synchros connexion refus proposition deux-sens; do for t in 1100x720 768x900 400x420; do HOME=$d timeout 60 smoky-nas --capture $d/$e-$t.png $e $t && test $(stat -c %s $d/$e-$t.png) -gt 15000 || exit 1; done; done; test ! -e $d/.config; r=$?; rm -rf $d; exit $r'
check "v1.28 : SMOKY NAS, rclone sait reprendre une synchro coupée, kdialog choisit le dossier" bash -c 'rclone bisync --help | grep -q -- --max-lock && rclone bisync --help | grep -q -- --resync-mode && command -v kdialog >/dev/null'
# SMOKY Visionneuse en Rust : PDF par hayro, poppler en secours ; photos HEIC et AVIF par heif-dec (même libheif que Qt)
check "v1.28 : SMOKY Visionneuse en Rust, l'ancienne est partie" bash -c 'test "$(head -c 4 /usr/bin/smoky-visionneuse | od -An -c | tr -d " ")" = 177ELF && test ! -e /usr/lib/smoky-visionneuse && l=$(ldd /usr/bin/smoky-visionneuse) && ! grep "not found" <<<"$l"'
check "v1.28 : SMOKY Visionneuse dessine ses écrans" bash -c 'd=$(mktemp -d) && for e in photo pdf pause presenter projeter vide; do for t in 1200x820 768x900 1536x960; do HOME=$d timeout 60 smoky-visionneuse --capture $d/$e-$t.png $e $t && test $(stat -c %s $d/$e-$t.png) -gt 9000 || exit 1; done; done; test ! -e $d/.local; r=$?; rm -rf $d; exit $r'
check "v1.28 : SMOKY Visionneuse, secours présents (pdftoppm, pdfinfo, heif-dec)" bash -c 'command -v pdftoppm && command -v pdfinfo && command -v heif-dec'

# Bureau léger (docs/bureau-leger.md)
check "v1.30 : barre du bureau léger, bibliothèques présentes" bash -c '/usr/bin/smoky-bureau --version | grep -q "^smoky-bureau [0-9]" && l=$(ldd /usr/bin/smoky-bureau) && ! grep "not found" <<<"$l"'
check "v1.30 : barre du bureau léger, dessinée en paysage et en portrait" bash -c 'd=$(mktemp -d) && for e in silent beast secours; do for t in 1536x38 960x38; do HOME=$d timeout 60 smoky-bureau --capture $d/$e-$t.png $e $t && test $(stat -c %s $d/$e-$t.png) -gt 3000 || exit 1; done; done; rm -rf $d'

check "v1.30 : lanceur, avis, volume et dock du bureau léger, dessinés avec les applis de l'image" bash -c 'd=$(mktemp -d) && for e in applis:1536x922 applis:960x1498 recus:1536x922 avis:400x1 osd:280x72 dock:464x68; do HOME=$d timeout 60 smoky-bureau --capture $d/x.png ${e%:*} ${e#*:} && test $(stat -c %s $d/x.png) -gt 2500 || exit 1; done; rm -rf $d'
check "v1.30 : session légère complète (cible, services de KDE gardés, secours)" bash -c 'cd /usr/lib/systemd/user && for u in smoky-leger.target smoky-bureau.service smoky-leger-abandon.service plasma-kwin_wayland.service plasma-kded6.service plasma-powerdevil.service plasma-polkit-agent.service; do test -e $u || { echo "$u absent"; exit 1; }; done; command -v startplasma-wayland systemd-run dbus-update-activation-environment notify-send >/dev/null'
check "v1.30 : KWin donne la liste des fenêtres au bureau léger" bash -c 'grep -qx "Exec=/usr/bin/smoky-bureau --service" /usr/share/applications/smoky-bureau.desktop && grep -q "^X-KDE-Wayland-Interfaces=.*org_kde_plasma_window_management" /usr/share/applications/smoky-bureau.desktop'
check "v1.30 : la session Plasma reste la première proposée" bash -c 'cd /usr/share/wayland-sessions && test "$(ls *.desktop | head -1)" = plasma.desktop && test -e smoky-leger.desktop && grep -qx "RememberLastSession=false" /etc/sddm.conf.d/zz-smoky.conf && ! grep -rqs "Session=smoky-leger" /etc/sddm.conf /etc/sddm.conf.d /usr/lib/sddm/sddm.conf.d'

check "v1.31 : volets du bureau léger (centre, Wi-Fi, applis en fond, presse-papiers), dessinés en paysage et en portrait" bash -c 'd=$(mktemp -d) && for e in centre wifi wifi-passe zone copies; do for t in 1536x922 960x1498; do HOME=$d timeout 60 smoky-bureau --capture $d/x.png $e $t && test $(stat -c %s $d/x.png) -gt 9000 || exit 1; done; done; rm -rf $d'
check "v1.31 : kded6 garde les icônes des applis en fond et les mots de passe Wi-Fi, pour le bureau léger aussi" bash -c 'd=$(ls -d /usr/lib64/qt6/plugins/kf6/kded /usr/lib/qt6/plugins/kf6/kded 2>/dev/null | head -1) && test -e $d/statusnotifierwatcher.so && test -e $d/networkmanagement.so'
check "v1.31 : outils du centre de contrôle et eduroam présents" bash -c 'for p in smokyctl nmcli wpctl bluetoothctl kscreen-doctor busctl smoky-eduroam systemsettings; do command -v $p >/dev/null || { echo "$p absent"; exit 1; }; done'

# Informations (ne bloquent pas) : l'unité de bootupd existe-t-elle dans la base, et qui signe le shim de l'image ?
echo "  info  bootloader-update.service dans la base : $([ -e /usr/lib/systemd/system/bootloader-update.service ] && echo oui || echo 'non (drop-in sans effet)')"
SMOKY_EFIVARS=/nulle-part /usr/libexec/smoky/unites-connues etat 2>/dev/null | grep "^shim de l'image" | sed 's/^/  info  /'
# Avertissements systemd-tmpfiles « /usr/local/* : Read-only file system » vus sur le Z13 : /usr/local est-il un lien ?
echo "  info  /usr/local : $(ls -ld /usr/local 2>&1 | awk '{print $1, $NF}') ; /var/usrlocal : $(ls -ld /var/usrlocal 2>&1 | awk '{print $1}')"
echo "  info  politique des images : $(python3 -c 'import json; p = json.load(open("/etc/containers/policy.json")); d = p.get("transports", {}).get("docker", {}); print("défaut", p["default"][0]["type"], "; docker", {k or "*": v[0]["type"] for k, v in d.items()})' 2>&1 | tail -1) ; cosign : $(command -v cosign || echo absent) ; sshd : $(systemctl is-enabled sshd.service 2>/dev/null || true)"
echo "  info  langues : $(rpm -q glibc-all-langpacks glibc-langpack-fr glibc-langpack-en | tr '\n' ' ') ; archive : $(du -h /usr/lib/locale/locale-archive 2>/dev/null | cut -f1)"
echo "  info  nom du PC pas donné au DHCP : $(NetworkManager --print-config 2>&1 | grep -c '^ipv[46].dhcp-send-hostname=0') réglage(s) lus sur 2, clés refusées : $(NetworkManager --print-config 2>&1 | grep -c 'unknown key .ipv[46].dhcp-send-hostname')"
echo "  info  Wi-Fi : $(grep -rhs '^wifi.cloned-mac-address' /usr/lib/NetworkManager/conf.d /etc/NetworkManager/conf.d | tail -1) ; activés : $(for u in sshd avahi-daemon cups-browsed rpcbind.socket; do printf '%s=%s ' $u "$(systemctl is-enabled $u 2>/dev/null)"; done)"
echo "  info  Vulkan 32 bits : $(ls /usr/share/vulkan/icd.d/*i686* /usr/lib/libGLX_nvidia.so.0 /usr/lib/libvulkan.so.1 2>/dev/null | tr '\n' ' ')"
# Clavier tactile de l'écran de verrouillage = celui de la session (kwinrc, [Wayland] InputMethod, posé par Fedora)
echo "  info  clavier tactile de la session : $(HOME=$(mktemp -d) XDG_CONFIG_DIRS=/etc/xdg:/usr/share/kde-settings/kde-profile/default/xdg kreadconfig6 --file kwinrc --group Wayland --key InputMethod --default 'aucun réglage' 2>&1 | tail -1)"
if [[ $echec -eq 0 ]]; then echo "RÉSULTAT : image valide"; else echo "RÉSULTAT : image REFUSÉE"; fi
exit $echec
