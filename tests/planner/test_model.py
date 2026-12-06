"""Tests de SMOKY PLANNER (modèle et lecture ICS) : TZ=Europe/Paris python3 -m unittest discover -s tests/planner"""
import os, sys, tempfile, time, unittest
from datetime import date, datetime
from pathlib import Path
os.environ["TZ"] = "Europe/Paris"; time.tzset()
sys.path.insert(0, os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner")))
from smoky_planner import ics, model as m

ADE = """BEGIN:VCALENDAR\r
VERSION:2.0\r
PRODID:-//ADE/version 6.0\r
BEGIN:VEVENT\r
DTSTART:20261207T070000Z\r
DTEND:20261207T090000Z\r
SUMMARY:CM Automatique\r
LOCATION:Amphi B\r
DESCRIPTION:\\nL1 SPI G2\\nDUPONT Marie\\n(Exporté le:01/12/2026)\\n\r
UID:ADEa1\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART;TZID=Europe/Paris:20261208T101500\r
DTEND;TZID=Europe/Paris:20261208T121500\r
SUMMARY:TD Allemand\r
LOCATION:Salle B204\\, bât. Matisse\r
RRULE:FREQ=WEEKLY;UNTIL=20270119T235959Z\r
EXDATE;TZID=Europe/Paris:20261222T101500,20261229T101500\r
UID:rec1\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART;VALUE=DATE:20261210\r
SUMMARY:Journée portes ouvertes\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART:20261211T130000Z\r
DTEND:20261211T150000Z\r
SUMMARY:Partiel d'anglais\r
STATUS:CONFIRMED\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART:20261211T150000Z\r
DTEND:20261211T160000Z\r
SUMMARY:Cours annulé\r
STATUS:CANCELLED\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART;TZID=Europe/Paris:20261207T140000\r
DTEND;TZID=Europe/Paris:20261207T170000\r
SUMMARY:TP Solid\r
 Works\r
RRULE:FREQ=WEEKLY;BYDAY=MO,TH;COUNT=4\r
END:VEVENT\r
END:VCALENDAR\r
"""


class Ics(unittest.TestCase):
    def setUp(self):
        self.ev = ics.parse(ADE)

    def test_utc_converti_en_heure_de_paris(self):
        cm = next(e for e in self.ev if e["title"] == "CM Automatique")
        self.assertEqual(cm["start"], "2026-12-07T08:00")
        self.assertEqual((cm["kind"], cm["room"], cm["teacher"]), ("CM", "Amphi B", "DUPONT Marie"))

    def test_repetition_et_exceptions(self):
        td = next(e for e in self.ev if e["title"] == "TD Allemand")
        self.assertEqual(td["room"], "Salle B204, bât. Matisse")
        self.assertEqual(td["weekly_until"], "2027-01-20")   # 23:59 UTC = 00:59 à Paris le 20
        self.assertIn("2026-12-22", td["exdates"])

    def test_journee_entiere_et_annule_ignores(self):
        titres = [e["title"] for e in self.ev]
        self.assertNotIn("Journée portes ouvertes", titres)
        self.assertNotIn("Cours annulé", titres)
        self.assertEqual(next(e for e in self.ev if "Partiel" in e["title"])["kind"], "Examen")

    def test_ligne_repliee_et_byday_deplie(self):
        tp = [e for e in self.ev if e["title"] == "TP SolidWorks"]
        self.assertEqual([e["start"] for e in tp],
                         ["2026-12-07T14:00", "2026-12-10T14:00", "2026-12-14T14:00", "2026-12-17T14:00"])
        self.assertEqual(tp[0]["kind"], "TP")


class Modele(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = m.Planner(Path(self.tmp.name) / "planner.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_import_remplace_seulement_sa_source(self):
        self.p.add_session(title="Révisions", start="2026-12-08T18:00", end="2026-12-08T19:00")
        src = self.p.new_source("ADE")
        self.p.import_events(src, ics.parse(ADE))
        n = len(self.p.sessions)
        self.p.import_events(src, ics.parse(ADE))      # 2e import : pas de doublons
        self.assertEqual(len(self.p.sessions), n)
        self.assertTrue(any(s.title == "Révisions" for s in self.p.sessions))

    def test_semaine_avec_repetitions_et_exceptions(self):
        src = self.p.new_source("ADE")
        self.p.import_events(src, ics.parse(ADE))
        sem = self.p.occurrences(date(2026, 12, 21), date(2026, 12, 27))
        self.assertFalse(any(s.title == "TD Allemand" for _, _, s in sem))   # vacances (EXDATE)
        sem = self.p.occurrences(date(2027, 1, 4), date(2027, 1, 10))
        self.assertEqual([(b.isoformat(timespec="minutes"), s.title) for b, _, s in sem], [("2027-01-05T10:15", "TD Allemand")])

    def test_sauvegarde_et_secours(self):
        s = self.p.add_session(title="TD Maths", start="2026-12-09T08:00", end="2026-12-09T10:00",
                               weekly_until="2027-01-31", room="C12")
        self.p.add_homework("Exercices 3 à 7", "TD Maths", "2026-12-09")
        self.p.save(); self.p.save()
        self.p.path.write_text("{ cassé")
        p2 = m.Planner(self.p.path)
        self.assertEqual(p2.sessions[0].room, "C12")
        self.assertEqual(p2.pending_homework()[0].title, "Exercices 3 à 7")
        p2.delete_session(s.id, only_date="2026-12-16")
        self.assertEqual(len(p2.occurrences(date(2026, 12, 14), date(2026, 12, 20))), 0)
        self.assertEqual(len(p2.occurrences(date(2026, 12, 7), date(2026, 12, 13))), 1)

    def test_type_devine(self):
        for t, k in (("CM Physique", "CM"), ("Allemand - TD", "TD"), ("TP3 électronique", "TP"),
                     ("DS de maths", "Examen"), ("Réunion", "Autre"), ("TP Chimie", "TP")):
            self.assertEqual(m.guess_kind(t), k, t)


if __name__ == "__main__":
    unittest.main()
