"""SMOKY PLANNER : rien de coupé, rien qui déborde, cibles ≥ 44 px, avec une semaine chargée (intitulés longs,
salles, enseignants, devoirs), aux largeurs du Z13 et aux deux polices (v0.97, détecteur partagé smoky_ui.capture).
Audit v0.97 : horaire « 09:45 – 11:15 · D1… » coupé avec la salle, échéance des devoirs coupée (« · j… »),
case « devoir fait » de 26 × 26 px, « Importer » hors de la fenêtre à la largeur minimale (720 px).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/planner
"""
import os, re, shutil, subprocess, sys, tempfile, unittest
from concurrent.futures import ThreadPoolExecutor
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


def semaine_en_conflit(d):
    """Mercredi : trois cours en même temps (deux groupes de TD importés + un TP ajouté) ; jeudi : un TD et des
    révisions qui se chevauchent ; lundi : deux cours qui se touchent sans se chevaucher."""
    from smoky_planner import model as m
    os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T10:00"
    try:
        p = m.Planner(Path(d) / "planner.json")
        for titre, debut, fin, salle, prof in (
                ("CM Analyse numérique et optimisation", "14T08:00", "14T10:00", "Amphithéâtre Marie Curie", "Mme Dupont"),
                ("TD Algèbre linéaire", "14T10:00", "14T12:00", "C204", "M. Nguyen"),
                ("TD Anglais scientifique", "16T09:45", "16T11:15", "D110", "Mrs Thompson"),
                ("CM Réseaux et télécommunications", "16T10:00", "16T12:00", "Amphithéâtre Pierre-Gilles de Gennes", "M. Petit"),
                ("TP Électronique numérique", "16T10:30", "16T12:30", "Laboratoire E-142", "M. Martin"),
                ("TD Physique quantique", "17T08:00", "17T10:00", "B201", "Mme Roux"),
                ("Révisions", "17T09:00", "17T10:00", "", "")):
            p.add_session(title=titre, start="2026-12-" + debut, end="2026-12-" + fin, room=salle, teacher=prof)
        p.add_homework("Rendre le compte rendu du TP d'électronique numérique", "TP Électronique numérique", "2026-12-17")
        p.save()
    finally:
        os.environ.pop("SMOKY_PLANNER_NOW", None)


