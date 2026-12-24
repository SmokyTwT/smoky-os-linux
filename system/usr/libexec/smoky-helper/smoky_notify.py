#!/usr/bin/python3
"""Notifications SMOKY OS (service utilisateur smoky-notify).

- XG Mobile branché mais pas activé → fenêtre SMOKY « Passer en BEAST » (smoky_xg.py ; à défaut,
  notification avec boutons).
  Si tu acceptes : le mode XG Mobile est enregistré, puis on propose de redémarrer.
- Arrivée en mode BEAST → courte notification de confirmation.
- Mise à jour de SMOKY OS téléchargée (/run/smoky/update.json) → « Redémarrer pour installer ».
- Écran à 60 Hz sur batterie (SILENT), 120 Hz sinon, au branchement et au débranchement
  (« Auto » dans Helper → Écran ; choisir 60 ou 120 Hz là-bas le désactive). Un taux choisi depuis la tuile du
  centre de contrôle tient jusqu'au prochain branchement ou débranchement.
- Indexation des fichiers (Baloo) en pause sur batterie, reprise sur secteur.
- En jeu et en cours : notifications en silence, sauvegarde, synchro et indexation reportées (smoky_auto.py ;
  interrupteur : ~/.config/smoky/auto.json).
- Ventilateur du processeur arrêté depuis une minute alors qu'il est à 85 °C ou plus : alerte (classe Chaleur).
- Contrôle mensuel du disque : une notification seulement s'il a trouvé des erreurs, une fois par contrôle.
- Sauvegarde vieille de plus de 14 jours : rappel discret, au plus un par semaine (classe RappelSauvegarde).
- Barre et dock qui suivent le mode : liseré chrome, ou braise en BEAST (thème Plasma « smoky-braise »).
- Fond d'écran qui suit le mode : chrome « Smoky » en SILENT, « Smoky Braise » en BEAST,
  seulement si tu as gardé un des deux fonds SMOKY (un fond choisi par toi n'est jamais touché).

Lit /run/smoky/state.json (publié par smokyd) ; parle à smokyd par son socket.
Les notifications passent par notify-send (boutons : option --action).

Entre deux états, le service dort : le noyau le réveille quand smokyd remplace state.json (inotify), donc en même
temps que lui et sans retard. Chaque avis n'est dit qu'une fois (Avis) ; en « Ne pas déranger », la fenêtre du
XG Mobile ne s'ouvre pas. La batterie basse est annoncée par Plasma (PowerDevil), pas ici : jamais deux avis.
"""

import ctypes
import json
import os
import select
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path

if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))
import smoky_auto

RUN_DIR = Path(os.environ.get("SMOKY_RUN_DIR", "/run/smoky"))
POLL = float(os.environ.get("SMOKY_NOTIFY_POLL", "3"))
REPOS = float(os.environ.get("SMOKY_NOTIFY_REPOS", "30"))   # s sans la cause avant qu'un avis puisse revenir
ENCORE = float(os.environ.get("SMOKY_NOTIFY_ENCORE", "20"))  # s avant de renvoyer un avis que Plasma n'a pas pris
ECRAN = float(os.environ.get("SMOKY_NOTIFY_ECRAN", "10"))   # s avant de retenter un écran qui n'a pas pu être réglé, 5 fois au plus
SECOURS = 90.0      # s : relecture de sûreté si aucune écriture n'est vue ; smokyd écrit au moins toutes les 60 s
SCRUB = Path(os.environ.get("SMOKY_SCRUB_ETAT", "/var/lib/smoky/scrub.json"))
APP = ["-a", "SMOKY OS", "-i", "smoky-helper"]


def lire_json(nom):
    """Fichier JSON de /run/smoky, ou {} (absent, illisible, pas un objet)."""
    try:
        d = json.loads((RUN_DIR / nom).read_text())
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def read_state():
    return lire_json("state.json")


class Guetteur:
    """Dort jusqu'à ce que smokyd remplace state.json (inotify ; Python n'a pas de module pour ça : appel direct).
    Sans inotify ou sans fichier : relecture toutes les POLL secondes, comme avant."""
    DOSSIER = 0x80 | 0x8 | 0x200       # fichier posé, écrit, supprimé
    EVENEMENTS = 0x80000000 | 0x4 | 0x8 | 0x400   # une seule fois : lien retiré (remplacé), écrit, supprimé

    def __init__(self, chemin, dossiers=(), fichiers=()):
        self.chemin = os.fsencode(chemin)
        self.dossiers = [os.fsencode(d) for d in dossiers]      # réglages qui changent rarement, suivis en permanence
        self.fichiers = [os.fsencode(f) for f in fichiers]      # réécrits sur place : pas tout leur dossier (~/.config)
        self.arme = False
        try:
            self.libc = ctypes.CDLL(None, use_errno=True)
            self.fd = self.libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
        except (OSError, AttributeError):
            self.fd = -1

    def armer(self):
        """À appeler AVANT de lire le fichier : une écriture pendant la lecture n'est alors pas perdue."""
        self.arme = self.fd >= 0 and \
            self.libc.inotify_add_watch(self.fd, self.chemin, ctypes.c_uint32(self.EVENEMENTS)) >= 0
        for d in self.dossiers if self.fd >= 0 else ():         # déjà suivi : sans effet ; absent : repris au passage suivant
            self.libc.inotify_add_watch(self.fd, d, ctypes.c_uint32(self.DOSSIER))
        for f in self.fichiers if self.fd >= 0 else ():
            self.libc.inotify_add_watch(self.fd, f, ctypes.c_uint32(self.EVENEMENTS))

    def attendre(self, echeance=None):
        """echeance : secondes jusqu'à la prochaine chose à faire (début ou fin d'un cours), None si rien n'est prévu."""
        if echeance is not None:
            echeance = max(echeance, 0) + 0.02      # juste après, jamais juste avant
        if not self.arme:
            time.sleep(min(POLL, echeance or POLL))
        elif select.select([self.fd], [], [], min(SECOURS, echeance or SECOURS))[0]:
            try:
                os.read(self.fd, 4096)
            except BlockingIOError:
                pass


