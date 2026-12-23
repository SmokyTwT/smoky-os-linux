#!/usr/bin/python3
"""SMOKY OS : la session s'adapte seule en jeu et en cours (utilisé par smoky-notify, une fois la session ouverte).

EN JEU (clé « game » de /run/smoky/state.json, publiée par smokyd) :
  - notifications en silence : elles vont dans l'historique ; les avis critiques (batterie basse) s'affichent ;
  - smoky-sauvegarde, smoky-nas-sync et la mise à jour des Flatpak du compte ne démarrent pas, l'indexation des fichiers
    est en pause (smoky_notify).
EN COURS (CM, TD, TP ou examen de SMOKY Planner, en ce moment) :
  - notifications en silence, levé 45 s au moment du rappel du cours suivant ;
  - sur batterie, ni sauvegarde ni synchronisation.
À la fin, tout revient et ce qui a été sauté démarre.

Interrupteur : ~/.config/smoky/auto.json, par défaut {"jeu": true, "cours": true}. Une clé absente ou illisible vaut
« true » ; l'effet est immédiat, sans redémarrer. À la main ou par la commande :
    python3 /usr/libexec/smoky-helper/smoky_auto.py                 montre les réglages
    python3 /usr/libexec/smoky-helper/smoky_auto.py cours non       coupe (oui : remet)

Le silence est une demande faite à Plasma (org.freedesktop.Notifications.Inhibit) sur une connexion D-Bus gardée
ouverte : Plasma l'annule tout seul quand elle se ferme, même si le service meurt. C'est un mécanisme à part du « Ne pas
déranger » choisi par Smoky, qui n'est donc ni modifié ni rendu ; et s'il est coupé depuis Plasma pendant un cours, on
ne le remet pas après le rappel suivant.
Bibliothèque standard seulement (le service tourne avec « python3 -S »).
"""

import ctypes
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

COURS = ("CM", "TD", "TP", "Examen")        # « Autre » (réunion, vacances, journée portes ouvertes…) ne coupe rien
# L'emploi du temps vient de l'université : une « séance » ou une suite de séances plus longue est une erreur, ignorée
SEANCE_MAX = timedelta(hours=6)
SUITE_MAX = timedelta(hours=12)
FICHIER_MAX = 20_000_000                    # octets
RAPPEL_OUVERT = timedelta(seconds=45)       # le service des rappels passe toutes les 30 s, puis l'avis reste affiché
LIRE_AVIS = 8.0                             # s laissées à l'avis de la première fois avant le silence
ENCORE, ESSAIS = 5.0, 10                    # Plasma pas encore prêt (ouverture de session en plein cours)
REPOS = 30.0                                # s sans state.json (smokyd relancé) avant de conclure « plus de jeu »
# ConditionPathExists=!%t/smoky-notify/pause
UNITES = ("smoky-sauvegarde.service", "smoky-nas-sync.service", "flatpak-user-update.service")
PLANNER = os.environ.get("SMOKY_PLANNER_LIB", "/usr/lib/smoky-planner")


# ---------------------------------------------------------------- interrupteur
def dossier_reglages():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky"


def _ecrire(f, texte):
    f.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    t = f.with_name(f".{f.name}.{os.getpid()}.tmp")
    t.write_text(texte)
    os.replace(t, f)


def _objet(f):
    try:
        d = json.loads(f.read_text())
    except (OSError, ValueError, RecursionError):
        return {}
    return d if isinstance(d, dict) else {}


def reglages():
    d = _objet(dossier_reglages() / "auto.json")
    return {c: d.get(c) not in (False, "non") for c in ("jeu", "cours")}


def regler(**choix):
    """regler(cours=False) : change un réglage et garde les autres clés du fichier (aussi celles d'une autre version)."""
    f = dossier_reglages() / "auto.json"
    _ecrire(f, json.dumps({**_objet(f), **reglages(), **choix}, ensure_ascii=False, indent=1) + "\n")
    return reglages()


# ---------------------------------------------------------------- cours de SMOKY Planner (lecture seule)
def planner_json():
    base = os.environ.get("SMOKY_PLANNER_DIR")
    if not base:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "smoky-planner"
    return Path(base) / "planner.json"


