"""SMOKY PLANNER : cours en même temps (v1.12). Avant, des cours qui se chevauchaient étaient dessinés au même
endroit de la grille : le dernier recouvrait les autres (deux groupes de TD importés d'ADE, une option, des
révisions ajoutées sur un TD…). Ils sont maintenant rangés côte à côte, signalés, et l'ajout d'un cours prévient.
Rien n'est ajouté au fichier planner.json (calcul à la volée) : une version plus ancienne le relit telle quelle.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/planner
"""
import json, os, sys, tempfile, unittest
from datetime import date, datetime
from pathlib import Path
LIB = os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner"))
sys.path.insert(0, LIB)
from smoky_planner import model as m


def S(titre, debut, fin, **kw):
    return m.Session(id=titre, title=titre, kind="Autre", start=debut, end=fin, **kw)


def occ(*seances):
    return [(s.start_dt, s.end_dt, s) for s in seances]


class Disposition(unittest.TestCase):
    def test_trois_cours_en_meme_temps_trois_couloirs(self):
        a = S("A", "2026-12-16T09:45", "2026-12-16T11:15")
        b = S("B", "2026-12-16T10:00", "2026-12-16T12:00")
        c = S("C", "2026-12-16T10:30", "2026-12-16T12:30")
        p = m.disposer(occ(a, b, c))
        self.assertEqual([(x.couloir, x.couloirs) for x in p], [(0, 3), (1, 3), (2, 3)])
        self.assertEqual([sorted(x.voisins) for x in p], [[1, 2], [0, 2], [0, 1]])

    def test_cours_qui_se_touchent_ne_se_chevauchent_pas(self):
        a = S("A", "2026-12-14T08:00", "2026-12-14T10:00")
        b = S("B", "2026-12-14T10:00", "2026-12-14T12:00")
        p = m.disposer(occ(a, b))
        self.assertEqual([(x.couloir, x.couloirs, x.voisins) for x in p], [(0, 1, []), (0, 1, [])])
        self.assertNotEqual(p[0].groupe, p[1].groupe)

    def test_chaine_reutilise_le_couloir_libere(self):
        # A 8–10, B 9–11, C 10:30–12 : C reprend le couloir de A (fini à 10 h), deux couloirs suffisent
        a = S("A", "2026-12-15T08:00", "2026-12-15T10:00")
        b = S("B", "2026-12-15T09:00", "2026-12-15T11:00")
        c = S("C", "2026-12-15T10:30", "2026-12-15T12:00")
        p = m.disposer(occ(a, b, c))
        self.assertEqual([(x.couloir, x.couloirs) for x in p], [(0, 2), (1, 2), (0, 2)])
        self.assertEqual([x.voisins for x in p], [[1], [0, 2], [1]])
        self.assertEqual(len({x.groupe for x in p}), 1)

    def test_jours_differents_independants(self):
        a = S("A", "2026-12-15T08:00", "2026-12-15T10:00")
        b = S("B", "2026-12-16T08:00", "2026-12-16T10:00")
        self.assertEqual([(x.couloir, x.couloirs, x.voisins) for x in m.disposer(occ(a, b))], [(0, 1, []), (0, 1, [])])

    def test_cours_sans_duree_compte_quinze_minutes(self):
        # affiché sur 15 min dans la grille : il ne doit pas être recouvert par le cours qui commence à 10:05
        a = S("A", "2026-12-15T10:00", "2026-12-15T10:00")
        b = S("B", "2026-12-15T10:05", "2026-12-15T11:00")
        self.assertEqual([x.couloirs for x in m.disposer(occ(a, b))], [2, 2])

    def test_ordre_de_la_liste_conserve(self):
        a = S("Tard", "2026-12-15T14:00", "2026-12-15T15:00")
        b = S("Tôt", "2026-12-15T08:00", "2026-12-15T09:00")
        self.assertEqual([x.seance.title for x in m.disposer(occ(a, b))], ["Tard", "Tôt"])