class Avis:
    """Ce qui a déjà été dit dans cette session, gardé dans XDG_RUNTIME_DIR (tmpfs, vidé à la déconnexion) : un
    redémarrage du service ne répète rien. Un avis lié à une situation (câble branché, mode BEAST…) ne peut revenir
    qu'après REPOS secondes sans elle : un câble qui bouge ou un réveil de veille ne le relance pas."""

    def __init__(self):
        self.fichier = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "smoky-notify.json"
        try:
            d = json.loads(self.fichier.read_text())
        except (OSError, ValueError):
            d = {}
        self.dits = d if isinstance(d, dict) else {}
        self.vus = {}       # situation en cours → dernière fois qu'elle a été vue

    def _garder(self):
        t = self.fichier.with_suffix(".tmp")
        try:
            t.write_text(json.dumps(self.dits, ensure_ascii=False))
            os.replace(t, self.fichier)
        except OSError:
            pass            # pas de dossier de session : l'avis reste mémorisé tant que le service tourne

    def nouveau(self, cle, valeur):
        """True la première fois que « cle » prend cette valeur (empreinte d'une mise à jour…)."""
        if self.dits.get(cle) == valeur:
            return False
        self.dits[cle] = valeur
        self._garder()
        return True

    def debut(self, cle, present):
        """True quand la situation commence. present=None : on ne peut pas savoir, rien ne change."""
        t = time.monotonic()        # ne compte pas la veille
        dit = self.dits.get(cle) is True
        if present or (present is None and dit) or (dit and cle not in self.vus):
            self.vus[cle] = t
        if present:
            return self.nouveau(cle, True)
        if dit and t - self.vus[cle] >= REPOS:
            self.oublier(cle)
        return False

    def oublier(self, cle):
        if self.dits.pop(cle, None) is not None:
            self._garder()


