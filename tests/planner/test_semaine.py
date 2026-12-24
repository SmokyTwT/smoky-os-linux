"""SMOKY PLANNER v1.20 : la semaine se tient à jour toute seule. Changements de l'université signalés une fois, réseau
absent ou limité, adresse privée jamais au journal, rappels après une veille et un changement de fuseau.
Aucun réseau ni bus réel : faux /proc, faux busctl, faux téléchargement.
    python3 -m unittest discover -s tests/planner
"""
import contextlib, io, os, stat, sys, tempfile, time, unittest
from datetime import date
from datetime import datetime
from pathlib import Path
from unittest import mock

LIB = os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner"))
sys.path.insert(0, LIB)
from smoky_planner import ics, model as m, reminders as r  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
import pont  # noqa: E402

PRIVEE = "https://ade.exemple.fr/private-0123456789abcdef/basic.ics"
ENTETE = "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
ROUTE = ENTETE + "wlan0\t00000000\t0100A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n"


def ev(uid, titre, debut, fin, salle="", plus=""):
    return f"BEGIN:VEVENT\nUID:{uid}\nDTSTART:{debut}\nDTEND:{fin}\nSUMMARY:{titre}\nLOCATION:{salle}\n{plus}END:VEVENT\n"


def cal(*evs):
    return "BEGIN:VCALENDAR\n" + "".join(evs) + "END:VCALENDAR\n"


ALLEMAND = ev("a1", "TD Allemand", "20261210T080000", "20261210T100000", "B204")
MATHS = ev("m1", "CM Maths", "20261211T080000", "20261211T100000", "Amphi A")
PARTIEL = ev("p1", "Partiel Physique", "20261218T090000", "20261218T110000", "Amphi B")


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.addCleanup(time.tzset)                          # après le retour de l'environnement (ordre inverse)
        p = mock.patch.dict(os.environ, SMOKY_PLANNER_DIR=str(self.d), SMOKY_PLANNER_NOW="2026-12-07T08:00", TZ="Europe/Paris",
                            XDG_RUNTIME_DIR=str(self.d), SMOKY_CAMPUS_DIR=str(self.d / "campus"))
        p.start()
        self.addCleanup(p.stop)
        time.tzset()
        self.pont = pont.Pont()
        self.addCleanup(self.pont.fermer)
        self.notifs = []
        p = mock.patch.object(r, "notify", lambda *a: self.notifs.append(a))
        p.start()
        self.addCleanup(p.stop)

    def a(self, quand):
        os.environ["SMOKY_PLANNER_NOW"] = quand

    def importer(self, texte):
        p = m.Planner()
        src = p.new_source("ADE", PRIVEE)
        p.import_events(src, ics.parse(texte))
        p.add_session(title="Révisions", start="2026-12-10T14:00", end="2026-12-10T16:00", room="BU")
        p.save()

    def relire(self, texte, quand="2026-12-08T08:30", **k):
        self.a(quand)
        return r.actualiser(m.Planner(), lambda url: texte, **k)

    def titres(self):
        return [n[0] for n in self.notifs]


