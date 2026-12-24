"""La session s'adapte seule en jeu et en cours (smoky_auto.py) : silence demandé à Plasma, tâches de fond reportées,
retour à la normale même après un plantage, choix de Smoky respectés.
Le vrai service tourne contre un faux smokyd, de fausses commandes et, si dbus-daemon est là, un vrai bus D-Bus privé
avec un faux Plasma (org.freedesktop.Notifications : Inhibit lié à la connexion, comme libnotificationmanager).
    python3 -m unittest discover -s tests/notify
"""
import importlib.util, json, os, shutil, signal, subprocess, sys, tempfile, time, unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_avis_repetes import NOTIFY, Scene

AUTO = Path(NOTIFY).with_name("smoky_auto.py")
USR = Path(NOTIFY).parents[2]
PLANNER = str(USR / "lib/smoky-planner")
UNITES = USR / "lib/systemd/user"

PLASMA = '''
import sys
from gi.repository import Gio, GLib
journal, qui, n = sys.argv[1], {}, 0
def note(t): open(journal, "a").write(t + "\\n")
XML = """<node><interface name="org.freedesktop.Notifications">
<method name="Inhibit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/><arg type="u" direction="out"/></method>
<method name="ToutRendre"/>
<property name="Inhibited" type="b" access="read"/></interface></node>"""
def parti(bus, nom):
    if qui.pop(nom, None): note("plasma-rendu")
def appel(bus, client, chemin, iface, methode, args, inv):
    global n
    if methode == "Inhibit":
        n += 1; qui[client] = n; note("plasma-silence " + args.unpack()[0] + " " + args.unpack()[1])
        Gio.bus_watch_name_on_connection(bus, client, Gio.BusNameWatcherFlags.NONE, None, parti)
        inv.return_value(GLib.Variant("(u)", (n,)))
    else:
        qui.clear(); inv.return_value(None)      # Smoky coupe « Ne pas déranger » dans la zone de notification
def lire(*a): return GLib.Variant("b", bool(qui))
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
bus.register_object("/org/freedesktop/Notifications", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], appel, lire, None)
Gio.bus_own_name_on_connection(bus, "org.freedesktop.Notifications", 0, lambda *a: note("plasma-pret"), None)
GLib.MainLoop().run()
'''


def python_gi():
    """Un Python qui a PyGObject (/usr/bin/python3 dans l'image)."""
    for p in ("/usr/bin/python3", shutil.which("python3.12")):
        if p and os.path.exists(p) and subprocess.run([p, "-c", "from gi.repository import Gio"], capture_output=True).returncode == 0:
            return p
    return None


PY_GI = python_gi()
BUS = shutil.which("dbus-daemon")


def seance(debut, fin, kind="CM", i=1, **plus):
    iso = lambda d: d if isinstance(d, str) else d.isoformat()
    return {"id": f"s{i}", "title": "Cours <b>$(reboot)</b>", "kind": kind, "start": iso(debut), "end": iso(fin), **plus}


def poser(dossier, seances, minutes=0):
    dossier.mkdir(exist_ok=True)
    t = dossier / "planner.json.tmp"
    t.write_text(json.dumps({"format": 1, "reminder_minutes": minutes, "sessions": seances, "homework": [], "sources": []}))
    os.replace(t, dossier / "planner.json")


def charger():
    spec = importlib.util.spec_from_file_location("smoky_auto", AUTO)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@unittest.skipUnless(BUS and PY_GI, "dbus-daemon ou PyGObject absent")
