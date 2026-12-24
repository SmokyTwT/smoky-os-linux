"""Rappels de SMOKY PLANNER avec une fausse heure et un faux notify-send."""
import os, stat, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner")))
from smoky_planner import ics, model as m, reminders as r  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
from pont import Pont  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        os.environ["SMOKY_PLANNER_DIR"] = str(d)
        self.log = d / "notifs.log"
        fake = d / "bin" / "notify-send"
        fake.parent.mkdir()
        fake.write_text(f'#!/bin/sh\necho "$@" >> {self.log}\n')
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        os.environ["PATH"] = f"{fake.parent}:{os.environ['PATH']}"
        self.pont = Pont()
        self.addCleanup(self.pont.fermer)
        self.p = m.Planner()
        self.p.add_session(title="TD Allemand", start="2026-12-08T10:15", end="2026-12-08T12:15",
                           room="B204", weekly_until="2027-01-19")
        self.p.add_homework("Exercices 3 à 7", "TD Maths", "2026-12-09")
        self.p.save()

    def tearDown(self):
        os.environ.pop("SMOKY_PLANNER_NOW", None)
        self.tmp.cleanup()

    def at(self, t, sent):
        os.environ["SMOKY_PLANNER_NOW"] = t
        return self.pont.check(self.p, sent)


