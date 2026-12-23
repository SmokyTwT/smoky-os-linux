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

# Ménage v1.04 (inventaire du Z13 du 20 déc. : 2 303 paquets) : groupes retirés ENSEMBLE, seulement si
# « rpm -e --test » prouve qu'aucun autre paquet n'en a besoin ; sinon gardés tels quels (journal). Jamais la
# chaîne de démarrage, Secure Boot, le retour arrière, le réseau, le son ou l'impression.
MENAGE = [
    (("open-vm-tools-desktop", "open-vm-tools"), "outils VMware : le Z13 est un vrai PC, pas une machine virtuelle"),
    (("virtualbox-guest-additions",), "outils VirtualBox : le Z13 n'est pas une machine virtuelle"),
    (("qemu-guest-agent",), "agent QEMU : le Z13 n'est pas une machine virtuelle"),
    (("spice-vdagent", "spice-webdavd"), "agents SPICE : le Z13 n'est pas une machine virtuelle"),
    (("plasma-workspace-wallpapers",), "fonds d'écran KDE (≈ 300 Mo) : SMOKY a les siens"),
    (("glibc-all-langpacks",), "toutes les langues de glibc (227 Mio, recopiées dans la couche SMOKY à chaque version) :"
     " français et anglais installés à part"),
    (("kf5-kio-doc", "kf6-kio-doc"), "documentation de développeur"),
    (("git-core-doc",), "documentation de git (20 Mo) : git reste"),
    (("qemu-user-static-aarch64",), "émulation de processeurs ARM : inutile sur ce PC"),
    (("NetworkManager-wwan", "ModemManager"), "modem 4G/5G : le Z13 n'en a pas (service lancé pour rien)"),
    (("akonadi-server-mysql", "mariadb-server", "mariadb-server-utils", "mariadb-backup", "mariadb-gssapi-server",
      "mariadb", "mariadb-errmsg", "mariadb-common", "mariadb-cracklib-password-check"),
     "serveur MariaDB (≈ 135 Mo) d'Akonadi, la base du courrier KDE : aucune appli SMOKY ne s'en sert"),
    # v1.20 (tailles installées : inventaire du Z13). Le redécoupage (build/decouper.sh) relit l'arbre final : ce qui est
    # retiré ici n'est plus ni téléchargé ni gardé sur le disque, même si c'était dans la base. Groupes petits exprès :
    # l'un peut rester sans bloquer les autres.
    (("cosign",), "signature d'images en ligne de commande (146 Mo) : la CI a le sien ; sur le PC, bootc, skopeo et podman"
     " vérifient les signatures eux-mêmes, sans lui"),
    (("python3-boto3", "python3-botocore", "python3-s3transfer", "python3-jmespath"),
     "client Python des serveurs d'Amazon (125 Mo)"),
    (("vim-default-editor", "vim-enhanced", "vim-common"), "Vim complet (41 Mo) : nano et vi (vim-minimal) restent"),
    (("google-noto-sans-cjk-fonts",), "polices chinoises, japonaises et coréennes en double (131 Mo) : la version variable reste"),
    (("ibus-typing-booster", "emoji-picker"), "saisie prédictive d'IBus : KWin utilise le clavier de Plasma"),
    (("cldr-emoji-annotation", "cldr-emoji-annotation-dtd"), "noms des émojis en XML pour IBus (128 Mo) : Plasma a les siens"),
    (("unicode-ucd",), "tables Unicode en texte (40 Mo), pour la même saisie prédictive"),
    (("python3-rapidfuzz",), "recherche approchée (12 Mo), pour la même saisie prédictive"),
    (("ibus-libpinyin", "libpinyin", "libpinyin-data"), "saisie du chinois (39 Mo)"),
    (("ibus-anthy", "ibus-anthy-python", "kasumi", "kasumi-common", "kasumi-unicode", "anthy-unicode"),
     "saisie du japonais (27 Mo)"),
    (("intel-mediasdk",), "accélération vidéo des anciens processeurs Intel (27 Mo) : le i9-12900H utilise intel-vpl-gpu-rt"),
    (("buildah",), "construction d'images de conteneurs (33 Mo) : faite par la CI, podman reste"),
]

# Paquet du MENAGE → paquets qui doivent être installés avant de le retirer (rpm se contenterait d'une seule langue).
PREALABLES = {
    "glibc-all-langpacks": ("glibc-langpack-fr", "glibc-langpack-en"),
    "google-noto-sans-cjk-fonts": ("google-noto-sans-cjk-vf-fonts",),
    "vim-common": ("vim-minimal",),
    "intel-mediasdk": ("intel-vpl-gpu-rt",),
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
    "org.kde.partitionmanager.desktop": "partitions : risqué sur le disque du système (lançable par son nom)",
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


def menage(groupe, why) -> bool:
    """Retire un groupe de paquets d'un coup, seulement si rien d'autre n'en dépend. Jamais de cascade."""
    presents = [p for p in groupe if run(["rpm", "-q", p]).returncode == 0]
    if not presents:
        print(f"  absent   {' + '.join(groupe)}")
        return True
    absents = [q for p in presents for q in PREALABLES.get(p, ()) if run(["rpm", "-q", q]).returncode != 0]
    if absents:
        print(f"  gardé    {' + '.join(presents)} (il manque : {' '.join(absents)})")
        return False
    test = run(["rpm", "-e", "--test", *presents])
    if test.returncode != 0:
        need = sorted({l.split()[-1] for l in test.stderr.splitlines() if "needed by" in l})
        print(f"  gardé    {' + '.join(presents)} (requis par : {' '.join(need)[:160] or '?'})")
        return False
    r = run(["rpm", "-e", *presents])
    print(f"  retiré   {' + '.join(presents)} : {why}" if r.returncode == 0
          else f"  échec    {' + '.join(presents)} : {r.stderr.strip()[:120]}")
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
    print("SMOKY : ménage des paquets inutiles")
    for groupe, why in MENAGE:
        menage(groupe, why)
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
