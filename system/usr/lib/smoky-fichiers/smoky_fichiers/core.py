"""SMOKY FICHIERS — opérations sur les fichiers, sans interface (testables seules).

Règles :
  - rien n'est supprimé définitivement : « supprimer » = corbeille (spécification freedesktop, via Qt) ;
  - jamais d'écrasement : un collage sur un nom existant donne « nom (2).ext » ;
  - un nom ne peut pas contenir « / », ni être « . » ou « .. » ;
  - copier un dossier dans lui-même est refusé.
"""
from __future__ import annotations

import os
import shutil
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
    if dst.exists() and dst.name.casefold() != src.name.casefold():
        raise FileError(f"« {new_name} » existe déjà")
    src.rename(dst)
    return str(dst)


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def transfer(paths: list[str], dest: str, move: bool, progress=None) -> list[str]:
    """Copie ou déplace des fichiers/dossiers dans « dest ». Renvoie les nouveaux chemins."""
    done = []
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
        target = free_name(dest, src.name)
        if move:
            shutil.move(str(src), target)
        elif src.is_dir() and not src.is_symlink():
            shutil.copytree(src, target, symlinks=True)
        else:
            shutil.copy2(src, target, follow_symlinks=False)
        done.append(target)
        if progress:
            progress(i + 1, len(paths))
    return done


def search(root: str, text: str, limit=300, show_hidden=False) -> list[Entry]:
    """Recherche par nom (sans casse) dans le dossier et ses sous-dossiers."""
    text = text.casefold().strip()
    out = []
    if not text:
        return out
    for cur, dirs, files in os.walk(root):
        if not show_hidden:
            dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in dirs + files:
            if (show_hidden or not n.startswith(".")) and text in n.casefold():
                p = os.path.join(cur, n)
                try:
                    st = os.stat(p)
                    out.append(Entry(n, p, os.path.isdir(p), 0 if os.path.isdir(p) else st.st_size,
                                     st.st_mtime, n.startswith("."), os.path.islink(p)))
                except OSError:
                    continue
                if len(out) >= limit:
                    return out
    return out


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
    with os.fdopen(fd, "w") as f:
        f.write("[Trash Info]\nPath=%s\nDeletionDate=%s\n" % (quote(orig), datetime.now().strftime("%Y-%m-%dT%H:%M:%S")))
    target = base / "files" / cand
    try:
        os.rename(src, target)                    # même disque : instantané
    except OSError:
        try:
            shutil.move(str(src), target)
        except OSError:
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
    shutil.move(str(t), target)
    info.unlink(missing_ok=True)
    return target


# ---------------------------------------------------------------- disques non montés
SYSTEM_MOUNTS = ("/", "/boot", "/boot/efi", "/sysroot", "/var", "/etc", "/usr")
READ_ONLY_FS = {"ntfs", "ntfs3", "bitlocker"}      # disques NTFS (externes) : lecture seule, toujours


def drives_from_lsblk(data: dict) -> list[dict]:
    """Partitions qu'on peut proposer d'ouvrir, d'après « lsblk -J -b -o NAME,PATH,LABEL,FSTYPE,MOUNTPOINTS,SIZE,TYPE,PARTTYPENAME ».
    Exclut : système (/, /boot…), partition EFI, swap, partitions sans système de fichiers, Microsoft « réservée »."""
    out = []

    def walk(nodes):
        for n in nodes or []:
            walk(n.get("children"))
            if n.get("type") not in ("part", "disk") or not n.get("fstype"):
                continue
            fs = n["fstype"].lower()
            mps = [m for m in (n.get("mountpoints") or []) if m]
            ptype = (n.get("parttypename") or "").lower()
            if fs in ("swap", "linux_raid_member", "lvm2_member", "crypto_luks") or "efi" in ptype or "reserved" in ptype:
                continue
            if any(m in SYSTEM_MOUNTS or m.startswith(("/sysroot", "/boot")) for m in mps):
                continue
            if fs == "vfat" and int(n.get("size") or 0) < 1_100_000_000:     # petites FAT = EFI/récupération
                continue
            if "recovery" in ptype or (n.get("label") or "").lower() in ("recovery", "winre"):
                continue
            label = n.get("label") or ("Disque NTFS" if fs.startswith("ntfs") else n.get("name"))
            out.append({"dev": n.get("path") or "/dev/" + n["name"], "label": label, "fs": fs,
                        "size": human_size(int(n.get("size") or 0)), "mountpoint": mps[0] if mps else "",
                        "readonly": fs in READ_ONLY_FS})
    walk(data.get("blockdevices"))
    return out


def mount_command(drive: dict) -> list[str]:
    """Montage via udisks (autorisation demandée par polkit si besoin). NTFS en lecture seule."""
    cmd = ["udisksctl", "mount", "--no-user-interaction", "-b", drive["dev"]]
    if drive.get("readonly"):
        cmd += ["-o", "ro"]
    return cmd
