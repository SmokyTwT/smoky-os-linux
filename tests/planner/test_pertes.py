"""SMOKY PLANNER, aucune perte (audit v1.21) : fenêtre, widget, rappels et Campus qui écrivent en même temps, coupure à
chaque étape, même calendrier importé deux fois, changement d'heure.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/planner
"""
import os, sys, tempfile, time, unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner")))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QGuiApplication  # noqa: E402
APP = QGuiApplication.instance() or QGuiApplication([])
from smoky_planner import app as a, cli, ics, model as m  # noqa: E402


def cal(*cours):
    """Calendrier : (uid, titre, « 20261210T080000 ») ; une heure par cours."""
    return "BEGIN:VCALENDAR\n" + "".join(
        f"BEGIN:VEVENT\nUID:{u}\nSUMMARY:{t}\nDTSTART:{d}\nDTEND:{d[:9]}{int(d[9:11]) + 1:02d}0000\nEND:VEVENT\n"
        for u, t, d in cours) + "END:VCALENDAR\n"


JANVIER = (("1", "TD Allemand", "20270111T080000"), ("2", "CM Maths", "20270112T080000"))
FEVRIER = (("3", "TP Physique", "20270208T080000"),)


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.f = self.d / "planner.json"
        p = mock.patch.dict(os.environ, SMOKY_PLANNER_DIR=str(self.d), SMOKY_PLANNER_NOW="2026-12-08T08:30")
        p.start()
        self.addCleanup(p.stop)

    def fenetre(self):
        k = a.Backend(m.Planner())
        k._watch.directoryChanged.disconnect()                 # la fenêtre n'a pas encore vu l'écriture de l'autre
        self.addCleanup(k.arreter)
        return k

    def titres(self):
        p = m.Planner()
        return sorted(s.title for s in p.sessions), sorted(h.title for h in p.homework)


class Ensemble(Base):
    def test_widget_et_fenetre(self):
        """Devoir ajouté par le widget pendant que la fenêtre enregistre : il disparaissait."""
        p = m.Planner()
        h = p.add_homework("Lire", "", "2026-12-10")
        p.save()
        k = self.fenetre()
        self.assertEqual(cli.main(["devoir", "Exercices", "2026-12-09"]), 0)
        self.assertEqual(cli.main(["fait", h.id]), 0)
        k.addHomework("Exposé", "", "2026-12-11")
        self.assertEqual(self.titres()[1], ["Exercices", "Exposé", "Lire"])
        self.assertTrue(m.Planner().get_homework(h.id).done)
        self.assertEqual(len(k.p.homework), 3)                 # la fenêtre les montre aussi

    def test_rappels_et_fenetre_importent_le_meme_emploi_du_temps(self):
        p = m.Planner()
        src = p.new_source("ADE", "https://ade.exemple.fr/cal.ics")
        p.import_events(src, ics.parse(cal(JANVIER[0])))
        p.add_session(title="Tutorat", start="2027-01-13T18:00", end="2027-01-13T19:00")
        p.save()
        x, y = m.Planner(), m.Planner()
        for q in (x, y):
            q.import_events(q.sources[0], ics.parse(cal(*JANVIER)))
        y.add_homework("Exposé")
        x.save()
        y.save()
        self.assertEqual(self.titres(), (["CM Maths", "TD Allemand", "Tutorat"], ["Exposé"]))

    def test_supprime_ici_modifie_la_bas(self):
        p = m.Planner()
        s = p.add_session(title="TD", start="2027-01-13T18:00", end="2027-01-13T19:00")
        t = p.add_session(title="CM", start="2027-01-14T18:00", end="2027-01-14T19:00")
        p.save()
        x, y = m.Planner(), m.Planner()
        x.delete_session(s.id)
        x.delete_session(t.id)
        x.save()
        y.get(s.id).room = "B12"
        y.save()
        self.assertEqual([(z.title, z.room) for z in m.Planner().sessions], [("TD", "B12")])

    def test_fichier_abime_pendant_que_la_fenetre_est_ouverte(self):
        """La bonne copie .bak était remplacée par le fichier vide."""
        p = m.Planner()
        p.add_homework("Lire")
        p.save()
        p.save()
        copie = self.f.with_suffix(".json.bak").read_text()
        self.f.write_text("")
        p.add_homework("Exposé")
        p.save()
        self.assertEqual(self.f.with_suffix(".json.bak").read_text(), copie)
        self.assertEqual(self.titres()[1], ["Exposé", "Lire"])