class Ergonomie(unittest.TestCase):
    def ouvrir(self, largeur, police, volet=False, donnees=semaine_chargee, sortie=False, **extra):
        d = tempfile.mkdtemp()
        donnees(d)
        shot = Path(d) / "p.png"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SMOKY_MULTI_INSTANCE="1", SMOKY_PLANNER_DIR=d,
                   SMOKY_PLANNER_NO_SYNC="1", SMOKY_PLANNER_SCREENSHOT=str(shot), PYTHONPATH=LIB, HOME=d,
                   SMOKY_PLANNER_NOW="2026-12-15T10:00", SMOKY_PLANNER_WIDTH=str(largeur), SMOKY_POLICE=police, **FONTS)
        env.update(extra)
        if volet:
            env["SMOKY_PLANNER_PANEL"] = "1"
        r = subprocess.run([sys.executable, "-m", "smoky_planner.app"], env=env, capture_output=True, text=True, timeout=90)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        defauts = [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]
        return (defauts, r.stderr) if sortie else defauts

    def test_semaine_chargee_sans_defaut(self):
        for largeur in (MINI, 770, 960, 1180):
            for police in ("maquette", "classique"):
                for volet in (False, True):
                    with self.subTest(largeur=largeur, police=police, volet=volet):
                        defauts, err = self.ouvrir(largeur, police, volet, sortie=True)
                        self.assertEqual(defauts, [])
                        self.verifier_titres(err, attendus=0 if volet and largeur < 980 else 12)

    def test_fenetre_basse_sans_defaut(self):
        """Hauteur minimale, puis plus bas encore (clavier tactile ouvert) : la colonne de droite défile. Avant, la liste
        des devoirs tombait à 0-38 px et « Ajouter » sortait de la fenêtre."""
        polices = ("maquette", "classique")
        cas = ([(560, l, p, etat) for l in (MINI, 770, 960, 1180) for p in polices for etat in ("conflits", "Supprimer ?")]
               + [(560, l, p, "liste des cours") for l in (MINI, 1180) for p in polices]
               + [(420, l, p, "conflits") for l in (MINI, 1180) for p in polices])
        modeles = {}                    # préparés une fois (l'heure simulée passe par l'environnement), puis copiés
        for nom, donnees in (("charge", semaine_chargee), ("conflits", semaine_en_conflit)):
            modeles[nom] = Path(tempfile.mkdtemp())
            donnees(modeles[nom])

        def une(c):
            hauteur, largeur, police, etat = c
            modele = modeles["conflits" if etat == "conflits" else "charge"]
            extra = {"Supprimer ?": {"SMOKY_PLANNER_ARMER": "1"},
                     "liste des cours": {"SMOKY_PLANNER_COURS": "TP Programmation orientée objet (Java)"}}.get(etat, {})
            return self.ouvrir(largeur, police, volet=True, SMOKY_PLANNER_HEIGHT=str(hauteur),
                               donnees=lambda d: shutil.copy(modele / "planner.json", d), **extra)

        with ThreadPoolExecutor(4) as pool:
            for c, defauts in zip(cas, pool.map(une, cas)):
                with self.subTest(hauteur=c[0], largeur=c[1], police=c[2], etat=c[3]):
                    self.assertEqual(defauts, [])

    def verifier_titres(self, stderr, attendus):
        """Intitulés des cours dans la grille (v1.12) : jamais coupés au milieu d'un mot (« Révisio/ns »). Chaque
        ligne est faite de mots entiers du titre ; seule une ligne qui finit par « … » peut finir par un début de
        mot (élision). Aucune ligne ne dépasse la largeur du cours."""
        titres = []
        for l in stderr.splitlines():
            m = re.match(r"titre : largeur=([\d.]+) contenu=([\d.]+) \| (.*) \| (.+)$", l)
            if m:
                titres.append((float(m[1]), float(m[2]), m[3].split(" ⏎ "), m[4]))
        self.assertGreaterEqual(len(titres), attendus, stderr[-1500:])
        for largeur, contenu, lignes, titre in titres:
            mots = titre.split()
            self.assertLessEqual(contenu, largeur + 0.5, titre)
            self.assertTrue(lignes and lignes[0], titre)
            for ligne in lignes:
                elidee = ligne.endswith("…")
                jetons = (ligne[:-1] if elidee else ligne).split()
                entiers = jetons[:-1] if elidee else jetons
                for j in entiers:
                    self.assertIn(j, mots, f"« {ligne} » coupe un mot de « {titre} »")
                if elidee and jetons:
                    self.assertTrue(any(w.startswith(jetons[-1]) for w in mots), f"« {ligne} » / « {titre} »")
            # dans l'ordre du titre, sans mot sauté : chaque ligne reprend au mot suivant
            i = 0
            for ligne in lignes:
                elidee = ligne.endswith("…")
                for k, j in enumerate((ligne[:-1] if elidee else ligne).split()):
                    self.assertLess(i, len(mots), titre)
                    if elidee and k == len(ligne[:-1].split()) - 1:
                        self.assertTrue(mots[i].startswith(j), f"« {ligne} » / « {titre} »")
                    else:
                        self.assertEqual(j, mots[i], f"« {ligne} » / « {titre} »")
                    i += 1
            if not any(l.endswith("…") for l in lignes):
                self.assertEqual(" ".join(lignes), " ".join(mots), titre)    # rien de perdu sans « … »

    # ------------------------------------------------------------ cours en même temps (v1.12)
    @staticmethod
    def seances(stderr):
        """Lignes « seance : » du mode capture : [(date, début, fin, x, largeur, visible, caches, titre)]."""
        out = []
        for l in stderr.splitlines():
            m = re.match(r"seance : (\S+) (\d\d:\d\d) – (\d\d:\d\d) x=(-?\d+) largeur=(\d+) visible=(\w+) "
                         r"caches=(\d+) \| (.+)", l)
            if m:
                out.append((m[1], m[2], m[3], int(m[4]), int(m[5]), m[6] == "True", int(m[7]), m[8]))
        return out

    def verifier_couloirs(self, seances, semaine=True):
        """Deux cours visibles qui se chevauchent ne se recouvrent jamais ; chaque cours visible fait au moins
        44 px de large ; en vue Semaine, chaque cours caché est annoncé par un « +N » sur un cours visible du
        même jour (en vue Jour, les autres jours sont cachés : normal)."""
        vus = [s for s in seances if s[5]]
        for a in vus:
            self.assertGreaterEqual(a[4], 44, a)
            for b in vus:
                if a is not b and a[0] == b[0] and a[1] < b[2] and b[1] < a[2]:
                    self.assertTrue(a[3] + a[4] <= b[3] or b[3] + b[4] <= a[3], (a, b))
        if not semaine:
            return
        semaine = [s for s in seances if "2026-12-14" <= s[0] <= "2026-12-20"]
        for jour in {s[0] for s in semaine}:
            caches = [s for s in semaine if s[0] == jour and not s[5]]
            annonces = sum(s[6] for s in semaine if s[0] == jour and s[5])
            self.assertGreaterEqual(annonces, len(caches), jour)

    def test_cours_en_meme_temps_cote_a_cote(self):
        for largeur in (MINI, 770, 1180):
            for police in ("maquette", "classique"):
                with self.subTest(largeur=largeur, police=police):
                    defauts, err = self.ouvrir(largeur, police, donnees=semaine_en_conflit, sortie=True)
                    self.assertEqual(defauts, [])
                    seances = self.seances(err)
                    self.assertEqual(len(seances), 7, err[-1500:])
                    self.verifier_couloirs(seances)
                    self.verifier_titres(err, attendus=6)      # le TP de mercredi est derrière « +1 »
                    # les deux cours de jeudi tiennent côte à côte à toutes les largeurs
                    self.assertTrue(all(s[5] for s in seances if s[0] == "2026-12-17"))
                    # lundi : 8 h – 10 h puis 10 h – 12 h, pas de chevauchement → pleine largeur, pas de pastille
                    lundi = [s for s in seances if s[0] == "2026-12-14"]
                    self.assertEqual(lundi[0][4], lundi[1][4])
                    self.assertGreater(lundi[0][4], 100)
                    if largeur >= 980:
                        self.assertIn("objet : conflits visible=True", err)

    def test_volet_et_fiche_des_cours_en_meme_temps(self):
        for police in ("maquette", "classique"):
            with self.subTest(police=police, etat="volet"):
                defauts, err = self.ouvrir(770, police, volet=True, donnees=semaine_en_conflit, sortie=True)
                self.assertEqual(defauts, [])
                self.assertIn("objet : conflits visible=True", err)
            with self.subTest(police=police, etat="fiche"):
                defauts, err = self.ouvrir(MINI, police, donnees=semaine_en_conflit, sortie=True,
                                           SMOKY_PLANNER_FICHE="1")
                self.assertEqual(defauts, [])
                fiche = sorted(l[len("fiche : "):] for l in err.splitlines() if l.startswith("fiche : "))
                self.assertEqual(fiche, ["CM Réseaux et télécommunications", "TP Électronique numérique"])

    def test_vue_jour_montre_tous_les_cours_en_meme_temps(self):
        defauts, err = self.ouvrir(MINI, "maquette", donnees=semaine_en_conflit, sortie=True,
                                   SMOKY_PLANNER_VUE="2026-12-16")
        self.assertEqual(defauts, [])
        mercredi = [s for s in self.seances(err) if s[0] == "2026-12-16"]
        self.assertEqual(len(mercredi), 3)
        self.assertTrue(all(s[5] for s in mercredi))        # la vue Jour a la place pour les trois
        self.assertEqual(sum(s[6] for s in mercredi), 0)
        self.verifier_couloirs(self.seances(err), semaine=False)
        self.verifier_titres(err, attendus=3)

    # ------------------------------------------------------------ devoirs : cours choisi, suppression confirmée (v1.12)
    def test_devoirs_cours_et_suppression(self):
        for largeur in (MINI, 1180):
            for police in ("maquette", "classique"):
                with self.subTest(largeur=largeur, police=police, etat="Supprimer ?"):
                    defauts, err = self.ouvrir(largeur, police, volet=True, sortie=True, SMOKY_PLANNER_ARMER="1")
                    self.assertEqual(defauts, [])
                    self.assertIn("devoir arme : largeur=", err)
                with self.subTest(largeur=largeur, police=police, etat="liste des cours"):
                    defauts, err = self.ouvrir(largeur, police, volet=True, sortie=True,
                                               SMOKY_PLANNER_COURS="TP Programmation orientée objet (Java)")
                    self.assertEqual(defauts, [])
                    proposes = [l[len("cours propose : "):] for l in err.splitlines() if l.startswith("cours propose : ")]
                    self.assertIn("(aucun)", proposes)
                    self.assertIn("TD Anglais scientifique", proposes)

    def test_largeur_minimale_tient_dans_le_demi_ecran(self):
        self.assertLessEqual(MINI, 768)          # demi-écran du Z13 à 125 %


if __name__ == "__main__":
    unittest.main()
