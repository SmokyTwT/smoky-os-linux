"""SMOKY NAS : logique (sans interface) — connexion au NAS UGREEN, partages, synchronisations.

UGREEN ne publie pas de client NAS pour Linux : SMOKY NAS parle au NAS par SMB (le partage de
fichiers standard d'UGOS Pro) avec rclone.
  - Le mot de passe va dans le trousseau du système (Secret Service, via secret-tool) — jamais dans
    un fichier. rclone le reçoit seulement en mémoire (variable d'environnement, sous forme obscurcie).
  - Réglages (sans secret) : ~/.config/smoky/nas.json ; état des synchros : ~/.local/state/smoky/nas.json
  - Deux sortes de synchro :
      « sauvegarde » : copie du PC vers le NAS, ne supprime jamais rien sur le NAS ;
      « deux sens »  : rclone bisync, les modifications vont dans les deux sens (1re fois : --resync).
  - Sur batterie : synchro automatique toutes les 2 h au plus (au lieu de 15 min), pour la batterie ;
    « Synchroniser maintenant » marche toujours.
  - Alerte : si une synchro n'a pas réussi depuis 7 jours (NAS éteint, hors du réseau, mot de passe
    changé…), une notification le dit, une fois par jour au plus.
"""
from __future__ import annotations

import fcntl
import html
import json
import os
import subprocess
import time
import uuid
from pathlib import Path

RCLONE = os.environ.get("SMOKY_RCLONE", "rclone")
SECRET_TOOL = os.environ.get("SMOKY_SECRET_TOOL", "secret-tool")
SENS = ("sauvegarde", "deux sens")
ALERTE_JOURS = 7
LISTES_PERDUES = ("cannot find prior Path1 or Path2 listings", "Must run --resync")     # messages de rclone bisync
BATTERIE_INTERVALLE = 2 * 3600      # sur batterie, une synchro automatique toutes les 2 h au plus


def sur_secteur() -> bool:
    """Vrai si un chargeur est branché (ou si on ne sait pas : PC fixe, machine de test)."""
    racine = Path(os.environ.get("SMOKY_POWER_SUPPLY", "/sys/class/power_supply"))
    secteurs = [d for d in racine.glob("*") if (d / "type").is_file()
                and (d / "type").read_text().strip() in ("Mains", "USB")]
    if not secteurs:
        return True
    return any((d / "online").is_file() and (d / "online").read_text().strip() == "1" for d in secteurs)


def attendre_sur_batterie(state: dict, maintenant: float | None = None) -> bool:
    """Synchro automatique à sauter : sur batterie et la dernière tentative a moins de 2 h.
    « Synchroniser maintenant » dans l'appli n'est jamais retenu."""
    if sur_secteur():
        return False
    maintenant = time.time() if maintenant is None else maintenant
    derniere = max((v.get("quand", 0) for k, v in state.items() if not k.startswith("_") and isinstance(v, dict)),
                   default=0)
    return bool(derniere) and 0 <= maintenant - derniere < BATTERIE_INTERVALLE       # date future : horloge fausse


class NasError(Exception):
    pass


def config_path() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky/nas.json"


def state_path() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "smoky/nas.json"


def _read(p: Path, default):
    try:
        d = json.loads(p.read_text())
    except (OSError, ValueError):
        return default
    return d if isinstance(d, type(default)) else default