class Changements(Base):
    def test_salle_signalee_une_seule_fois(self):
        self.importer(cal(ALLEMAND, MATHS))
        neuf = cal(ALLEMAND.replace("B204", "C101"), MATHS)
        self.relire(neuf)
        self.assertEqual(self.titres(), ["Changement de salle : TD Allemand"])
        self.assertIn("jeu. 10 déc. à 08:00 : C101 (avant : B204)", self.notifs[0][1])
        self.relire(neuf, "2026-12-08T21:00")
        self.assertEqual(len(self.notifs), 1)

    def test_horaire_signale(self):
        self.importer(cal(ALLEMAND, MATHS))
        self.relire(cal(ALLEMAND.replace("T08", "T14").replace("T10", "T16"), MATHS))
        self.assertEqual(self.titres(), ["Changement d'horaire : TD Allemand"])
        self.assertIn("jeu. 10 déc. à 14:00 (avant : jeu. 10 déc. à 08:00) · B204", self.notifs[0][1])

    def test_seance_retiree_et_seance_a_la_main_gardee(self):
        self.importer(cal(ALLEMAND, MATHS))
        self.relire(cal(MATHS))
        self.assertEqual(self.titres(), ["Séance retirée : TD Allemand"])
        self.assertEqual(sorted(s.title for s in m.Planner().sessions), ["CM Maths", "Révisions"])

    def test_partiel_deplace_une_seule_annonce_et_rappels_non_repetes(self):
        """Déplacé, il était annoncé « Nouveau dans ton emploi du temps », et ses rappels J-7 repartaient de zéro."""
        self.importer(cal(ALLEMAND, PARTIEL))
        avant = next(s.id for s in m.Planner().sessions if s.uid == "p1")
        self.relire(cal(ALLEMAND, PARTIEL.replace("T09", "T10").replace("T11", "T12")))
        self.assertEqual(self.titres(), ["Changement d'horaire : Partiel Physique"])
        self.assertEqual(next(s.id for s in m.Planner().sessions if s.uid == "p1"), avant)

    def test_uid_refaits_a_chaque_export(self):
        self.importer(cal(ALLEMAND, MATHS))
        self.relire(cal(ALLEMAND.replace("a1", "x9"), MATHS.replace("m1", "x8")))
        self.assertEqual(self.notifs, [])

    def test_salle_enfin_indiquee_silencieux(self):
        self.importer(cal(ALLEMAND.replace("B204", ""), MATHS))
        self.relire(cal(ALLEMAND, MATHS))
        self.assertEqual(self.notifs, [])

    def test_seances_passees_silencieuses(self):
        """ADE ne garde souvent que les semaines à venir."""
        self.importer(cal(ALLEMAND, MATHS))
        self.relire(cal(MATHS), "2026-12-10T12:00")
        self.assertEqual(self.notifs, [])

    def test_salle_d_une_serie_un_seul_message(self):
        serie = ev("s1", "TP Réseaux", "20261210T080000", "20261210T100000", "R1", "RRULE:FREQ=WEEKLY;COUNT=4\n")
        self.importer(cal(serie))
        self.relire(cal(serie.replace("R1", "R2")))
        self.assertEqual(self.titres(), ["Changement de salle : TP Réseaux"])
        self.assertIn("et 3 autres dates", self.notifs[0][1])

    def test_beaucoup_de_changements_un_seul_message(self):
        evs = [ev(f"u{i}", f"Cours {i}", f"2026121{i}T080000", f"2026121{i}T090000", "A") for i in range(7)]
        self.importer(cal(*evs))
        self.relire(cal(*(e.replace("LOCATION:A", "LOCATION:B") for e in evs)))
        self.assertEqual(self.titres(), ["7 changements dans ton emploi du temps"])
        self.assertIn("et 2 de plus", self.notifs[0][1])

    def test_date_deplacee_ou_annulee_dans_une_serie(self):
        """Google Agenda : la date déplacée arrive en plus de la série ; le cours était montré aux deux heures."""
        serie = ev("g1", "TD Anglais", "20261208T100000", "20261208T120000", "", "RRULE:FREQ=WEEKLY;COUNT=3\n")
        deplacee = ev("g1", "TD Anglais", "20261216T140000", "20261216T160000", "", "RECURRENCE-ID:20261215T100000\n")
        annulee = ev("g1", "TD Anglais", "20261222T100000", "20261222T120000", "",
                     "RECURRENCE-ID:20261222T100000\nSTATUS:CANCELLED\n")
        p = m.Planner()
        p.import_events(p.new_source("G"), ics.parse(cal(serie, deplacee, annulee)))
        self.assertEqual([b.isoformat(timespec="minutes") for b, _, _ in p.occurrences(date(2026, 12, 1), date(2027, 1, 30))],
                         ["2026-12-08T10:00", "2026-12-16T14:00"])

    def test_fenetre_ouverte_annonce_aussi(self):
        """La fenêtre actualise à l'ouverture : ce qu'elle a vu, les rappels ne le verront plus."""
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.instance() or QGuiApplication([])
        from smoky_planner import app as a
        self.importer(cal(ALLEMAND, MATHS))
        b = a.Backend(m.Planner())
        dits = []
        with mock.patch.object(a.Backend, "_annoncer", staticmethod(dits.extend)):
            b._appliquer({"url": PRIVEE, "nom": "", "events": ics.parse(cal(ALLEMAND.replace("B204", "C101"), MATHS))})
            fin = time.monotonic() + 5
            while not dits and time.monotonic() < fin:
                time.sleep(0.01)
        self.assertEqual([d[0] for d in dits], ["Changement de salle : TD Allemand"])


