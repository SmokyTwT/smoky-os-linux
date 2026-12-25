"""Le service en Rust fait-il ce que faisaient les programmes Python de la v1.26 (tests/session/anciens/v1_26) ? Chaque règle est
rejouée dans les deux sur des situations tirées au hasard, puis les deux vrais services sur la même suite d'états de smokyd.
Un essai raté donne sa graine. GRAINE=$RANDOM : d'autres situations ; TIRAGES=<n> : plus de situations.
    python3 -m unittest discover -s tests/session
"""
import contextlib, importlib, io, json, os, random, shutil, sys, tempfile, time, unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

ICI = Path(__file__).resolve().parent
ANCIENS = ICI / "anciens/v1_26"
sys.path[:0] = [str(ICI), str(ICI.parent / "notify"), str(ANCIENS)]
import pont  # noqa: E402
from pont import SYSTEME, Pont  # noqa: E402
ANCIEN_PLANNER = str(ICI.parent / "planner/ancien")                    # l'ancien Planner complet (Python), figé
sys.path.insert(0, ANCIEN_PLANNER)
sys.path.insert(0, str(SYSTEME / "usr/libexec/smoky-helper"))        # l'ancien smoky_auto se charge par son chemin
from test_avis_repetes import Scene  # noqa: E402
from test_session_auto import WPCTL  # noqa: E402

GRAINE = int(os.environ.get("GRAINE", "1227"))                   # fixe : la construction ne dépend jamais du hasard
TIRAGES = float(os.environ.get("TIRAGES", "1"))
os.environ["SMOKY_PLANNER_LIB"] = ANCIEN_PLANNER


def ancien(nom):
    """Un module de la v1.26, chargé à neuf dans l'environnement du moment."""
    for m in ("smoky_notify", "smoky_auto", "reminders", "campus", "reseau"):
        sys.modules.pop(m, None)
    with mock.patch.object(sys, "path", [str(ANCIENS), *(p for p in sys.path if p != str(ANCIENS))]):
        m = importlib.import_module(nom)
    assert Path(m.__file__).parent == ANCIENS, m.__file__
    return m


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        for cote in ("a", "b"):
            for n in ("cfg/smoky", "etat/smoky", "session", "planner", "bin"):
                (self.d / cote / n).mkdir(parents=True)
        self.pont = Pont()
        self.addCleanup(self.pont.fermer)

    def env(self, cote, **plus):
        d = self.d / cote
        return mock.patch.dict(os.environ, {
            "HOME": str(d), "XDG_CONFIG_HOME": str(d / "cfg"), "XDG_STATE_HOME": str(d / "etat"), "XDG_RUNTIME_DIR": str(d / "session"),
            "SMOKY_PLANNER_DIR": str(d / "planner"), "SMOKY_SYSFS_ROOT": str(self.d), "SMOKY_SCRUB_ETAT": str(self.d / "scrub.json"),
            "PATH": f"{d}/bin:/usr/bin:/bin", **plus})

    def tirages(self, n):
        self.addCleanup(lambda: self._outcome.success or print(f"\nGRAINE={self.graine}", file=sys.stderr))
        for self.graine in range(GRAINE, GRAINE + max(1, int(n * TIRAGES))):
            yield random.Random(self.graine)


def une_date(h, base):
    """Une date plausible, parfois tordue, comme un fichier modifié à la main."""
    d = base + timedelta(minutes=h.choice([0, 0, 15, 30, 45]), hours=h.randrange(-80, 200))
    if h.random() < .06:
        return h.choice(["", "x", "2026-13-01T08:00", None, 7, d.isoformat() + "+02:00", d.date().isoformat(), "2026-02-30", d.isoformat() + "Z"])
    return d.isoformat(timespec=h.choice(["minutes", "seconds"]))