def _write(p: Path, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", opener=lambda p, o: os.open(p, o, 0o600)) as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False))
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(p)


def load_config() -> dict:
    c = _read(config_path(), {})
    c.setdefault("adresse", "")
    c.setdefault("utilisateur", "")
    c.setdefault("web", "")
    if not isinstance(c.get("paires"), list):
        c["paires"] = []
    c.pop("mot_de_passe", None)          # jamais de secret dans le fichier, même ancien
    return c


def save_config(c: dict):
    c = {k: v for k, v in c.items() if k not in ("mot_de_passe", "password")}
    _write(config_path(), c)


def load_state() -> dict:
    return {k: v for k, v in _read(state_path(), {}).items() if k.startswith("_") or isinstance(v, dict)}


def save_state(s: dict):
    _write(state_path(), s)


# ---------------------------------------------------------------- trousseau
def _secret(*args, **options):
    """secret-tool ; un trousseau verrouillé (il attend le mot de passe de KWallet) est une erreur ordinaire."""
    try:
        return subprocess.run([SECRET_TOOL, *args], text=True, capture_output=True, timeout=20, **options)
    except (OSError, subprocess.SubprocessError) as e:
        raise NasError("le trousseau ne répond pas : déverrouille-le puis réessaie") from e


def secret_set(user: str, adresse: str, password: str):
    r = _secret("store", "--label", f"SMOKY NAS ({user}@{adresse})",
                "service", "smoky-nas", "user", user, "server", adresse, input=password)
    if r.returncode != 0:
        raise NasError("trousseau indisponible : mot de passe non enregistré")


def secret_get(user: str, adresse: str) -> str:
    r = _secret("lookup", "service", "smoky-nas", "user", user, "server", adresse)
    if r.returncode != 0 or not r.stdout:
        raise NasError("mot de passe introuvable dans le trousseau : reconnecte-toi")
    return r.stdout.rstrip("\n")


def secret_clear(user: str, adresse: str):
    try:
        _secret("clear", "service", "smoky-nas", "user", user, "server", adresse)
    except NasError:
        pass


# ---------------------------------------------------------------- rclone (SMB à la volée, sans fichier de config)
def _remote(c: dict, chemin: str = "") -> str:
    host = c["adresse"].strip()
    for p in ("smb://", "http://", "https://"):
        host = host.removeprefix(p)
    host = host.split("/")[0].split(":")[0]
    if not host or not c["utilisateur"]:
        raise NasError("adresse ou utilisateur manquant")
    return f":smb,host={host},user={c['utilisateur']}:{chemin.strip('/')}"


def _env(password: str) -> dict:
    r = subprocess.run([RCLONE, "obscure", "-"], input=password, text=True, capture_output=True, timeout=20)
    if r.returncode != 0:
        raise NasError("rclone introuvable")
    env = dict(os.environ, RCLONE_SMB_PASS=r.stdout.strip(), RCLONE_CONFIG="/dev/null")
    return env


def _rclone(args, password, timeout=3600):
    try:
        return subprocess.run([RCLONE, *args], env=_env(password), text=True, capture_output=True, timeout=timeout)
    except FileNotFoundError as e:
        raise NasError("rclone introuvable") from e
    except subprocess.TimeoutExpired as e:
        raise NasError("le NAS ne répond pas") from e


def list_shares(c: dict, password: str) -> list[str]:
    r = _rclone(["lsd", _remote(c), "--contimeout", "8s"], password, timeout=60)
    if r.returncode != 0:
        msg = (r.stderr or "").lower()
        if "logon failure" in msg or "access denied" in msg or "status_logon" in msg:
            raise NasError("identifiant ou mot de passe refusé par le NAS")
        raise NasError("NAS injoignable (même réseau ? SMB activé dans UGOS ?)")
    # lignes « -1 2024-01-01 00:00:00 -1 Nom du partage »
    out = []
    for line in r.stdout.splitlines():
        parts = line.split(None, 4)
        if len(parts) == 5:
            out.append(parts[4].strip())
    return out


def new_pair(local: str, partage: str, dossier: str, sens: str) -> dict:
    if sens not in SENS:
        raise NasError("sens inconnu")
    if not local or not Path(local).is_dir():
        raise NasError("dossier du PC introuvable")
    if not partage:
        raise NasError("choisis un partage du NAS")
    return {"id": uuid.uuid4().hex[:8], "local": str(Path(local)), "partage": partage,
            "dossier": dossier.strip("/"), "sens": sens, "cree": int(time.time())}


def donnees_smoky() -> list[tuple[str, Path]]:
    """Ce qui mérite une sauvegarde d'office : (nom, dossier). Documents contient SMOKY Notes."""
    maison = Path.home()
    data = Path(os.environ.get("XDG_DATA_HOME") or maison / ".local/share")
    return [("Documents", maison / "Documents"), ("Planner", data / "smoky-planner"),
            ("Budget", data / "smoky-budget")]


def proposition_sauvegarde(c: dict) -> list[dict]:
    """Dossiers SMOKY existants pas encore sauvegardés vers le NAS : [{nom, local}]."""
    deja = {str(Path(p["local"])) for p in c["paires"]}
    return [{"nom": n, "local": str(d)} for n, d in donnees_smoky() if d.is_dir() and str(d) not in deja]


def ajouter_sauvegarde(c: dict, partage: str) -> list[dict]:
    """Une synchro « sauvegarde » par dossier proposé, rangée dans SMOKY OS/<nom du PC>/<dossier>.
    Sens unique : le NAS reçoit, rien n'est jamais supprimé sur le PC."""
    pc = (os.uname().nodename or "pc").split(".")[0]
    nouvelles = [new_pair(x["local"], partage, f"SMOKY OS/{pc}/{x['nom']}", "sauvegarde")
                 for x in proposition_sauvegarde(c)]
    c["paires"].extend(nouvelles)
    return nouvelles


def pair_command(c: dict, p: dict, state: dict) -> list[str]:
    dest = _remote(c, f"{p['partage']}/{p['dossier']}".rstrip("/"))
    common = ["--contimeout", "10s", "--exclude", ".~lock.*", "--exclude", "*.tmp"]
    if p["sens"] == "sauvegarde":
        return ["copy", p["local"], dest, "--create-empty-src-dirs", *common]
    # --max-lock : une synchro coupée net (PC éteint, délai dépassé) laisse son verrou ; sans lui, toutes les suivantes
    # échouent (vérifié avec rclone 1.71). 2 min est le minimum ; rclone le renouvelle tant qu'il travaille. --recover
    # repart de l'avant-dernière liste ; s'il n'y en a pas : voir _sync_all.
    args = ["bisync", p["local"], dest, "--create-empty-src-dirs", "--resilient", "--recover", "--max-lock", "2m", *common]
    if not state.get(p["id"], {}).get("initialise"):
        # état de départ, ou état perdu : la version la plus récente gagne (« --resync » seul : toujours celle du PC)
        args += ["--resync", "--resync-mode", "newer"]
    return args


def sync_all(c: dict | None = None, password: str | None = None, only: str | None = None) -> dict:
    """Synchronise les paires ; renvoie l'état mis à jour. Ne lève pas pour une paire en échec. Une seule synchro à la
    fois : le minuteur et « Synchroniser maintenant » se gênaient, et l'état de l'une effaçait celui de l'autre."""
    c = c or load_config()
    if not c["paires"]:
        return load_state()
    f = state_path().with_suffix(".lock")
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "w") as verrou:
        try:
            fcntl.flock(verrou, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise NasError("une synchronisation est déjà en cours") from e
        return _sync_all(c, password, only)


def _sync_all(c: dict, password: str | None, only: str | None) -> dict:
    state = load_state()
    if password is None:
        password = secret_get(c["utilisateur"], c["adresse"])
    for p in c["paires"]:
        if only and p["id"] != only:
            continue
        st = state.setdefault(p["id"], {})
        if not Path(p["local"]).is_dir():
            st.update(ok=False, quand=int(time.time()), message="dossier du PC introuvable")
            continue
        try:
            r = _rclone(pair_command(c, p, state), password)
            if r.returncode == 7 and st.get("initialise") and any(x in r.stderr for x in LISTES_PERDUES):
                # Sans ses listes, rclone ne repartira qu'avec --resync. Rien n'est supprimé d'un côté ni de l'autre, le
                # plus récent gagne ; un fichier supprimé depuis peut revenir. Une panne de réseau (code 7 aussi) attend.
                st["initialise"] = False
                r = _rclone(pair_command(c, p, state), password)
            ok, message = r.returncode == 0, (r.stderr.strip().splitlines() or ["erreur"])[-1][:160]
        except NasError as e:               # délai dépassé : les autres paires passent quand même
            ok, message = False, str(e)
        if "deletefile" in message:         # verrou d'une synchro coupée il y a moins de 2 min (conseil de rclone)
            message = "synchro précédente coupée, reprise au prochain passage"
        st.update(ok=ok, quand=int(time.time()), message="à jour" if ok else message)
        if ok:
            st["reussi"] = st["quand"]          # dernière synchro réussie (pour l'alerte des 7 jours)
        if ok and p["sens"] == "deux sens":
            st["initialise"] = True
        save_state(state)                   # après chaque paire : une coupure ne fait pas oublier les synchros finies
    save_state(state)
    return state


def jours_sans_synchro(p: dict, state: dict, maintenant: float | None = None) -> int | None:
    """Jours depuis la dernière synchro réussie de cette paire (ou depuis sa création si elle n'a
    jamais réussi). None si on ne sait pas (ancienne paire jamais synchronisée)."""
    maintenant = time.time() if maintenant is None else maintenant
    st = state.get(p["id"], {})
    # « reussi » depuis la v0.57 ; avant, « quand » d'une synchro réussie en tient lieu
    depuis = st.get("reussi") or (st.get("quand") if st.get("ok") else None) or p.get("cree")
    return int((maintenant - depuis) // 86400) if depuis else None


def alerte(c: dict, state: dict, maintenant: float | None = None) -> tuple[str, str] | None:
    """(titre, texte) de la notification « pas de synchro depuis 7 jours », ou None."""
    retard = []
    for p in c["paires"]:
        j = jours_sans_synchro(p, state, maintenant)
        if j is not None and j >= ALERTE_JOURS:
            retard.append((j, p))
    if not retard:
        return None
    retard.sort(key=lambda x: -x[0])
    j = retard[0][0]
    titre = f"Pas de sauvegarde sur le NAS depuis {j} jours"
    lignes = [f"• {Path(p['local']).name or p['local']} → {p['partage']} : "
              f"{state.get(p['id'], {}).get('message', 'jamais synchronisé')}" for _, p in retard[:4]]
    return titre, "\n".join(lignes) + "\nVérifie que le NAS est allumé et sur le même réseau, puis ouvre SMOKY NAS."


def prevenir(c: dict, state: dict, maintenant: float | None = None, notifier=None) -> bool:
    """Envoie l'alerte au plus une fois par jour. Renvoie True si une notification est partie."""
    a = alerte(c, state, maintenant)
    if not a:
        state.pop("_alerte", None)
        return False
    jour = time.strftime("%Y-%m-%d", time.localtime(time.time() if maintenant is None else maintenant))
    if state.get("_alerte") == jour:
        return False
    (notifier or _notify)(*a)
    state["_alerte"] = jour
    return True


def _notify(titre, texte):
    try:
        subprocess.run(["notify-send", "-a", "SMOKY NAS", "-i", "smoky-nas", "-u", "critical", titre,
                        html.escape(texte, quote=False)],       # corps balisé : noms de dossiers et de partages
                       timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def web_url(c: dict) -> str:
    if c.get("web"):
        return c["web"]
    a = c["adresse"].strip()
    return a if a.startswith(("http://", "https://")) else f"http://{a}"


def smb_url(c: dict) -> str:
    host = _remote(c).split("host=")[1].split(",")[0]
    return f"smb://{c['utilisateur']}@{host}/"