class Coupure(Base):
    def test_avant_chaque_appel(self):
        for panne in ("coupure", "plein"):
            k = 0
            while True:
                k += 1
                for f in self.d.iterdir():
                    f.unlink()
                p = m.Planner()
                p.add_homework("Lire")
                p.save()
                p.save()
                p.add_homework("Exposé")
                pid = os.fork()
                if not pid:
                    reste = [k]

                    def pannes(vrai):
                        def g(*x, **kw):
                            reste[0] -= 1
                            if not reste[0]:
                                if panne == "coupure":
                                    os._exit(77)
                                raise OSError(28, "Aucun espace disponible")
                            return vrai(*x, **kw)
                        return g
                    for o, n in ((os, "replace"), (os, "rename"), (os, "fsync"), (os, "open"), (Path, "replace")):
                        setattr(o, n, pannes(getattr(o, n)))
                    try:
                        p.save()
                        os._exit(0)
                    except OSError:
                        os._exit(77)
                code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
                q = m.Planner()
                self.assertFalse(q.perdu)
                self.assertIn([h.title for h in q.homework], (["Lire"], ["Lire", "Exposé"]), f"{panne} avant l'appel {k}")
                if code == 0:
                    break
            self.assertGreater(k, 3)


class Import(Base):
    def importer(self, k, nom, *cours):
        f = self.d / nom
        f.write_text(cal(*cours))
        k.importFile(str(f))

    def test_deux_fois_le_meme(self):
        """Le navigateur nomme le second téléchargement « ADECal (1).ics » : chaque cours était en double."""
        k = self.fenetre()
        self.importer(k, "ADECal.ics", *JANVIER)
        self.importer(k, "ADECal.ics", *JANVIER)
        self.assertEqual(self.titres()[0], ["CM Maths", "TD Allemand"])
        self.importer(k, "ADECal (1).ics", *JANVIER)
        self.assertEqual(self.titres()[0], ["CM Maths", "TD Allemand"])
        self.assertEqual([s["name"] for s in k.sources], ["ADECal (1)"])

    def test_autre_periode_sous_le_meme_nom(self):
        """ADE exporte les semaines choisies, toujours dans « ADECal.ics » : importer février effaçait janvier."""
        k = self.fenetre()
        k.saveSession({"title": "Tutorat", "date": "2027-01-13", "start": 1080, "end": 1140})
        self.importer(k, "ADECal.ics", *JANVIER)
        self.importer(k, "ADECal.ics", *FEVRIER)
        self.assertEqual(self.titres()[0], ["CM Maths", "TD Allemand", "TP Physique", "Tutorat"])
        self.importer(k, "ADECal.ics", *JANVIER[:1], ("9", "CM Chimie", "20270115T080000"))       # janvier corrigé : maths annulé
        self.assertEqual(self.titres()[0], ["CM Chimie", "TD Allemand", "TP Physique", "Tutorat"])

    def test_calendrier_sans_cours(self):
        k = self.fenetre()
        self.importer(k, "ADECal.ics", *JANVIER)
        self.importer(k, "ADECal.ics")
        self.assertEqual(self.titres()[0], ["CM Maths", "TD Allemand"])
        self.assertIn("rien n'a changé", k.message)


class Heure(Base):
    def test_cours_hebdomadaire_a_travers_le_changement_d_heure(self):
        """Vérifié sans défaut : 8 h reste 8 h après le 28 mars et le 31 octobre 2027."""
        ancien = os.environ.get("TZ")

        def remettre():
            os.environ.pop("TZ", None) if ancien is None else os.environ.__setitem__("TZ", ancien)
            time.tzset()
        self.addCleanup(remettre)
        os.environ["TZ"] = "Europe/Paris"
        time.tzset()
        base = ("BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:1\nSUMMARY:TD\nDTSTART{}\nDTEND{}\nRRULE:FREQ=WEEKLY;COUNT={}\nEND:VEVENT\n"
                "END:VCALENDAR\n")
        p = m.Planner()
        for debut, fin, n in ((";TZID=Europe/Paris:20270322T080000", ";TZID=Europe/Paris:20270322T100000", 3),
                              (":20271025T060000Z", ":20271025T080000Z", 3)):
            p.import_events(p.new_source(debut), ics.parse(base.format(debut, fin, n)))
        occ = p.occurrences(date(2027, 3, 1), date(2027, 11, 30))
        self.assertEqual([(b.hour, (e - b).seconds) for b, e, _ in occ], [(8, 7200)] * 6)


if __name__ == "__main__":
    unittest.main()
