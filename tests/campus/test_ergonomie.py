"""SMOKY CAMPUS : page des cours une fois connecté (copie hors ligne simulée : cours aux noms longs, sections,
fichiers, notes, devoirs) et page de connexion, aux largeurs du Z13 et aux deux polices (v0.97, smoky_ui.capture).
v1.12 : colonne « Échéances » avec tous les états (en retard, brouillon non envoyé, à rendre, rendu et noté,
dépôt hors Moodle, test du calendrier), et sans echeances.json (copie d'une ancienne version : « État inconnu »).
Audit v0.97 : à 760 px, trois colonnes → contenu du cours réduit à 150 px, « Télécharger » / « Ouvrir » coupés,
titres de section sortis du cadre (même à 1180 px). Sous 1100 px, « À rendre » s'ouvre à la place du cours.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/campus
"""
import json, os, re, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_CAMPUS_LIB", str(ROOT / "system/usr/lib/smoky-campus"))
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))
from smoky_ui.capture import DEFAUTS  # noqa: E402

_FONTS = ROOT / "system/usr/share/fonts/smoky"
FONTS = {"SMOKY_FONTS_DIR": str(_FONTS)} if _FONTS.is_dir() else {}
MINI = int(re.search(r"minimumWidth:\s*(\d+)", (Path(LIB) / "smoky_campus/main.qml").read_text()).group(1))
LONG = "Mathématiques pour l'ingénieur : analyse, algèbre linéaire et probabilités (L2 S3)"


def nouvelle_version(d):
    """Le polycopié au nom long est sur le PC, l'enseignant l'a remplacé depuis (v1.21)."""
    docs = Path(d) / "docs" / LONG.replace(":", "")[:120].replace("  ", " ")
    docs.mkdir(parents=True)
    nom = "Polycopie_Analyse_Chapitre1_Suites_et_series_version_definitive.pdf"
    (docs / nom).write_text("ancien")
    (Path(d) / "campus/telechargements.json").write_text(json.dumps({"version": 1, "dossiers": {docs.name: {
        f"moodle.exemple.fr/f/1/{nom}": {"nom": nom, "taille": 6, "modifie": 1}}}}))


def copie_hors_ligne(d, avec_echeances=True):
    now = int(time.time())

    def mod(i, nom, kind, fichiers=()):
        return {"id": i, "name": nom, "modname": kind, "url": f"https://moodle.exemple.fr/mod/{kind}/view.php?id={i}",
                "contents": [{"type": "file", "filename": f, "filesize": 2_345_678,
                              "fileurl": f"https://moodle.exemple.fr/f/{i}/{f}"} for f in fichiers]}
    cache = {
        "site": "https://moodle.universite-exemple.fr", "fetched": now - 600, "user": "Smoky Étudiant", "userid": 7,
        "sitename": "Moodle", "courses": [
            {"id": 11, "fullname": LONG, "shortname": "MATH-L2-S3"},
            {"id": 12, "fullname": "Programmation orientée objet et conception logicielle", "shortname": "INFO-POO"},
            {"id": 13, "fullname": "Anglais scientifique et technique – groupe 4", "shortname": "ANG-4"},
            {"id": 15, "fullname": "Systèmes d'exploitation", "shortname": "SYS"}],
        "contents": {"11": [
            {"name": "Chapitre 1 – Suites et séries numériques, convergence et critères", "summary": "", "modules": [
                mod(1, "Polycopié du cours complet (version du 2 décembre)", "resource",
                    ["Polycopie_Analyse_Chapitre1_Suites_et_series_version_definitive.pdf"]),
                mod(2, "Feuille de TD n°1 : exercices corrigés et compléments", "resource", ["TD1_corrige.pdf"]),
                mod(3, "Devoir maison n°2 à rendre avant les vacances", "assign"),
                mod(4, "Quiz d'entraînement sur les séries entières", "quiz")]},
            {"name": "Chapitre 2 – Algèbre linéaire", "summary": "x", "modules": [
                mod(6, "Vidéos du cours (lien externe vers la plateforme de l'université)", "url"),
                mod(7, "Annales des partiels 2019 à 2025", "folder", ["Partiel_2025_avec_corrige_detaille.pdf"])]}]},
        "grades": {"11": [{"gradeitems": [
            {"itemname": "Devoir maison n°1 : suites et séries", "gradeformatted": "15,50", "grademax": 20, "itemtype": "mod"},
            {"itemname": "Contrôle continu n°1 (en amphithéâtre)", "gradeformatted": "12,25", "grademax": 20, "itemtype": "mod"},
            {"itemname": None, "gradeformatted": "13,92", "grademax": 20, "itemtype": "course"}]}]},
        "assignments": [
            {"id": 1, "course": LONG, "courseid": 11, "name": "Devoir maison n°2 à rendre avant les vacances", "due": now + 90000, "cmid": 3},
            {"id": 2, "course": "Programmation orientée objet et conception logicielle", "courseid": 12,
             "name": "Projet : gestionnaire de bibliothèque en Java avec interface graphique", "due": now + 5 * 86400, "cmid": 31},
            {"id": 3, "course": "Anglais scientifique et technique – groupe 4", "courseid": 13, "name": "Essay", "due": now - 86400, "cmid": 32},
            {"id": 4, "course": LONG, "courseid": 11, "name": "Devoir maison n°1 : suites et séries", "due": now - 2 * 86400, "cmid": 33},
            {"id": 5, "course": "Systèmes d'exploitation", "courseid": 15, "name": "Compte rendu de TP rendu sur papier", "due": now + 20 * 86400, "cmid": 34},
            {"id": 6, "course": "Systèmes d'exploitation", "courseid": 15, "name": "Rapport de stage (facultatif)", "due": 0, "cmid": 35}]}
    c = Path(d) / "campus"
    c.mkdir()
    (c / "cache.json").write_text(json.dumps(cache, ensure_ascii=False))
    if avec_echeances:
        etat = lambda e, **k: {"etat": e, "note": "", "prolongation": 0, "modifiable": e != "rendu", "quand": now - 3 * 86400, **k}
        (c / "echeances.json").write_text(json.dumps({
            "version": 1, "site": cache["site"], "fetched": now - 600,
            "etats": {"1": etat("brouillon"), "2": etat("a_rendre"), "3": etat("a_rendre"),
                      "4": etat("rendu", note="15,50 / 20,00"), "5": etat("sans_depot"), "6": etat("a_rendre")},
            "autres": [{"id": 900, "nom": "Quiz d'entraînement sur les séries entières", "module": "quiz", "cours": LONG,
                        "coursid": 11, "date": now + 3 * 86400, "url": "https://moodle.universite-exemple.fr/mod/quiz/view.php?id=4"}]},
            ensure_ascii=False))
    return c


