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
import stat
import time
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
    if len(os.fsencode(name)) > 255:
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


PLEIN = (errno.ENOSPC, errno.EDQUOT)
ARRET = PLEIN + (errno.ENODEV, errno.EROFS)          # le disque ne prendra plus rien : inutile d'essayer la suite
RAISONS = {errno.EFBIG: "trop gros pour ce disque (4 Go au plus par fichier en FAT32)",
           errno.EINVAL: "nom refusé par ce disque (interdits : \\ : * ? \" < > |)",
           errno.EEXIST: "un nom identique, aux majuscules près, existe déjà sur ce disque",
           errno.EPERM: "lien ou droits refusés par ce disque",
           errno.EACCES: "accès refusé",
           errno.EIO: "erreur de lecture ou d'écriture (disque débranché ?)",
           errno.ENODEV: "disque débranché", errno.ENXIO: "ce n'est pas un vrai fichier",
           errno.EROFS: "disque en lecture seule", errno.ENOENT: "disparu entre-temps (disque débranché ?)",
           errno.ENAMETOOLONG: "nom trop long pour ce disque",
           **{n: "plus assez de place" for n in PLEIN}}


def raison(e: OSError) -> str:
    """Pourquoi le disque a refusé, en français."""
    return "ce n'est pas un vrai fichier" if isinstance(e, shutil.SpecialFileError) else RAISONS.get(e.errno) or e.strerror or str(e)


def _supprimer_dossier(p):
    """rmtree, y compris d'un dossier en lecture seule (copié avec ses droits, il ne se laisserait pas vider)."""
    def ouvrir(fonction, chemin, exc):
        if not isinstance(exc, PermissionError):
            raise exc
        for d in (os.path.dirname(chemin), chemin):
            if os.path.isdir(d) and not os.path.islink(d) and (d == str(p) or d.startswith(f"{p}/")):
                os.chmod(d, 0o700)
        if fonction in (os.unlink, os.rmdir):
            fonction(chemin)
        else:                                # dossier illisible : maintenant ouvert, on le reprend
            shutil.rmtree(chemin)
    shutil.rmtree(p, onexc=ouvrir)


def _effacer(p: Path):
    """Retire une copie provisoire (jamais appelé sur un original ni sur une copie entière)."""
    try:
        if p.is_dir() and not p.is_symlink():
            _supprimer_dossier(p)
        else:
            p.unlink(missing_ok=True)
    except OSError:
        pass


def _ecrire(fd: int):
    """Attend que tout soit réellement écrit sur le disque de `fd` ; une écriture ratée (clé retirée) lève OSError."""
    import ctypes
    if ctypes.CDLL(None, use_errno=True).syncfs(fd):
        n = ctypes.get_errno()
        raise OSError(n, os.strerror(n))


def _reserver(dest: str) -> int:
    """Ouvre `dest` pour la durée d'une copie. Si aucune autre copie n'y est en cours (verrou), retire les copies
    provisoires qu'une coupure y a laissées : jamais renommées, elles n'ont jamais remplacé un original."""
    import fcntl
    fd = os.open(dest, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for nom in os.listdir(dest):
            if re.match(r"\.smoky-copie-[0-9a-f]{8}(-|$)", nom):
                _effacer(Path(dest, nom))
    except OSError:
        pass
    for _ in range(50):                      # une autre fenêtre nettoie ici : un instant (5 s au plus)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            time.sleep(.1)
        except OSError:
            break                            # partage réseau sans verrou : rien n'y sera nettoyé
    return fd


def _empreinte(p):
    """De quoi savoir si un original a changé depuis qu'on l'a copié."""
    st = os.lstat(p)
    return "dossier" if stat.S_ISDIR(st.st_mode) else (stat.S_IFMT(st.st_mode), st.st_size, st.st_mtime_ns)


def _copier_element(s: str, d: str, vus: dict, rates: list):
    """Copie un fichier, un lien ou un dossier entier. Dans un dossier, un élément refusé est noté dans `rates` et la
    suite continue ; ce qui a été copié est noté dans `vus` avec son empreinte d'avant la copie."""
    empreinte = _empreinte(s)
    if empreinte == "dossier":
        noms = os.listdir(s)
        os.mkdir(d)                          # déjà là (« TD » et « td » sur une clé) : refusé, jamais fusionné
        for nom in noms:
            try:
                _copier_element(os.path.join(s, nom), os.path.join(d, nom), vus, rates)
            except OSError as e:
                if e.errno in ARRET:
                    raise
                rates.append((nom, raison(e)))
    else:
        if os.path.lexists(d):               # « a.txt » et « A.txt » sur une clé : jamais l'un par-dessus l'autre
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), d)
        try:
            shutil.copyfile(s, d, follow_symlinks=False)
        except OSError:
            _effacer(Path(d))                # jamais un fichier tronqué
            raise
    vus[s] = empreinte
    try:
        shutil.copystat(s, d, follow_symlinks=False)
    except OSError:
        pass                                 # dates ou droits refusés (clé, partage réseau) : le contenu est là


