"""SMOKY FICHIERS — opérations sur les fichiers, sans interface (testables seules).

Règles :
  - rien n'est supprimé définitivement : « supprimer » = corbeille (spécification freedesktop, via Qt) ;
  - jamais d'écrasement : un collage sur un nom existant donne « nom (2).ext » ;
  - un nom ne peut pas contenir « / », ni être « . » ou « .. » ;
  - copier un dossier dans lui-même est refusé ;
  - un disque amovible s'éjecte proprement (démontage, qui écrit ce qui reste en attente, puis mise hors
    tension d'une clé USB) avant qu'on le retire : jamais « arraché » pendant une écriture.
"""
from __future__ import annotations

import errno
import os
import re
import shutil
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"}
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


class FileError(Exception):
    """Erreur expliquée en français, affichable telle quelle."""


@dataclass
class Entry:
    name: str
    path: str
    is_dir: bool
    size: int
    mtime: float
    hidden: bool
    link: bool


def nom_visible(nom: str) -> str:
    """Le nom tel qu'il est montré, jamais utilisé pour agir sur le fichier. Les caractères qui trompent l'œil sont écrits
    en clair : « photo‹U+202E›gpj.exe » au lieu de « photoexe.jpg » (sens d'écriture inversé), de même les caractères
    invisibles, de contrôle, et les octets qui ne sont pas de l'UTF-8. Accents, arabe, hébreu, émojis : inchangés."""
    if nom.isascii() and nom.isprintable():
        return nom
    out = []
    for c in nom:
        genre = unicodedata.category(c)
        if c == "\n":
            out.append("⏎")
        elif genre == "Cs" and 0xDC80 <= ord(c) <= 0xDCFF:            # octet non UTF-8 (surrogateescape)
            out.append(f"‹octet {ord(c) - 0xDC00:02X}›")
        elif genre in ("Cc", "Cf", "Cs", "Zl", "Zp") and c not in "\u200c\u200d":     # liants : persan, émojis composés
            out.append(f"‹U+{ord(c):04X}›")
        else:
            out.append(c)
    return "".join(out)


def human_size(n: int) -> str:
    if n < 1024:
        return f"{n} o"
    for unit in ("Ko", "Mo", "Go", "To"):
        n /= 1024
        if n < 1024 or unit == "To":
            return f"{n:.1f} {unit}".replace(".", ",").replace(",0 ", " ")
    return ""


def human_date(ts: float, now: datetime | None = None) -> str:
    d = datetime.fromtimestamp(ts)
    now = now or datetime.now()
    if d.date() == now.date():
        return f"aujourd'hui {d:%H:%M}"
    if (now.date() - d.date()).days == 1:
        return f"hier {d:%H:%M}"
    if d.year == now.year:
        return f"{d.day} {MOIS[d.month - 1]}"
    return f"{d.day} {MOIS[d.month - 1]} {d.year}"


def list_dir(path: str, show_hidden=False, sort="nom") -> list[Entry]:
    """Contenu d'un dossier : dossiers d'abord, puis tri par nom (sans casse), date ou taille."""
    out = []
    try:
        it = os.scandir(path)
    except PermissionError:
        raise FileError("Accès refusé à ce dossier")
    except FileNotFoundError:
        raise FileError("Ce dossier n'existe plus")
    with it:
        for e in it:
            hidden = e.name.startswith(".")
            if hidden and not show_hidden:
                continue
            try:
                is_dir = e.is_dir()
                st = e.stat(follow_symlinks=True)
                size, mtime = (0 if is_dir else st.st_size), st.st_mtime
            except OSError:                     # lien cassé
                is_dir, size, mtime = False, 0, 0.0
            out.append(Entry(e.name, e.path, is_dir, size, mtime, hidden, e.is_symlink()))
    key = {"nom": lambda x: x.name.casefold(), "date": lambda x: -x.mtime, "taille": lambda x: -x.size}[sort]
    out.sort(key=lambda x: (not x.is_dir, key(x)))
    return out


