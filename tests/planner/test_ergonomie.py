"""SMOKY PLANNER : rien de coupé, rien qui déborde, cibles ≥ 44 px, avec une semaine chargée (intitulés longs,
salles, enseignants, devoirs), aux largeurs du Z13 et aux deux polices (v0.97, détecteur partagé smoky_ui.capture).
Audit v0.97 : horaire « 09:45 – 11:15 · D1… » coupé avec la salle, échéance des devoirs coupée (« · j… »),
case « devoir fait » de 26 × 26 px, « Importer » hors de la fenêtre à la largeur minimale (720 px).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/planner
"""
import os, re, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_PLANNER_LIB", str(ROOT / "system/usr/lib/smoky-planner"))
sys.path.insert(0, LIB)
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))
from smoky_ui.capture import DEFAUTS  # noqa: E402

_FONTS = ROOT / "system/usr/share/fonts/smoky"
FONTS = {"SMOKY_FONTS_DIR": str(_FONTS)} if _FONTS.is_dir() else {}
MINI = int(re.search(r"minimumWidth:\s*(\d+)", (Path(LIB) / "smoky_planner/main.qml").read_text()).group(1))


def semaine_chargee(d):
    from smoky_planner import model as m
    os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T10:00"
    try:
        p = m.Planner(Path(d) / "planner.json")
        for titre, debut, fin, salle, prof in (
                ("CM Analyse numérique et optimisation", "14T08:00", "14T10:00", "Amphithéâtre Marie Curie", "Mme Dupont-Leclerc"),
                ("TD Algèbre linéaire", "14T10:15", "14T12:15", "Bât. C – salle 204", "M. Nguyen"),
                ("TP Programmation orientée objet (Java)", "14T14:00", "14T17:00", "Salle informatique B012", "M. Bernard-Rousseau"),
                ("CM Probabilités et statistiques", "15T08:00", "15T09:30", "Amphi A", "Mme Lefèvre"),
                ("TD Anglais scientifique", "15T09:45", "15T11:15", "D110", "Mrs Thompson"),
                ("CM Systèmes d'exploitation", "15T13:30", "15T15:30", "Amphi B", "M. Lambert"),
                ("TP Électronique numérique", "16T08:00", "16T12:00", "Laboratoire E-142", "M. Martin"),
                ("TD Bases de données relationnelles", "16T14:00", "16T16:00", "C302", "Mme Garcia"),
                ("CM Réseaux et télécommunications", "17T10:00", "17T12:00", "Amphithéâtre Pierre-Gilles de Gennes", "M. Petit"),
                ("TD Physique quantique", "17T13:30", "17T15:00", "B201", "Mme Roux"),
                ("Partiel Algèbre linéaire", "18T09:00", "18T12:00", "Gymnase universitaire", "M. Nguyen"),
                ("TD Méthodologie du travail universitaire", "18T14:00", "18T15:30", "A005", "Mme Fontaine")):
            p.add_session(title=titre, start="2026-12-" + debut, end="2026-12-" + fin, room=salle, teacher=prof)
        p.add_homework("Exercices 3 à 7 du polycopié chapitre 4", "TD Algèbre linéaire", "2026-12-16")
        p.add_homework("Rendre le compte rendu du TP d'électronique numérique", "TP Électronique numérique", "2026-12-17")
        p.add_homework("Préparer l'exposé en anglais sur les réseaux de neurones", "TD Anglais scientifique", "2026-12-19")
        p.add_homework("Réviser le partiel", "Algèbre linéaire", "2026-12-18")
        p.save()
    finally:
        os.environ.pop("SMOKY_PLANNER_NOW", None)


class Ergonomie(unittest.TestCase):
    def ouvrir(self, largeur, police, volet=False):
        d = tempfile.mkdtemp()
        semaine_chargee(d)
        shot = Path(d) / "p.png"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SMOKY_MULTI_INSTANCE="1", SMOKY_PLANNER_DIR=d,
                   SMOKY_PLANNER_NO_SYNC="1", SMOKY_PLANNER_SCREENSHOT=str(shot), PYTHONPATH=LIB, HOME=d,
                   SMOKY_PLANNER_NOW="2026-12-15T10:00", SMOKY_PLANNER_WIDTH=str(largeur), SMOKY_POLICE=police, **FONTS)
        if volet:
            env["SMOKY_PLANNER_PANEL"] = "1"
        r = subprocess.run([sys.executable, "-m", "smoky_planner.app"], env=env, capture_output=True, text=True, timeout=90)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        return [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]

    def test_semaine_chargee_sans_defaut(self):
        for largeur in (MINI, 770, 960, 1180):
            for police in ("maquette", "classique"):
                for volet in (False, True):
                    with self.subTest(largeur=largeur, police=police, volet=volet):
                        self.assertEqual(self.ouvrir(largeur, police, volet), [])

    def test_largeur_minimale_tient_dans_le_demi_ecran(self):
        self.assertLessEqual(MINI, 768)          # demi-écran du Z13 à 125 %


if __name__ == "__main__":
    unittest.main()