class Rappels(Base):
    def test_rappel_avant_le_cours_une_seule_fois(self):
        sent = {}
        self.assertEqual(self.at("2026-12-08T09:50", sent), [])            # trop tôt (25 min)
        self.assertEqual(len(self.at("2026-12-08T10:01", sent)), 1)        # 14 min avant
        self.assertEqual(self.at("2026-12-08T10:05", sent), [])            # déjà envoyé
        self.assertIn("Dans 14 min : TD Allemand", self.log.read_text())
        self.assertIn("B204", self.log.read_text())
        self.assertEqual(len(self.at("2026-12-15T10:05", sent)), 1)        # semaine suivante

    def test_devoirs_pour_demain_le_soir(self):
        sent = {}
        self.assertEqual(self.at("2026-12-08T17:30", sent), [])
        self.assertEqual(self.at("2026-12-08T18:02", sent), ["devoirs:2026-12-09"])
        self.assertEqual(self.at("2026-12-08T21:00", sent), [])
        self.assertIn("Pour demain : 1 devoir", self.log.read_text())

    def test_reveil_a_l_heure_juste_du_prochain_rappel(self):
        """Le service dort jusque-là (avant : un réveil par minute)."""
        for t, attendu in (("07:00", "10:00"), ("09:59:59", "10:00"), ("10:00", "18:00"), ("17:59", "18:00"), ("18:00", None)):
            os.environ["SMOKY_PLANNER_NOW"] = f"2026-12-08T{t}"
            prochain = self.pont("prochain")
            jour = "2026-12-08" if attendu else "2026-12-09"            # ensuite : les devoirs du jour, au matin
            self.assertEqual(prochain, f"{jour}T{attendu or '07:00'}:00", t)

    def test_service_complet_une_passe(self):
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-08T10:00"
        self.pont("rappels", None, True, True)
        self.pont("rappels", None, True, True)   # service relancé : le rappel est mémorisé dans rappels.json, pas de doublon
        self.assertEqual(self.log.read_text().count("TD Allemand"), 1)


ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:a1
DTSTART:20261208T101500
DTEND:20261208T121500
SUMMARY:TD Allemand
END:VEVENT
{plus}END:VCALENDAR
"""
PARTIEL = """BEGIN:VEVENT
UID:p1
DTSTART:20261218T090000
DTEND:20261218T110000
SUMMARY:Partiel Allemand
LOCATION:Amphi A
END:VEVENT
"""


class Partiels(Base):
    def setUp(self):
        super().setUp()
        self.p.add_session(title="Partiel Allemand", start="2026-12-18T09:00", end="2026-12-18T11:00", room="Amphi A")
        self.p.save()

    def test_compte_a_rebours(self):
        sent = {}
        self.assertEqual([k for k in self.at("2026-12-11T08:30", sent) if "examen" in k], [])  # J-7 mais avant 9 h
        self.assertEqual([k.rsplit(":", 1)[1] for k in self.at("2026-12-11T09:10", sent) if "examen" in k], ["J-7"])
        self.assertEqual([k for k in self.at("2026-12-11T20:00", sent) if "examen" in k], [])  # une seule fois
        self.assertEqual([k.rsplit(":", 1)[1] for k in self.at("2026-12-15T09:00", sent) if "examen" in k], ["J-3"])
        self.assertEqual([k for k in self.at("2026-12-17T12:00", sent) if "examen" in k], [])  # J-1 : le soir
        self.assertEqual([k.rsplit(":", 1)[1] for k in self.at("2026-12-17T18:30", sent) if "examen" in k], ["J-1"])
        self.assertEqual([k.rsplit(":", 1)[1] for k in self.at("2026-12-18T07:05", sent) if "examen" in k], ["J-0"])
        log = self.log.read_text()
        self.assertIn("Dans 7 jours : Partiel Allemand", log)
        self.assertIn("Demain : Partiel Allemand", log)
        self.assertIn("Aujourd'hui : Partiel Allemand", log)
        self.assertIn("vendredi 18 déc. à 09:00", log)
        self.assertIn("Amphi A", log)
        self.assertEqual(self.at("2026-12-18T11:30", sent), [])  # après le partiel : plus rien

    def test_cours_normal_sans_compte_a_rebours(self):
        sent = {}
        self.at("2026-12-11T09:10", sent)
        self.assertNotIn("Dans 7 jours : TD Allemand", self.log.read_text() if self.log.exists() else "")


class Actualisation(Base):
    def setUp(self):
        super().setUp()
        self.src = self.p.new_source("ADE", "https://ade.exemple.fr/cal.ics")
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-07T08:00"
        self.p.import_events(self.src, ics.parse(ICS.format(plus="")))
        self.p.save()
        self.appels = []

    def faux(self, plus="", erreur=False):
        def fetch(url):
            self.appels.append(url)
            if erreur:
                raise OSError("pas de réseau")
            return ICS.format(plus=plus)
        return fetch

    def test_rien_avant_12_h(self):
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-07T19:00"
        self.assertIsNone(r.actualiser(self.p, self.faux()))
        self.assertEqual(self.appels, [])

    def test_nouveau_partiel_signale(self):
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-08T08:30"
        nouveaux = r.actualiser(self.p, self.faux(PARTIEL))
        self.assertEqual(nouveaux, [("Partiel Allemand", "2026-12-18T09:00")])
        self.assertIn("Nouveau dans ton emploi du temps : Partiel Allemand", self.log.read_text())
        relu = m.Planner()                                     # bien enregistré
        self.assertEqual(relu.sources[0].last_import, "2026-12-08T08:30")
        self.assertTrue(any(s.title == "Partiel Allemand" for s in relu.sessions))
        self.assertTrue(any(s.title == "Exercices 3 à 7" for s in relu.homework))   # devoirs conservés
        self.assertEqual(r.actualiser(m.Planner(), self.faux(PARTIEL)), None)        # 12 h pas écoulées

    def test_reimport_sans_nouveaute_silencieux(self):
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-08T08:30"
        self.assertEqual(r.actualiser(self.p, self.faux()), [])
        self.assertFalse(self.log.exists())

    def test_reseau_coupe_rien_ne_change(self):
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-08T08:30"
        self.assertIsNone(r.actualiser(self.p, self.faux(erreur=True)))
        self.assertEqual(m.Planner().sources[0].last_import, "2026-12-07T08:00")   # on réessaiera


if __name__ == "__main__":
    unittest.main()
