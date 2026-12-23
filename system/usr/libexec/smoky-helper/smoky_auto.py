#!/usr/bin/python3
"""SMOKY OS : la session s'adapte seule en jeu et en cours (utilisé par smoky-notify, une fois la session ouverte).

EN JEU (clé « game » de /run/smoky/state.json, publiée par smokyd) :
  - notifications en silence : elles vont dans l'historique ; les avis critiques (batterie basse) s'affichent ;
  - smoky-sauvegarde, smoky-nas-sync et la mise à jour des Flatpak du compte ne démarrent pas, l'indexation des fichiers
    est en pause (smoky_notify).
EN COURS (CM, TD, TP ou examen de SMOKY Planner, en ce moment) :
  - notifications en silence, levé 45 s au moment du rappel du cours suivant ;
  - son coupé une fois, au début ; s'il est remis (touche de volume), il le reste ; rendu à la fin, même après un
    plantage ou une fermeture de session ; un son déjà coupé avant le cours n'est pas touché ;
  - sur batterie, ni sauvegarde ni synchronisation (smokyd y est déjà en SILENT, sauf autre mode choisi dans Helper).
À la fin, tout revient et ce qui a été sauté démarre.

Interrupteurs : SMOKY Helper, carte « Automatique ». Ils sont dans ~/.config/smoky/auto.json, par défaut
{"jeu": true, "cours": true, "son": true} ; une clé absente ou illisible vaut « true », l'effet est immédiat. Aussi par la commande :
    python3 /usr/libexec/smoky-helper/smoky_auto.py                 montre les réglages
    python3 /usr/libexec/smoky-helper/smoky_auto.py cours non       coupe (oui : remet)
    python3 /usr/libexec/smoky-helper/smoky_auto.py son non         laisse le son en cours, garde le reste

Le silence est une demande faite à Plasma (org.freedesktop.Notifications.Inhibit) sur une connexion D-Bus gardée
ouverte : Plasma l'annule tout seul quand elle se ferme, même si le service meurt. C'est un mécanisme à part du « Ne pas
déranger » choisi par Smoky, qui n'est donc ni modifié ni rendu ; et s'il est coupé depuis Plasma pendant un cours, on
ne le remet pas après le rappel suivant.
Bibliothèque standard seulement (le service tourne avec « python3 -S »).
"""

import ctypes
import json
import os
import re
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
FIGE = 150.0                                # s avec le même état : smokyd est bloqué (il écrit au moins toutes les 60 s)
VERIFIER = float(os.environ.get("SMOKY_AUTO_VERIFIER", "25"))   # s entre deux « Plasma est-il toujours le même ? »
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


def son_voulu():
    """Couper le son en cours ? Clé à part : reglages() garde les deux interrupteurs de la v1.18."""
    return _objet(dossier_reglages() / "auto.json").get("son") not in (False, "non")


def dossier_etat():
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "smoky"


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
        self.lib = self.bus = self.plasma = None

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
        else:
            self.plasma, self.verifie = self._plasma(), time.monotonic()
        return r >= 0

    def _plasma(self):
        """Adresse D-Bus de celui qui affiche les notifications ; None s'il est parti."""
        reponse, nom = ctypes.c_void_p(), ctypes.c_char_p()
        if self.lib.sd_bus_call_method(
                self.bus, b"org.freedesktop.DBus", b"/org/freedesktop/DBus", b"org.freedesktop.DBus", b"GetNameOwner",
                None, ctypes.byref(reponse), b"s", b"org.freedesktop.Notifications") < 0:
            return None
        self.lib.sd_bus_message_read(reponse, b"s", ctypes.byref(nom))
        adresse = nom.value                 # copiée avant de libérer le message
        self.lib.sd_bus_message_unref.restype = ctypes.c_void_p
        self.lib.sd_bus_message_unref(reponse)
        return adresse

    def perdu(self):
        """plasmashell relancé : le nouveau ne connaît pas notre demande. Un appel local, au plus toutes les 25 s."""
        t = time.monotonic()
        if self.bus is None or t - self.verifie < VERIFIER:
            return False
        self.verifie = t
        return self._plasma() != self.plasma

    def rendre(self):
        if self.bus is not None:
            self.lib.sd_bus_flush_close_unref.restype = ctypes.c_void_p
            self.lib.sd_bus_flush_close_unref(self.bus)
            self.bus = None


def wpctl(*args):
    """Sortie de wpctl (WirePlumber, déjà utilisé par le centre de contrôle), ou None."""
    try:
        r = subprocess.run(["wpctl", *args], capture_output=True, text=True, errors="replace", timeout=5,
                           env=dict(os.environ, LC_ALL="C.UTF-8"))
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