def planning(h, n):
    """Contenu de planner.json ; une fois sur dix, quelque chose n'y est pas du bon type."""
    base = n.replace(minute=0, second=0, microsecond=0)
    sessions = []
    for i in range(h.randrange(0, 14)):
        debut = une_date(h, base)
        try:
            fin = (datetime.fromisoformat(debut) + timedelta(minutes=h.choice([-60, 0, 30, 60, 90, 120, 120, 120, 420]))).isoformat()
        except (ValueError, TypeError):
            fin = debut
        s = {"id": f"s{i}", "title": h.choice(["TD Allemand", "Été & <b>", "CM", "é" * 40]), "start": debut, "end": fin,
             "kind": h.choice(["CM", "TD", "TP", "Examen", "Examen", "Autre", ""])}
        if h.random() < .5:
            s["room"] = h.choice(["B204", "", "Amphi <A>"])
        if h.random() < .3:
            s["teacher"] = "M. Dupont"
        if h.random() < .3:
            s["weekly_until"] = h.choice(["", (n + timedelta(days=h.randrange(-5, 60))).date().isoformat(), "2026-99-99"])
            s["exdates"] = [(n + timedelta(days=h.randrange(-3, 9))).date().isoformat() for _ in range(h.randrange(3))]
        sessions.append(s)
    devoirs = [{"id": f"h{i}", "title": f"Exercice {i}", "course": h.choice(["", "Maths"]), "done": h.random() < .2,
                "due": h.choice(["", (n + timedelta(days=h.randrange(-2, 4))).date().isoformat(),
                                 (base + timedelta(hours=h.randrange(-20, 60))).isoformat(timespec="minutes"), "bientôt"])}
               for i in range(h.randrange(0, 9))]
    d = {"format": 1, "reminder_minutes": h.choice([0, 5, 10, 15, 30, 60]), "sessions": sessions, "homework": devoirs, "sources": []}
    if h.random() < .1:
        d[h.choice(["sessions", "homework", "sources", "reminder_minutes"])] = h.choice([None, "x", 3, {}, [1], "", [{"id": 1}], True, " 20 ", 12.7])
    if h.random() < .05:
        del d[h.choice(list(d))]
    return d


