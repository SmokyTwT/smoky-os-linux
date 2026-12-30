"""Données d'essai et bus D-Bus privé pour les tests de la recherche. Rien ne touche le vrai HOME ni le vrai bus."""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RACINE = Path(os.environ.get("SMOKY_USR") or Path(__file__).resolve().parents[2] / "system/usr")
LIB = RACINE / "lib"
for d in ("smoky-recherche", "smoky-notes", "smoky-planner", "smoky-ui"):
    sys.path.insert(0, str(LIB / d))
# règles de Campus : l'ancien moteur, que campus/tests/croise.rs compare au nouveau
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "campus/anciens"))
MAINTENANT = "2026-12-22T10:00"
T = 1797933600                       # à peu près la même heure, pour les échéances de Campus

FORMULES = [r"\int_0^1 x^2 \, dx = \frac{1}{3}", r"\alpha + \beta = \pi", r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}"]


def ecrire(f: Path, data):
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False))
    tmp.replace(f)


def cahier(racine: Path, rep, nom, formules=(), pages=2):
    ids = [f"p{i}" for i in range(pages)]
    ecrire(racine / rep / "notebook.json", {"format": 1, "name": nom, "pages": [{"id": i} for i in ids]})
    if formules:
        ecrire(racine / rep / f"formules-{ids[-1]}.json", {"formules": [{"src": s, "x": 1, "y": 1} for s in formules]})


def seance(i, titre, debut, fin, **plus):
    return {"id": f"s{i}", "title": titre, "kind": "CM", "start": debut, "end": fin, **plus}