def seances():
    """Séances d'hier à demain, avec le modèle de SMOKY Planner (le même que les rappels). Tourne dans un processus à
    part (« --seances ») : ≈ 2 Mo de moins en permanence dans le service, et un fichier anormal ne peut pas le bloquer.
    Une séance illisible est sautée, les autres comptent ; aucun texte (titre, salle) ne sort d'ici."""
    sys.path.insert(0, PLANNER)
    from smoky_planner import model as m
    p, jour, out = m.Planner(), datetime.now().date(), []
    for s in p.sessions:
        try:
            for b, e in s.occurrences(jour - timedelta(days=1), jour + timedelta(days=1)):
                if b.tzinfo is None and e.tzinfo is None:
                    out.append([b.isoformat(), e.isoformat(), s.kind in COURS])
        except (ValueError, TypeError, OverflowError, AttributeError):
            continue
    return {"rappel": min(max(p.reminder_minutes, 0), 24 * 60), "seances": out}


def lire_seances():
    """(minutes du rappel, [(début, fin, cours ?)]) ; rien si Planner n'a pas de données ou si elles sont illisibles."""
    f = planner_json()
    try:
        if max(p.stat().st_size for p in (f, f.with_suffix(".json.bak")) if p.exists()) > FICHIER_MAX:
            return 0, []
        r = subprocess.run([sys.executable or "/usr/bin/python3", "-S", os.path.abspath(__file__), "--seances"],
                           capture_output=True, text=True, timeout=10)
        d = json.loads(r.stdout)
        return d["rappel"], [(datetime.fromisoformat(b), datetime.fromisoformat(e), c) for b, e, c in d["seances"]]
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return 0, []


def periodes(liste):
    """Cours qui se suivent ou se chevauchent réunis : [(début, fin)]. Durées impossibles écartées."""
    out = []
    for b, e in sorted((b, e) for b, e, cours in liste if cours and timedelta(0) < e - b <= SEANCE_MAX):
        if out and b <= out[-1][1]:
            out[-1] = (out[-1][0], max(e, out[-1][1]))
        else:
            out.append((b, e))
    return [(b, e) for b, e in out if e - b <= SUITE_MAX]


def rappels(liste, minutes):
    """Moments où SMOKY Planner rappelle une séance : [(début, fin)] du silence à lever."""
    if minutes <= 0:
        return []
    avant = timedelta(minutes=minutes)
    return [(b - avant, min(b - avant + RAPPEL_OUVERT, b)) for b in sorted({b for b, _, _ in liste})]


# ---------------------------------------------------------------- Plasma et systemd
class Silence:
    """« Ne pas déranger » demandé à Plasma tant que la connexion (libsystemd, déjà sur le système) reste ouverte."""

    def __init__(self):
        self.lib = self.bus = None

    def prendre(self, raison):
        try:
            self.lib = self.lib or ctypes.CDLL("libsystemd.so.0")
        except OSError:
            return False
        bus = ctypes.c_void_p()
        if self.lib.sd_bus_open_user(ctypes.byref(bus)) < 0:
            return False
        self.lib.sd_bus_set_method_call_timeout(bus, ctypes.c_uint64(3_000_000))
        r = self.lib.sd_bus_call_method(
            bus, b"org.freedesktop.Notifications", b"/org/freedesktop/Notifications", b"org.freedesktop.Notifications",
            b"Inhibit", None, None, b"ssa{sv}", b"smoky-helper", raison.encode(), ctypes.c_int(0))
        self.bus = bus
        if r < 0:
            self.rendre()
        return r >= 0

    def rendre(self):
        if self.bus is not None:
            self.lib.sd_bus_flush_close_unref.restype = ctypes.c_void_p
            self.lib.sd_bus_flush_close_unref(self.bus)
            self.bus = None


def reprendre(depuis):
    """Démarre ce que la pause a fait sauter : systemd note lui-même quand il a sauté une unité et pourquoi."""
    for u in UNITES:
        try:
            r = subprocess.run(["systemctl", "--user", "show", "-p", "ConditionResult", "-p", "ConditionTimestampMonotonic",
                                u], capture_output=True, text=True, timeout=10)
            d = dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)
            if d.get("ConditionResult") == "no" and int(d.get("ConditionTimestampMonotonic") or 0) >= depuis:
                subprocess.run(["systemctl", "--user", "start", "--no-block", u], capture_output=True, timeout=10)
        except (OSError, ValueError, subprocess.SubprocessError):
            continue