class Ergonomie(unittest.TestCase):
    def ouvrir(self, largeur, police, connecte=True, volet=False, echeances=True, neuf=False):
        d = tempfile.mkdtemp()
        shot = Path(d) / "c.png"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SMOKY_MULTI_INSTANCE="1", PYTHONPATH=LIB, HOME=d, XDG_CONFIG_HOME=str(Path(d) / "cfg"),
                   SMOKY_CAMPUS_SCREENSHOT=str(shot), SMOKY_CAMPUS_WIDTH=str(largeur), SMOKY_POLICE=police,
                   SMOKY_CAMPUS_NO_SYNC="1", SMOKY_SECRET_TOOL="/nonexistent", SMOKY_CAMPUS_FILES=str(Path(d) / "docs"),
                   SMOKY_CAMPUS_DIR=str(copie_hors_ligne(d, echeances) if connecte else Path(d) / "vide"),
                   SMOKY_PLANNER_DIR=str(Path(d) / "pl"), **FONTS)
        if neuf:
            nouvelle_version(d)
            shot = Path(os.environ.get("SMOKY_CAMPUS_CAPTURE_NOUVELLE") or shot)
            env["SMOKY_CAMPUS_SCREENSHOT"] = str(shot)
        if volet:
            env["SMOKY_CAMPUS_PANEL"] = "1"
        if os.environ.get("SMOKY_CAMPUS_CAPTURE_ECHEANCES") and connecte and echeances and largeur == 1180 \
                and police == "maquette" and not volet:
            env["SMOKY_CAMPUS_SCREENSHOT"] = os.environ["SMOKY_CAMPUS_CAPTURE_ECHEANCES"]     # capture gardée
            shot = Path(env["SMOKY_CAMPUS_SCREENSHOT"])
        r = subprocess.run([sys.executable, "-m", "smoky_campus.app"], env=env, capture_output=True, text=True, timeout=90)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        return [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]

    def test_cours_connecte_sans_defaut(self):
        for largeur in (MINI, 770, 960, 1180):
            for police in ("maquette", "classique"):
                for volet in (False, True):
                    with self.subTest(largeur=largeur, police=police, volet=volet):
                        self.assertEqual(self.ouvrir(largeur, police, volet=volet), [])

    def test_nouvelle_version_sans_defaut(self):
        """« nouvelle version », « Ouvrir » et « Télécharger » tiennent sur la ligne d'un fichier au nom long."""
        for largeur in (1180, MINI):
            for police in ("maquette", "classique"):
                with self.subTest(largeur=largeur, police=police):
                    self.assertEqual(self.ouvrir(largeur, police, neuf=True), [])

    def test_echeances_sans_etat_connu_sans_defaut(self):
        # copie écrite par une version d'avant les échéances (pas d'echeances.json) : « État inconnu », rien ne casse
        for largeur in (MINI, 1180):
            with self.subTest(largeur=largeur):
                self.assertEqual(self.ouvrir(largeur, "maquette", volet=True, echeances=False), [])

    def test_connexion_sans_defaut(self):
        for largeur in (MINI, 1180):
            for police in ("maquette", "classique"):
                with self.subTest(largeur=largeur, police=police):
                    self.assertEqual(self.ouvrir(largeur, police, connecte=False), [])


if __name__ == "__main__":
    unittest.main()