def _copier(src: Path, dest: str, deplace=False) -> tuple[str, list, dict]:
    """Copie `src` dans `dest` sous un nom provisoire caché, renommé une fois entier (et écrit pour de bon, d'un disque
    à l'autre) : fenêtre fermée, clé retirée, coupure ou disque plein ne laissent jamais un fichier à moitié copié
    sous son vrai nom. Renvoie (chemin, éléments non copiés, empreintes de ce qui l'a été)."""
    vus, rates = {}, []
    fd = _reserver(dest)
    try:
        # le vrai nom est dans le provisoire : un nom refusé par le disque l'est tout de suite, pas après 4 Go
        tmp = Path(dest, f".smoky-copie-{os.urandom(4).hex()}-{src.name[:50]}")
        try:
            durable = deplace or os.lstat(src).st_dev != os.fstat(fd).st_dev
            _copier_element(str(src), str(tmp), vus, rates)
            if durable:
                _ecrire(fd)
            target = free_name(dest, src.name)
            os.rename(tmp, target)
        except BaseException:
            _effacer(tmp)
            raise
        if durable:
            _ecrire(fd)
    finally:
        os.close(fd)
    return target, rates, vus


def _dire_rates(src: Path, rates: list, suite="") -> FileError:
    n, (nom, pourquoi) = len(rates), rates[0]
    return FileError(f"« {src.name} » copié sauf {n} élément{'s' if n > 1 else ''} "
                     f"({nom[:40]}{'…' if n > 1 else ''}) : {pourquoi}{suite}")


def _intact(src: Path, vus: dict) -> bool:
    """Rien n'a été ajouté ni modifié dans l'original depuis sa copie."""
    def tous():
        yield str(src)
        if not src.is_symlink():
            for d, dossiers, fichiers in os.walk(src):
                yield from (os.path.join(d, n) for n in dossiers + fichiers)
    for p in tous():
        try:
            if vus.get(p) != _empreinte(p):
                return False
        except FileNotFoundError:
            pass                             # retiré entre-temps : il est dans la copie
    return True