class Auto:
    """Suit le jeu et les cours. passer() applique ce qu'il faut et rend les secondes jusqu'à la prochaine échéance."""

    def __init__(self, deranger=lambda: None):
        self.inhibe = deranger          # « Inhibited » de Plasma : True, False ou None (pas de réponse)
        self.jeu = False
        self.secteur = True
        self.vu = time.monotonic()      # dernier state.json lisible
        self.silence = Silence()
        self.essais = 0
        self.laisse = False             # Smoky a rendu les notifications pendant cette période : on n'y revient pas
        self.apres = 0.0                # pas de silence avant (horloge monotone)
        self.lu = None                  # (jour, date du fichier) des séances en mémoire
        self.minutes, self.seances = 0, []

    def dossiers(self):
        """À surveiller : l'interrupteur et l'emploi du temps."""
        return dossier_reglages(), planner_json().parent

    def _relire(self, maintenant):
        f = planner_json()
        try:
            date = f.stat().st_mtime_ns
        except OSError:
            date = None
        cle = (maintenant.date(), date)
        if cle != self.lu:
            self.lu = cle
            existe = date is not None or f.with_suffix(".json.bak").exists()
            self.minutes, self.seances = lire_seances() if existe else (0, [])

    def passer(self, st):
        r, t, n = reglages(), time.monotonic(), datetime.now()
        if st:
            jeu = st.get("game")
            self.jeu = isinstance(jeu, dict) and jeu.get("active") is True
            self.secteur, self.vu = st.get("on_ac") is True, t
        elif t - self.vu >= REPOS:
            self.jeu = False
        self.jeu = self.jeu and r["jeu"]
        cours, ouvert, echeances = False, False, []
        if r["cours"]:
            self._relire(n)
            p, o = periodes(self.seances), rappels(self.seances, self.minutes)
            cours = any(b <= n < e for b, e in p)
            ouvert = cours and any(b <= n < e for b, e in o)
            echeances = [(x - n).total_seconds() for b, e in p for x in (b, e)]
            echeances += [(x - n).total_seconds() for b, e in o for x in (b, e) if any(d < x < f for d, f in p)]
        self._taire(self.jeu or cours, ouvert and not self.jeu, t)
        self._pause(self.jeu or (cours and not self.secteur))
        if self.apres > t:
            echeances.append(self.apres - t)
        return min((s for s in echeances if s > 0), default=None)

    def _taire(self, voulu, ouvert, t):
        if not voulu:
            self.silence.rendre()
            self.essais, self.laisse, self.apres = 0, False, 0.0
        elif self.silence.bus is not None:
            if ouvert:
                self.laisse = self.inhibe() is False
                self.silence.rendre()
        elif not ouvert and not self.laisse and self.essais < ESSAIS and t >= self.apres:
            if self._annoncer():
                self.apres = t + LIRE_AVIS
            elif self.silence.prendre("Jeu en cours" if self.jeu else "Cours en ce moment (SMOKY Planner)"):
                self.essais = 0
                print(f"SMOKY notify : notifications en silence ({'jeu' if self.jeu else 'cours'})", flush=True)
            else:
                self.essais, self.apres = self.essais + 1, t + ENCORE

    def _annoncer(self):
        """Une seule fois pour ce compte : ce qui se passe et où le couper. True si l'avis vient d'être affiché."""
        dit = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "smoky/auto-annonce"
        if dit.exists():
            return False
        try:
            if not (dossier_reglages() / "auto.json").exists():
                regler()                        # le fichier à modifier existe, avec ses deux réglages
            r = subprocess.run(["notify-send", "-a", "SMOKY OS", "-i", "smoky-helper", "Silence en jeu et en cours",
                                "Les notifications vont dans l'historique ; sauvegarde et synchro attendent. La batterie "
                                "basse reste affichée. Pour couper : ~/.config/smoky/auto.json"],
                               capture_output=True, timeout=10)
            if r.returncode != 0:
                return False                    # Plasma pas prêt : redit à la prochaine période
            _ecrire(dit, "")
        except (OSError, subprocess.SubprocessError):
            return False
        return True

    def _pause(self, voulue):
        """Le fichier « pause » fait sauter les unités de fond. Il survit à un plantage du service (relancé 10 s après,
        RuntimeDirectoryPreserve=restart) et systemd l'efface avec la session."""
        f = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "smoky-notify/pause"
        try:
            if voulue and not f.exists():
                _ecrire(f, str(time.monotonic_ns() // 1000))        # même horloge que systemd
            elif not voulue and f.exists():
                depuis = f.read_text()
                f.unlink()
                reprendre(int(depuis) if depuis.isdigit() else 0)
        except OSError:
            pass


def main(argv):
    if argv == ["--seances"]:
        print(json.dumps(seances()))
        return 0
    if len(argv) == 2 and argv[0] in ("jeu", "cours") and argv[1] in ("oui", "non"):
        regler(**{argv[0]: argv[1] == "oui"})
    elif argv:
        print(__doc__)
        return 64
    for c, v in reglages().items():
        print(f"{c} : {'oui' if v else 'non'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
