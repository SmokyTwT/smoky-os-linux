"""SMOKY Helper (en Rust, helper/) vu des tests Python, et l'ancienne fenêtre (v1.27, PySide6) à côté pour comparer.

- `HELPER` : le programme éprouvé (SMOKY_HELPER, sinon celui qui vient d'être construit, sinon /usr/bin/smoky-helper) ;
- `Banc` : un faux PC (dossier personnel, faux smokyd, faux programmes) qui note tout ce qu'il reçoit, dans l'ordre ;
- `Fenetre` : la vraie fenêtre, dessinée sans bureau ; `toucher("Mode : Silent, autonomie")` clique au milieu du bouton de ce nom.

Un programme absent est une erreur, jamais un test sauté : `cargo build -p smoky-helper`.
"""
import json, os, shutil, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_construits = [ROOT / "target" / p / "smoky-helper" for p in ("debug", "release")]
HELPER = os.environ.get("SMOKY_HELPER") or max((str(p) for p in _construits if p.is_file()), default=None, key=os.path.getmtime) \
    or shutil.which("smoky-helper")
if not HELPER:
    raise RuntimeError("smoky-helper pas construit : cargo build -p smoky-helper")
SYSTEME = next(d for d in (ROOT / "system", Path("/")) if (d / "usr/share/smoky/essais.json").is_file())
ANCIEN = Path(__file__).resolve().parent / "anciens/v1_27"
UI = SYSTEME / "usr/lib/smoky-ui"
FONTS = SYSTEME / "usr/share/fonts/smoky"

ECRAN = {"outputs": [{"name": "eDP-1", "connected": True, "enabled": True, "currentModeId": "2", "modes": [
    {"id": "1", "refreshRate": 59.95, "size": {"width": 1920, "height": 1200}},
    {"id": "2", "refreshRate": 120.0, "size": {"width": 1920, "height": 1200}}]}]}
SILENT = {"mode": "SILENT", "on_ac": False, "battery": {"percent": 70, "watts": 8.0, "minutes_left": 300},
          "cpu_temp_c": 45, "cpu_mhz": 1400, "egpu_connected": False, "hint": "none",
          "helper": {"profile": "auto", "gpu_current": "eco", "gpu_target": None, "gpu_pending_reboot": False,
                     "gpu_supported": ["eco", "standard", "xg"], "charge_limit": 80, "fans": "auto", "fan_curves": True,
                     "attributes": "asus-armoury", "kbd_backlight": {"level": 2, "max": 3}}}
BEAST = {"mode": "BEAST", "on_ac": True, "cpu_watts": 64.3,
         "battery": {"percent": 60, "watts": 0.0, "minutes_left": None, "status": "Discharging"},
         "cpu_temp_c": 96, "cpu_mhz": 4210, "egpu_connected": True, "egpu_enabled": True, "hint": "xg_detected",
         "helper": {"profile": "beast", "gpu_current": "xg", "gpu_target": "xg", "gpu_pending_reboot": True,
                    "gpu_supported": ["eco", "standard", "ultimate", "xg"], "charge_limit": 60, "fans": "perf",
                    "fan_curves": True, "attributes": "asus-armoury"}}


