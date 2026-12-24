"""Rappels de SMOKY PLANNER (smoky-session) avec une fausse heure et un faux notify-send."""
import os, stat, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "ancien"))      # ancien module, figé : écrit les données que lit le service
from smoky_planner import model as m  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
from pont import Pont  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "notify"))
from test_avis_repetes import Scene  # noqa: E402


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


class DelaiRappel(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        p = mock.patch.dict(os.environ, SMOKY_PLANNER_NOW="2026-12-15T09:00", SMOKY_PLANNER_DIR=str(self.d))
        p.start()
        self.addCleanup(p.stop)
        self.p = m.Planner()
        self.p.add_session(title="TD Allemand", start="2026-12-15T10:15", end="2026-12-15T12:15", weekly_until="2027-01-19")
        self.p.add_homework("Exercices 3 à 7", "TD Allemand", "2026-12-16")
        self.p.save()
        self.notifs = []
        self.pont = Pont()
        self.addCleanup(self.pont.fermer)

    def delai(self, minutes):
        """Ce que fait la fiche « Rappel » de l'appli : la clé écrite dans planner.json."""
        self.p.reminder_minutes = minutes
        self.p.save()

    def relu(self):
        return m.Planner(self.p.path)

    def check(self, p, sent):
        return self.pont.check(p, sent, lambda titre, *_: self.notifs.append(titre))

    def rappels_entre(self, delai):
        """Minutes avant le cours de 10 h 15 où le rappel part, en regardant chaque minute de 9 h à 10 h 15."""
        self.delai(delai)
        p, sent, out = self.relu(), {}, []
        for minute in range(0, 76):
            os.environ["SMOKY_PLANNER_NOW"] = f"2026-12-15T{9 + minute // 60:02d}:{minute % 60:02d}"
            if self.check(p, sent):
                out.append(75 - minute)
        return out

    def test_chaque_delai_propose(self):
        self.assertEqual(self.p.reminder_minutes, 15)                     # valeur de départ inchangée
        for delai in (5, 10, 15, 30, 60):
            self.assertEqual(self.rappels_entre(delai), [delai], delai)   # une seule fois, à l'heure dite
        self.assertEqual(self.rappels_entre(0), [])                       # aucun

    def test_sans_rappel_le_partiel_et_les_devoirs_restent_annonces(self):
        self.p.add_session(title="Partiel Allemand", start="2026-12-16T09:00", end="2026-12-16T11:00")
        self.delai(0)
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T18:30"
        self.check(self.relu(), {})
        self.assertEqual(self.notifs, ["Demain : Partiel Allemand", "Pour demain : 1 devoir"])
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-16T08:50"
        self.assertEqual([k for k in self.check(self.relu(), {}) if k.startswith("cours:")], [])

    def test_delai_raccourci_apres_un_premier_rappel(self):
        sent = {}
        self.delai(60)
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T09:20"
        self.assertEqual(len(self.check(self.relu(), sent)), 1)
        self.delai(5)                                             # rappelé 55 min avant, il en veut un à 5 min
        self.assertEqual(self.check(self.relu(), sent), [])
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T10:11"
        self.assertEqual(len(self.check(self.relu(), sent)), 1)
        self.assertEqual(self.check(self.relu(), sent), [])

    def test_service_en_marche_prend_le_nouveau_delai_sans_relance_ni_reveil_de_plus(self):
        """Le vrai service tourne (une seule fois lancé) ; l'appli change le délai : l'écriture du fichier le réveille."""
        s = Scene(SMOKY_PLANNER_DIR=str(self.d), SMOKY_PLANNER_NOW="2026-12-15T09:50")      # 25 min avant : rien avec 15 min
        self.addCleanup(s.arreter)
        s.etat(); s.demarrer(); s.calme()

        def reveils():
            t = Path(f"/proc/{s.p.pid}/status").read_text()
            return int(t.split("\nvoluntary_ctxt_switches:")[1].split()[0])
        avant = reveils(); time.sleep(2)
        self.assertEqual(reveils() - avant, 0)
        self.assertEqual(s.avis("Dans"), [])
        self.delai(30)
        s.attendre(lambda: s.avis("Dans"), 5); s.calme()
        self.assertEqual(len(s.avis("Dans 25 min : TD Allemand")), 1)
        self.assertEqual(len(s.avis("Dans")), 1)


if __name__ == "__main__":
    unittest.main()