class Donnees:
    """Un faux compte complet dans un dossier temporaire."""

    def __init__(self):
        self.base = Path(tempfile.mkdtemp(prefix="smoky-recherche-"))
        self.home = self.base / "home"
        self.notes, self.planner, self.campus = self.base / "notes", self.base / "planner", self.base / "campus"
        for d in (self.home, self.notes, self.planner, self.campus):
            d.mkdir()
        self.env = {"HOME": str(self.home), "SMOKY_NOTES_DIR": str(self.notes), "SMOKY_PLANNER_DIR": str(self.planner),
                    "SMOKY_CAMPUS_DIR": str(self.campus), "SMOKY_RECHERCHE_NOW": MAINTENANT}

    def remplir(self):
        cahier(self.notes, "Électromagnétisme", "Électromagnétisme", FORMULES[:2])
        cahier(self.notes, "algebre", "Algèbre linéaire", FORMULES[2:], pages=1)
        ecrire(self.notes / "dossiers.json", {"dossiers": [{"id": "d1", "nom": "Prépa"}], "rangement": {"algebre": "d1"}})
        ecrire(self.planner / "planner.json", {"sessions": [
            seance(1, "Thermodynamique", "2026-12-01T08:00", "2026-12-01T10:00", weekly_until="2027-02-01",
                   exdates=["2026-12-22"], room="Amphi B12", teacher="Mme Curie"),
            seance(2, "Thermodynamique", "2026-12-23T14:00", "2026-12-23T16:00", room="C3"),
            seance(3, "Histoire des sciences", "2026-11-02T08:00", "2026-11-02T10:00"),
            seance(4, "Mécanique", "2026-12-22T09:00", "2026-12-22T11:00")],
            "homework": [{"id": "h1", "title": "Exercices de thermo", "course": "Thermodynamique", "due": "2026-12-24", "done": False},
                         {"id": "h2", "title": "Exposé fini", "course": "", "due": "", "done": True}]})
        ecrire(self.campus / "cache.json", {"site": "https://m.example", "courses": [
            {"id": 7, "fullname": "<span lang=\"fr\">Optique &amp; ondes</span>", "shortname": "PHY-204"}],
            "assignments": [{"id": 1, "name": "Compte rendu optique", "course": "Optique", "due": T + 86400},
                            {"id": 2, "name": "Devoir rendu optique", "course": "Optique", "due": T + 86400}],
            "grades": {"7": [{"gradeformatted": "18,00"}]}})
        ecrire(self.campus / "echeances.json", {"site": "https://m.example", "etats": {
            "1": {"etat": "brouillon", "modifiable": True}, "2": {"etat": "rendu", "quand": T}},
            "autres": [{"id": 5, "nom": "Test optique", "cours": "Optique", "module": "quiz", "date": T + 3600}]})
        ecrire(self.home / ".local/share/smoky-budget/budget.json", {"operations": [{"nom": "Loyer secret", "montant": 487.12}]})
        return self

    def photo(self):
        """Chemins, tailles, dates et contenus : pour prouver que rien n'a été écrit."""
        return {str(p): (p.lstat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in sorted(self.base.rglob("*")) if "journal" not in p.name}

    def supprimer(self):
        shutil.rmtree(self.base, ignore_errors=True)


def python_gi():
    """Un Python qui a PyGObject (celui du système, si celui des tests ne l'a pas), sinon None."""
    for py in dict.fromkeys((sys.executable, "/usr/bin/python3", *sorted(glob.glob("/usr/bin/python3.[0-9]*[0-9]")))):
        try:
            if subprocess.run([py, "-c", "from gi.repository import Gio"], capture_output=True, timeout=30).returncode == 0:
                return py
        except OSError:
            continue
    return None


CLIENT = r'''
import json, sys
from gi.repository import Gio, GLib
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
for ligne in sys.stdin:
    dest, chemin, interface, methode, sig, args = json.loads(ligne)
    try:
        r = bus.call_sync(dest, chemin, interface, methode, GLib.Variant(sig, tuple(args)) if sig else None, None, 0, 20000, None)
        rep = {"type": r.get_type_string(), "valeur": r.unpack()}
    except GLib.Error as e:
        rep = {"erreur": e.message}
    print(json.dumps(rep), flush=True)
'''

FAUX = """#!/bin/sh
{ printf '%s' "$(basename "$0")"; for a in "$@"; do printf ' [%s]' "$a"; done; printf ' jeton=%s\\n' "$XDG_ACTIVATION_TOKEN"; } >> "$SMOKY_FAUX_JOURNAL"
"""


class Bus:
    """Bus privé (dbus-run-session) où org.smoky.recherche est lancé par le vrai fichier .service (chemin d'Exec changé)."""

    def __init__(self, donnees: Donnees, python, repos=30, systemd=0):
        d = donnees.base / "bus"
        services, self.bin = d / "services", d / "bin"
        for x in (services, self.bin):
            x.mkdir(parents=True, exist_ok=True)
        self.lances, self.journal = donnees.base / "journal-lances", donnees.base / "journal-erreurs"
        service = (RACINE / "share/dbus-1/services/org.smoky.recherche.service").read_text()
        exe = RACINE / "libexec/smoky/recherche"
        assert "Exec=/usr/libexec/smoky/recherche\n" in service
        (services / "org.smoky.recherche.service").write_text(
            service.replace("Exec=/usr/libexec/smoky/recherche", f"Exec={python} -IB {exe}"))
        for nom in ("smoky-notes", "smoky-planner", "smoky-campus", "smoky-helper"):
            self._outil(nom, FAUX)
        self._outil("systemd-run", FAUX + (f"exit {systemd}\n" if systemd else
                    'while [ "${1#--}" != "$1" ]; do shift; done; exec "$@"\n'))
        conf = d / "session.conf"
        conf.write_text('<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" '
                        '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd"><busconfig><type>session</type>'
                        f'<listen>unix:dir={d}</listen><auth>EXTERNAL</auth><servicedir>{services}</servicedir>'
                        '<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/>'
                        '<allow own="*"/></policy></busconfig>')
        env = {**donnees.env, "PATH": f"{self.bin}:/usr/bin:/bin", "SMOKY_RECHERCHE_BIN": str(self.bin), "LANG": "C.UTF-8",
               "SMOKY_RECHERCHE_REPOS": str(repos), "SMOKY_FAUX_JOURNAL": str(self.lances)}
        self.err = open(self.journal, "wb")
        self.p = subprocess.Popen(["dbus-run-session", f"--config-file={conf}", "--", python, "-Ic", CLIENT], env=env, text=True,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err, cwd=donnees.base)

    def _outil(self, nom, texte):
        (self.bin / nom).write_text(texte)
        (self.bin / nom).chmod(0o755)

    def envoyer(self, *message):
        self.p.stdin.write(json.dumps(message) + "\n")
        self.p.stdin.flush()

    def reponse(self):
        return json.loads(self.p.stdout.readline())

    def brut(self, *message):
        self.envoyer(*message)
        return self.reponse()

    def appel(self, methode, sig="", *args):
        r = self.brut("org.smoky.recherche", "/runner", "org.kde.krunner1", methode, sig, args)
        if "erreur" in r:
            raise RuntimeError(r["erreur"])
        return r

    def match(self, q):
        return self.appel("Match", "(s)", q)["valeur"][0]

    def pid(self):
        """PID du service, ou None s'il ne tourne pas (cette question ne le lance pas)."""
        r = self.brut("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetConnectionUnixProcessID",
                      "(s)", ["org.smoky.recherche"])
        return r["valeur"][0] if "valeur" in r else None

    def fermer(self):
        self.p.stdin.close()
        self.p.wait(timeout=20)
        self.p.stdout.close()
        self.err.close()
        return self.journal.read_text(errors="replace")