class Planificateur(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = m.Planner(Path(self.tmp.name) / "planner.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_conflits_d_un_cours_hebdomadaire_sauf_jour_exclu(self):
        td = self.p.add_session(title="TD Allemand", start="2026-12-08T10:15", end="2026-12-08T12:15",
                                weekly_until="2027-01-19", exdates=["2026-12-15"])
        self.p.add_session(title="Révisions", start="2026-12-15T11:00", end="2026-12-15T12:00")
        self.p.add_session(title="CM Maths", start="2026-12-22T11:00", end="2026-12-22T13:00")
        self.assertEqual(self.p.conflits(date(2026, 12, 14), date(2026, 12, 20)), [])     # TD exclu ce jour-là
        g = self.p.conflits(date(2026, 12, 21), date(2026, 12, 27))
        self.assertEqual([[x.seance.title for x in grp] for grp in g], [["TD Allemand", "CM Maths"]])
        self.assertEqual([(d.isoformat(), s.title) for d, s in self.p.chevauchements(td)],
                         [("2026-12-22", "CM Maths")])

    def test_chevauchements_d_un_cours_isole(self):
        a = self.p.add_session(title="TD Physique", start="2026-12-17T08:00", end="2026-12-17T10:00")
        self.p.add_session(title="Révisions", start="2026-12-17T09:00", end="2026-12-17T10:00")
        self.p.add_session(title="CM Chimie", start="2026-12-17T10:00", end="2026-12-17T11:00")   # se touchent
        self.assertEqual([s.title for _, s in self.p.chevauchements(a)], ["Révisions"])

    def test_aucun_champ_ajoute_au_fichier(self):
        """Retour arrière ostree : l'ancienne version relit et réécrit planner.json sans rien perdre, puisque les
        chevauchements ne sont jamais enregistrés (mêmes clés qu'avant la v1.12)."""
        self.p.add_session(title="TD A", start="2026-12-17T08:00", end="2026-12-17T10:00")
        self.p.add_session(title="TD B", start="2026-12-17T09:00", end="2026-12-17T10:00")
        self.p.conflits(date(2026, 12, 14), date(2026, 12, 20))
        self.p.save()
        d = json.loads(self.p.path.read_text())
        self.assertEqual(set(d), {"format", "reminder_minutes", "sessions", "homework", "sources"})
        self.assertEqual(set(d["sessions"][0]), {"id", "title", "kind", "start", "end", "room", "teacher", "notes",
                                                 "weekly_until", "exdates", "source", "uid"})
        self.assertEqual(d["format"], 1)


class Fenetre(unittest.TestCase):
    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtGui import QGuiApplication
        self.app = QGuiApplication.instance() or QGuiApplication([])
        from smoky_planner import app as a
        self.a = a
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T10:00"
        self.p = m.Planner(Path(self.tmp.name) / "planner.json")

    def tearDown(self):
        os.environ.pop("SMOKY_PLANNER_NOW", None)
        self.tmp.cleanup()

    def test_evenements_avec_couloirs_et_voisins(self):
        self.p.add_session(title="TD Anglais", start="2026-12-16T09:45", end="2026-12-16T11:15")
        self.p.add_session(title="CM Réseaux", start="2026-12-16T10:00", end="2026-12-16T12:00")
        self.p.add_session(title="CM Probas", start="2026-12-15T08:00", end="2026-12-15T09:30")
        b = self.a.Backend(self.p)
        ev = {e["title"]: e for e in b.events}
        self.assertEqual((ev["TD Anglais"]["lane"], ev["TD Anglais"]["lanes"], ev["TD Anglais"]["conflict"]), (0, 2, True))
        self.assertEqual((ev["CM Réseaux"]["lane"], ev["CM Réseaux"]["lanes"]), (1, 2))
        self.assertEqual([(o["title"], o["time"], o["lane"]) for o in ev["TD Anglais"]["others"]],
                         [("CM Réseaux", "10:00 – 12:00", 1)])
        self.assertEqual((ev["CM Probas"]["lanes"], ev["CM Probas"]["conflict"], ev["CM Probas"]["others"]), (1, False, []))

    def test_encart_des_14_prochains_jours(self):
        self.p.add_session(title="Passé A", start="2026-12-14T08:00", end="2026-12-14T10:00")
        self.p.add_session(title="Passé B", start="2026-12-14T09:00", end="2026-12-14T10:00")
        self.p.add_session(title="TD Physique", start="2026-12-17T08:00", end="2026-12-17T10:00")
        self.p.add_session(title="Révisions", start="2026-12-17T09:00", end="2026-12-17T10:30")
        self.p.add_session(title="Loin A", start="2027-01-05T08:00", end="2027-01-05T10:00")   # au-delà de 14 jours
        self.p.add_session(title="Loin B", start="2027-01-05T09:00", end="2027-01-05T10:00")
        b = self.a.Backend(self.p)
        self.assertEqual(b.conflicts, [{"date": "2026-12-17", "count": 2, "titles": ["TD Physique", "Révisions"],
                                        "when": "jeu. 17 déc. · 08:00 – 10:30"}])
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-17T10:31"                                  # fini : plus d'alerte
        self.assertEqual(b.conflicts, [])

    def test_aller_au_jour_du_conflit(self):
        b = self.a.Backend(self.p)
        b.goTo("2026-12-24")
        self.assertEqual((b.view, b.weekLabel, b.dayIndex), ("jour", "21 – 27 déc. 2026", 3))

    def test_ajout_d_un_cours_previent_du_chevauchement(self):
        b = self.a.Backend(self.p)
        self.p.add_session(title="TD Physique", start="2026-12-17T08:00", end="2026-12-17T10:00")
        self.assertTrue(b.saveSession({"title": "Révisions", "kind": "Autre", "date": "2026-12-17", "start": 9 * 60,
                                       "end": 10 * 60, "room": "", "teacher": "", "weeks": 0}))
        self.assertEqual(b.message, "« Révisions » ajouté · en même temps que « TD Physique » (jeu. 17 déc.)")
        self.assertTrue(b.saveSession({"title": "Sport", "kind": "Autre", "date": "2026-12-17", "start": 10 * 60,
                                       "end": 11 * 60, "room": "", "teacher": "", "weeks": 0}))
        self.assertEqual(b.message, "« Sport » ajouté")                     # commence quand les autres finissent
        self.assertTrue(b.saveSession({"title": "Club", "kind": "Autre", "date": "2026-12-17", "start": 8 * 60,
                                       "end": 11 * 60, "room": "", "teacher": "", "weeks": 2}))
        self.assertEqual(b.message, "« Club » ajouté · en même temps que 3 cours (dès le jeu. 17 déc.)")
        self.assertEqual(len(m.Planner(self.p.path).sessions), 4)          # enregistré quand même


if __name__ == "__main__":
    unittest.main()
