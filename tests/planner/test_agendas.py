"""SMOKY PLANNER et le service de session : rappels qui partent toujours, une seule fois ; agenda en ligne et échéances de
Campus relus rarement, jamais sans réseau. L'appli elle-même est éprouvée en Rust (planner/tests).
    python3 tests/lancer.py discover -s tests/planner
"""
import os, sys, tempfile, time, unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "ancien"))      # ancien module, figé : écrit les données que lit le service
from smoky_planner import ics, model as m  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
import pont  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "notify"))
from test_avis_repetes import Scene  # noqa: E402

PRIVEE = "https://ade.exemple.fr/private-0123456789abcdef/basic.ics"


def ev(uid, titre, debut, fin, salle="", plus=""):
    return f"BEGIN:VEVENT\nUID:{uid}\nDTSTART:{debut}\nDTEND:{fin}\nSUMMARY:{titre}\nLOCATION:{salle}\n{plus}END:VEVENT\n"


def cal(*evs):
    return "BEGIN:VCALENDAR\n" + "".join(evs) + "END:VCALENDAR\n"


ALLEMAND = ev("a1", "TD Allemand", "20261210T080000", "20261210T100000", "B204")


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

    def a(self, quand):
        os.environ["SMOKY_PLANNER_NOW"] = quand

    def importer(self, texte):
        p = m.Planner()
        src = p.new_source("ADE", PRIVEE)
        p.import_events(src, ics.parse(texte))
        p.add_session(title="Révisions", start="2026-12-10T14:00", end="2026-12-10T16:00", room="BU")
        p.save()

    def avis(self, *a):
        self.notifs.append(a)

    def service(self):
        s = Scene(SMOKY_PLANNER_DIR=str(self.d), SMOKY_PLANNER_NOW=os.environ["SMOKY_PLANNER_NOW"])
        self.addCleanup(s.arreter)
        return s


class Agendas(Base):
    """L'agenda en ligne est relu par « smoky-planner --actualiser », lancé par le service de session quand il est dû."""
    def setUp(self):
        super().setUp()
        self.importer(cal(ALLEMAND))
        f = self.d / "systemctl"
        f.write_text(f'#!/bin/sh\necho "$*" >> {self.d}/lances\n'); f.chmod(0o755)
        os.environ["PATH"] = f"{self.d}:{os.environ['PATH']}"

    def lances(self):
        f = self.d / "lances"
        return f.read_text().splitlines() if f.exists() else []

    def test_sans_reseau_rien_n_est_lance_puis_tout_de_suite(self):
        self.a("2026-12-08T08:30")
        for _ in range(5):
            self.assertTrue(self.pont("planner", False))     # demandé, absent : ce n'est pas un échec
        self.assertEqual(self.lances(), [])
        self.pont("planner", True); self.pont("planner_attendre")
        self.assertEqual(self.lances(), ["--user start smoky-planner-actualiser.service"])

    def test_reseau_pas_demande_si_rien_n_est_du(self):
        self.a("2026-12-07T12:00")
        self.assertFalse(self.pont("planner", True))

    def test_les_essais_s_espacent(self):
        """Elle échoue à chaque fois (l'agenda reste à relire) : pas un lancement par passage."""
        self.a("2026-12-08T08:30")
        t = [0.0]
        with mock.patch.object(self.pont.time, "monotonic", lambda: t[0]):
            while t[0] < 3600:                               # une heure, un passage toutes les 30 s
                self.pont("planner", True)
                self.pont("planner_attendre")
                t[0] += 30
        self.assertTrue(3 <= len(self.lances()) <= 8, self.lances())             # 120 avant

    def test_droit_au_reseau(self):
        """v1.18 : « RestrictAddressFamilies=AF_UNIX » coupait l'actualisation toutes les 12 h, sans un mot."""
        for u in ("smoky-planner-actualiser.service", "smoky-campus-echeances.service"):
            ligne = next(l for l in (pont.UNITES / u).read_text().splitlines() if l.startswith("RestrictAddressFamilies="))
            self.assertLessEqual({"AF_UNIX", "AF_INET", "AF_INET6"}, set(ligne.split("=", 1)[1].split()))


class RappelsFiables(Base):
    def test_devoirs_du_jour_au_reveil(self):
        """PC en veille toute la soirée : le rappel de la veille ne partait jamais."""
        p = m.Planner()
        p.add_homework("Compte rendu", "TP Physique", "2026-12-09")
        p.add_homework("Déjà passé", "", "2026-12-09T06:00")
        sent = {}
        self.a("2026-12-09T06:30")
        self.assertEqual(self.pont.check(p, sent, self.avis), [])
        self.a("2026-12-09T07:40")
        self.assertEqual(self.pont.check(p, sent, self.avis), ["devoirs:2026-12-09"])
        self.assertEqual(self.notifs[0][:2], ("Pour aujourd'hui : 1 devoir", "• Compte rendu (TP Physique)"))
        self.assertEqual(self.pont.check(p, sent, self.avis), [])

    def test_pas_de_repetition_au_matin(self):
        p, sent = m.Planner(), {}
        p.add_homework("Compte rendu", "", "2026-12-09")
        self.a("2026-12-08T19:00")
        self.assertEqual(len(self.pont.check(p, sent, self.avis)), 1)
        self.a("2026-12-09T08:00")
        self.assertEqual(self.pont.check(p, sent, self.avis), [])

    def test_fuseau_change_pendant_que_le_service_tourne(self):
        """La libc garde le fuseau du démarrage : les rappels restaient décalés jusqu'à la reconnexion."""
        del os.environ["SMOKY_PLANNER_NOW"]
        avant = m.now()
        os.environ["TZ"] = "Asia/Tokyo"
        self.assertGreater((m.now() - avant).total_seconds(), 6 * 3600)
        paris, tokyo = [(os.environ.update(TZ=z), datetime.fromisoformat(self.pont("maintenant")))[1] for z in ("Europe/Paris", "Asia/Tokyo")]
        self.assertGreater((tokyo - paris).total_seconds(), 6 * 3600)


class Service(Base):
    def test_disque_plein_ne_repete_pas_le_rappel(self):
        """Le vrai service, et un fichier des rappels impossible à écrire : un seul avis, et il continue."""
        self.importer(cal(ALLEMAND))
        (self.d / "rappels.json").mkdir()                            # le remplacer échoue, comme sur un disque plein (même en root)
        self.a("2026-12-10T07:50")
        s = self.service()
        s.etat(); s.demarrer()
        for _ in range(4):
            s.etat()
        s.calme()
        self.assertEqual(len(s.avis("Dans 10 min : TD Allemand")), 1)
        self.assertIsNone(s.p.poll())

    def test_etat_des_rappels_abime(self):
        for contenu in ("[]", "3", '{"cours:a:b": 5}', '{"cours:a:b": "demain"}'):
            (self.d / "rappels.json").write_text(contenu)
            self.assertEqual(self.pont("rappels_lus"), {}, contenu)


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