class Journal(Base):
    def test_adresse_privee_jamais_au_journal(self):
        """« http.client.InvalidURL: URL can't contain control characters. '/private-…' » partait dans le journal."""
        import http.client
        import urllib.error
        self.importer(cal(ALLEMAND))
        for e in (http.client.InvalidURL(f"URL can't contain control characters. {PRIVEE!r}"),
                  ValueError(f"unknown url type: {PRIVEE!r}"), OSError(f"échec {PRIVEE}"),
                  urllib.error.HTTPError(PRIVEE, 302, f"Redirection to url '{PRIVEE}' is not allowed", {}, None)):
            def fetch(url, e=e):
                raise e
            s = io.StringIO()
            self.a("2026-12-08T08:30")
            with contextlib.redirect_stderr(s):
                self.assertIsNone(r.actualiser(m.Planner(), fetch))
            self.assertIn("« ADE » non actualisé", s.getvalue())
            self.assertNotIn("private", s.getvalue(), type(e).__name__)


class Reseau(Base):
    def setUp(self):
        super().setUp()
        from smoky_planner import reseau
        self.reseau = reseau
        self.net = self.d / "proc/net"
        self.net.mkdir(parents=True)
        os.environ["SMOKY_PROC"] = str(self.d / "proc")
        self.busctl("u 4", "u 4")

    def busctl(self, *lignes, code=0):
        f = self.d / "busctl"
        f.write_text("\n".join(["#!/bin/sh", f"echo x >> {self.d}/appels", *(f"echo '{x}'" for x in lignes), f"exit {code}", ""]))
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
        os.environ["SMOKY_BUSCTL"] = str(f)

    def appels(self):
        f = self.d / "appels"
        return len(f.read_text().split()) if f.exists() else 0

    def test_hors_ligne_aucun_programme_lance(self):
        zero = "0" * 32
        (self.net / "route").write_text(ENTETE)
        (self.net / "ipv6_route").write_text(f"{zero} 00 {zero} 00 {zero} ffffffff 1 0 00200200 lo\n")
        res = self.reseau.Reseau()
        self.assertFalse(res())
        self.assertEqual(self.appels(), 0)
        (self.net / "ipv6_route").write_text(f"{zero} 00 {zero} 00 fe80{'0' * 28} 00000400 1 0 3 wlan0\n")
        self.assertTrue(res())                               # réseau revenu : tout de suite

    def test_connexion_limitee_ou_portail(self):
        (self.net / "route").write_text(ROUTE)
        for connexion, limite, attendu in ((4, 2, True), (4, 4, True), (0, 0, True), (3, 2, True),
                                           (4, 1, False), (4, 3, False), (2, 2, False), (1, 0, False)):
            self.busctl(f"u {connexion}", f"u {limite}")
            self.assertEqual(self.reseau.Reseau()(), attendu, (connexion, limite))
        self.busctl(code=1)                                  # pas de NetworkManager : la route suffit
        self.assertTrue(self.reseau.Reseau()())

    def test_connexion_limitee_pas_redemandee_a_chaque_passage(self):
        (self.net / "route").write_text(ROUTE)
        self.busctl("u 4", "u 1")
        res = self.reseau.Reseau()
        for _ in range(20):
            self.assertFalse(res())
        self.assertEqual(self.appels(), 1)

    def test_pause_en_jeu_ou_en_cours(self):
        (self.net / "route").write_text(ROUTE)
        (self.d / "smoky-notify").mkdir()
        (self.d / "smoky-notify/pause").touch()
        self.assertFalse(self.reseau.Reseau()())
        self.assertEqual(self.appels(), 0)

    def test_sans_reseau_rien_n_est_telecharge_puis_tout_de_suite(self):
        self.importer(cal(ALLEMAND))
        self.a("2026-12-08T08:30")
        f = self.d / "systemctl"
        f.write_text(f'#!/bin/sh\necho "$*" >> {self.d}/lances\n'); f.chmod(0o755)
        with mock.patch.dict(os.environ, PATH=f"{self.d}:{os.environ['PATH']}"):
            for _ in range(5):
                self.assertTrue(self.pont("planner", False))     # demandé, absent : ce n'est pas un échec
            self.assertFalse((self.d / "lances").exists())
            self.pont("planner", True); self.pont("planner_attendre")
        self.assertEqual((self.d / "lances").read_text().splitlines(), ["--user start smoky-planner-actualiser.service"])

    def test_reseau_pas_demande_si_rien_n_est_du(self):
        self.importer(cal(ALLEMAND))
        self.a("2026-12-07T12:00")
        self.assertFalse(self.pont("planner", True))
        self.assertIsNone(self.relire(cal(ALLEMAND), "2026-12-07T12:00"))