def check_name(name: str) -> str:
    name = name.strip()
    if not name or name in (".", "..") or "/" in name or "\0" in name:
        raise FileError("Nom impossible : pas de « / », et pas vide")
    if len(name.encode()) > 255:
        raise FileError("Nom trop long")
    return name


def free_name(folder: str, name: str) -> str:
    """« rapport.pdf » → « rapport (2).pdf » si le nom est déjà pris (jamais d'écrasement)."""
    target = Path(folder, name)
    if not target.exists() and not target.is_symlink():
        return str(target)
    stem, ext = os.path.splitext(name)          # « .bashrc » → (".bashrc", "")
    i = 2
    while True:
        cand = Path(folder, f"{stem} ({i}){ext}")
        if not cand.exists() and not cand.is_symlink():
            return str(cand)
        i += 1


def new_folder(parent: str, name: str) -> str:
    name = check_name(name)
    target = Path(parent, name)
    if target.exists():
        raise FileError(f"« {name} » existe déjà")
    target.mkdir()
    return str(target)


def rename(path: str, new_name: str) -> str:
    new_name = check_name(new_name)
    src = Path(path)
    dst = src.with_name(new_name)
    if dst == src:
        return str(src)
    # déjà pris, sauf par le fichier lui-même (« b.txt » en « B.txt » sur une clé exFAT)
    if os.path.lexists(dst) and not (dst.exists() and src.exists() and dst.samefile(src) and dst.name.casefold() == src.name.casefold()):
        raise FileError(f"« {new_name} » existe déjà")
    src.rename(dst)
    return str(dst)


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


class _DisquePlein(Exception):
    """Sort de shutil.copytree, qui continue après chaque OSError : sur un disque plein, il tronquerait tout le reste."""


PLEIN = (errno.ENOSPC, errno.EDQUOT)


def _effacer(p: Path):
    """Retire une copie provisoire (jamais appelé sur un original ni sur une copie entière)."""
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p, ignore_errors=True)
    else:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


def _copier_fichier(s, d):
    try:
        shutil.copyfile(s, d, follow_symlinks=False)
    except OSError as e:
        _effacer(Path(d))                    # jamais un fichier tronqué
        if e.errno in PLEIN:
            raise _DisquePlein from e
        raise
    try:
        shutil.copystat(s, d, follow_symlinks=False)
    except OSError:
        pass                                 # dates ou droits refusés (clé, partage réseau) : le contenu est là
    return d


def _copier(src: Path, dest: str) -> tuple[str, list[str]]:
    """Copie `src` dans `dest` sous un nom provisoire caché, renommé une fois entier : fenêtre fermée, clé retirée ou
    disque plein ne laissent jamais un fichier à moitié copié sous son vrai nom. Renvoie (chemin, noms non copiés)."""
    tmp, rates = Path(dest, f".smoky-copie-{os.urandom(4).hex()}"), []
    try:
        if src.is_dir() and not src.is_symlink():
            try:
                shutil.copytree(src, tmp, symlinks=True, copy_function=_copier_fichier)
            except shutil.Error as e:
                if any(os.strerror(n) in str(x[2]) for x in e.args[0] for n in PLEIN):
                    raise _DisquePlein from e
                rates = [os.path.basename(str(x[0])) for x in e.args[0]]
        else:
            _copier_fichier(src, tmp)
        target = free_name(dest, src.name)
        os.rename(tmp, target)
    except BaseException as e:
        _effacer(tmp)
        if isinstance(e, _DisquePlein):
            raise FileError(f"Plus assez de place : « {src.name} » n'a pas été copié") from e
        raise
    return target, rates


def _dire_rates(src: Path, rates: list[str], suite="") -> FileError:
    n = len(rates)
    return FileError(f"« {src.name} » copié sauf {n} élément{'s' if n > 1 else ''} ({rates[0][:40]}{'…' if n > 1 else ''}){suite}")