class Son:
    """Sortie par défaut coupée au début d'un cours. PipeWire garde ce réglage d'une session à l'autre : ce qui est à rendre
    est donc noté sur le disque AVANT de couper, par nom de sortie (les numéros changent)."""

    def __init__(self):
        self.f = dossier_etat() / "auto-son.json"       # {"cours": début, "sorties": [noms à rendre]}

    def _notees(self):
        s = _objet(self.f).get("sorties")
        return [n for n in s if isinstance(n, str)] if isinstance(s, list) else []

    def _defaut(self):
        t = wpctl("inspect", "@DEFAULT_AUDIO_SINK@") or ""
        n, nom = re.search(r"\bid (\d+)", t), re.search(r'node\.name = "([^"]+)"', t)
        return (n[1], nom[1]) if n and nom else (None, None)

    def couper(self, cours):
        """« coupé », « rien » (déjà fait pour ce cours, ou déjà coupé par Smoky) ou None : à réessayer."""
        if _objet(self.f).get("cours") == cours:
            return "rien"
        numero, nom = self._defaut()
        volume = numero and wpctl("get-volume", numero)
        if not volume or nom == "auto_null":            # PipeWire pas prêt, ou sortie factice en attendant la carte son
            return None
        avant, coupe = self._notees(), "[MUTED]" not in volume
        _ecrire(self.f, json.dumps({"cours": cours, "sorties": avant + [nom] * (coupe and nom not in avant)}))
        if coupe and wpctl("set-mute", numero, "1") is None:
            _ecrire(self.f, json.dumps({"cours": None, "sorties": avant}))
            return None
        return "coupé" if coupe else "rien"

    def rendre(self):
        """Rend le son de ce qui est encore coupé. False : PipeWire ne répond pas. Une sortie débranchée reste notée."""
        notees, reste = self._notees(), []
        defaut, nom_defaut = self._defaut() if notees else (None, None)
        for nom in notees:
            numero = defaut if nom == nom_defaut else None
            if not numero:
                liste = wpctl("status", "--name")
                if liste is None:
                    return False
                trouve = re.search(rf"\b(\d+)\. {re.escape(nom)}(?=\s|$)", liste)
                numero = trouve and trouve[1]
            if not numero:
                reste.append(nom)
                continue
            volume = wpctl("get-volume", numero)
            if volume is None or "[MUTED]" in volume and wpctl("set-mute", numero, "0") is None:
                return False
        if reste:
            _ecrire(self.f, json.dumps({"cours": None, "sorties": reste}))
        else:
            self.f.unlink(missing_ok=True)
        return True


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
        self.vu = time.monotonic()      # dernier état nouveau de smokyd…
        self.date = None                # … et sa date chez lui
        self.silence = Silence()
        self.son = Son()
        self.son_pour = None            # (cours, jour et secteur hors d'un cours) du dernier passage, essais qui restent
        self.son_essais = 0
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
            self.secteur = st.get("on_ac") is True
            if self.date is None or st.get("time") != self.date:
                self.date, self.vu = st.get("time"), t
        if t - self.vu >= (FIGE if st else REPOS):
            self.jeu = False            # horloge sans la veille : un réveil ne coupe pas une partie
        self.jeu = self.jeu and r["jeu"]
        cours, ouvert, echeances = False, False, []
        if r["cours"]:
            self._relire(n)
            p, o = periodes(self.seances), rappels(self.seances, self.minutes)
            cours = next((b.isoformat() for b, e in p if b <= n < e), False)
            ouvert = bool(cours) and any(b <= n < e for b, e in o)
            echeances = [(x - n).total_seconds() for b, e in p for x in (b, e)]
            echeances += [(x - n).total_seconds() for b, e in o for x in (b, e) if any(d < x < f for d, f in p)]
        try:
            self._son(cours if cours and son_voulu() else None, (n.date(), self.secteur), t)
        except OSError:
            pass                        # disque plein ou protégé : rien n'a été noté, donc rien n'a été coupé
        self._taire(bool(self.jeu or cours), ouvert and not self.jeu, t)
        self._pause(bool(self.jeu or (cours and not self.secteur)))
        if self.apres > t:
            echeances.append(self.apres - t)
        return min((s for s in echeances if s > 0), default=None)

    def _son(self, cours, lieu, t):
        """Un passage au début du cours, un à la fin, et un au changement de chargeur ou de jour pour une sortie absente
        alors. PipeWire pas prêt : quelques essais, aux réveils qui ont lieu de toute façon."""
        pour = (cours, None if cours else lieu)
        if pour != self.son_pour:
            self.son_pour, self.son_essais = pour, ESSAIS
        if not self.son_essais:
            return
        self.son_essais -= 1
        fait = self.son.couper(cours) if cours else not self.son.f.exists() or self.son.rendre()
        if fait:
            self.son_essais = 0
        if fait == "coupé" and (dossier_etat() / "auto-annonce").exists() and self._dire(
                "auto-annonce-son", "Son coupé pendant les cours",
                "La touche de volume le remet ; il revient seul à la fin. Pour le garder : SMOKY Helper, carte « Automatique »."):
            self.apres = t + LIRE_AVIS

    def _taire(self, voulu, ouvert, t):
        if voulu and self.silence.bus is not None and self.silence.perdu():
            self.silence.rendre()
            self.essais, self.apres = 0, 0.0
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
        return self._dire("auto-annonce", "Silence en jeu et en cours",
                          "Les notifications vont dans l'historique ; sauvegarde et synchro attendent. En cours, le son est aussi "
                          "coupé. La batterie basse reste affichée. Pour couper : SMOKY Helper, carte « Automatique ».",
                          "auto-annonce-son")

    def _dire(self, marque, titre, texte, *aussi):
        """Avis montré une fois pour toutes ; `aussi` : ceux qu'il rend inutiles."""
        if (dossier_etat() / marque).exists():
            return False
        try:
            r = subprocess.run(["notify-send", "-a", "SMOKY OS", "-i", "smoky-helper", titre, texte],
                               capture_output=True, timeout=10)
            if r.returncode != 0:
                return False                    # Plasma pas prêt : redit à la prochaine période
            for m in (marque, *aussi):
                _ecrire(dossier_etat() / m, "")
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
    if len(argv) == 2 and argv[0] in ("jeu", "cours", "son") and argv[1] in ("oui", "non"):
        regler(**{argv[0]: argv[1] == "oui"})
    elif argv:
        print(__doc__)
        return 64
    for c, v in {**reglages(), "son": son_voulu()}.items():
        print(f"{c} : {'oui' if v else 'non'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
