#!/usr/bin/python3
"""SMOKY OS — tri des applications de base de Fedora / KDE (lancé par build.sh dans l'image).

Trois traitements, décidés d'après l'inventaire de l'image (tests/inventaire-apps.sh) :
  RETIRER  : paquet supprimé, SEULEMENT si aucun autre paquet n'en dépend (« rpm -e --test » d'abord) ;
             sinon il est simplement caché. Jamais de suppression en cascade.
  CACHER   : l'appli reste installée (une autre appli peut s'en servir) mais n'encombre plus le menu.
  RENOMMER : nom français simple (+ icône Smoky) pour les applis du quotidien.
Chaque décision est écrite dans le journal de construction.
"""
import re
import subprocess
import sys
from pathlib import Path

import os
APPS = Path(os.environ.get("SMOKY_APPS_DIR", "/usr/share/applications"))

# Paquet → raison. Doublons de SMOKY, outils inutiles ici, ou risqués.
RETIRER = {
    "plasma-welcome": "accueil KDE : SMOKY a le sien",
    "khelpcenter": "aide KDE en anglais, peu utile",
    "kwrite": "doublon de Kate",
    "kfind": "remplacé par la recherche de SMOKY FICHIERS",
    "kcharselect": "table de caractères, inutile au quotidien",
    "kdebugsettings": "réglages de débogage KDE",
    "krfb": "partage d'écran à distance (serveur VNC) : surface d'attaque inutile",
}

# .desktop → raison. Installés mais hors du menu.
CACHER = {
    "org.kde.dolphin.desktop": "remplacé par SMOKY FICHIERS (Dolphin reste là en secours)",
    "org.kde.drkonqi.coredump.gui.desktop": "outil de rapport de plantage",
    "org.kde.kjournaldbrowser.desktop": "journaux système (outil technique)",
    "org.kde.kmenuedit.desktop": "éditeur de menu",
    "nvidia-settings.desktop": "réglages NVIDIA pour X11 : sans effet sous Wayland, SMOKY Helper gère le GPU",
    "org.kde.kwalletmanager.desktop": "gestion du portefeuille KDE (outil technique)",
    "firewall-config.desktop": "pare-feu (outil technique)",
    "org.kde.partitionmanager.desktop": "partitions : risqué avec Windows sur le même disque (lançable par son nom)",
    "htop.desktop": "outil de terminal",
    "nvtop.desktop": "outil de terminal",
    "org.kde.kinfocenter.desktop": "infos système : présentes dans Paramètres",
    "kdesystemsettings.desktop": "doublon de Paramètres",
    "org.kde.plasma.emojier.desktop": "sélecteur d'émojis : reste sur Meta + .",
    "org.kde.kdeconnect.nonplasma.desktop": "doublon de KDE Connect",
    "org.kde.kdeconnect.sms.desktop": "doublon de KDE Connect",
    "org.kde.ark.desktop": "archives : s'ouvre tout seul depuis SMOKY FICHIERS",
    "org.kde.filelight.desktop": "occupation du disque (outil technique)",
    "org.kde.plasma-welcome.desktop": "accueil KDE",
    "org.kde.khelpcenter.desktop": "aide KDE",
    "org.kde.plasma-systemmonitor.desktop": "remplacé par SMOKY Moniteur (reste lançable par son nom)",
}

# .desktop → (nom, icône ou None)
RENOMMER = {
    "org.kde.konsole.desktop": ("Terminal", "utilities-terminal"),
    "systemsettings.desktop": ("Paramètres", "preferences-system"),
    "org.kde.kate.desktop": ("Éditeur de texte", None),
    "org.kde.spectacle.desktop": ("Capture d'écran", None),
    "org.kde.discover.desktop": ("Logithèque", None),
    "org.kde.kdeconnect.app.desktop": ("Téléphone (KDE Connect)", None),
}


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def remove(pkg, why) -> bool:
    if run(["rpm", "-q", pkg]).returncode != 0:
        print(f"  absent   {pkg}")
        return True
    group = [pkg]
    test = run(["rpm", "-e", "--test", pkg])
    if test.returncode != 0:
        need = sorted({l.split()[-1] for l in test.stderr.splitlines() if "needed by" in l})
        names = {run(["rpm", "-q", "--qf", "%{NAME}", n]).stdout or n for n in need}
        # requis seulement par ses propres sous-paquets (ex. krfb ↔ krfb-libs) : on retire le groupe entier
        if names and all(n.startswith(pkg + "-") for n in names):
            group = [pkg] + sorted(names)
            test = run(["rpm", "-e", "--test", *group])
        if test.returncode != 0:
            print(f"  gardé    {pkg} (requis par : {' '.join(need)[:120] or '?'}) → caché à la place")
            return False
    r = run(["rpm", "-e", *group])
    pkg = " + ".join(group)
    print(f"  retiré   {pkg} : {why}" if r.returncode == 0 else f"  échec    {pkg} : {r.stderr.strip()[:120]}")
    return r.returncode == 0


def edit_desktop(name, fn):
    f = APPS / name
    if not f.exists():
        print(f"  absent   {name}")
        return False
    lines = f.read_text().splitlines()
    # seule la section principale [Desktop Entry] est modifiée (pas les actions)
    end = next((i for i, l in enumerate(lines) if i > 0 and l.startswith("[")), len(lines))
    head, tail = lines[:end], lines[end:]
    head = fn(head)
    f.write_text("\n".join(head + tail) + "\n")
    return True


def hide(name, why):
    def fn(h):
        h = [l for l in h if not l.startswith(("NoDisplay=", "Hidden="))]
        return h + ["NoDisplay=true"]
    if edit_desktop(name, fn):
        print(f"  caché    {name} : {why}")


def rename(name, new, icon):
    def fn(h):
        h = [l for l in h if not re.match(r"^(Name|GenericName)(\[[^\]]+\])?=", l)]
        h.insert(1, f"Name={new}")
        if icon:
            h = [f"Icon={icon}" if l.startswith("Icon=") else l for l in h]
        return h
    if edit_desktop(name, fn):
        print(f"  renommé  {name} → {new}")


def main():
    print("SMOKY : tri des applications de base")
    for pkg, why in RETIRER.items():
        remove(pkg, why)
    # .desktop d'un paquet gardé malgré la demande de retrait : on le cache
    for name, why in CACHER.items():
        if (APPS / name).exists():
            hide(name, why)
    for pkg in RETIRER:
        for f in run(["rpm", "-ql", pkg]).stdout.split():
            if (f.startswith(str(APPS)) and f.endswith(".desktop") and Path(f).exists()
                    and Path(f).name not in CACHER):
                hide(Path(f).name, "paquet gardé (dépendance)")
    for name, (new, icon) in RENOMMER.items():
        rename(name, new, icon)
    return 0


if __name__ == "__main__":
    sys.exit(main())