def _deplacer(src: Path, target: str) -> str:
    """Renomme, ou, d'un disque à l'autre, copie puis efface l'original, seulement si la copie est entière."""
    try:
        os.rename(src, target)
        return target
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    copie, rates = _copier(src, os.path.dirname(target))
    if rates:
        raise _dire_rates(src, rates, " : l'original est gardé")
    if copie != target:                      # corbeille : le nom y est imposé
        os.rename(copie, target)
    try:
        if src.is_dir() and not src.is_symlink():
            shutil.rmtree(src)
        else:
            src.unlink()
    except OSError as e:
        raise FileError(f"« {src.name} » est copié, mais l'original n'a pas pu être supprimé") from e
    return target


def transfer(paths: list[str], dest: str, move: bool, progress=None) -> list[str]:
    """Copie ou déplace des fichiers/dossiers dans « dest ». Renvoie les nouveaux chemins."""
    done, avis = [], None
    destp = Path(dest)
    for i, p in enumerate(paths):
        src = Path(p)
        if not src.exists() and not src.is_symlink():
            raise FileError(f"« {src.name} » n'existe plus")
        if src.is_dir() and _inside(destp, src):
            raise FileError(f"Impossible de mettre « {src.name} » dans lui-même")
        if move and src.parent.resolve() == destp.resolve():
            done.append(str(src))               # déplacer au même endroit : rien à faire
            continue
        if move:
            target = _deplacer(src, free_name(dest, src.name))
        else:
            target, rates = _copier(src, dest)
            if rates:
                avis = avis or _dire_rates(src, rates)
        done.append(target)
        if progress:
            progress(i + 1, len(paths))
    if avis:                                 # les autres éléments sont copiés : dit à la fin
        raise avis
    return done


RECHERCHE_MAX = 500                                  # au-delà : « précise ta recherche »
PSEUDO_FS = ("/proc", "/sys", "/dev")                # jamais parcourus (fichiers virtuels, sans fin)


def points_de_montage(mountinfo="/proc/self/mountinfo") -> set[str]:
    """Points de montage réels (pas les sous-volumes btrfs : ils n'y figurent pas). La recherche ne les traverse
    pas : chercher dans l'Accueil ne descend ni dans une clé USB, ni dans le NAS, ni dans un autre système."""
    out = set()
    try:
        with open(mountinfo, encoding="utf-8", errors="replace") as f:
            for ligne in f:
                champs = ligne.split()
                if len(champs) > 4:          # 5e champ : point de montage, espaces en \040 (octal)
                    out.add(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), champs[4]))
    except OSError:
        pass
    return out


def search_iter(root: str, text: str, show_hidden=False, stop=None, montages=None):
    """Recherche par nom (sans casse) dans `root` et ses sous-dossiers, les plus proches d'abord (en largeur).
    Générateur interruptible : `stop()` est consulté à chaque entrée (nouvelle frappe, changement de dossier).
    Ne suit pas les liens, ne traverse ni /proc, /sys, /dev, ni un autre point de montage que `root` lui-même."""
    from collections import deque
    text = text.casefold().strip()
    if not text:
        return
    montages = points_de_montage() if montages is None else set(montages)
    racine = os.path.realpath(root)
    file = deque([racine])
    while file:
        if stop and stop():
            return
        cur = file.popleft()
        try:
            it = os.scandir(cur)
        except OSError:                         # accès refusé, dossier disparu : on passe
            continue
        with it:
            for e in it:
                if stop and stop():
                    return
                n = e.name
                if n.startswith(".") and not show_hidden:
                    continue
                try:
                    dossier_reel = e.is_dir(follow_symlinks=False)
                except OSError:
                    dossier_reel = False
                if text in n.casefold():
                    try:
                        st = e.stat(follow_symlinks=True)
                        is_dir = e.is_dir()
                        yield Entry(n, e.path, is_dir, 0 if is_dir else st.st_size, st.st_mtime,
                                    n.startswith("."), e.is_symlink())
                    except OSError:                 # lien cassé
                        yield Entry(n, e.path, False, 0, 0.0, n.startswith("."), True)
                if dossier_reel and e.path not in PSEUDO_FS and e.path not in montages:
                    file.append(e.path)