class Planner(Base):
    def poser(self, h, n):
        d = planning(h, n)
        t = json.dumps(d)
        principal = h.choice([t] * 12 + ["", "{", "[]", "null", t[:-3], "[" * 5000])
        for cote in ("a", "b"):
            p = self.d / cote / "planner"
            (p / "planner.json").write_text(principal)
            (p / "planner.json.bak").write_text(t)
        return d

    def test_rappels_de_cours_partiels_et_devoirs(self):
        """Une semaine par tirage, à des heures croissantes, ce qui a été envoyé étant retenu d'un passage à l'autre."""
        r = ancien("reminders")
        from smoky_planner import model as m
        for h in self.tirages(120):
            n = datetime(2026, h.choice([3, 10, 12]), h.randrange(20, 29), h.randrange(24), h.randrange(60))
            self.poser(h, n)
            sa, sb = {}, {}
            for _ in range(25):
                n += timedelta(minutes=h.choice([1, 5, 14, 30, 60, 240]), seconds=h.randrange(60))
                with self.env("a", SMOKY_PLANNER_NOW=n.isoformat()):
                    va = []
                    p = m.Planner()
                    p.reminder_minutes = min(max(p.reminder_minutes, 0), 1440)
                    try:
                        with mock.patch.object(r.subprocess, "run", lambda argv, **k: va.append(argv[-2:] + [argv[6]])):
                            cles = r.check(p, sa)
                    except (ValueError, TypeError, AttributeError):
                        break                                    # l'ancien service s'arrêtait là : une seule séance abîmée suffisait
                with self.env("b", SMOKY_PLANNER_NOW=n.isoformat()):
                    messages, sb = self.pont("rappels", sb)
                self.assertEqual([x[0] for x in messages], cles, n)
                self.assertEqual([x[1:] for x in messages], va, n)
                self.assertEqual(sb, sa, n)

    def test_reveil_juste_avant_chaque_rappel(self):
        """Dormir jusqu'au prochain rappel annoncé ne fait rien manquer : regardé chaque minute, rien ne part entre-temps."""
        for h in self.tirages(25):
            n = datetime(2026, 12, 8, h.randrange(24), h.randrange(60))
            self.poser(h, n)
            with self.env("b", SMOKY_PLANNER_NOW=n.isoformat()):
                _, sent = self.pont("rappels", {})
                prochain = self.pont("prochain")
            fin = min(datetime.fromisoformat(prochain) if prochain else datetime.max, datetime.combine(n.date(), datetime.max.time()))
            while (n := n + timedelta(minutes=1)) < fin:         # le changement de jour réveille aussi (état de smokyd)
                with self.env("b", SMOKY_PLANNER_NOW=n.isoformat()):
                    messages, sent = self.pont("rappels", sent)
                self.assertEqual(messages, [], n)

    def test_seances_et_periodes(self):
        for h in self.tirages(40):
            self.poser(h, datetime.now())
            with self.env("a"):
                a = ancien("smoky_auto")
                minutes, liste = a.lire_seances()
            with self.env("b"):
                nouveaux, nouvelle = self.pont.lire_seances()
                self.assertEqual(sorted(nouvelle), sorted(liste))
                if liste:                                        # sans séance, le délai du rappel ne sert à rien
                    self.assertEqual(nouveaux, minutes)
                self.assertEqual(self.pont.periodes(liste), a.periodes(liste))

    def test_agenda_a_relire(self):
        """La règle appliquée aussi par le programme lancé (smoky-planner --actualiser)."""
        from smoky_planner import reminders
        n = datetime(2026, 12, 8, 8, 30)
        for h in self.tirages(150):
            fuseau = h.choice(["Europe/Paris", "Asia/Tokyo", "America/Sao_Paulo", "UTC", "Asia/Kolkata", "Australia/Lord_Howe"])
            importe = h.choice(["", "x", (n - timedelta(minutes=h.randrange(-900, 1500))).isoformat(timespec="minutes"), "2031-01-01T00:00"])
            fuseaux = h.choice([None, {}, {"s": "-3600 CET/CEST"}, {"s": "-32400 JST/JST"}, {"s": 3}, {"t": "x"}, []])
            f = self.d / "b/planner/semaine.json"
            f.write_text(json.dumps({"fuseaux": fuseaux}) if fuseaux is not None else "{")
            with self.env("b", TZ=fuseau, SMOKY_PLANNER_NOW=n.isoformat()):
                time.tzset()
                src = mock.Mock(id="s", last_import=importe)
                try:
                    attendu = reminders.a_actualiser(src, n)
                    self.assertEqual(self.pont("due", "s", importe), attendu, (fuseau, importe, fuseaux))
                    self.assertEqual(self.pont("fuseau"), reminders.changements.fuseau())
                finally:
                    os.environ.pop("TZ", None)
        time.tzset()

    def test_reseau(self):
        from smoky_planner import reseau
        zero = "0" * 32
        for h in self.tirages(60):
            net = self.d / "proc/net"
            net.mkdir(parents=True, exist_ok=True)
            (net / "route").write_text("Iface Destination Gateway Flags\n" + "\n".join(
                h.choice(["wlan0 00000000 0101A8C0 0003", "wlan0 0001A8C0 00000000 0001", "x", "wlan0 00000000 0 0002"])
                for _ in range(h.randrange(3))) + h.choice(["", "\nw 00000000 0 zz"]))      # en dernier : l'ancien arrêtait sa lecture là
            (net / "ipv6_route").write_text("\n".join(
                h.choice([f"{zero} 00 {zero} 00 fe80 00000400 1 0 3 wlan0", f"{zero} 00 {zero} 00 {zero} ffffffff 1 0 2 lo", "court"])
                for _ in range(h.randrange(3))))
            f = self.d / "b/bin/busctl"
            f.write_text("#!/bin/sh\n" + h.choice([f"echo 'u {h.randrange(5)}'; echo 'u {h.randrange(5)}'", "exit 1", "echo x", "echo 'u 4'"]))
            f.chmod(0o755)
            pause = self.d / "b/session/smoky-notify/pause"
            pause.parent.mkdir(exist_ok=True)
            pause.touch() if h.random() < .2 else pause.unlink(missing_ok=True)
            with self.env("b", SMOKY_PROC=str(self.d / "proc")):
                self.assertEqual(pont.Reseau(self.pont)(), reseau.Reseau()())


