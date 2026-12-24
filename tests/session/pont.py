"""Le service de session (smoky-session, en Rust) vu des tests Python.

- `SESSION` : le programme éprouvé (SMOKY_SESSION, sinon celui qui vient d'être construit, sinon /usr/bin/smoky-session) ;
- `Pont` : une fonction du programme à la fois (« smoky-session --essais », session/src/essais.rs), avec l'environnement du moment et,
  si le test les remplace, l'horloge (`pont.time.monotonic`) et l'heure (`pont.datetime.now`).

Un programme absent est une erreur, jamais un test sauté : `cargo build -p smoky-session`.
"""
import json, os, shutil, subprocess, time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_construits = [ROOT / "target" / p / "smoky-session" for p in ("debug", "release")]
SESSION = os.environ.get("SMOKY_SESSION") or max((str(p) for p in _construits if p.is_file()), default=None, key=os.path.getmtime) \
    or shutil.which("smoky-session")
SYSTEME = next(d for d in (ROOT / "system", Path("/")) if (d / "usr/lib/systemd/user/smoky-notify.service").is_file())
UNITES = SYSTEME / "usr/lib/systemd/user"
if not SESSION:
    raise RuntimeError("smoky-session pas construit : cargo build -p smoky-session")

_date = lambda t: datetime.fromisoformat(t)


class Pont:
    def __init__(self):
        self.time, self.datetime = time, datetime
        self.p = None

    def __call__(self, f, *args, n=None):
        if self.p is None:
            self.p = subprocess.Popen([SESSION, "--essais"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        if n is None and not os.environ.get("SMOKY_PLANNER_NOW"):
            n = self.datetime.now()
        ordre = {"env": dict(os.environ), "t": self.time.monotonic(), "n": n and n.isoformat(), "f": f, "a": args}
        self.p.stdin.write(json.dumps(ordre) + "\n"); self.p.stdin.flush()
        for ligne in self.p.stdout:
            if ligne.startswith("="):
                return json.loads(ligne[1:])
        raise AssertionError(f"smoky-session s'est arrêté ({f})")

    def fermer(self):
        if self.p is not None:
            self.p.stdin.close(); self.p.stdout.close(); self.p.wait(10)
            self.p = None

    def __del__(self):
        try:
            self.fermer()
        except (OSError, ValueError, subprocess.SubprocessError):
            pass

    # ---- bureau
    def sync_wallpaper(self, mode): return self("fond", mode)
    def sync_theme(self, mode): return self("theme", mode)
    def sync_lockscreen(self, mode): return self("verrouillage", mode)
    def sync_effets(self, mode, secteur): return self("effets", mode, secteur)
    def sync_indexation(self, secteur): return self("indexation", secteur)
    def sync_refresh(self, mode, secteur): return self("frequence", mode, secteur)

    # ---- avis
    def avis_beast_relache(self, hint, avant, st): return self("beast_relache", hint, avant, st)
    def fenetre_beast(self): return self("fenetre_beast")
    def inhibe(self): return self("inhibe")

    def erreurs_disque(self):
        r = self("erreurs_disque")
        return r and tuple(r)

    # ---- jeu, cours, écran externe
    def periodes(self, liste):
        return [(_date(b), _date(e)) for b, e in self("periodes", [(b.isoformat(), e.isoformat(), c) for b, e, c in liste])]

    def lire_seances(self):
        rappel, liste = self("seances")
        return rappel, [(_date(b), _date(e), c) for b, e, c in liste]

    # ---- rappels de Planner : (clés envoyées), `sent` mis à jour comme par le service
    def check(self, planner, sent, notify=None):
        """`planner` : celui du test, écrit s'il ne l'est pas encore. notify : reçoit les avis au lieu de les afficher."""
        if not planner.path.exists():
            planner.save()
        avant = os.environ.get("SMOKY_PLANNER_DIR")
        os.environ["SMOKY_PLANNER_DIR"] = str(planner.path.parent)
        try:
            messages, envoyes = self("rappels", sent, notify is None)
        finally:
            os.environ.pop("SMOKY_PLANNER_DIR") if avant is None else os.environ.__setitem__("SMOKY_PLANNER_DIR", avant)
        sent.clear(); sent.update(envoyes)
        for _, *message in messages:
            if notify:
                notify(*message)
        return [m[0] for m in messages]


class Chaleur:
    """Une seule par pont ; relancer le service = en créer une nouvelle."""
    def __init__(self, pont):
        self.m = pont
        pont("chaleur_neuve")

    def passer(self, st): return self.m("chaleur", st) is not None

    @property
    def lectures(self): return self.m("chaleur_lectures")


class RappelSauvegarde:
    def __init__(self, pont):
        self.m = pont
        pont("sauvegarde_neuve")

    def passer(self, occupe):
        r = self.m("sauvegarde", occupe())
        return r and tuple(r)


class Auto:
    """Auto.passer du service avec un Plasma d'essai : `pris`, `journal`, et `muet` pour qu'il ne réponde pas."""
    def __init__(self, pont, inhibe=lambda: None):
        self.m, self.inhibe = pont, inhibe
        self.seances, self.minutes = None, 0
        self.pris, self.journal, self.essais, self._apres, self._vu, self.lectures = False, [], 0, 0.0, 0.0, 0
        pont("auto_neuf")

    def passer(self, st):
        liste = self.seances and [(b.isoformat(), e.isoformat(), c) for b, e, c in self.seances]
        r = self.m("auto", st, self.inhibe(), liste if self.seances is not None else None, self.minutes)
        self.pris, self.journal, self.essais, self.lectures = r["pris"], r["journal"], r["essais"], r["lectures"]
        self._apres, self._vu, self.jeu, self.leve = r["apres"], r["vu"], r["jeu"], r["leve"]
        return r["echeance"]

    def _poser(nom):
        def ecrire(self, v):
            setattr(self, "_" + nom, v)
            self.m("auto_poser", nom, v)
        return property(lambda self: getattr(self, "_" + nom), ecrire)

    vu, apres = _poser("vu"), _poser("apres")
    muet = property(None, lambda self, v: self.m("auto_poser", "muet", v))


class Reseau:
    def __init__(self, pont):
        self.m = pont
        pont("reseau_neuf")

    def __call__(self): return self.m("reseau")


class Campus:
    def __init__(self, pont):
        self.m = pont
        pont("campus_neuf")

    def due(self): return self.m("campus_du")

    def passe(self, reseau):
        if self.m("campus", False) and reseau():         # demandé seulement s'il y a quelque chose à relire
            self.m("campus", True)