def search(root: str, text: str, limit=300, show_hidden=False, montages=None) -> list[Entry]:
    """Recherche complète (bloquante), pour les scripts et les tests : l'appli utilise search_iter dans un fil."""
    from itertools import islice
    return list(islice(search_iter(root, text, show_hidden, montages=montages), limit))


def trash_dir() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "Trash/files"


def _mount_top(p: Path) -> Path:
    """Racine du système de fichiers qui contient p (là où le device change)."""
    p = p.resolve()
    dev = p.stat().st_dev
    while p.parent != p and p.parent.stat().st_dev == dev:
        p = p.parent
    return p


def _trash_for(src: Path) -> Path:
    """Corbeille à utiliser (spécification freedesktop « Trash ») :
    celle de l'utilisateur si le fichier est sur le même disque, sinon <racine du disque>/.Trash-<uid>."""
    home_trash = trash_dir().parent
    home_trash.mkdir(parents=True, exist_ok=True)
    if src.lstat().st_dev == home_trash.stat().st_dev:
        return home_trash
    top = _mount_top(src.parent) / f".Trash-{os.getuid()}"
    (top / "files").mkdir(parents=True, exist_ok=True, mode=0o700)
    (top / "info").mkdir(parents=True, exist_ok=True, mode=0o700)
    return top