class Regles(Base):
    def test_interrupteurs(self):
        """Réglages lus par le service et par SMOKY Helper (smoky_auto.py, encore en Python)."""
        sys.modules.pop("smoky_auto", None)
        with mock.patch.object(sys, "path", [str(SYSTEME / "usr/libexec/smoky-helper"), *sys.path]):
            actuel = importlib.import_module("smoky_auto")
        sys.modules.pop("smoky_auto", None)
        f = self.d / "b/cfg/smoky/auto.json"
        for h in self.tirages(80):
            f.write_text(h.choice(["", "{", "[]", "3"] + [json.dumps({c: h.choice([True, False, "oui", "non", None, 0, 1, 0.0, [], {}, ""])
                                                                       for c in ("jeu", "cours", "son", "ecran", "autre") if h.random() < .7})] * 9))
            with self.env("b"):
                voulu = {**actuel.reglages(), "son": actuel.son_voulu(), "ecran": actuel.ecran_voulu()}
                self.assertEqual(self.pont("reglages"), voulu, f.read_text())

    def test_avis_et_chaleur(self):
        """Mémoire des avis et alerte du ventilateur, seconde par seconde, avec relances et trous."""
        d = self.d / "sys/class/hwmon/hwmon3"
        d.mkdir(parents=True)
        (d / "name").write_text("asus\n"); (d / "fan1_label").write_text("cpu_fan\n")
        for h in self.tirages(40):
            for cote in ("a", "b"):
                (self.d / cote / "session/smoky-notify.json").unlink(missing_ok=True)
            t, i = 1000.0, 0
            with self.env("a"):
                m = ancien("smoky_notify"); avis = m.Avis(); c = m.Chaleur(avis)
            with self.env("b"):
                nouvelle = pont.Chaleur(self.pont)
            tours, temp = 0, 90
            for _ in range(150):
                t += h.choice([1, 3, 3, 3, 10, 14, 16, 31]); i += h.random() < .95
                if h.random() < .06:
                    tours = h.choice([0, 0, 3000, ""])
                if h.random() < .1:
                    temp = h.choice([40, 59, 60, 79, 80, 84.9, 85, 92, 96, None, "x", True])
                (d / "fan1_input").write_text(f"{tours}\n")
                st = {"time": i, "cpu_temp_c": temp, "helper": h.choice([{"fans": "auto", "fan_curves": True}] * 9 + [{"fans": "usine", "fan_curves": True}, None])}
                if temp is True:
                    continue                                     # vaut 1 pour Python : sans intérêt
                cle, present = h.choice(["xg", "relache", "beast"]), h.choice([True, False, False, None])
                horloge = lambda: t
                with self.env("a"), mock.patch.object(time, "monotonic", horloge):
                    va = [c.passer(st), avis.debut(cle, present)]
                with self.env("b"), mock.patch.object(self.pont.time, "monotonic", horloge):
                    vb = [nouvelle.passer(st), self.pont("debut", cle, present)]
                self.assertEqual(vb, va, (t, st))
                fa, fb = (self.d / x / "session/smoky-notify.json" for x in ("a", "b"))
                self.assertEqual(fb.exists() and json.loads(fb.read_text()), fa.exists() and json.loads(fa.read_text()))

    def test_sauvegarde_et_disque(self):
        for h in self.tirages(60):
            n = datetime.now().astimezone()
            date_ = lambda: h.choice(["?", None, 3] + [(n - timedelta(days=h.randrange(0, 40), hours=h.randrange(24))).isoformat(timespec="seconds")] * 9)
            contenus = {"etat/smoky/sauvegarde.json": {"reussie": {"quand": date_()}}, "etat/smoky/sauvegarde-documents.json": {"reussie": {"quand": date_()}},
                        "cfg/smoky/sauvegarde-documents.json": {"dossiers": h.choice([[], ["images"], None])},
                        "etat/smoky/sauvegarde-rappel.json": {"rappel": {"quand": date_()}}}
            contenus = {f: c for f, c in contenus.items() if h.random() < .8}
            (self.d / "scrub.json").write_text(json.dumps(h.choice([{}, {"fini": None}, {"fini": {"quand": h.choice("abc"), "erreurs": h.choice([0, 0, 4, None]),
                                                                                                  "perdus": h.choice([0, 2])}}])))
            vus = []
            occupe = h.random() < .2
            for cote in ("a", "b"):
                for f in ("etat/smoky/sauvegarde.json", "etat/smoky/sauvegarde-documents.json", "cfg/smoky/sauvegarde-documents.json", "etat/smoky/sauvegarde-rappel.json"):
                    (self.d / cote / f).unlink(missing_ok=True)
                    if f in contenus:
                        (self.d / cote / f).write_text(json.dumps(contenus[f]))
                t, dits = [1000.0], []
                with self.env(cote), mock.patch.object(time, "monotonic", lambda: t[0]):
                    m = ancien("smoky_notify") if cote == "a" else self.pont
                    r = m.RappelSauvegarde() if cote == "a" else pont.RappelSauvegarde(m)
                    for _ in range(6):
                        t[0] += 1000
                        dits.append(r.passer(lambda: occupe))
                    dits.append(m.erreurs_disque()); dits.append(m.erreurs_disque())
                vus.append(dits)
            self.assertEqual(vus[1], vus[0], contenus)

    def test_fond_theme_ecran_de_verrouillage(self):
        noms = ["SmokyLiquide", "SmokyLiquideBeast", "Smoky", "SmokyBraise", "SmokyFumee", "Next"]
        for cote in ("a", "b"):
            for n in ("plasma-apply-wallpaperimage", "plasma-apply-desktoptheme", "kwriteconfig6"):
                f = self.d / cote / "bin" / n
                f.write_text(f'#!/bin/sh\necho "{n} $*" >> {self.d}/{cote}/log\n'); f.chmod(0o755)
        for h in self.tirages(60):
            image = lambda: h.choice(["file:///usr/share/wallpapers/{}/", "/usr/share/wallpapers/{}/contents/images/1.jpg", "file:///usr/share/wallpapers/{}",
                                      "file:///home/s/{}.jpg"]).format(h.choice(noms))
            fichiers = {"plasma-org.kde.plasma.desktop-appletsrc": "".join(
                            f"[Containments][{i}][Wallpaper][org.kde.image][General]\n{h.choice(['Image=', 'Image=', 'Autre='])}{image()}\n\n[X]\nImage=z\n"
                            for i in range(h.randrange(4))),
                        "kscreenlockerrc": f"[Greeter][Wallpaper][org.kde.image][General]\nImage={image()}\n[Daemon]\nAutolock=true\n",
                        "plasmarc": h.choice(["", "[Theme]\nname=smoky\n", "[Theme]\nname=smoky-braise\n", "[Theme]\nname=breeze\n", "[Autre]\nname=x\n"])}
            fichiers = {f: c for f, c in fichiers.items() if h.random() < .85}
            mode, vus = h.choice(["SILENT", "SECTEUR", "BEAST"]), []
            for cote in ("a", "b"):
                (self.d / cote / "log").unlink(missing_ok=True)
                for f in ("plasma-org.kde.plasma.desktop-appletsrc", "kscreenlockerrc", "plasmarc"):
                    (self.d / cote / "cfg" / f).unlink(missing_ok=True)
                    if f in fichiers:
                        (self.d / cote / "cfg" / f).write_text(fichiers[f])
                with self.env(cote):
                    m = ancien("smoky_notify") if cote == "a" else self.pont
                    vus.append([bool(m.sync_wallpaper(mode)), m.sync_theme(mode) or None, m.sync_lockscreen(mode) or None,
                                (self.d / cote / "log").read_text() if (self.d / cote / "log").exists() else ""])
            self.assertEqual(vus[1], vus[0], fichiers)