def _deplacer(src: Path, target: str, impose=False) -> str:
    """Renomme, ou, d'un disque à l'autre, copie puis efface l'original, seulement si la copie est entière, écrite sur
    le disque, et si l'original n'a pas changé entre-temps. `impose` : nom réservé d'avance (corbeille)."""
    try:
        os.rename(src, target)
        return target
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    copie, rates, vus = _copier(src, os.path.dirname(target), deplace=True)
    if rates:
        raise _dire_rates(src, rates, " ; l'original est gardé")
    if impose and copie != target:           # sinon, `target` a pu être pris pendant la copie : on garde « nom (2) »
        os.rename(copie, target)
        copie = target
    if not _intact(src, vus):
        raise FileError(f"« {src.name} » a changé pendant la copie : la copie est faite et l'original est gardé")
    try:
        if src.is_dir() and not src.is_symlink():
            shutil.rmtree(src)
        else:
            src.unlink()
    except OSError as e:
        raise FileError(f"« {src.name} » est copié, mais l'original n'a pas pu être supprimé") from e
    return copie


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
        try:
            if move:
                target = _deplacer(src, free_name(dest, src.name))
            else:
                target, rates, _ = _copier(src, dest)
                if rates:
                    avis = avis or _dire_rates(src, rates)
        except OSError as e:
            raise FileError(f"« {src.name} » n'a pas été {'déplacé' if move else 'copié'} : {raison(e)}") from e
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
    if any(d.is_symlink() for d in (top, top / "files", top / "info")):
        raise FileError("La corbeille de ce disque mène ailleurs : rien n'a été supprimé")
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
    while len(os.fsencode(stem + ext)) > 235:     # « .123.trashinfo » doit tenir en 255 octets ; le vrai nom est dans Path=
        stem, ext = (stem[:-1], ext) if len(stem) > 1 else (stem, ext[:-1])
    name = stem + ext
    i = 1
    while True:                                   # nom libre dans files/ ET info/ (création exclusive)
        cand = name if i == 1 else f"{stem}.{i}{ext}"
        info = base / "info" / f"{cand}.trashinfo"
        try:
            fd = os.open(info, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            i += 1
            continue
        if os.path.lexists(base / "files" / cand):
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
            f.write("[Trash Info]\nPath=%s\nDeletionDate=%s\n" % (quote(os.fsencode(orig)), datetime.now().strftime("%Y-%m-%dT%H:%M:%S")))
        _deplacer(src, str(target), impose=True)               # même disque : instantané
    except (OSError, FileError):
        if not os.path.lexists(target):           # copie entière déjà là : elle doit rester restaurable
            os.unlink(info)
        raise
    return str(target)


def restore(trashed: str) -> str:
    """Remet un élément de la corbeille à sa place d'origine (sans écraser)."""
    from urllib.parse import unquote_to_bytes
    t = Path(trashed)
    info = t.parent.parent / "info" / f"{t.name}.trashinfo"
    try:
        orig = next(os.fsdecode(unquote_to_bytes(l.split("=", 1)[1].strip())) for l in info.read_text().splitlines() if l.startswith("Path="))
    except (OSError, StopIteration, UnicodeDecodeError):
        raise FileError("Emplacement d'origine inconnu")
    if not os.path.isabs(orig):
        orig = str(t.parent.parent.parent / orig)
    # corbeille d'une clé : elle vient peut-être d'ailleurs, et ne doit rien déposer hors de la clé (démarrage auto…)
    # ni une fausse corbeille rangée dans un dossier jeté : seule celle du compte remet n'importe où
    if t.parent.parent.resolve() != trash_dir().parent.resolve() and not _inside(Path(orig).parent, t.parent.parent.parent):
        raise FileError("Emplacement d'origine hors de ce disque : copie l'élément où tu veux")
    Path(orig).parent.mkdir(parents=True, exist_ok=True)
    target = _deplacer(t, free_name(str(Path(orig).parent), Path(orig).name))
    info.unlink(missing_ok=True)
    return target


def corbeille_de(path: str) -> Path | None:
    """La corbeille (dossier « files ») où se trouve `path` : celle du compte ou celle d'une clé ; None ailleurs."""
    p = Path(path)
    for q in (p, *p.parents):
        if q in (trash_dir(), trash_dir().resolve()) or (q.name == "files" and q.parent.name == f".Trash-{os.getuid()}"):
            return q
    return None


def corbeille_du_disque(montage: str) -> Path | None:
    """Corbeille non vide d'une clé montée sur `montage`."""
    t = Path(montage, f".Trash-{os.getuid()}/files")
    try:
        return t if not t.is_symlink() and not t.parent.is_symlink() and any(t.iterdir()) else None
    except OSError:
        return None


def vider_corbeille(t: Path) -> tuple[int, int]:
    """Supprime pour de bon le contenu d'une corbeille ; renvoie (supprimés, impossibles). Un élément qui résiste garde
    sa fiche « info », donc son bouton Restaurer. Une fausse corbeille (lien vers mes documents) est refusée."""
    if t not in (trash_dir(), trash_dir().resolve()) and (t.is_symlink() or t.parent.is_symlink()):
        raise FileError("La corbeille de ce disque mène ailleurs : rien n'a été supprimé")
    n = rates = 0
    for x in list(t.iterdir()) if t.is_dir() else []:
        try:
            _supprimer_dossier(x) if x.is_dir() and not x.is_symlink() else x.unlink()
            n += 1
        except OSError:
            rates += 1
    info = t.parent / "info"
    for x in list(info.iterdir()) if info.is_dir() and not info.is_symlink() else []:
        if not os.path.lexists(t / x.name.removesuffix(".trashinfo")):
            try:
                x.unlink()
            except OSError:
                pass
    return n, rates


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
    # d'abord tout écrire, sans limite de temps (une clé lente peut demander des minutes) : un démontage qui dépasse
    # son délai, ou une écriture ratée, ne doit jamais passer pour « tu peux le retirer »
    try:
        fd = os.open(drive.get("mountpoint") or "", os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        fd = -1                                  # déjà démonté : udisks le dira
    if fd >= 0:
        try:
            _ecrire(fd)
        except OSError as e:
            return False, f"« {nom} » n'a pas tout enregistré ({raison(e)}) : vérifie tes derniers fichiers avant de le retirer"
        finally:
            os.close(fd)
    try:
        r = run(unmount_command(drive))
    except subprocess.TimeoutExpired:
        return False, f"« {nom} » n'a pas fini d'écrire : ne le retire pas, réessaie dans un moment"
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