def move_to_trash(path: str) -> str:
    """Met un fichier ou dossier à la corbeille ; renvoie son chemin dans la corbeille.
    Le fichier .trashinfo permet à toutes les applis (Dolphin compris) de le restaurer."""
    from urllib.parse import quote
    src = Path(path)
    if not src.exists() and not src.is_symlink():
        raise FileError(f"« {src.name} » n'existe plus")
    base = _trash_for(src)
    (base / "files").mkdir(parents=True, exist_ok=True)
    (base / "info").mkdir(parents=True, exist_ok=True)
    name = src.name
    stem, ext = os.path.splitext(name)
    i = 1
    while True:                                   # nom libre dans files/ ET info/ (création exclusive)
        cand = name if i == 1 else f"{stem}.{i}{ext}"
        info = base / "info" / f"{cand}.trashinfo"
        try:
            fd = os.open(info, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            i += 1
            continue
        if (base / "files" / cand).exists():
            os.close(fd); os.unlink(info); i += 1
            continue
        break
    # chemin relatif à la racine du disque pour une corbeille de disque, absolu sinon
    orig = str(src.resolve().parent / src.name)
    if base != trash_dir().parent:
        orig = os.path.relpath(orig, base.parent)
    target = base / "files" / cand
    try:
        with os.fdopen(fd, "w") as f:
            f.write("[Trash Info]\nPath=%s\nDeletionDate=%s\n" % (quote(orig), datetime.now().strftime("%Y-%m-%dT%H:%M:%S")))
        _deplacer(src, str(target))               # même disque : instantané
    except (OSError, FileError):
        if not os.path.lexists(target):           # copie entière déjà là : elle doit rester restaurable
            os.unlink(info)
        raise
    return str(target)


def restore(trashed: str) -> str:
    """Remet un élément de la corbeille à sa place d'origine (sans écraser)."""
    from urllib.parse import unquote
    t = Path(trashed)
    info = t.parent.parent / "info" / f"{t.name}.trashinfo"
    try:
        orig = next(unquote(l.split("=", 1)[1].strip()) for l in info.read_text().splitlines() if l.startswith("Path="))
    except (OSError, StopIteration):
        raise FileError("Emplacement d'origine inconnu")
    if not os.path.isabs(orig):
        orig = str(t.parent.parent.parent / orig)
    Path(orig).parent.mkdir(parents=True, exist_ok=True)
    target = free_name(str(Path(orig).parent), Path(orig).name)
    _deplacer(t, target)
    info.unlink(missing_ok=True)
    return target


# ---------------------------------------------------------------- disques non montés
SYSTEM_MOUNTS = ("/", "/boot", "/boot/efi", "/sysroot", "/var", "/etc", "/usr")
READ_ONLY_FS = {"ntfs", "ntfs3", "bitlocker"}      # disques NTFS (externes) : lecture seule, toujours


LSBLK_COLONNES = "NAME,PATH,LABEL,FSTYPE,UUID,MOUNTPOINTS,SIZE,TYPE,PARTTYPENAME,RM,HOTPLUG,TRAN"


def _vrai(v) -> bool:
    """Colonnes RM / HOTPLUG de lsblk : booléen JSON (util-linux récent) ou « 0 » / « 1 » (ancien)."""
    return v is True or str(v).strip() in ("1", "true")


def drives_from_lsblk(data: dict) -> list[dict]:
    """Partitions qu'on peut proposer d'ouvrir, d'après « lsblk -J -b -o LSBLK_COLONNES ».
    Exclut : système (/, /boot…), partition EFI, swap, partitions sans système de fichiers, Microsoft « réservée »,
    et le second membre d'un système de fichiers déjà monté (même UUID : sur le Z13, /var est un btrfs sur deux
    partitions, p6 + p4, et lsblk ne rattache le montage qu'à p6 ; ouvrir p4 remonterait le système une seconde
    fois). Une vraie partition de données non montée (NTFS, ext4 d'un disque externe…) reste proposée.
    Chaque disque dit aussi d'où il vient : « disk » (le disque qui le porte), « removable » (clé USB, carte
    microSD, disque externe : on peut l'éjecter), « usb », et « eteignable » : disque USB à support fixe (SSD ou
    disque dur externe), qu'on met aussi hors tension. Jamais une clé ou un lecteur de cartes (support amovible,
    RM=1) : un lecteur microSD interne branché en USB, une fois éteint, disparaîtrait jusqu'au redémarrage."""
    out = []
    systeme, btrfs_montes = set(), set()          # UUID des systèmes de fichiers système / des btrfs montés

    def releve(nodes):
        for n in nodes or []:
            releve(n.get("children"))
            uuid = n.get("uuid") or n.get("fsuuid")
            mps = [m for m in (n.get("mountpoints") or []) if m]
            if not uuid or not mps:
                continue
            if any(m in SYSTEM_MOUNTS or m.startswith(("/sysroot", "/boot")) for m in mps):
                systeme.add(uuid)
            if (n.get("fstype") or "").lower() == "btrfs":
                btrfs_montes.add(uuid)
    releve(data.get("blockdevices"))

    def walk(nodes, parent=None):
        for n in nodes or []:
            disque = parent if parent is not None else n
            walk(n.get("children"), disque)
            if n.get("type") not in ("part", "disk") or not n.get("fstype"):
                continue
            fs = n["fstype"].lower()
            mps = [m for m in (n.get("mountpoints") or []) if m]
            ptype = (n.get("parttypename") or "").lower()
            if fs in ("swap", "linux_raid_member", "lvm2_member", "crypto_luks") or "efi" in ptype or "reserved" in ptype:
                continue
            if any(m in SYSTEM_MOUNTS or m.startswith(("/sysroot", "/boot")) for m in mps):
                continue
            uuid = n.get("uuid") or n.get("fsuuid")
            if uuid and not mps and (uuid in systeme or (fs == "btrfs" and uuid in btrfs_montes)):
                continue                                  # autre membre d'un système de fichiers déjà monté
            if fs == "vfat" and int(n.get("size") or 0) < 1_100_000_000:     # petites FAT = EFI/récupération
                continue
            if "recovery" in ptype or (n.get("label") or "").lower() in ("recovery", "winre"):
                continue
            label = n.get("label") or ("Disque NTFS" if fs.startswith("ntfs") else n.get("name"))
            usb = (disque.get("tran") or n.get("tran") or "") == "usb"
            amovible = (usb or any(_vrai(x.get(c)) for x in (n, disque) for c in ("rm", "hotplug"))
                        or str(disque.get("name") or "").startswith("mmcblk"))       # lecteur microSD intégré
            out.append({"dev": n.get("path") or "/dev/" + n["name"], "label": label, "fs": fs,
                        "size": human_size(int(n.get("size") or 0)), "mountpoint": mps[0] if mps else "",
                        "readonly": fs in READ_ONLY_FS,
                        "disk": disque.get("path") or "/dev/" + str(disque.get("name")),
                        "removable": amovible, "usb": usb,
                        "eteignable": usb and not _vrai(disque.get("rm"))})
    walk(data.get("blockdevices"))
    return out


def mount_command(drive: dict) -> list[str]:
    """Montage via udisks (autorisation demandée par polkit si besoin). NTFS en lecture seule."""
    cmd = ["udisksctl", "mount", "--no-user-interaction", "-b", drive["dev"]]
    if drive.get("readonly"):
        cmd += ["-o", "ro"]
    return cmd


def unmount_command(drive: dict, interactif=False) -> list[str]:
    """Démontage via udisks : il écrit sur le disque tout ce qui attend encore en mémoire avant de rendre la main."""
    cmd = ["udisksctl", "unmount", "-b", drive["dev"]]
    return cmd if interactif else cmd[:2] + ["--no-user-interaction"] + cmd[2:]


def power_off_command(drive: dict) -> list[str] | None:
    """Mise hors tension du disque entier (SSD ou disque USB externe : il s'arrête avant qu'on le débranche).
    Rien pour une clé, une carte microSD ou un disque interne : le démontage a déjà tout écrit, c'est suffisant."""
    if not drive.get("eteignable") or not drive.get("disk"):
        return None
    return ["udisksctl", "power-off", "--no-user-interaction", "-b", drive["disk"]]


def _derniere_ligne(sortie: str) -> str:
    lignes = [l.strip() for l in (sortie or "").splitlines() if l.strip()]
    return lignes[-1] if lignes else "erreur inconnue"


def eject(drive: dict, eteindre=True, run=None) -> tuple[bool, str]:
    """Éjecte un disque : démontage (avec demande d'autorisation polkit seulement si udisks la réclame), puis
    mise hors tension d'un disque USB externe si `eteindre` (aucune autre de ses partitions n'est encore montée).
    Renvoie (réussi, message en français). Un disque encore utilisé n'est jamais forcé."""
    import subprocess
    run = run or (lambda cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=120))
    nom = drive.get("label") or drive.get("dev")
    r = run(unmount_command(drive))
    sortie = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0 and "NotMounted" in sortie:
        r, sortie = None, ""                     # déjà démonté ailleurs (Plasma, autre appli) : on continue
    elif r.returncode != 0 and ("NotAuthorized" in sortie or "not authorized" in sortie.lower()):
        r = run(unmount_command(drive, interactif=True))
        sortie = (r.stdout or "") + (r.stderr or "")
    if r is not None and r.returncode != 0:
        if "DeviceBusy" in sortie or "target is busy" in sortie:
            return False, (f"« {nom} » est encore utilisé : ferme les fichiers ouverts depuis ce disque, "
                           "puis réessaie")
        return False, f"Impossible d'éjecter « {nom} » : {_derniere_ligne(sortie)}"
    if not drive.get("removable"):
        return True, f"« {nom} » est démonté"
    cmd = power_off_command(drive) if eteindre else None
    if cmd:
        p = run(cmd)
        if p.returncode == 0:
            return True, f"« {nom} » est éjecté : tu peux le retirer"
    # clé, carte microSD, ou extinction refusée : le démontage a déjà tout écrit, le retirer est sans risque
    return True, f"« {nom} » est démonté : tu peux le retirer"