class FauxSilence:
    """Celui de l'ancien programme ; le nouveau a le même, dans session/src/essais.rs."""
    def __init__(self): self.bus, self.plasma, self.journal, self.muet = None, 1, [], False
    def prendre(self, raison):
        if self.muet:
            return False
        self.bus = 1; self.journal.append("pris"); return True
    def rendre(self):
        if self.bus:
            self.bus = None; self.journal.append("rendu")
    def perdu(self): return False
    def _plasma(self): return 1


class Session(Base):
    def test_jeu_cours_son_ecran(self):
        """Une journée par tirage : jeux, cours, chargeur, projecteurs, choix de Smoky dans Plasma, sorties audio qui partent et
        reviennent, réglages changés, service relancé. Même silence, mêmes fichiers, même prochaine échéance."""
        for d in (self.d / "a", self.d / "b"):                   # une seule fois : un enfant peut encore les lancer
            (d / "bin/wpctl").write_text(WPCTL)
            (d / "bin/notify-send").write_text('#!/bin/sh\necho "$5" >> "$SON/avis"\n')
            (d / "bin/systemctl").write_text('#!/bin/sh\necho ConditionResult=yes\n')
            (d / "bin/kscreen-doctor").write_text(f'#!/bin/sh\ncat {self.d}/sorties.json\n')
            for f in (d / "bin").iterdir():
                f.chmod(0o755)
        for h in self.tirages(30):
            jour = date(2027, 1, 12)
            seances = []
            for _ in range(h.randrange(0, 6)):
                b = datetime.combine(jour, datetime.min.time()) + timedelta(minutes=h.randrange(7 * 60, 20 * 60, 15))
                seances.append((b, b + timedelta(minutes=h.choice([60, 90, 120, 120, 400])), h.random() < .85))
            minutes = h.choice([0, 5, 15, 30])
            cotes = {}
            shutil.rmtree(self.d / "sys", True)
            for cote in ("a", "b"):
                d = self.d / cote
                for n in ("etat/smoky", "cfg", "son", "session/smoky-notify"):
                    shutil.rmtree(d / n, True)
                for n in ("etat/smoky", "cfg/smoky", "son"):
                    (d / n).mkdir(parents=True)
                for n in h.sample(["auto-annonce", "auto-annonce-son", "auto-annonce-ecran"], 3)[:2] if cote == "a" else marques:
                    (d / "etat/smoky" / n).touch()
                marques = [p.name for p in (d / "etat/smoky").iterdir()]
                (d / "son/57").write_text("hp 0\n"); (d / "son/60").write_text("hdmi 0\n"); (d / "son/defaut").write_text("57")
            env = lambda c: self.env(c, SON=str(self.d / c / "son"))
            inhibe, t = [True], [5000.0]

            def neufs():
                with env("a"), mock.patch.object(time, "monotonic", lambda: t[0]):
                    sn = ancien("smoky_notify")
                    a = sn.smoky_auto.Auto(lambda: inhibe[0], sn.sorties)
                    a.silence, a.minutes, a.seances, a._relire = FauxSilence(), minutes, seances, lambda n: None
                    cotes["a"] = (a, sn.smoky_auto)
                with env("b"), mock.patch.object(time, "monotonic", lambda: t[0]):
                    b = pont.Auto(self.pont, lambda: inhibe[0])
                    b.minutes, b.seances = minutes, seances
                    cotes["b"] = b
            neufs()
            n, i = datetime.combine(jour, datetime.min.time()) + timedelta(hours=7), 0
            st = {"on_ac": True, "mode": "SECTEUR"}
            for _ in range(90):
                p = h.choice([1, 5, 9, 20, 45, 60, 300, 900])
                n += timedelta(seconds=p); t[0] += p if h.random() < .9 else 1       # le reste du temps en veille
                des = h.random()
                deux = lambda f: [f(self.d / c) for c in ("a", "b")]
                if des < .12: st["game"] = {"active": h.random() < .5}
                elif des < .2: st["on_ac"] = not st["on_ac"]
                elif des < .25: st["mode"] = h.choice(["BEAST", "SECTEUR", "SILENT"])
                elif des < .3: inhibe[0] = h.choice([True, False, None])
                elif des < .36:
                    r = json.dumps({c: h.random() < .8 for c in ("jeu", "cours", "son", "ecran")})
                    deux(lambda d: (d / "cfg/smoky/auto.json").write_text(r))
                elif des < .46:
                    e = self.d / "sys/class/drm/card1-HDMI-A-1"; e.mkdir(parents=True, exist_ok=True)
                    (e / "edid").write_bytes(h.choice([b"salle", b"amphi", b""])); (e / "status").write_text(h.choice(["connected\n", "connected\n", "disconnected\n"]))
                    interne = h.random() < .5
                    (self.d / "sorties.json").write_text(h.choice(["", json.dumps({"outputs": [
                        {"name": "eDP-1", "connected": True, "enabled": interne, "priority": h.choice([1, 2]), "replicationSource": h.choice([0, 0, 2])},
                        {"name": "HDMI-A-1", "connected": True, "enabled": True, "priority": h.choice([1, 2, 0])}]})] + ["{}"]))
                    deux(lambda d: ((d / "cfg/kwinoutputconfig.json").write_text(str(i)), os.utime(d / "cfg/kwinoutputconfig.json", (i, i))))
                elif des < .5: deux(lambda d: (d / "son/57").exists() and (d / "son/57").write_text("hp 0\n"))
                elif des < .53: deux(lambda d: (d / "son/57").exists() and (d / "son/57").rename(d / "son/88"))
                elif des < .56: s = h.choice(["57", "60", "88"]); deux(lambda d: (d / "son/defaut").write_text(s))
                elif des < .6:
                    panne = h.random() < .5
                    deux(lambda d: (d / "son/panne").touch() if panne else (d / "son/panne").unlink(missing_ok=True))
                elif des < .62: neufs()
                i += h.random() < .95
                etat = {} if h.random() < .05 else {**st, "time": i}
                (a, module), b = cotes["a"], cotes["b"]
                muet = h.random() < .1
                a.silence.muet = muet
                with env("a"), mock.patch.object(time, "monotonic", lambda: t[0]), \
                     mock.patch.object(module, "datetime", mock.Mock(now=lambda: n)), mock.patch.object(module, "reprendre", lambda d: None), \
                     contextlib.redirect_stdout(io.StringIO()):
                    ea = a.passer(dict(etat))
                if not etat and a.jeu:       # écart voulu : smokyd disparu en jeu, le service se réveille seul à la fin des 30 s
                    ea = min(30 - (t[0] - a.vu), ea or 1e9)
                with env("b"), mock.patch.object(time, "monotonic", lambda: t[0]), mock.patch.object(self.pont, "datetime", mock.Mock(now=lambda: n)):
                    b.muet = muet
                    eb = b.passer(etat)
                ici = f"{n:%H:%M:%S} {etat} {seances} {minutes}"
                self.assertEqual((b.pris, b.journal, b.jeu, b.essais), (a.silence.bus is not None, a.silence.journal, a.jeu, a.essais), ici)
                self.assertAlmostEqual(-1 if eb is None else eb, -1 if ea is None else ea, 3, ici)
                va, vb = deux(lambda d: (sorted(p.name for p in (d / "etat/smoky").iterdir()), (d / "session/smoky-notify/pause").exists(),
                                         {p.name: p.read_text() for p in (d / "son").iterdir()},
                                         {p.name: json.loads(p.read_text()) for p in (d / "etat/smoky").glob("*.json")}))
                self.assertEqual(vb, va, ici)


