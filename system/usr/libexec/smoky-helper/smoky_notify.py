#!/usr/bin/python3
"""Notifications SMOKY OS (service utilisateur smoky-notify).

- XG Mobile branché mais pas activé → fenêtre SMOKY « Passer en BEAST » (smoky_xg.py ; à défaut,
  notification avec boutons).
  Si tu acceptes : le mode XG Mobile est enregistré, puis on propose de redémarrer.
- Arrivée en mode BEAST → courte notification de confirmation.
- Mise à jour de SMOKY OS téléchargée (/run/smoky/update.json) → « Redémarrer pour installer ».
- Écran à 60 Hz sur batterie (SILENT), 120 Hz sinon, au branchement et au débranchement
  (« Auto » dans Helper → Écran ; choisir 60 ou 120 Hz là-bas le désactive).
- Indexation des fichiers (Baloo) en pause sur batterie, reprise sur secteur.
- Barre et dock qui suivent le mode : liseré chrome, ou braise en BEAST (thème Plasma « smoky-braise »).
- Fond d'écran qui suit le mode : chrome « Smoky » en SILENT, « Smoky Braise » en BEAST,
  seulement si tu as gardé un des deux fonds SMOKY (un fond choisi par toi n'est jamais touché).

Lit /run/smoky/state.json (publié par smokyd) ; parle à smokyd par son socket.
Les notifications passent par notify-send (boutons : option --action).
"""

import json
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

RUN_DIR = Path(os.environ.get("SMOKY_RUN_DIR", "/run/smoky"))
POLL = float(os.environ.get("SMOKY_NOTIFY_POLL", "3"))
APP = ["-a", "SMOKY OS", "-i", "smoky-helper"]


def read_state():
    try:
        return json.loads((RUN_DIR / "state.json").read_text())
    except (OSError, ValueError):
        return {}


def send(command):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(5)
            s.connect(str(RUN_DIR / "control.sock"))
            s.sendall((command + "\n").encode())
            return s.makefile().readline().strip()
    except OSError as e:
        return f"err {e}"


def notify(title, body, actions=None, urgency="normal", wait=600):
    """Affiche une notification ; renvoie la clé du bouton choisi (ou "")."""
    cmd = ["notify-send", *APP, "-u", urgency]
    for key, label in (actions or []):
        cmd.append(f"--action={key}={label}")
    cmd += [title, body]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=wait if actions else 10)
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def read_update():
    try:
        return json.loads((RUN_DIR / "update.json").read_text())
    except (OSError, ValueError):
        return {}


def propose_reboot_update():
    if notify(
        "Mise à jour de SMOKY OS prête",
        "Elle s'installera au prochain redémarrage. L'ancienne version reste disponible dans le menu de démarrage.",
        actions=[("reboot", "Redémarrer maintenant"), ("plus-tard", "Plus tard")],
    ) == "reboot":
        subprocess.Popen(["systemctl", "reboot"])


def read_sante():
    try:
        return json.loads((RUN_DIR / "sante.json").read_text())
    except (OSError, ValueError):
        return {}


