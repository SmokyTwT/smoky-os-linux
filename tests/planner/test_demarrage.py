"""SMOKY PLANNER : démarrage léger (v1.16, « faible empreinte »).
Mesuré : la lecture des .ics (urllib.request → http.client, ssl, email ; zoneinfo) coûtait ≈ 30 ms de processeur
à chaque lancement, et les fenêtres surgissantes (fiche, ajout, devoir, rappel, cours d'un devoir, import) ≈ 23 ms
et ≈ 3 Mo sans être vues. Elles sont maintenant chargées à la première utilisation ; ce test garde ce gain sans
chronomètre.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/planner
"""
import os, re, subprocess, sys, tempfile, unittest
from pathlib import Path

LIB = os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner"))
sys.path.insert(0, LIB)
QML = Path(LIB) / "smoky_planner/main.qml"
LOURDS = ("smoky_planner.ics", "urllib.request", "http.client", "ssl", "zoneinfo")

# Lance l'appli entière (mode capture : elle se ferme après la première capture) et liste, à la sortie, les
# modules lourds qui ont été importés pendant ce démarrage.
SONDE = """
import atexit, runpy, sys
LOURDS = %r
atexit.register(lambda: print("LOURDS :", ",".join(m for m in LOURDS if m in sys.modules), file=sys.stderr))
sys.argv = ["smoky-planner"]
runpy.run_module("smoky_planner.app", run_name="__main__", alter_sys=True)
""" % (LOURDS,)