class AncienneScene(Scene):
    COMMANDE = (sys.executable, "-S", str(ANCIENS / "smoky_notify.py"))


class DeuxServices(unittest.TestCase):
    """Les deux vrais services, chacun dans sa session d'essai, reçoivent les mêmes états ; leurs commandes sont comparées."""
    KSCREEN = '''cd {d}
if [ "$1" = -j ]; then [ -e muet ] && exit 1; echo '{{"outputs":[{{"name":"eDP-1","connected":true,"enabled":true,"currentModeId":"'$(cat mode)'","modes":[
{{"id":"1","refreshRate":120.0,"size":1}},{{"id":"2","refreshRate":60.0,"size":1}}]}}]}}'
else echo "${{1##*.}}" > mode; fi'''

    def scene(self, classe):
        s = classe(SMOKY_NOTIFY_REPOS="0", SMOKY_NOTIFY_ECRAN="0", SMOKY_NOTIFY_POLL="30")
        self.addCleanup(s.arreter)
        s.env["PATH"] = f"{s.d}/bin:{os.environ['PATH']}"
        (s.d / "mode").write_text("1")
        s.faux("kscreen-doctor", self.KSCREEN.format(d=s.d))
        s.faux("balooctl6", f'case $1 in status) echo "Indexer state: $(cat {s.d}/baloo 2>/dev/null || echo Idle)";; '
                            f'suspend) echo Suspended > {s.d}/baloo;; resume) rm -f {s.d}/baloo;; esac')
        (s.d / "etat/smoky").mkdir(parents=True)
        (s.d / "etat/smoky/auto-annonce").touch()
        (s.d / "cfg/smoky").mkdir()
        (s.d / "cfg/plasma-org.kde.plasma.desktop-appletsrc").write_text(
            "[Containments][1][Wallpaper][org.kde.image][General]\nImage=file:///usr/share/wallpapers/SmokyLiquide/\n")
        return s

    def test_memes_commandes_pour_les_memes_etats(self):
        for i in range(max(1, int(3 * TIRAGES))):
            g = GRAINE + i
            h = random.Random(g)
            with self.subTest(GRAINE=g):
                deux = [self.scene(AncienneScene), self.scene(Scene)]
                etat = {"mode": "SECTEUR", "on_ac": True}
                for s in deux:
                    s.etat(**etat); s.demarrer()
                vus = [0, 0]
                for _ in range(25):
                    des = h.random()
                    fichier = None
                    if des < .3: etat.update(mode=h.choice(["SILENT", "SECTEUR", "BEAST"]))
                    elif des < .5: etat.update(on_ac=not etat["on_ac"])
                    elif des < .62: etat.update(hint=h.choice(["none", "xg_detected", "beast_released"]), hint_message="Sur batterie…")
                    elif des < .72: etat.update(game={"active": h.random() < .6})
                    elif des < .78: etat.update(egpu_enabled=h.random() < .5)
                    elif des < .84: fichier = ("run/update.json", {"state": h.choice(["ready", "idle"]), "staged": {"digest": h.choice("ab")}})
                    elif des < .88: fichier = ("run/sante.json", {"state": h.choice(["retour", "ok"]), "rate": h.choice("xy")})
                    elif des < .92: fichier = ("cfg/smoky/hz-auto", h.choice(["oui", "non"]))
                    elif des < .95: fichier = ("cfg/smoky/effets-auto", h.choice(["oui", "non"]))
                    else: fichier = ("muet", None) if h.random() < .5 else ("muet", "")
                    for s in deux:
                        if fichier:
                            f = s.d / fichier[0]
                            if fichier[1] is None: f.unlink(missing_ok=True)
                            else: f.write_text(fichier[1] if isinstance(fichier[1], str) else json.dumps(fichier[1]))
                        s.etat(attente=0, **etat)
                    for s in deux:
                        s.calme()
                    nouveaux = []
                    for k, s in enumerate(deux):
                        # écart voulu (v1.29) : la fenêtre XG Mobile est « smoky-helper --xg », plus un script à elle seule
                        l = [x.replace(str(s.d), "").replace("fenetre --xg", "fenetre") for x in s.appels()]
                        neufs = sorted(l[vus[k]:]); vus[k] = len(l)
                        if (s.d / "muet").exists() or fichier and fichier[0] == "muet":
                            # KWin muet : une question par réveil (ECRAN=0), et le noyau groupe ou non deux écritures
                            neufs = [x for x in neufs if x != "kscreen-doctor -j"]
                        nouveaux.append(neufs)
                    self.assertEqual(nouveaux[1], nouveaux[0], (etat, fichier))
                    memoire = [json.loads(p.read_text()) if (p := s.d / "session/smoky-notify.json").exists() else {} for s in deux]
                    self.assertEqual(memoire[1], memoire[0])
                for s in deux:
                    self.assertIsNone(s.p.poll()); s.arreter()

    def test_retour_arriere_et_mise_a_jour_en_pleine_partie(self):
        """L'ancien service reprend ce que le nouveau a laissé (retour arrière ostree), et l'inverse : rien de redit, tout est rendu."""
        for avant, apres in ((Scene, AncienneScene), (AncienneScene, Scene)):
            with self.subTest(apres=apres.__name__):
                s = self.scene(avant)
                s.ecrire("update.json", {"state": "ready", "staged": {"digest": "a"}})
                s.etat("BEAST", egpu_enabled=True, game={"active": True}); s.demarrer(); s.calme()
                self.assertEqual((len(s.avis("Mode BEAST")), len(s.avis("Mise à jour"))), (1, 1))
                self.assertTrue((s.d / "session/smoky-notify/pause").exists())
                s.p.kill(); s.arreter()
                s.COMMANDE = apres.COMMANDE
                s.demarrer(); s.etat("BEAST", egpu_enabled=True, game={"active": True}); s.calme()
                self.assertEqual((len(s.avis("Mode BEAST")), len(s.avis("Mise à jour"))), (1, 1))
                s.etat("SECTEUR"); s.calme()
                self.assertFalse((s.d / "session/smoky-notify/pause").exists())
                self.assertTrue(s.appels("balooctl6 resume"))


if __name__ == "__main__":
    unittest.main()