class VraiBus(unittest.TestCase):
    JEU = {"game": {"active": True, "name": "Fortnite"}}

    def scene(self, annonce=True, plasma=True):
        s = self.s = Scene()
        self.addCleanup(s.arreter)
        (s.d / "bin/busctl").unlink()
        s.env["SMOKY_PLANNER_LIB"] = PLANNER
        d = subprocess.Popen([BUS, "--session", "--nofork", "--print-address", f"--address=unix:path={s.d}/bus"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(lambda: (d.kill(), d.wait(), d.stdout.close()))
        s.env["DBUS_SESSION_BUS_ADDRESS"] = d.stdout.readline().strip()
        if annonce:
            (s.d / "etat/smoky").mkdir(parents=True)
            (s.d / "etat/smoky/auto-annonce").touch()
        s.faux("balooctl6", f'case $1 in status) echo "Indexer state: $(cat {s.d}/baloo 2>/dev/null || echo Idle)";; '
                            f'suspend) echo Suspended > {s.d}/baloo;; resume) rm -f {s.d}/baloo;; esac')
        if plasma:
            self.plasma()
        return s

    def plasma(self):
        p = subprocess.Popen([PY_GI, "-c", PLASMA, str(self.s.d / "log")], env=self.s.env)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        self.s.attendre(lambda: self.s.appels("plasma-pret"))

    def vu(self, *debuts):
        return [l for l in self.s.appels() if l.startswith(debuts)]

    def silences(self):
        return self.vu("plasma-silence", "plasma-rendu")

    def pause(self):
        return (self.s.d / "session/smoky-notify/pause").exists()

    def test_jeu_silence_et_taches_reportees_puis_rendues(self):
        s = self.scene()
        # systemd a sauté la sauvegarde pendant la pause (horodatage monotone, µs), pas la synchro
        s.faux("systemctl", 'case "$*" in *show*sauvegarde*) echo ConditionResult=no; echo ConditionTimestampMonotonic=9999999999999999;;'
                            ' *show*) echo ConditionResult=yes; echo ConditionTimestampMonotonic=9999999999999999;; esac')
        s.etat(); s.demarrer()
        self.assertEqual((self.silences(), self.pause()), ([], False))
        s.etat(**self.JEU)
        s.attendre(lambda: self.silences() and s.appels("balooctl6 suspend")); s.calme()
        self.assertEqual(self.silences(), ["plasma-silence smoky-helper Jeu en cours"])
        self.assertTrue(self.pause())
        s.etat(battery={"percent": 61, "status": "Full"}, **self.JEU); s.calme()      # rien de refait à chaque état
        s.etat()
        s.attendre(lambda: s.appels("balooctl6 resume")); s.calme()
        self.assertEqual(self.silences(), ["plasma-silence smoky-helper Jeu en cours", "plasma-rendu"])
        self.assertFalse(self.pause())
        self.assertEqual(s.appels("systemctl --user start"), ["systemctl --user start --no-block smoky-sauvegarde.service"])
        self.assertEqual(self.vu("balooctl6 s", "balooctl6 r")[-2:], ["balooctl6 status", "balooctl6 resume"])
        self.assertEqual(len(s.appels("balooctl6 suspend")), 1)
        self.assertEqual(s.avis(), [])

    def test_jeu_ne_touche_pas_a_une_frequence_deja_posee(self):
        """120 Hz est déjà le taux sur secteur : un taux choisi depuis dans les réglages de KDE n'est pas repris."""
        s = self.scene()
        s.faux("kscreen-doctor", '[ "$1" = -j ] && echo \'{"outputs":[{"name":"eDP-1","connected":true,"enabled":true,'
               '"currentModeId":"1","modes":[{"id":"1","refreshRate":120.0,"size":1}]}]}\'')
        s.etat(); s.demarrer()
        avant = s.appels("kscreen-doctor")
        s.etat(**self.JEU); s.attendre(self.silences); s.calme()
        self.assertEqual(s.appels("kscreen-doctor"), avant)

    def test_jeu_retente_120_hz_s_il_n_avait_pas_pu_etre_pose(self):
        s = self.scene()            # faux kscreen-doctor muet : écran illisible
        s.etat(); s.demarrer()
        avant = len(s.appels("kscreen-doctor"))
        s.etat(**self.JEU); s.calme()
        self.assertEqual(len(s.appels("kscreen-doctor")), avant + 1)

    def test_plantage_en_jeu_plasma_rend_seul_et_la_relance_remet_tout(self):
        s = self.scene()
        s.etat(**self.JEU); s.demarrer(); s.attendre(self.silences); s.calme()
        s.p.send_signal(signal.SIGKILL); s.arreter()
        s.attendre(lambda: "plasma-rendu" in self.silences())
        self.assertEqual(len(self.silences()), 2)
        self.assertTrue(self.pause())                       # RuntimeDirectoryPreserve=restart
        s.demarrer(); s.attendre(lambda: len(self.silences()) == 3); s.calme()      # jeu toujours là
        self.assertEqual(len(self.silences()), 3)
        self.assertEqual(s.appels("balooctl6 resume"), [])
        s.p.send_signal(signal.SIGKILL); s.arreter()
        s.etat(); s.demarrer()                              # jeu fini pendant l'arrêt
        s.attendre(lambda: s.appels("balooctl6 resume")); s.calme()
        self.assertFalse(self.pause())
        self.assertTrue(s.appels("balooctl6 resume"))
        self.assertEqual(len(self.silences()), 4)

    def test_indexation_suspendue_par_smoky_reste_suspendue(self):
        s = self.scene()
        s.etat(); s.demarrer()
        (s.d / "baloo").write_text("Suspended")
        rendu = len(s.appels("balooctl6 resume"))
        s.etat(**self.JEU); s.attendre(self.silences); s.calme()
        s.etat(); s.attendre(lambda: "plasma-rendu" in self.silences()); s.calme()
        self.assertEqual(len(s.appels("balooctl6 resume")), rendu)

    def test_chargeur_rebranche_pendant_le_jeu(self):
        """L'indexation, en pause sur batterie, ne repart qu'à la fin du jeu."""
        s = self.scene()
        s.etat("SILENT", on_ac=False); s.demarrer()
        s.etat("SILENT", on_ac=False, **self.JEU); s.calme()
        s.etat(**self.JEU); s.calme()
        self.assertEqual(s.appels("balooctl6 resume"), [])
        s.etat(); s.attendre(lambda: s.appels("balooctl6 resume"))
        self.assertEqual(len(s.appels("balooctl6 resume")), 1)

    def test_ancien_smokyd_sans_cle_game(self):
        s = self.scene()
        s.etat(); s.demarrer()
        for g in (None, [], {}, {"active": "oui"}, {"active": False}):
            s.etat(game=g)
        self.assertEqual((self.silences(), self.pause()), ([], False))

    def test_interrupteur_coupe_en_plein_jeu(self):
        """Aucun nouvel état de smokyd : c'est l'écriture d'auto.json qui réveille le service."""
        s = self.scene()
        (s.d / "cfg/smoky").mkdir()
        s.etat(**self.JEU); s.demarrer(); s.attendre(self.silences)
        subprocess.run([sys.executable, str(AUTO), "jeu", "non"], env=s.env, check=True, capture_output=True)
        s.attendre(lambda: len(self.silences()) == 2 and not self.pause(), 5)
        self.assertEqual(self.silences()[-1], "plasma-rendu")
        self.assertFalse(self.pause())

    def test_cours_commence_et_finit_a_l_heure_sans_reveil_entre_deux(self):
        s = self.scene()
        n = datetime.now()
        debut, fin = n + timedelta(seconds=4), n + timedelta(seconds=9)
        poser(s.d / "planner", [seance(debut, fin, "TD")])
        s.etat("SILENT", on_ac=False); s.demarrer()
        self.assertEqual(self.silences(), [])
        s.attendre(self.silences, 6)
        self.assertLess(abs((datetime.now() - debut).total_seconds()), 1.5)
        self.assertEqual(self.silences(), ["plasma-silence smoky-helper Cours en ce moment (SMOKY Planner)"])
        s.attendre(self.pause, 2)
        self.assertTrue(self.pause())
        time.sleep(0.5)
        reveils = lambda: int(Path(f"/proc/{s.p.pid}/status").read_text().split("\nvoluntary_ctxt_switches:")[1].split()[0])
        a = reveils(); time.sleep(2)
        self.assertEqual(reveils() - a, 0)
        s.attendre(lambda: len(self.silences()) == 2 and not self.pause(), 8)
        self.assertLess(abs((datetime.now() - fin).total_seconds()), 1.5)
        self.assertFalse(self.pause())
        self.assertNotIn("reboot", "\n".join(s.appels()))

    def test_cours_sur_secteur_sauvegarde_permise(self):
        s = self.scene()
        n = datetime.now()
        s.etat(); s.demarrer()
        poser(s.d / "planner", [])                          # le dossier de Planner apparaît, puis un cours y est ajouté
        s.etat()
        poser(s.d / "planner", [seance(n - timedelta(minutes=5), n + timedelta(hours=1), "Examen")])
        s.attendre(self.silences, 5)
        self.assertEqual((len(self.silences()), self.pause()), (1, False))
        s.etat("SILENT", on_ac=False); s.calme()
        self.assertTrue(self.pause())
        s.etat(); s.calme()
        self.assertFalse(self.pause())
        self.assertEqual(len(self.silences()), 1)

    def test_premiere_fois_annonce_unique_puis_silence(self):
        s = self.scene(annonce=False)
        s.etat(**self.JEU); s.demarrer()
        s.attendre(lambda: s.avis("Silence en jeu et en cours"))
        self.assertEqual(self.silences(), [])               # le temps de le lire
        self.assertIn("SMOKY Helper, carte « Automatique »", s.avis("Silence")[0])
        s.attendre(self.silences, 12)
        self.assertEqual(len(self.silences()), 1)
        s.arreter(); s.demarrer(); s.attendre(lambda: len(self.silences()) == 3); s.calme()
        self.assertEqual(len(s.avis("Silence")), 1)

    def test_plasma_pas_encore_pret(self):
        s = self.scene(plasma=False)
        s.etat(**self.JEU); s.demarrer()
        self.assertEqual(self.silences(), [])
        self.plasma()
        s.attendre(self.silences, 12)
        self.assertEqual(len(self.silences()), 1)

    def test_smokyd_relance_en_jeu_rien_ne_clignote(self):
        s = self.scene()
        s.etat(**self.JEU); s.demarrer(); s.attendre(self.silences)
        (s.d / "run/state.json").unlink(); time.sleep(0.4)
        s.etat(**self.JEU); s.calme()
        self.assertEqual(len(self.silences()), 1)

    def test_plasma_relance_pendant_un_jeu_ou_un_cours(self):
        """plasmashell planté puis relancé : il a oublié le silence, alors que notre connexion D-Bus est toujours ouverte."""
        s = self.scene(plasma=False)
        s.env["SMOKY_AUTO_VERIFIER"] = "0"
        p = subprocess.Popen([PY_GI, "-c", PLASMA, str(s.d / "log")], env=s.env)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        s.attendre(lambda: s.appels("plasma-pret"))
        s.etat(**self.JEU); s.demarrer(); s.attendre(self.silences)
        s.etat(**self.JEU); s.calme()
        self.assertEqual(len(self.silences()), 1)
        p.kill(); p.wait()
        self.plasma()
        s.attendre(lambda: len(s.appels("plasma-pret")) == 2)
        s.etat(**self.JEU)
        s.attendre(lambda: len(self.silences()) == 2, 12); s.calme()
        self.assertEqual(self.silences(), ["plasma-silence smoky-helper Jeu en cours"] * 2)

    def test_inhibited_de_plasma_lu_comme_le_vrai(self):
        """Silence rendu par Smoky depuis Plasma : la lecture « Inhibited » le voit."""
        s = self.scene()
        s.etat(**self.JEU); s.demarrer(); s.attendre(self.silences)
        lire = f"import sys; sys.path.insert(0, {str(Path(NOTIFY).parent)!r}); import smoky_notify as m; print(m.inhibe())"
        dit = lambda: subprocess.run([sys.executable, "-c", lire], env=s.env, capture_output=True, text=True).stdout.strip()
        self.assertEqual(dit(), "True")
        subprocess.run(["busctl", "--user", "call", "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                        "org.freedesktop.Notifications", "ToutRendre"], env=s.env, check=True)
        self.assertEqual(dit(), "False")


class FauxSilence:
    def __init__(self):
        self.bus, self.journal = None, []

    def prendre(self, raison):
        self.bus = 1; self.journal.append("pris"); return True

    def rendre(self):
        if self.bus:
            self.bus = None; self.journal.append("rendu")

    def perdu(self):
        return False


WPCTL = """#!/bin/sh
# faux PipeWire : un fichier par sortie (son nom, « 1 » = coupée) ; « defaut » donne le numéro de la sortie par défaut
cd "$SON" || exit 1
echo "$*" >> log
[ -e panne ] && exit 2
case $2 in @*) n=$(cat defaut);; *) n=$2;; esac
[ "$1" = status ] && { for f in [0-9]*; do echo " │  *   $f. $(cut -d' ' -f1 $f)   [vol: 0.45]"; done; exit; }
[ -e "$n" ] || exit 3
read nom coupee < "$n"
case $1 in
 inspect) printf 'id %s, type PipeWire:Interface:Node\\n    device.api = "alsa"\\n  * node.name = "%s"\\n' "$n" "$nom";;
 get-volume) [ "$coupee" = 1 ] && echo "Volume: 0.45 [MUTED]" || echo "Volume: 0.45";;
 set-mute) echo "$nom $3" > "$n";;
esac
"""


class Horloge(datetime):
    ici = datetime(2027, 1, 12, 9, 0)

    @classmethod
    def now(cls, tz=None):
        return cls.ici


class Logique(unittest.TestCase):
    """Auto.passer à des heures choisies, avec les vraies séances lues par le modèle de Planner."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        # SMOKY_SYSFS_ROOT : sans lui, un écran branché à la machine qui teste (vu sur GitHub) changeait les échéances
        env = {"HOME": str(self.d), "XDG_CONFIG_HOME": str(self.d / "cfg"), "XDG_STATE_HOME": str(self.d / "etat"),
               "XDG_RUNTIME_DIR": str(self.d), "SMOKY_SYSFS_ROOT": str(self.d), "SMOKY_PLANNER_DIR": str(self.d / "planner"),
               "SMOKY_PLANNER_LIB": PLANNER}
        p = mock.patch.dict(os.environ, env); p.start(); self.addCleanup(p.stop)
        os.environ.pop("SMOKY_PLANNER_NOW", None)
        (self.d / "etat/smoky").mkdir(parents=True)
        (self.d / "etat/smoky/auto-annonce").touch()
        self.m = charger()
        self.inhibe = True
        self.a = self.m.Auto(lambda: self.inhibe)
        self.a.silence = FauxSilence()

    def seances(self, liste, minutes=0):
        """Les séances sont lues à la date du jour choisi : le modèle travaille par dates, la lecture est faite ici."""
        self.a.minutes = minutes
        self.a.seances = [(datetime.fromisoformat(b), datetime.fromisoformat(e), k in self.m.COURS) for b, e, k in liste]
        self.a._relire = lambda n: None

    def a_l_heure(self, h, **st):
        Horloge.ici = datetime.fromisoformat(f"2027-01-12T{h}")
        with mock.patch.object(self.m, "datetime", Horloge), mock.patch.object(self.m, "reprendre", lambda d: None):
            return self.a.passer({"on_ac": True, **st})

    def pris(self):
        return self.a.silence.bus is not None

    def test_rappel_du_cours_suivant_passe(self):
        self.seances([("2027-01-12T08:00", "2027-01-12T10:00", "CM"), ("2027-01-12T10:00", "2027-01-12T12:00", "TD")], 15)
        self.assertAlmostEqual(self.a_l_heure("07:50:00"), 600, 0)
        self.assertFalse(self.pris())
        self.assertAlmostEqual(self.a_l_heure("08:00:00"), 6300, 0)     # 9 h 45 : rappel du TD
        self.assertTrue(self.pris())
        self.assertAlmostEqual(self.a_l_heure("09:45:00"), 45, 0)
        self.assertFalse(self.pris())
        self.a_l_heure("09:45:45"); self.assertTrue(self.pris())
        self.a_l_heure("10:00:00"); self.assertTrue(self.pris())        # cours enchaînés : pas de coupure
        self.assertIsNone(self.a_l_heure("12:00:00"))
        self.assertFalse(self.pris())
        self.assertEqual(self.a.silence.journal, ["pris", "rendu", "pris", "rendu"])

    def test_pas_de_trou_en_jeu(self):
        self.seances([("2027-01-12T08:00", "2027-01-12T10:00", "CM"), ("2027-01-12T10:15", "2027-01-12T12:00", "TD")], 30)
        self.a_l_heure("09:00:00", game={"active": True})
        self.a_l_heure("09:45:01", game={"active": True})
        self.assertEqual(self.a.silence.journal, ["pris"])

    def test_silence_rendu_par_smoky_pas_remis_apres_le_rappel(self):
        self.seances([("2027-01-12T08:00", "2027-01-12T10:00", "CM"), ("2027-01-12T10:00", "2027-01-12T12:00", "TD"),
                      ("2027-01-12T14:00", "2027-01-12T15:00", "TP")], 15)
        self.a_l_heure("08:00:00")
        self.inhibe = False                                             # coupé dans la zone de notification de Plasma
        for h in ("09:45:00", "09:46:00", "11:00:00"):
            self.a_l_heure(h); self.assertFalse(self.pris())
        self.a_l_heure("12:30:00"); self.inhibe = True
        self.a_l_heure("14:00:00"); self.assertTrue(self.pris())        # cours suivant : de nouveau automatique

    def test_seul_un_vrai_cours_coupe(self):
        for genre, fin, attendu in (("Autre", "10:00", False), ("CM", "10:00", True), ("TP", "10:00", True), ("Examen", "13:59", True),
                                    ("CM", "15:01", False), ("CM", "08:00", False), ("CM", "07:00", False)):
            with self.subTest(genre=genre, fin=fin):
                self.seances([("2027-01-12T08:00", f"2027-01-12T{fin}", genre)])
                self.a_l_heure("08:30:00")
                self.assertEqual(self.pris(), attendu)

    def test_suite_sans_fin_ignoree(self):
        """Un emploi du temps importé qui remplirait toute la semaine ne coupe pas les notifications toute la semaine."""
        self.seances([(f"2027-01-{j}T{h:02}:00", f"2027-01-{j}T{h + 4 if h < 20 else 23:02}:59", "CM")
                      for j in (11, 12, 13) for h in range(0, 24, 4)])
        self.a_l_heure("08:30:00")
        self.assertFalse(self.pris())

    def test_jeu_oublie_si_smokyd_ne_revient_pas(self):
        self.a_l_heure("08:00:00", game={"active": True}); self.assertTrue(self.pris())
        self.a.passer({}); self.assertTrue(self.pris())
        self.a.vu -= 31
        self.a.passer({}); self.assertFalse(self.pris())

    def test_plasma_muet_quelques_essais_puis_rien(self):
        self.a.silence.prendre = lambda r: False
        for _ in range(30):
            self.a.apres = 0.0
            self.a_l_heure("08:00:00", game={"active": True})
        self.assertEqual(self.a.essais, self.m.ESSAIS)
        self.a.apres = 0.0
        self.assertIsNone(self.a_l_heure("08:00:00", game={"active": True}))

    def test_jeu_oublie_si_smokyd_est_bloque(self):
        """smokyd figé (appel ACPI qui ne revient pas) : state.json reste là, « jeu en cours » pour toujours."""
        fige = dict(time=1000, game={"active": True})
        self.a_l_heure("08:00:00", **fige); self.assertTrue(self.pris())
        self.a.vu -= 100
        self.a_l_heure("08:01:40", **fige); self.assertTrue(self.pris())
        self.a.vu -= 100
        self.a_l_heure("08:03:20", **fige)
        self.assertEqual((self.pris(), (self.d / "smoky-notify/pause").exists()), (False, False))
        self.a_l_heure("08:03:23", **dict(fige, time=1003)); self.assertTrue(self.pris())

    # ---- son coupé en cours
    def pipewire(self, **sorties):
        """pipewire(s57="haut-parleurs 0") ; la première est la sortie par défaut"""
        self.son = self.d / "son"; (self.d / "bin").mkdir(); self.son.mkdir()
        (self.d / "bin/wpctl").write_text(WPCTL); (self.d / "bin/wpctl").chmod(0o755)
        for k, v in sorties.items():
            (self.son / k[1:]).write_text(v + "\n")
        (self.son / "defaut").write_text(next(iter(sorties))[1:])
        p = mock.patch.dict(os.environ, {"PATH": f"{self.d}/bin:{os.environ['PATH']}", "SON": str(self.son)})
        p.start(); self.addCleanup(p.stop)
        (self.d / "etat/smoky/auto-annonce-son").touch()
        self.seances([("2027-01-12T08:00", "2027-01-12T10:00", "CM"), ("2027-01-12T10:15", "2027-01-12T12:00", "TD")])

    def sortie(self, n):
        return (self.son / str(n)).read_text().strip()

    def relancer(self):
        """smoky-notify planté ou session rouverte : plus rien en mémoire."""
        relire = self.a._relire
        minutes, seances = self.a.minutes, self.a.seances
        self.a = self.m.Auto(lambda: self.inhibe)
        self.a.silence, self.a._relire, self.a.minutes, self.a.seances = FauxSilence(), relire, minutes, seances

    def test_son_coupe_pendant_le_cours_et_rendu(self):
        self.pipewire(s57="hp 0", s60="hdmi 0")
        self.a_l_heure("07:59:00"); self.assertFalse((self.son / "log").exists())       # aucun programme hors des cours
        self.a_l_heure("08:00:00"); self.assertEqual((self.sortie(57), self.sortie(60)), ("hp 1", "hdmi 0"))
        n = len((self.son / "log").read_text())
        for _ in range(3):
            self.a_l_heure("08:30:00")
        self.assertEqual(len((self.son / "log").read_text()), n)                        # ni pendant
        self.a_l_heure("10:00:00"); self.assertEqual(self.sortie(57), "hp 0")           # la pause : comme avant
        self.a_l_heure("10:15:00"); self.assertEqual(self.sortie(57), "hp 1")
        self.a_l_heure("12:00:00"); self.assertEqual(self.sortie(57), "hp 0")
        self.assertEqual(sorted(p.name for p in (self.d / "etat/smoky").iterdir()), ["auto-annonce", "auto-annonce-son"])

    def test_son_deja_coupe_par_smoky_le_reste(self):
        self.pipewire(s57="hp 1")
        self.a_l_heure("08:00:00"); self.a_l_heure("10:00:00")
        self.assertEqual(self.sortie(57), "hp 1")
        self.assertNotIn("set-mute", (self.son / "log").read_text())

    def test_son_remis_par_smoky_pendant_le_cours(self):
        self.pipewire(s57="hp 0")
        self.a_l_heure("08:00:00")
        (self.son / "57").write_text("hp 0\n")
        self.a_l_heure("08:30:00", game={"active": True}); self.a_l_heure("08:40:00")
        self.relancer(); self.a_l_heure("09:00:00")                                     # service relancé : même cours
        self.assertEqual(self.sortie(57), "hp 0")
        self.a_l_heure("10:00:00"); self.assertEqual(self.sortie(57), "hp 0")

    def test_son_rendu_apres_un_plantage_ou_une_autre_session(self):
        self.pipewire(s57="hp 0", s60="hdmi 0")
        self.a_l_heure("08:00:00"); self.relancer()
        (self.son / "57").rename(self.son / "88")                                       # autre session : autre numéro
        (self.son / "defaut").write_text("60")
        self.a_l_heure("13:00:00")
        self.assertEqual((self.sortie(88), self.sortie(60)), ("hp 0", "hdmi 0"))

    def test_son_d_une_sortie_partie_rendu_a_son_retour(self):
        self.pipewire(s57="casque 0", s60="hp 0")
        self.a_l_heure("08:00:00")
        (self.son / "57").rename(self.d / "casque"); (self.son / "defaut").write_text("60")
        self.a_l_heure("12:30:00"); n = len((self.son / "log").read_text())
        self.a_l_heure("12:31:00"); self.assertEqual(len((self.son / "log").read_text()), n)     # pas de relecture en boucle
        (self.d / "casque").rename(self.son / "61")
        self.a_l_heure("13:00:00", on_ac=False)                                         # prochaine occasion : le chargeur
        self.assertEqual((self.sortie(61), self.sortie(60)), ("casque 0", "hp 0"))

    def test_son_reessaye_si_pipewire_n_est_pas_pret(self):
        self.pipewire(s57="hp 0")
        (self.son / "panne").touch()
        self.a_l_heure("08:00:00"); (self.son / "panne").unlink()
        self.a_l_heure("08:00:10"); self.assertEqual(self.sortie(57), "hp 1")
        (self.son / "panne").touch()
        self.a_l_heure("12:00:00"); (self.son / "panne").unlink()
        self.a_l_heure("12:00:10"); self.assertEqual(self.sortie(57), "hp 0")

    def test_son_interrupteur(self):
        self.pipewire(s57="hp 0")
        self.m.regler(son=False)
        self.a_l_heure("08:00:00"); self.assertEqual((self.sortie(57), self.pris()), ("hp 0", True))
        self.m.regler(son=True); self.a_l_heure("08:10:00"); self.assertEqual(self.sortie(57), "hp 1")
        self.m.regler(cours=False); self.a_l_heure("08:20:00"); self.assertEqual((self.sortie(57), self.pris()), ("hp 0", False))

    def test_son_annonce_une_fois_avant_le_silence(self):
        self.pipewire(s57="hp 0")
        (self.d / "etat/smoky/auto-annonce-son").unlink()
        (self.d / "bin/notify-send").write_text('#!/bin/sh\necho "$*" >> "$SON/avis"\n'); (self.d / "bin/notify-send").chmod(0o755)
        self.assertLess(self.a_l_heure("08:00:00"), 9); self.assertFalse(self.pris())
        self.a.apres = 0.0; self.a_l_heure("08:00:08"); self.assertTrue(self.pris())
        self.a_l_heure("10:00:00"); self.a_l_heure("10:15:00"); self.assertTrue(self.pris())
        self.assertEqual((self.son / "avis").read_text().count("Son coupé pendant les cours"), 1)

    # ---- lecture de planner.json
    def lues(self, contenu):
        f = self.d / "planner/planner.json"
        f.parent.mkdir(exist_ok=True)
        f.write_text(contenu if isinstance(contenu, str) else json.dumps(contenu))
        return self.m.lire_seances()

    def test_seances_abimees_sautees_les_autres_comptent(self):
        n = datetime.now().replace(microsecond=0)
        bonne = seance(n - timedelta(hours=1), n + timedelta(hours=1))
        ancienne = seance(n - timedelta(days=21, hours=1), n - timedelta(days=21) + timedelta(hours=1), "TP",
                          weekly_until=(n + timedelta(days=30)).date().isoformat())
        minutes, liste = self.lues({"reminder_minutes": 10, "sessions": [
            seance("pas une date", "x"), {**seance("x", "x"), "start": 7, "end": None}, bonne, seance("0001-01-01T00:00", "9999-12-31T23:59", weekly_until="9999-12-31"),
            seance("2027-01-01T08:00+02:00", "2027-01-01T09:00+02:00"), seance(n, n, exdates=None), seance(n, n, kind=["CM"]),
            seance(n, n, weekly_until="toujours"), ancienne]})
        self.assertEqual(minutes, 10)
        cours = self.m.periodes(liste)
        self.assertEqual([(b, e) for b, e in cours if b <= n < e], [(n - timedelta(hours=1), n + timedelta(hours=1))])
        self.assertIn((n - timedelta(hours=1), n + timedelta(hours=1), True), liste)

    def test_fichier_illisible_aucun_cours(self):
        for c in ("", "{", "[]", "null", '{"sessions": 3}', '{"sessions": [{"inconnu": 1}]}', '{"reminder_minutes": "x"}', "[" * 100000):
            with self.subTest(c=c[:20]):
                self.assertEqual(self.lues(c)[1], [])

    def test_planner_seulement_lu(self):
        n = datetime.now()
        self.lues({"sessions": [seance(n, n + timedelta(hours=1))]})
        photo = lambda: {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in (self.d / "planner").rglob("*")}
        avant = photo()
        self.m.lire_seances()
        self.assertEqual(photo(), avant)

    def test_sans_planner_aucun_processus(self):
        with mock.patch.object(self.m.subprocess, "run", side_effect=AssertionError):
            self.assertIsNone(self.a.passer({"on_ac": False}))

    def test_seances_relues_seulement_si_le_fichier_ou_le_jour_change(self):
        n = datetime.now()
        self.lues({"sessions": [seance(n + timedelta(hours=1), n + timedelta(hours=2))]})
        with mock.patch.object(self.m, "lire_seances", return_value=(0, [])) as lire:
            for _ in range(5):
                self.a.passer({"on_ac": True})
            self.assertEqual(lire.call_count, 1)
            os.utime(self.d / "planner/planner.json", ns=(1, 1))
            self.a.passer({"on_ac": True})
            self.assertEqual(lire.call_count, 2)

    # ---- interrupteur
    def test_interrupteur(self):
        f = self.d / "cfg/smoky/auto.json"
        self.assertEqual(self.m.reglages(), {"jeu": True, "cours": True})
        self.m.regler(cours=False)
        self.assertEqual(json.loads(f.read_text()), {"jeu": True, "cours": False})
        f.write_text('{"jeu": false, "plus_tard": 3}')
        self.assertEqual(self.m.regler(cours=False), {"jeu": False, "cours": False})
        self.assertEqual(json.loads(f.read_text())["plus_tard"], 3)     # réglage d'une version plus récente gardé
        for abime in ("", "{", "[]", '{"jeu": "peut-être"}'):
            f.write_text(abime)
            self.assertEqual(self.m.reglages(), {"jeu": True, "cours": True})
        f.write_text('{"cours": "non"}')
        self.assertEqual(self.m.reglages(), {"jeu": True, "cours": False})
        self.assertEqual([p.name for p in f.parent.iterdir()], ["auto.json"])

    def test_reglages_coupes_rien_ne_change(self):
        self.seances([("2027-01-12T08:00", "2027-01-12T10:00", "CM")])
        self.m.regler(jeu=False, cours=False)
        self.assertIsNone(self.a_l_heure("09:00:00", on_ac=False, game={"active": True}))
        self.assertFalse(self.pris())
        self.assertFalse((self.d / "smoky-notify/pause").exists())


class Unites(unittest.TestCase):
    def test_taches_de_fond_sautees_pendant_la_pause(self):
        m = charger()
        for u in m.UNITES:
            f = next(f for f in (UNITES / u, UNITES / f"{u}.d/10-smoky.conf") if f.exists() and "pause" in f.read_text())
            self.assertIn("ConditionPathExists=!%t/smoky-notify/pause", f.read_text().splitlines(), u)
        # le vidage du cache QML n'a lieu qu'à l'ouverture de session, avant Plasma : le sauter garderait l'ancien code
        self.assertNotIn("pause", (UNITES / "smoky-qmlcache.service").read_text())


if __name__ == "__main__":
    unittest.main()