class Demarrage(unittest.TestCase):
    def test_lecture_ics_pas_importee_au_lancement(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SMOKY_MULTI_INSTANCE="1", SMOKY_PLANNER_DIR=d,
                       SMOKY_PLANNER_NO_SYNC="1", SMOKY_PLANNER_SCREENSHOT=str(Path(d) / "p.png"), PYTHONPATH=LIB,
                       SMOKY_PLANNER_NOW="2026-12-08T10:40", HOME=d)
            r = subprocess.run([sys.executable, "-c", SONDE], env=env, capture_output=True, text=True, timeout=90)
            self.assertTrue((Path(d) / "p.png").is_file(), r.stderr[-1500:])
            lignes = [l for l in r.stderr.splitlines() if l.startswith("LOURDS :")]
            self.assertEqual(lignes, ["LOURDS : "], r.stderr[-1500:])

    def test_rappels_sans_le_reseau_en_memoire(self):
        """Service de fond : http, ssl et email pesaient 4,3 Mo en permanence. Chargés s'il y a de quoi actualiser."""
        code = ("import sys\nfrom smoky_planner import model as m, reminders as r\np = m.Planner()\n"
                "r.actualiser(p); r.check(p, {})\nprint([x for x in %r if x in sys.modules])\n"
                "p.sources.append(p.new_source('ADE', 'https://ade.exemple.fr/cal.ics'))\n"
                "r.actualiser(p, lambda url: 'BEGIN:VCALENDAR\\nEND:VCALENDAR\\n')\n"
                "print('smoky_planner.ics' in sys.modules)" % (LOURDS,))
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, SMOKY_PLANNER_DIR=d, PYTHONPATH=LIB, SMOKY_PLANNER_NOW="2026-12-08T10:40", HOME=d)
            r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout.split("\n")[:2], ["[]", "True"], r.stderr)

    def test_import_dun_fichier_ics_marche_toujours(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.instance() or QGuiApplication([])
        from smoky_planner import app as a, model as m
        ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:1\r\nDTSTART:20261209T080000Z\r\n"
               "DTEND:20261209T100000Z\r\nSUMMARY:TD Physique\r\nLOCATION:C3\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        with tempfile.TemporaryDirectory() as d:
            os.environ["SMOKY_PLANNER_NOW"] = "2026-12-08T10:40"
            try:
                f = Path(d) / "L1.ics"
                f.write_text(ics)
                b = a.Backend(m.Planner(Path(d) / "planner.json"))
                b.importFile(f.as_uri())
                self.assertIn("1 séance importée", b.message)
                self.assertEqual([e["title"] for e in b.events], ["TD Physique"])
            finally:
                os.environ.pop("SMOKY_PLANNER_NOW")

    def test_fenetres_surgissantes_creees_a_la_demande(self):
        qml = QML.read_text()
        # aucune fenêtre surgissante créée d'office : chacune dans un Loader inactif au départ
        popups = re.findall(r"^.*\bPopup \{.*$", qml, re.M)
        self.assertGreaterEqual(len(popups), 6, popups)
        for ligne in popups:
            self.assertRegex(ligne, r"Loader \{ id: \w+L; active: false; sourceComponent: Component \{ Popup \{$")
        # on ne les appelle plus par leur id hors de leur propre composant
        fenetre = qml.split("// ---------------------------------------------------------------- fiche")[0]
        for nom in re.findall(r"Loader \{ id: (\w+)L; active: false", qml):
            dehors = [l for l in fenetre.splitlines() if re.search(rf"\b{nom}\.(open|show|ouvrir|openNew|openEdit|visible)\b", l)]
            self.assertEqual(dehors, [], nom)

    def test_devoirs_et_prochain_cours_calcules_une_fois(self):
        """La liste des devoirs était refaite à chaque valeur lue par la fenêtre (226 fois pour 25 devoirs) et l'emploi du
        temps reparcouru 44 fois, à l'ouverture puis à chaque minute."""
        code = """
import collections, os, runpy
from datetime import date, timedelta
from smoky_planner import model as m
p = m.Planner()
for i in range(25):
    p.add_homework(f"Devoir {i}", "Analyse", (date(2026, 12, 9) + timedelta(i)).isoformat())
p.add_session(title="Partiel", kind="Examen", start="2026-12-10T08:00", end="2026-12-10T10:00")
p.save()
n = collections.Counter()
for nom in ("pending_homework", "occurrences"):
    def poser(nom, vrai):
        setattr(m.Planner, nom, lambda self, *a: (n.update([nom]), vrai(self, *a))[1])
    poser(nom, getattr(m.Planner, nom))
from PySide6.QtGui import QGuiApplication
def fin(*_):
    print("RESULTAT", n["pending_homework"], n["occurrences"], flush=True)
    os._exit(0)
QGuiApplication.exec = staticmethod(fin)
runpy.run_module("smoky_planner.app", run_name="__main__", alter_sys=True)
"""
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SMOKY_MULTI_INSTANCE="1", SMOKY_PLANNER_DIR=d, SMOKY_PLANNER_NO_SYNC="1",
                       PYTHONPATH=LIB, SMOKY_PLANNER_NOW="2026-12-08T10:40", HOME=d)
            r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=90)
        ligne = next((l for l in r.stdout.splitlines() if l.startswith("RESULTAT ")), "")
        self.assertTrue(ligne, r.stdout + r.stderr[-1500:])
        devoirs, parcours = map(int, ligne.split()[1:])
        self.assertLessEqual(devoirs, 2)
        self.assertLessEqual(parcours, 15)

    def test_seances_hors_periode_sautees_sans_rien_perdre(self):
        from datetime import date
        from smoky_planner import model as m
        with tempfile.TemporaryDirectory() as d:
            p = m.Planner(Path(d) / "planner.json")
            for debut, fin, suite in (("2026-12-06T22:00", "2026-12-07T01:00", ""), ("2026-12-07T08:00", "2026-12-07T10:00", ""),
                                      ("2026-12-13T08:00", "2026-12-13T10:00", ""), ("2026-12-14T08:00", "2026-12-14T10:00", ""),
                                      ("2026-09-09T08:00", "2026-09-09T10:00", "2027-01-15")):
                p.add_session(title=debut, kind="CM", start=debut, end=fin, weekly_until=suite)
            vues = [b.isoformat()[:10] for b, _, _ in p.occurrences(date(2026, 12, 7), date(2026, 12, 13))]
            self.assertEqual(vues, ["2026-12-07", "2026-12-09", "2026-12-13"])


if __name__ == "__main__":
    unittest.main()
