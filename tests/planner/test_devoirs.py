"""SMOKY PLANNER : cours d'un devoir choisi dans l'emploi du temps, suppression confirmée (v1.12).
Le champ « course » existait déjà dans planner.json (rempli seulement par la ligne de commande) : aucun champ
nouveau, une version plus ancienne relit et réécrit le fichier sans rien perdre (testé ci-dessous avec les
classes de la v1.11, recopiées telles quelles).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/planner
"""
import json, os, sys, tempfile, unittest
from dataclasses import asdict, dataclass, field
from pathlib import Path
LIB = os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner"))
sys.path.insert(0, LIB)
from smoky_planner import model as m


# --- planner.json tel que la v1.11 le lit et l'écrit (model.py de la v1.11 : Session, Homework, IcsSource, save)
@dataclass
class SessionV111:
    id: str
    title: str
    kind: str
    start: str
    end: str
    room: str = ""
    teacher: str = ""
    notes: str = ""
    weekly_until: str = ""
    exdates: list = field(default_factory=list)
    source: str = "manuel"
    uid: str = ""


@dataclass
class HomeworkV111:
    id: str
    title: str
    course: str = ""
    due: str = ""
    done: bool = False


@dataclass
class IcsSourceV111:
    id: str
    name: str
    url: str = ""
    last_import: str = ""


def relire_et_reecrire_en_v111(path: Path):
    d = json.loads(path.read_text())
    sessions = [SessionV111(**s) for s in d.get("sessions", [])]       # TypeError si un champ inconnu apparaît
    homework = [HomeworkV111(**h) for h in d.get("homework", [])]
    sources = [IcsSourceV111(**s) for s in d.get("sources", [])]
    path.write_text(json.dumps({"format": 1, "reminder_minutes": int(d.get("reminder_minutes", 15)),
                                "sessions": [asdict(s) for s in sessions], "homework": [asdict(h) for h in homework],
                                "sources": [asdict(s) for s in sources]}, ensure_ascii=False, indent=1))


class Devoirs(unittest.TestCase):
    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtGui import QGuiApplication
        self.app = QGuiApplication.instance() or QGuiApplication([])
        from smoky_planner import app as a
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T10:00"
        self.p = m.Planner(Path(self.tmp.name) / "planner.json")
        self.p.add_session(title="TD Allemand", start="2026-12-08T10:15", end="2026-12-08T12:15", weekly_until="2027-01-19")
        self.p.add_session(title="CM Maths", start="2026-12-15T08:00", end="2026-12-15T11:00")     # en cours
        self.p.add_session(title="CM Maths", start="2026-12-17T08:00", end="2026-12-17T10:00")     # même intitulé
        self.p.add_session(title="TP Chimie", start="2026-12-14T14:00", end="2026-12-14T17:00")    # passé
        self.p.add_session(title="atelier CV", start="2027-03-01T14:00", end="2027-03-01T16:00")   # dans 2 mois
        self.b = a.Backend(self.p)

    def tearDown(self):
        os.environ.pop("SMOKY_PLANNER_NOW", None)
        self.tmp.cleanup()

    def test_cours_proposes_les_prochains_d_abord_sans_doublon(self):
        self.assertEqual(self.b.courses, ["CM Maths", "TD Allemand", "atelier CV", "TP Chimie"])

    def test_devoir_avec_cours_enregistre(self):
        self.b.addHomework("Exercices 3 à 7", "TD Allemand", "2026-12-16")
        self.assertEqual(self.b.message, "Devoir ajouté · TD Allemand")
        self.b.addHomework("Lire le chapitre 2", "", "2026-12-17")
        self.assertEqual(self.b.message, "Devoir ajouté")
        relu = m.Planner(self.p.path)
        self.assertEqual([(h.title, h.course) for h in relu.homework],
                         [("Exercices 3 à 7", "TD Allemand"), ("Lire le chapitre 2", "")])
        self.assertEqual(self.b.homework[0]["course"], "TD Allemand")

    def test_suppression_annoncee(self):
        self.b.addHomework("Exercices 3 à 7", "TD Allemand", "2026-12-16")
        hid = self.p.homework[0].id
        self.b.deleteHomework(hid)
        self.assertEqual(self.b.message, "« Exercices 3 à 7 » supprimé")
        self.assertEqual(m.Planner(self.p.path).homework, [])
        self.b.deleteHomework(hid)                                  # déjà supprimé : rien ne se passe
        self.assertEqual(self.b.message, "« Exercices 3 à 7 » supprimé")

    def test_retour_arriere_vers_la_v111_sans_perte(self):
        self.b.addHomework("Exercices 3 à 7", "TD Allemand", "2026-12-16")
        self.b.toggleHomework(self.p.homework[0].id)
        relire_et_reecrire_en_v111(self.p.path)                     # l'ancienne version ouvre puis enregistre
        relu = m.Planner(self.p.path)                               # puis on remonte en v1.12
        h = relu.homework[0]
        self.assertEqual((h.title, h.course, h.due, h.done), ("Exercices 3 à 7", "TD Allemand", "2026-12-16", True))
        self.assertEqual(len(relu.sessions), 5)


if __name__ == "__main__":
    unittest.main()
