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


if __name__ == "__main__":
    unittest.main()