class Banc:
    """`reponse` du faux smokyd : None = « ok <ordre> » ; un texte ; "" = raccroche ; "muet" = ne répond jamais."""

    def __init__(self, etat=None, smokyd=True, reponse=None, **fichiers):
        self.d = Path(tempfile.mkdtemp(prefix="helper-"))
        self.recus, self.reponse, self.muets = [], reponse, []
        for x in ("run", "bin", "home/.config/smoky", "home/Documents"):
            (self.d / x).mkdir(parents=True)
        if etat is not None:
            self.publier(etat)
        for nom, contenu in fichiers.items():                         # maj=…, sante=…
            (self.d / "run" / {"maj": "update.json", "sante": "sante.json"}[nom]).write_text(json.dumps(contenu))
        self.programme("kscreen-doctor", f"[ \"$1\" = -j ] && cat <<'FIN'\n{json.dumps(ECRAN)}\nFIN\nexit 0", noter='[ "$1" = -j ] ||')
        self.programme("police", "[ \"$1\" = etat ] && echo maquette; exit 0", noter='[ "$1" = etat ] ||')
        self.programme("animations", "[ \"$1\" = etat ] && echo normales; exit 0", noter='[ "$1" = etat ] ||')
        self.programme("smoky-jeu", 'echo "prereglage=$2" > "$XDG_CONFIG_HOME/smoky/jeu.conf"')
        self.programme("diag", 'echo début; echo "$HOME/Documents/rapport.txt"')
        self.programme("smoky-sauvegarde", "echo '{}'")
        for n in ("systemctl", "xdg-open", "kdialog", "balooctl6", "smoky-nas"):
            self.programme(n)
        if smokyd:
            self.s = socket.socket(socket.AF_UNIX)
            self.s.bind(str(self.d / "run/control.sock")); self.s.listen(8)
            threading.Thread(target=self._servir, daemon=True).start()

    def _servir(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            ordre = c.makefile().readline().strip()
            self.recus.append("smokyd " + ordre)
            if self.reponse == "muet":
                self.muets.append(c)
                continue
            c.sendall(((f"ok {ordre}" if self.reponse is None else self.reponse) + "\n").encode() if self.reponse != "" else b"")
            c.close()

    def publier(self, etat):
        t = self.d / "run/.state"
        t.write_text(json.dumps(etat)); t.rename(self.d / "run/state.json")

    def programme(self, nom, suite="exit 0", noter=""):
        f = self.d / "bin" / nom
        f.write_text(f"#!/bin/sh\n{noter} echo \"{nom} $*\" >> '{self.d}/journal'\n{suite}\n"); f.chmod(0o755)

    def env(self, **plus):
        b, h = self.d / "bin", self.d / "home"
        r = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(h), XDG_CONFIG_HOME=str(h / ".config"),
                    XDG_STATE_HOME=str(h / ".local/state"), XDG_DATA_HOME=str(h / ".local/share"), PATH=f"{b}:{os.environ['PATH']}",
                    SMOKY_MULTI_INSTANCE="1", SMOKY_RUN_DIR=str(self.d / "run"), SMOKY_POLICE_CMD=str(b / "police"),
                    SMOKY_ANIMATIONS_CMD=str(b / "animations"), SMOKY_DIAG_CMD=str(b / "diag"), SMOKY_JEU=str(b / "smoky-jeu"),
                    SMOKY_SAUVEGARDE_CMD=str(b / "smoky-sauvegarde"), SMOKY_FONTS_DIR=str(FONTS), SMOKY_UI_DIR=str(UI),
                    SMOKY_HELPER_COMMUN=str(SYSTEME / "usr/libexec/smoky-helper"), PYTHONDONTWRITEBYTECODE="1",
                    SMOKY_NOUVEAUTES=os.environ.get("SMOKY_NOUVEAUTES", str(SYSTEME / "usr/share/smoky/nouveautes.json")),
                    SMOKY_ESSAIS=os.environ.get("SMOKY_ESSAIS", str(SYSTEME / "usr/share/smoky/essais.json")))
        return r | plus

    def faits(self):
        """Ce qui a été envoyé depuis la dernière fois : ordres à smokyd, puis programmes lancés."""
        j = self.d / "journal"
        lus = j.read_text().replace(str(self.d), "…").splitlines() if j.exists() else []
        j.unlink(missing_ok=True)
        r, self.recus[:] = self.recus + lus, []
        return r

    def fermer(self):
        if hasattr(self, "s"):
            self.s.close()
        shutil.rmtree(self.d, ignore_errors=True)


def enfants(pid):
    """Programmes encore en route lancés par `pid` (/proc/<n>/stat : état puis parent, après le nom entre parenthèses)."""
    trouves = []
    for n in filter(str.isdigit, os.listdir("/proc")):
        try:
            etat, parent = Path("/proc", n, "stat").read_text().rpartition(")")[2].split()[:2]
        except (OSError, ValueError):
            continue
        if int(parent) == pid and etat != "Z":
            trouves.append(int(n))
    return trouves


class Fenetre:
    def __init__(self, banc, ancienne=False, taille="460x9000", **env):
        self.banc = banc
        cmd = [sys.executable, str(ANCIEN / "pilote.py")] if ancienne else [HELPER, "--essais", taille]
        self.err = tempfile.TemporaryFile("w+")
        self.p = subprocess.Popen(cmd, env=banc.env(**env), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err, text=True)

    def __call__(self, f, a="", **o):
        self.p.stdin.write(json.dumps(dict(o, f=f, a=a)) + "\n"); self.p.stdin.flush()
        for ligne in self.p.stdout:
            if ligne.startswith("="):
                return json.loads(ligne[1:])
        self.p.wait(10); self.err.seek(0)
        raise AssertionError(f"la fenêtre s'est arrêtée ({f}) : {self.err.read()[-1500:]}")

    def toucher(self, nom, ms=40):
        return self("toucher", nom, ms=ms)

    def gestes(self):
        return {g["nom"]: (g["actif"], bool(g["coche"])) for g in self("gestes")}

    def attendre(self, condition, delai=20):
        fin = time.monotonic() + delai
        while not condition():
            if time.monotonic() > fin:
                raise AssertionError(f"délai dépassé : {self('textes')}")
            self("passer", ms=30)

    def ouverte(self):
        """La sauvegarde est lue 150 ms après l'affichage : attendue, sinon une machine lente la voit partir au premier appui."""
        j = self.banc.d / "journal"
        self.attendre(lambda: j.exists() and "smoky-sauvegarde etat" in j.read_text())

    def calme(self, ms=60):
        """Laisse vivre la fenêtre jusqu'à la fin des programmes qu'elle a lancés (3 s au plus), puis `ms` de plus pour qu'elle les lise."""
        fin = time.monotonic() + 3
        while True:
            self("passer", ms=ms)
            if not enfants(self.p.pid) or time.monotonic() > fin:
                return self("passer", ms=ms)

    def fermer(self):
        self.p.stdin.close(); self.p.stdout.close()
        try:
            self.p.wait(15)
        except subprocess.TimeoutExpired:
            self.p.kill(); self.p.wait()
        self.err.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.fermer()