def inhibe():
    """« Ne pas déranger » de Plasma (choisi, ou automatique : plein écran, écran dupliqué, jeu ou cours).
    Sans réponse : None."""
    try:
        r = subprocess.run(["busctl", "--user", "--timeout=2", "get-property", "org.freedesktop.Notifications",
                            "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "Inhibited"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return {"b true": True, "b false": False}.get(r.stdout.strip()) if r.returncode == 0 else None


def ne_pas_deranger():
    return inhibe() is True


def send(command):
    import socket       # seulement quand on parle à smokyd : le service reste léger au repos
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(5)
            s.connect(str(RUN_DIR / "control.sock"))
            s.sendall((command + "\n").encode())
            return s.makefile().readline().strip()
    except OSError as e:
        return f"err {e}"


def notify(title, body, actions=None, urgency="normal", wait=600, essais=1):
    """Affiche une notification ; renvoie la clé du bouton choisi (ou ""). `essais` : pour un avis dit une seule fois,
    envoyé d'un fil à part ; Plasma peut ne pas être prêt à l'ouverture de la session."""
    cmd = ["notify-send", *APP, "-u", urgency]
    for key, label in (actions or []):
        cmd.append(f"--action={key}={label}")
    cmd += [title, body]
    for essai in range(essais):
        if essai:
            time.sleep(ENCORE)
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=wait if actions else 10)
        except (OSError, subprocess.SubprocessError):
            return ""
        if r.returncode == 0:
            return r.stdout.strip()
    return ""


def read_update():
    return lire_json("update.json")


def tranche(depuis, jours, maintenant=None):
    """Nombre de périodes de « jours » écoulées depuis cette date : un avis redevient nouveau à chaque période. Le PC se met
    en veille plus qu'il ne redémarre : une session dure des semaines, et une mise à jour prête y serait oubliée."""
    try:
        age = (maintenant or datetime.now().astimezone()) - datetime.fromisoformat(depuis)
        return max(0, age.days // jours)
    except (TypeError, ValueError):
        return 0


def propose_reboot_update():
    if notify(
        "Mise à jour de SMOKY OS prête",
        "Elle s'installera au prochain redémarrage. L'ancienne version reste disponible dans le menu de démarrage.",
        actions=[("reboot", "Redémarrer maintenant"), ("plus-tard", "Plus tard")], essais=6,
    ) == "reboot":
        subprocess.Popen(["systemctl", "reboot"])


def read_sante():
    return lire_json("sante.json")


def tell_rollback():
    if notify(
        "Retour à la version précédente",
        "La dernière mise à jour de SMOKY OS n'a pas démarré. Tes fichiers ne sont pas touchés : "
        "ouvre SMOKY Helper pour la garder de côté ou la réessayer.",
        actions=[("helper", "Ouvrir SMOKY Helper")], essais=6,
    ) == "helper":
        subprocess.Popen(["smoky-helper"])


XG_FENETRE = os.environ.get("SMOKY_XG_FENETRE", "/usr/libexec/smoky-helper/smoky_xg.py")


def fenetre_beast():
    """Ouvre la fenêtre SMOKY « XG Mobile détecté ». True si elle s'est affichée (elle gère tout elle-même)."""
    if XG_FENETRE in ("", "non") or not Path(XG_FENETRE).is_file():
        return False
    try:
        r = subprocess.run(["/usr/bin/python3", XG_FENETRE], capture_output=True, text=True, timeout=3600)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def propose_beast():
    if ne_pas_deranger():       # ni fenêtre, ni avis critique (Plasma le montrerait quand même) : l'historique suffit
        notify("XG Mobile RTX 3080 détecté", "Pour passer en BEAST, ouvre SMOKY Helper.")
        return
    if fenetre_beast():
        return
    choice = notify(
        "XG Mobile RTX 3080 détecté",
        "Passer en BEAST ? La RTX 3080 sera activée au prochain redémarrage.",
        actions=[("beast", "Passer en BEAST"), ("plus-tard", "Plus tard")],
        urgency="critical", essais=6,
    )
    if choice != "beast":
        return
    reply = send("gpu xg")
    if not reply.startswith("ok"):
        notify("BEAST impossible", reply.removeprefix("err ").strip())
        return
    if notify(
        "Prêt pour BEAST",
        "Enregistre ton travail, puis redémarre : la RTX 3080 s'active avant l'écran de connexion.",
        actions=[("reboot", "Redémarrer maintenant"), ("plus-tard", "Plus tard")],
    ) == "reboot":
        subprocess.Popen(["systemctl", "reboot"])


WALLS = Path(os.environ.get("SMOKY_WALLPAPERS", "/usr/share/wallpapers"))
APPLETSRC = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "plasma-org.kde.plasma.desktop-appletsrc"


def current_walls():
    """Images de fond de chaque bureau (lignes Image= du groupe [Wallpaper][org.kde.image])."""
    try:
        lines = APPLETSRC.read_text().splitlines()
    except OSError:
        return []
    out, in_wall = [], False
    for ln in lines:
        if ln.startswith("["):
            in_wall = ln.endswith("[Wallpaper][org.kde.image][General]")
        elif in_wall and ln.startswith("Image="):
            out.append(ln[6:].strip())
    return out


# Fond SMOKY (hors BEAST, BEAST) : le chrome liquide sombre, seul fond SMOKY depuis la v0.86.
LIQUIDE = ("SmokyLiquide", "SmokyLiquideBeast")
# Anciens fonds SMOKY retirés de l'image en v0.86 (fumée, braise, chrome) : un compte resté dessus
# afficherait un fond vide, il passe donc au chrome liquide.
ANCIENS = ("Smoky", "SmokyBraise", "SmokyChrome", "SmokyFumee")


def fond_voulu(noms, mode):
    """Fond SMOKY à mettre pour ce mode, ou None si un des fonds n'est pas un fond SMOKY (choix personnel, jamais touché)."""
    if not noms or any(n not in LIQUIDE + ANCIENS for n in noms):
        return None
    return LIQUIDE[1] if mode == "BEAST" else LIQUIDE[0]


def sync_wallpaper(mode):
    """Fond du bureau assorti au mode (chrome liquide, version BEAST en BEAST), sans jamais écraser un fond personnel."""
    walls = current_walls()

    def name(v):
        v = v.removeprefix("file://").rstrip("/")
        p = Path(v)
        for q in (p, *p.parents):
            if q.parent == WALLS:
                return q.name
        return None

    names = [name(w) for w in walls]
    want = fond_voulu(names, mode)
    if want is None:
        return False
    if all(n == want for n in names):
        return False
    try:
        r = subprocess.run(["plasma-apply-wallpaperimage", str(WALLS / want)], timeout=20,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


KSCREENLOCKERRC = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "kscreenlockerrc"
KWRITE = os.environ.get("SMOKY_KWRITECONFIG", "kwriteconfig6")


def lock_wall():
    """Fond actuel de l'écran de verrouillage pour ce compte (None = celui du système, /etc/xdg)."""
    try:
        sect = False
        for ln in KSCREENLOCKERRC.read_text().splitlines():
            if ln.startswith("["):
                sect = ln.strip() == "[Greeter][Wallpaper][org.kde.image][General]"
            elif sect and ln.startswith("Image="):
                return ln[6:].strip()
    except OSError:
        pass
    return None


def sync_lockscreen(mode):
    """Écran de verrouillage assorti au bureau (même paire de fonds que sync_wallpaper).
    Ne touche pas un fond de verrouillage choisi par l'utilisateur. Renvoie le fond appliqué ou None."""
    cur = lock_wall()
    nom = Path(cur.removeprefix("file://").rstrip("/")).name if cur else LIQUIDE[0]
    want = fond_voulu([nom], mode)
    if want is None or nom == want:
        return None
    try:
        subprocess.run([KWRITE, "--file", "kscreenlockerrc", "--group", "Greeter", "--group", "Wallpaper",
                        "--group", "org.kde.image", "--group", "General", "--key", "Image",
                        f"file://{WALLS / want}/"], timeout=10, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return want


KSCREEN = os.environ.get("SMOKY_KSCREEN_CMD", "kscreen-doctor")


PLASMARC = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "plasmarc"
APPLY_THEME = os.environ.get("SMOKY_APPLY_THEME", "plasma-apply-desktoptheme")


def current_theme():
    """Thème Plasma actif ([Theme] name= de ~/.config/plasmarc ; « smoky » par défaut, cf. /etc/xdg/plasmarc)."""
    try:
        in_theme = False
        for ln in PLASMARC.read_text().splitlines():
            if ln.startswith("["):
                in_theme = ln.strip() == "[Theme]"
            elif in_theme and ln.startswith("name="):
                return ln[5:].strip()
    except OSError:
        pass
    return "smoky"


def sync_theme(mode):
    """Barre et dock en braise en BEAST (thème « smoky-braise »), chrome sinon.
    Seulement si un des deux thèmes SMOKY est actif : un thème choisi par toi n'est jamais touché.
    Renvoie le thème appliqué, ou None si rien n'a changé."""
    want = "smoky-braise" if mode == "BEAST" else "smoky"
    cur = current_theme()
    if cur not in ("smoky", "smoky-braise") or cur == want:
        return None
    try:
        subprocess.run([*APPLY_THEME.split(), want], capture_output=True, timeout=30, env=_session_env())
    except (OSError, subprocess.SubprocessError):
        return None
    return want


def hz_fichier():
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "smoky/hz-auto"


def hz_provisoire(on_ac):
    """Taux choisi depuis la tuile Écran (écrit par « centre hz », dossier du service, effacé avec la session) :
    (toujours valable ?, taux de Helper à rendre ou None). Fini dès que le chargeur change ou que Helper choisit."""
    f = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "smoky-notify/hz"
    try:
        d = json.loads(f.read_text())
    except FileNotFoundError:
        return False, None
    except (OSError, ValueError):
        d = None
    d = d if isinstance(d, dict) else {}
    try:
        date = hz_fichier().stat().st_mtime_ns
    except OSError:
        date = 0
    meme_reglage = d.get("reglage") == date
    if meme_reglage and d.get("secteur") == on_ac:
        return True, None
    try:
        f.unlink()
    except OSError:
        pass
    avant = d.get("avant")
    return False, avant if meme_reglage and isinstance(avant, int) else None


def hz_auto_on():
    """Fréquence automatique, sauf si tu as choisi 60 ou 120 Hz toi-même dans Helper (« non »)."""
    reglage = hz_fichier()
    try:
        return reglage.read_text().strip().lower() != "non"
    except OSError:
        return True


def _session_env():
    """kscreen-doctor parle à KWin : il lui faut l'affichage Wayland, même si le service a démarré sans."""
    env = dict(os.environ)
    run = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    env["XDG_RUNTIME_DIR"] = run
    if not env.get("WAYLAND_DISPLAY"):
        socks = sorted(Path(run).glob("wayland-[0-9]"))
        if socks:
            env["WAYLAND_DISPLAY"] = socks[0].name
    return env


def sorties():
    """Écrans vus par KWin (kscreen-doctor -j), ou None."""
    try:
        out = subprocess.run([KSCREEN, "-j"], capture_output=True, text=True, timeout=10, env=_session_env())
        return [o for o in json.loads(out.stdout).get("outputs", []) if isinstance(o, dict)]
    except (OSError, ValueError, AttributeError, TypeError, subprocess.SubprocessError) as e:
        print(f"SMOKY notify : écran illisible ({e})", flush=True)
        return None


def set_refresh(hz):
    """Met l'écran interne au mode de même taille le plus proche de hz. Renvoie le Hz obtenu ou None."""
    env = _session_env()
    outs = sorties()
    if outs is None:
        return None
    internes = [o for o in outs if o.get("connected") and o.get("enabled")
                and str(o.get("name", "")).startswith(("eDP", "LVDS", "DSI"))]
    if not internes:
        print("SMOKY notify : écran interne introuvable", flush=True)
        return None
    o = internes[0]
    modes = o.get("modes", [])
    cur = next((m for m in modes if str(m.get("id")) == str(o.get("currentModeId"))), None)
    if not cur:
        return None
    cible = min((m for m in modes if m.get("size") == cur.get("size")), key=lambda m: abs(m.get("refreshRate", 0) - hz))
    if str(cible.get("id")) == str(cur.get("id")):
        return round(cible.get("refreshRate", hz))                  # déjà bon
    try:
        r = subprocess.run([KSCREEN, f"output.{o['name']}.mode.{cible['id']}"], capture_output=True, text=True, timeout=10, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"SMOKY notify : écran sans réponse ({type(e).__name__})", flush=True)
        return None
    if r.returncode != 0:
        print(f"SMOKY notify : kscreen-doctor a refusé ({(r.stderr or r.stdout).strip()[:200]})", flush=True)
        return None
    return round(cible.get("refreshRate", hz))


def sync_refresh(mode, on_ac):
    """Écran à 60 Hz sur batterie (SILENT), 120 Hz sur secteur ou en BEAST : moins de travail pour
    l'écran et le GPU intégré. Désactivé si tu choisis 60 ou 120 Hz toi-même dans Helper ; un choix fait depuis la
    tuile du centre de contrôle est gardé tant que le chargeur ne change pas (None). False : l'écran n'a pas répondu."""
    garde, rendre = hz_provisoire(on_ac)
    if garde:
        return None
    if not hz_auto_on():
        return set_refresh(rendre) if rendre else None
    hz = 60 if (mode == "SILENT" and not on_ac) else 120
    got = set_refresh(hz)
    print(f"SMOKY notify : écran {got or '?'} Hz (mode {mode}, {'secteur' if on_ac else 'batterie'})", flush=True)
    return got or False


QDBUS_NOMS = ("qdbus6", "qdbus-qt6", "qdbus")   # Fedora 44 n'a que « qdbus-qt6 » (mesuré sur le Z13, v0.90)


def qdbus():
    """Commande qdbus de Qt 6, sous l'un de ses noms selon la distribution ; None si aucune."""
    force = os.environ.get("SMOKY_QDBUS_CMD")
    if force:
        return force
    return next((c for n in QDBUS_NOMS for c in (os.path.join(d, n) for d in os.get_exec_path())
                 if os.path.isfile(c) and os.access(c, os.X_OK)), None)


EFFETS_LOURDS = ("blur", "contrast")   # flou et contraste derrière les panneaux : le plus coûteux pour le GPU intégré


def effets_auto_on():
    f = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky/effets-auto"
    try:
        return f.read_text().strip() != "non"
    except OSError:
        return True


def sync_effets(mode, on_ac):
    """SILENT sur batterie : flou et contraste coupés (KWin redessine moins, le GPU intégré se repose) ;
    ils reviennent sur secteur et en BEAST. Désactivable : « non » dans ~/.config/smoky/effets-auto.
    Renvoie "allégés", "complets" ou None (désactivé, ou KWin injoignable)."""
    if not effets_auto_on():
        return None
    leger = mode == "SILENT" and not on_ac
    methode = "org.kde.kwin.Effects.unloadEffect" if leger else "org.kde.kwin.Effects.loadEffect"
    env = _session_env()
    q = qdbus()
    if q is None:
        print("SMOKY notify : effets inchangés (qdbus introuvable : ni qdbus6, ni qdbus-qt6, ni qdbus)", flush=True)
        return None
    ok = True
    for e in EFFETS_LOURDS:
        try:
            r = subprocess.run([q, "org.kde.KWin", "/Effects", methode, e], capture_output=True, text=True,
                               timeout=10, env=env)
            ok = ok and r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
    etat = "allégés" if leger else "complets"
    print(f"SMOKY notify : effets {etat if ok else 'inchangés (KWin injoignable)'} (mode {mode}, "
          f"{'secteur' if on_ac else 'batterie'})", flush=True)
    return etat if ok else None


BALOO = os.environ.get("SMOKY_BALOOCTL", "balooctl6")


def etat_indexation():
    """État de Baloo en minuscules (« … suspended … »), ou None s'il est désactivé ou absent."""
    try:
        etat = subprocess.run([BALOO, "status"], capture_output=True, text=True, timeout=10,
                              env=dict(_session_env(), LC_ALL="C.UTF-8", LANGUAGE="en"))
    except (OSError, subprocess.SubprocessError):
        return None
    sortie = (etat.stdout + etat.stderr).lower()
    if etat.returncode != 0 or "disabled" in sortie or "désactivé" in sortie or "not running" in sortie:
        return None
    return sortie


def indexation_en_jeu(avis, rebranche):
    """Jeu sur secteur : indexation en pause. Une pause demandée par Smoky avant le jeu n'est pas à nous, donc pas
    levée à la fin ; celle de la batterie (rebranche : le chargeur revient pendant le jeu) l'aurait été."""
    etat = etat_indexation()
    if etat is None:
        return
    if rebranche or ("suspend" not in etat and sync_indexation(False)):
        avis.nouveau("indexation", True)


def sync_indexation(on_ac):
    """Indexation des fichiers de KDE (Baloo) en pause sur batterie, reprise sur secteur.
    Rien si Baloo est désactivé ou absent. Renvoie "pause", "reprise" ou None."""
    if etat_indexation() is None:
        return None
    action = "resume" if on_ac else "suspend"
    try:
        subprocess.run([BALOO, action], capture_output=True, timeout=10, env=_session_env())
    except (OSError, subprocess.SubprocessError):
        return None
    return "reprise" if on_ac else "pause"


def avis_beast_relache(hint, last_hint, st):
    """v1.12 : smokyd a arrêté un BEAST choisi parce que le chargeur a été débranché (ou démarrage sur batterie) :
    le dire une fois, avec le moyen de le reprendre. Renvoie (titre, texte) ou None."""
    if hint != "beast_released" or last_hint == "beast_released":
        return None
    return ("Mode automatique sur batterie",
            st.get("hint_message") or "BEAST arrêté pour l'autonomie : mode SILENT.")


def avis_beast(st):
    """Texte de l'arrivée en BEAST : la RTX 3080 n'est citée que si le XG Mobile est vraiment actif."""
    if st.get("egpu_enabled"):
        return "Mode BEAST", "XG Mobile RTX 3080 actif · profil performances"
    return "Mode BEAST", "Profil performances, sans le XG Mobile"


SYS = os.environ.get("SMOKY_SYSFS_ROOT", "")


def ventilateur_cpu():
    """Vitesse du ventilateur du processeur (tr/min), ou None si le Z13 ne la donne pas. L'autre, « gpu_fan », reste
    à 0 quand la RTX 3050 Ti est coupée, même à 96 °C (mesuré le 19 déc.) : il ne dit rien ici."""
    for d in Path(f"{SYS}/sys/class/hwmon").glob("hwmon*"):
        try:
            if (d / "name").read_text().strip() == "asus" and (d / "fan1_label").read_text().strip() == "cpu_fan":
                return int((d / "fan1_input").read_text())
        except (OSError, ValueError):
            continue
    return None


class Chaleur:
    """Ventilateur du processeur à l'arrêt, processeur très chaud, pendant une minute. Mesures du Z13 (v0.87 à v0.90) :
      - 94 à 96 °C pendant ≈ 1 min est la pointe normale d'Intel, ventilateur lancé : la température seule n'alerte jamais ;
      - toutes les courbes SMOKY demandent au moins 45 % dès 80 °C, et le ventilateur atteint son maximum en 12 à 31 s :
        encore à 0 tr/min après 60 s à 85 °C, il ne répond pas (courbe perdue après une veille, panne, blocage) ;
      - « Usine » : 0 tr/min à 90 °C est la courbe d'ASUS, choisie par Smoky, donc pas d'alerte.
    Aucun réveil en plus : smokyd écrit son état toutes les 3 s dès qu'il fait chaud. Le ventilateur n'est lu qu'au-dessus
    du seuil et, une fois vu en marche, pas avant 30 s."""
    CHAUD, TIEDE, FROID = 85, 80, 60    # °C : début du compte, fin du compte, fin de l'épisode
    DUREE, REVOIR, TROU = 60.0, 30.0, 15.0

    def __init__(self, avis):
        self.avis = avis
        self.depuis = None
        self.vu = 0.0           # dernier relevé (horloge monotone)
        self.date = None        # et sa date chez smokyd : le même état relu ne compte pas
        self.revoir = 0.0

    def passer(self, st):
        """True quand il faut prévenir : une fois par épisode (jusqu'à ce que le ventilateur tourne, ou sous 60 °C)."""
        t, temp, h = time.monotonic(), st.get("cpu_temp_c"), st.get("helper")
        if not isinstance(temp, (int, float)) or st.get("time") == self.date:
            return False
        if t - self.vu > self.TROU:
            self.depuis = None          # veille, ou smokyd arrêté : on ne sait rien de l'intervalle
        self.vu, self.date = t, st.get("time")
        if temp < self.FROID:
            self.avis.oublier("ventilateur")
        regle = isinstance(h, dict) and h.get("fan_curves") is True and h.get("fans") != "usine"
        if not regle or temp < (self.CHAUD if self.depuis is None else self.TIEDE):
            self.depuis = None
            return False
        if t < self.revoir:
            return False
        tours = ventilateur_cpu()
        if tours != 0:
            self.depuis = None
            self.revoir = t + self.REVOIR
            if tours:
                self.avis.oublier("ventilateur")
            return False
        if self.depuis is None:
            self.depuis = t
        return t - self.depuis >= self.DUREE and self.avis.nouveau("ventilateur", True)


def alerte_ventilateur(temp):
    if notify(
        "Le ventilateur ne tourne pas",
        f"Le processeur est à {temp:.0f} °C et son ventilateur est arrêté depuis une minute. Enregistre ton travail, puis "
        "choisis « Perf » dans SMOKY Helper, carte Ventilateurs. S'il ne démarre pas, éteins le PC.",
        actions=[("helper", "Ouvrir les ventilateurs")], urgency="critical", essais=6,
    ) == "helper":
        subprocess.Popen(["smoky-helper", "--ouvrir", "ventilateurs"])


class RappelSauvegarde:
    """Sauvegarde trop vieille : un avis discret, au plus un par semaine (retenu sur le disque, donc aussi après un
    redémarrage), jamais en silence, en jeu ou en cours. Rien si aucune sauvegarde n'a jamais été faite : la carte de
    SMOKY Helper le dit déjà. Regardé une fois par heure, seulement quand le service est déjà réveillé."""
    VIEILLE, ENCORE = 14, 7                 # jours

    def __init__(self):
        etat = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "smoky"
        conf = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky"
        self.applis, self.documents = etat / "sauvegarde.json", etat / "sauvegarde-documents.json"
        self.choix, self.dit = conf / "sauvegarde-documents.json", etat / "sauvegarde-rappel.json"
        self.apres = time.monotonic() + 300     # pas dans la bousculade de l'ouverture de session

    @staticmethod
    def _lire(p):
        try:
            d = json.loads(p.read_text())
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    @classmethod
    def _jours(cls, p, cle="reussie"):
        """Jours depuis la date de ce fichier, ou None."""
        d = cls._lire(p).get(cle)
        try:
            return (datetime.now().astimezone().date() - datetime.fromisoformat(d["quand"]).astimezone().date()).days
        except (KeyError, TypeError, ValueError):
            return None

    def age(self):
        """(jours, « tes documents » ou « tes applis ») de la plus vieille des copies voulues, ou None."""
        ages = [(self._jours(self.applis), "tes applis")]
        if self._lire(self.choix).get("dossiers"):
            ages.append((self._jours(self.documents), "tes documents"))
        return max((a for a in ages if a[0] is not None), default=None)

    def passer(self, occupe):
        """L'âge à annoncer maintenant, ou None. `occupe` n'est demandé (à Plasma) que s'il y a quelque chose à dire."""
        if time.monotonic() < self.apres:
            return None
        self.apres = time.monotonic() + 3600
        age, dernier = self.age(), self._jours(self.dit, "rappel")
        if age is None or age[0] <= self.VIEILLE or (dernier is not None and 0 <= dernier < self.ENCORE) or occupe():
            return None
        try:                                    # noté d'abord : sans place pour l'écrire, il reviendrait chaque heure
            self.dit.parent.mkdir(parents=True, exist_ok=True)
            t = self.dit.with_suffix(".tmp")
            t.write_text(json.dumps({"rappel": {"quand": datetime.now().astimezone().isoformat(timespec="seconds")}}))
            os.replace(t, self.dit)
        except OSError:
            return None
        return age


def rappeler_sauvegarde(age):
    if notify(f"Dernière sauvegarde : il y a {age[0]} jours",
              f"Une copie de {age[1]} date un peu. Branche ta clé si tu en utilises une, puis « Sauvegarder maintenant » "
              "dans SMOKY Helper.", [("ouvrir", "Ouvrir Helper")], urgency="low") == "ouvrir":
        subprocess.Popen(["smoky-helper", "--ouvrir", "sauvegarde"])


def erreurs_disque():
    """Contrôle mensuel du disque (/usr/libexec/smoky/scrub) : (abîmés, réparés) s'il a trouvé des erreurs pas encore dites,
    sinon None. Retenu sur le disque : une fois par contrôle, pas à chaque ouverture de session."""
    fini = RappelSauvegarde._lire(SCRUB).get("fini")
    if not isinstance(fini, dict) or not fini.get("erreurs") and not fini.get("perdus"):
        return None
    dit = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "smoky/disque-dit"
    try:
        if dit.exists() and dit.read_text() == str(fini.get("quand")):
            return None
        dit.parent.mkdir(parents=True, exist_ok=True)
        dit.write_text(str(fini.get("quand")))
    except OSError:
        return None
    return fini.get("perdus") or 0, fini.get("erreurs") or 0


def alerte_disque(perdus, erreurs):
    if not perdus:
        notify("Contrôle du disque : erreurs réparées", f"{erreurs} trouvées et réparées, rien n'est perdu. Si ce message "
               "revient, pense à sauvegarder tes fichiers.", urgency="low")
    elif notify("Contrôle du disque : des données abîmées",
                f"{perdus} endroit{'s' if perdus > 1 else ''} du disque ne se relit pas correctement. Le PC peut continuer à "
                "servir, mais un fichier peut être abîmé et SMOKY OS ne peut pas le réparer. Sauvegarde tes fichiers sur une "
                "clé, puis crée un rapport dans SMOKY Helper.".replace(
                    "ne se relit pas", "ne se relisent pas" if perdus > 1 else "ne se relit pas"),
                [("ouvrir", "Ouvrir Helper")]) == "ouvrir":
        subprocess.Popen(["smoky-helper", "--ouvrir", "sauvegarde"])


def main():
    last_hint = None
    last_mode = None
    last_power = None   # (mode, secteur ?) : la fréquence suit le branchement, pas seulement le mode
    avis = Avis()
    last_jeu = False
    hz = None           # dernier taux posé par l'automatique (None : choix de Smoky ; False : échec)
    encore = (0, 0.0)   # essais restants pour l'écran, et pas avant (horloge monotone)
    auto = smoky_auto.Auto(inhibe, sorties)
    interne = True      # écran du PC allumé
    chaleur = Chaleur(avis)
    rappel = RappelSauvegarde()
    guetteur = Guetteur(RUN_DIR / "state.json", auto.dossiers(), auto.fichiers())
    asking = threading.Event()
    while True:
        guetteur.armer()
        up = read_update()
        staged = (up.get("staged") or {}).get("digest")
        if up.get("state") == "ready" and staged and avis.nouveau("maj", f"{staged} {tranche(up.get('since'), 3)}"):
            threading.Thread(target=propose_reboot_update, daemon=True).start()

        sa = read_sante()
        if sa.get("state") == "retour" and avis.nouveau("retour", f"{sa.get('rate') or '?'} {date.today()}"):
            # chaque jour tant que Smoky n'a pas choisi : d'ici là, aucune mise à jour n'est préparée
            threading.Thread(target=tell_rollback, daemon=True).start()

        st = read_state()
        hint, mode = st.get("hint"), st.get("mode")

        if st and avis.debut("xg", hint == "xg_detected") and not asking.is_set():
            asking.set()

            def ask():
                try:
                    propose_beast()
                finally:
                    asking.clear()

            threading.Thread(target=ask, daemon=True).start()

        if mode == "BEAST":
            avis.oublier("relache")     # choisi de nouveau : le prochain arrêt sera annoncé
        # smokyd ne publie qu'un avis à la fois : « XG Mobile détecté » cache « BEAST relâché » sans y mettre fin
        texte = avis_beast_relache(hint, last_hint, st)
        if st and avis.debut("relache", None if hint == "xg_detected" else hint == "beast_released") and texte:
            notify(*texte)

        # au démarrage de la session, un BEAST choisi à la main est déjà connu : seul le XG Mobile est annoncé
        if st and avis.debut("beast", mode == "BEAST") and (last_mode is not None or st.get("egpu_enabled")):
            notify(*avis_beast(st))

        if chaleur.passer(st):
            threading.Thread(target=alerte_ventilateur, args=(st["cpu_temp_c"],), daemon=True).start()

        age = rappel.passer(lambda: auto.jeu or ne_pas_deranger())
        if age:
            threading.Thread(target=rappeler_sauvegarde, args=(age,), daemon=True).start()

        if (d := erreurs_disque()):
            threading.Thread(target=alerte_disque, args=d, daemon=True).start()

        if mode and mode != last_mode:
            sync_wallpaper(mode)
            sync_theme(mode)
            sync_lockscreen(mode)
        attente = auto.passer(st)
        power = (mode, bool(st.get("on_ac")))
        if mode:
            debut_jeu, fin_jeu = auto.jeu and not last_jeu, last_jeu and not auto.jeu
            avant = last_power[1] if last_power else None
            # en jeu : 120 Hz est déjà le taux sur secteur ; seulement un nouvel essai s'il n'avait pas pu être posé
            # projecteur débranché : l'écran du PC, éteint jusque-là, n'avait pas pu suivre le chargeur
            rallume, interne = auto.ecrans.interne and not interne, auto.ecrans.interne
            if power != last_power or (debut_jeu and power[1] and not hz) or (rallume and hz is False):
                hz, encore = sync_refresh(*power), (5, time.monotonic() + ECRAN)
                if power != last_power:
                    sync_effets(*power)
            elif hz is False and encore[0] and time.monotonic() >= encore[1]:
                # chargeur retiré pendant la veille : au réveil, KWin n'est pas toujours prêt. Sans nouvel essai, l'écran
                # resterait à 120 Hz sur batterie. Seulement quand smokyd écrit : aucun réveil en plus.
                hz, encore = sync_refresh(*power), (encore[0] - 1, time.monotonic() + ECRAN)
                if hz:
                    sync_effets(*power)
            if auto.jeu and power[1]:
                if debut_jeu or power[1] != avant:
                    indexation_en_jeu(avis, avant is False)
            elif power[1] != avant or (fin_jeu and avis.dits.get("indexation")):
                sync_indexation(power[1])
                avis.oublier("indexation")
            last_power, last_jeu = power, auto.jeu

        if st:
            last_hint, last_mode = hint, mode
        if os.environ.get("SMOKY_NOTIFY_ONCE"):
            # pour les tests : attendre la fin d'une éventuelle question puis sortir
            for _ in range(50):
                if not asking.is_set():
                    break
                time.sleep(0.1)
            return
        guetteur.attendre(attente)


if __name__ == "__main__":
    main()