class RappelsFiables(Base):
    def test_devoirs_du_jour_au_reveil(self):
        """PC en veille toute la soirée : le rappel de la veille ne partait jamais."""
        p = m.Planner()
        p.add_homework("Compte rendu", "TP Physique", "2026-12-09")
        p.add_homework("Déjà passé", "", "2026-12-09T06:00")
        sent = {}
        self.a("2026-12-09T06:30")
        self.assertEqual(self.pont.check(p, sent, r.notify), [])
        self.a("2026-12-09T07:40")
        self.assertEqual(self.pont.check(p, sent, r.notify), ["devoirs:2026-12-09"])
        self.assertEqual(self.notifs[0][:2], ("Pour aujourd'hui : 1 devoir", "• Compte rendu (TP Physique)"))
        self.assertEqual(self.pont.check(p, sent, r.notify), [])

    def test_pas_de_repetition_au_matin(self):
        p, sent = m.Planner(), {}
        p.add_homework("Compte rendu", "", "2026-12-09")
        self.a("2026-12-08T19:00")
        self.assertEqual(len(self.pont.check(p, sent, r.notify)), 1)
        self.a("2026-12-09T08:00")
        self.assertEqual(self.pont.check(p, sent, r.notify), [])

    def test_fuseau_change_pendant_que_le_service_tourne(self):
        """La libc garde le fuseau du démarrage : les rappels restaient décalés jusqu'à la reconnexion."""
        del os.environ["SMOKY_PLANNER_NOW"]
        avant = m.now()
        os.environ["TZ"] = "Asia/Tokyo"
        self.assertGreater((m.now() - avant).total_seconds(), 6 * 3600)
        paris, tokyo = [(os.environ.update(TZ=z), datetime.fromisoformat(self.pont("maintenant")))[1] for z in ("Europe/Paris", "Asia/Tokyo")]
        self.assertGreater((tokyo - paris).total_seconds(), 6 * 3600)

    def test_nouveau_fuseau_relu_sans_fausse_annonce(self):
        """Heures enregistrées dans l'ancien fuseau : relues sans attendre 12 h, et l'université n'a rien changé."""
        utc = cal(ev("a1", "TD Allemand", "20261210T080000Z", "20261210T100000Z", "B204"),
                  ev("p1", "Partiel Physique", "20261218T090000Z", "20261218T110000Z", "Amphi B"))
        self.importer(utc)
        self.relire(utc)                                     # premier passage v1.20 : fuseau noté
        self.assertIsNone(self.relire(utc, "2026-12-08T09:00"))
        os.environ["TZ"] = "Europe/London"
        self.assertEqual(self.relire(utc, "2026-12-08T09:00"), [])
        self.assertEqual(self.notifs, [])
        self.assertEqual(next(s.start for s in m.Planner().sessions if s.uid == "a1"), "2026-12-10T08:00")
        f = self.d / "semaine.json"
        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        self.assertTrue(f.with_name("semaine.json.bak").exists())
        self.assertNotIn("://", f.read_text())               # jamais l'adresse (« ade » seul : un identifiant au hasard peut le contenir)

    def test_heure_d_ete_meme_fuseau(self):
        from smoky_planner import changements as c
        self.assertEqual(c.fuseau(), "-3600 CET/CEST")       # le même toute l'année
        self.assertEqual(self.pont("fuseau"), c.fuseau())
        p = m.Planner()
        hiver = ev("s", "TD", "20270322T080000Z", "20270322T100000Z")          # 9 h à Paris avant…
        ete = ev("t", "TD", "20270329T070000Z", "20270329T090000Z")            # … et après le changement d'heure
        p.import_events(p.new_source("A"), ics.parse(cal(hiver, ete)))
        self.assertEqual([s.start[-5:] for s in p.sessions], ["09:00", "09:00"])