def tell_rollback():
    if notify(
        "Retour à la version précédente",
        "La dernière mise à jour de SMOKY OS n'a pas démarré. Tes fichiers ne sont pas touchés : "
        "ouvre SMOKY Helper pour la garder de côté ou la réessayer.",
        actions=[("helper", "Ouvrir SMOKY Helper")],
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
    if fenetre_beast():
        return
    choice = notify(
        "XG Mobile RTX 3080 détecté",
        "Passer en BEAST ? La RTX 3080 sera activée au prochain redémarrage.",
        actions=[("beast", "Passer en BEAST"), ("plus-tard", "Plus tard")],
        urgency="critical",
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


def hz_auto_on():
    """Fréquence automatique, sauf si tu as choisi 60 ou 120 Hz toi-même dans Helper (« non »)."""
    reglage = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "smoky/hz-auto"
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


def set_refresh(hz):
    """Met l'écran interne au mode de même taille le plus proche de hz. Renvoie le Hz obtenu ou None."""
    env = _session_env()
    try:
        out = subprocess.run([KSCREEN, "-j"], capture_output=True, text=True, timeout=10, env=env)
        outs = json.loads(out.stdout).get("outputs", [])
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"SMOKY notify : écran illisible ({e})", flush=True)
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
    r = subprocess.run([KSCREEN, f"output.{o['name']}.mode.{cible['id']}"], capture_output=True, text=True, timeout=10, env=env)
    if r.returncode != 0:
        print(f"SMOKY notify : kscreen-doctor a refusé ({(r.stderr or r.stdout).strip()[:200]})", flush=True)
        return None
    return round(cible.get("refreshRate", hz))


def sync_refresh(mode, on_ac):
    """Écran à 60 Hz sur batterie (SILENT), 120 Hz sur secteur ou en BEAST : moins de travail pour
    l'écran et le GPU intégré. Désactivé si tu choisis 60 ou 120 Hz toi-même dans Helper."""
    if not hz_auto_on():
        return None
    hz = 60 if (mode == "SILENT" and not on_ac) else 120
    got = set_refresh(hz)
    print(f"SMOKY notify : écran {got or '?'} Hz (mode {mode}, {'secteur' if on_ac else 'batterie'})", flush=True)
    return got


QDBUS_NOMS = ("qdbus6", "qdbus-qt6", "qdbus")   # Fedora 44 n'a que « qdbus-qt6 » (mesuré sur le Z13, v0.90)


def qdbus():
    """Commande qdbus de Qt 6, sous l'un de ses noms selon la distribution ; None si aucune."""
    force = os.environ.get("SMOKY_QDBUS_CMD")
    if force:
        return force
    return next((c for c in (shutil.which(n) for n in QDBUS_NOMS) if c), None)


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


def sync_indexation(on_ac):
    """Indexation des fichiers de KDE (Baloo) en pause sur batterie, reprise sur secteur.
    Rien si Baloo est désactivé ou absent. Renvoie "pause", "reprise" ou None."""
    try:
        etat = subprocess.run([BALOO, "status"], capture_output=True, text=True, timeout=10, env=_session_env())
    except (OSError, subprocess.SubprocessError):
        return None
    sortie = (etat.stdout + etat.stderr).lower()
    if etat.returncode != 0 or "disabled" in sortie or "désactivé" in sortie or "not running" in sortie:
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


def main():
    last_hint = None
    last_mode = None
    last_power = None   # (mode, secteur ?) : la fréquence suit le branchement, pas seulement le mode
    told_update = None  # empreinte de la mise à jour déjà annoncée dans cette session
    told_rollback = None
    asking = threading.Event()
    while True:
        up = read_update()
        staged = (up.get("staged") or {}).get("digest")
        if up.get("state") == "ready" and staged and staged != told_update:
            told_update = staged
            threading.Thread(target=propose_reboot_update, daemon=True).start()

        sa = read_sante()
        if sa.get("state") == "retour" and sa.get("rate") != told_rollback:
            told_rollback = sa.get("rate")
            threading.Thread(target=tell_rollback, daemon=True).start()

        st = read_state()
        hint, mode = st.get("hint"), st.get("mode")

        if hint == "xg_detected" and last_hint != "xg_detected" and not asking.is_set():
            asking.set()

            def ask():
                try:
                    propose_beast()
                finally:
                    asking.clear()

            threading.Thread(target=ask, daemon=True).start()

        avis = avis_beast_relache(hint, last_hint, st)
        if avis:
            notify(*avis)

        if mode == "BEAST" and last_mode not in (None, "BEAST") or (last_mode is None and mode == "BEAST" and st.get("egpu_enabled")):
            notify("Mode BEAST", "XG Mobile RTX 3080 actif · profil performances")

        if mode and mode != last_mode:
            sync_wallpaper(mode)
            sync_theme(mode)
            sync_lockscreen(mode)
        power = (mode, bool(st.get("on_ac")))
        if mode and power != last_power:
            sync_refresh(*power)
            sync_effets(*power)
            if power[1] != (last_power[1] if last_power else None):
                sync_indexation(power[1])
            last_power = power

        if st:
            last_hint, last_mode = hint, mode
        if os.environ.get("SMOKY_NOTIFY_ONCE"):
            # pour les tests : attendre la fin d'une éventuelle question puis sortir
            for _ in range(50):
                if not asking.is_set():
                    break
                time.sleep(0.1)
            return
        time.sleep(POLL)


if __name__ == "__main__":
    main()