class LanceurCampus(Base):
    """Le programme de Campus : lancé rarement, jamais attendu, jamais deux à la fois."""
    def setUp(self):
        super().setUp()
        # systemd d'essai : « restart » lance (un code prévu par SuccessExitStatus est une réussite), « show » rend le code
        prevus = next(l for l in (pont.UNITES / "smoky-campus-echeances.service").read_text().splitlines() if l.startswith("SuccessExitStatus="))
        self.assertEqual(prevus, "SuccessExitStatus=1 3 4")
        f = self.d / "systemctl"
        f.write_text(f"""#!/bin/sh
case "$*" in
 "--user restart smoky-campus-echeances.service") printf x >> {self.d}/lances;;
 "--user show -p ExecMainStatus --value smoky-campus-echeances.service") echo $CODE;;
 *) exit 9;;
esac
"""); f.chmod(0o755)
        os.environ.update(PATH=f"{self.d}:{os.environ['PATH']}", CODE="0")
        (self.d / "campus").mkdir()
        self.t = 1000.0

    def lances(self):
        f = self.d / "lances"
        return len(f.read_text()) if f.exists() else 0

    def heure(self, c, reseau=lambda: True):
        for _ in range(60):                                  # une heure, un passage par minute
            with mock.patch.object(self.pont.time, "monotonic", lambda: self.t):
                c.passe(reseau)
            self.t += 60

    def test_jamais_sans_campus_ni_sans_reseau(self):
        c = pont.Campus(self.pont)
        self.heure(c, lambda: self.fail("réseau demandé pour rien"))
        (self.d / "campus/cache.json").write_text("{}")
        self.heure(c, lambda: False)
        self.assertEqual(self.lances(), 0)

    def test_selon_le_resultat(self):
        (self.d / "campus/cache.json").write_text("{}")
        for code, maxi in (("0", 1), ("3", 1), ("4", 2), ("1", 4)):
            os.environ["CODE"] = code
            (self.d / "lances").unlink(missing_ok=True)
            self.heure(pont.Campus(self.pont))
            self.assertTrue(1 <= self.lances() <= maxi, f"code {code} : {self.lances()} lancements en une heure")

    def test_echeances_recentes(self):
        (self.d / "campus/cache.json").write_text("{}")
        f = self.d / "campus/echeances.json"
        f.write_text("{}")
        self.assertFalse(pont.Campus(self.pont).due())
        os.utime(f, (time.time() - 13 * 3600,) * 2)
        self.assertTrue(pont.Campus(self.pont).due())


if __name__ == "__main__":
    unittest.main()
