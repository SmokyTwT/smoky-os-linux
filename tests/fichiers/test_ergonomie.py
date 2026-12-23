"""SMOKY FICHIERS : dossier aux noms longs (grille et liste, un favori), aux largeurs du Z13 et aux deux polices
(v0.97, détecteur partagé smoky_ui.capture). Audit v0.97 : noms de la grille coupés sans « … » (Qt n'élide pas au
milieu sur 2 lignes : « …semestre d'automne.xls »), dossier courant plus large que le fil d'Ariane (coupé à
gauche), « ✕ » des favoris visible seulement au survol et zone de 28 px.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/fichiers
"""
import json, os, re, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_FICHIERS_LIB", str(ROOT / "system/usr/lib/smoky-fichiers"))
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))
from smoky_ui.capture import DEFAUTS  # noqa: E402

_FONTS = ROOT / "system/usr/share/fonts/smoky"
FONTS = {"SMOKY_FONTS_DIR": str(_FONTS)} if _FONTS.is_dir() else {}
MINI = int(re.search(r"minimumWidth:\s*(\d+)", (Path(LIB) / "smoky_fichiers/main.qml").read_text()).group(1))
NOMS = ("Compte_rendu_TP_electronique_numerique_groupe_B_version_finale_corrigee.pdf",
        "Polycopié d'algèbre linéaire – chapitres 1 à 6 (édition 2026).pdf",
        "Planning des partiels du semestre d'automne.xlsx", "notes.txt",
        "projet-java-gestionnaire-bibliotheque.zip")


# Disques affichés : un faux lsblk, pour ne pas dépendre de la machine qui lance le test (en CI, un disque
# « 220,7 Go · toucher pour ouvrir » du runner sortait de sa ligne). Pire cas : NTFS non monté (lecture seule
# + toucher pour ouvrir) au nom long, et une grande partition ext4 de DONNÉES non montée (≈ 951 Go, la taille du
# /var du Z13 : la plus longue ligne de taille). Le second membre du btrfs système (p4 du Z13), lui, n'apparaît
# jamais dans DISQUES (v1.12, test_fichiers.Disques.test_z13_second_membre_du_btrfs_systeme_exclu).
# Et une clé USB montée au nom long : son bouton « ⏏ » (éjecter) partage la ligne avec le nom (v1.12).
LSBLK = {"blockdevices": [{"name": "nvme0n1", "type": "disk", "children": [
    {"name": "nvme0n1p4", "path": "/dev/nvme0n1p4", "label": "Sauvegarde des cours et projets", "fstype": "ntfs",
     "mountpoints": [None], "size": 999_653_638_144, "type": "part", "parttypename": "Microsoft basic data"},
    {"name": "nvme0n1p5", "path": "/dev/nvme0n1p5", "label": None, "fstype": "ext4",
     "mountpoints": [None], "size": 1_021_313_069_056, "type": "part", "parttypename": "Linux filesystem"}]},
    {"name": "sdb", "path": "/dev/sdb", "type": "disk", "rm": True, "hotplug": True, "tran": "usb", "children": [
        {"name": "sdb1", "path": "/dev/sdb1", "label": "Clé USB de cours – semestre 3 (sauvegardes)", "fstype": "exfat",
         "mountpoints": ["/run/media/smoky/COURS"], "size": 64_000_000_000, "type": "part",
         "parttypename": "Microsoft basic data"}]}]}


class Ergonomie(unittest.TestCase):
    def ouvrir(self, largeur, police, vue):
        d = Path(tempfile.mkdtemp())
        base = d / "Documents" / "Cours de deuxième année de licence informatique"
        favori = base / "Analyse numérique et optimisation – supports de cours"
        favori.mkdir(parents=True)
        (base / "Projets").mkdir()
        for i, n in enumerate(NOMS):
            (base / n).write_bytes(b"x" * 1000 * (i + 1) ** 3)
        (d / "cfg").mkdir()
        (d / "cfg" / "smoky-fichiers.json").write_text(json.dumps({"view": vue, "pins": [str(favori)]}))
        (d / "bin").mkdir()
        faux = d / "bin" / "lsblk"
        faux.write_text("#!/bin/sh\ncat <<'FIN'\n" + json.dumps(LSBLK) + "\nFIN\n")
        faux.chmod(0o755)
        shot = d / "f.png"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=LIB, HOME=str(d), XDG_CONFIG_HOME=str(d / "cfg"),
                   XDG_DATA_HOME=str(d / "data"), PATH=f"{d / 'bin'}:{os.environ.get('PATH', '/usr/bin')}", SMOKY_MULTI_INSTANCE="1", SMOKY_FICHIERS_SCREENSHOT=str(shot),
                   SMOKY_FICHIERS_WIDTH=str(largeur), SMOKY_POLICE=police, **FONTS)
        r = subprocess.run([sys.executable, "-m", "smoky_fichiers.app", str(base)], env=env, capture_output=True,
                           text=True, timeout=90)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        self.assertNotIn("lsblk", r.stderr)                  # le faux lsblk a bien été lu
        return [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]

    def test_ejection_en_cours_sans_defaut(self):
        """Pendant l'éjection d'une clé ouverte : retour à l'Accueil, « Éjection… » sur sa ligne, « ⏏ » inactif,
        pilule « Éjection de « … »… » ; aucun défaut, aux deux polices (colonne des emplacements visible)."""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_fichiers import _faux_outils
        for largeur, police in ((770, "maquette"), (1180, "classique")):
            with self.subTest(largeur=largeur, police=police):
                d = Path(tempfile.mkdtemp())
                montage, home = d / "media" / "COURS", d / "home"
                (montage / "TP réseaux").mkdir(parents=True)
                for n in ("Documents", "Images", "Téléchargements"):
                    (home / n).mkdir(parents=True)
                (home / "Emploi du temps S3.pdf").write_bytes(b"x" * 180_000)
                b = _faux_outils(d, montage, attente=4)              # outils et journal hors du dossier personnel
                shot = Path(os.environ.get("SMOKY_FICHIERS_CAPTURE_EJECTION", d / "e.png"))
                if largeur != 1180:
                    shot = d / "e.png"
                env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=LIB, HOME=str(home),
                           XDG_CONFIG_HOME=str(d / "cfg"), XDG_DATA_HOME=str(d / "data"),
                           PATH=f"{b}:{os.environ.get('PATH', '/usr/bin')}", SMOKY_MULTI_INSTANCE="1",
                           SMOKY_FICHIERS_SCREENSHOT=str(shot), SMOKY_FICHIERS_DELAY="900",
                           SMOKY_FICHIERS_WIDTH=str(largeur), SMOKY_POLICE=police, **FONTS)
                r = subprocess.run([sys.executable, str(Path(__file__).with_name("scenarios_fenetre.py")),
                                    str(montage / "TP réseaux")], env=env, capture_output=True, text=True, timeout=90)
                self.assertTrue(shot.is_file(), r.stderr[-1500:])
                etat = next((l for l in r.stderr.splitlines() if l.startswith("ÉTAT")), r.stderr[-1500:])
                self.assertIn("occupé=True éjection=/dev/sdb1", etat)
                self.assertIn(f"dossier={home.resolve()} ", etat)              # la clé n'est plus ouverte
                self.assertIn("bouton=oui en_cours=True", etat)
                self.assertIn("pilule=Éjection de « Clé USB de cours – semestre 3 (sauvegardes) »…", etat)
                self.assertEqual([l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)], [])

    def scenario(self, nom, largeur, police, prepare):
        """Lance scenarios_fenetre.py (état passager capturé pendant qu'il dure) ; renvoie (ligne ÉTAT, défauts)."""
        d = Path(tempfile.mkdtemp())
        home = d / "home"
        dossier = prepare(home)
        (d / "bin").mkdir()
        (d / "bin" / "lsblk").write_text("#!/bin/sh\necho '{\"blockdevices\": []}'\n")
        (d / "bin" / "lsblk").chmod(0o755)
        shot = d / f"{nom}.png"
        if largeur == 1180 and os.environ.get(f"SMOKY_FICHIERS_CAPTURE_{nom.upper()}"):
            shot = Path(os.environ[f"SMOKY_FICHIERS_CAPTURE_{nom.upper()}"])
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=LIB, HOME=str(home),
                   XDG_CONFIG_HOME=str(d / "cfg"), XDG_DATA_HOME=str(d / "data"), SMOKY_SCENARIO=nom,
                   PATH=f"{d / 'bin'}:{os.environ.get('PATH', '/usr/bin')}", SMOKY_MULTI_INSTANCE="1",
                   SMOKY_FICHIERS_SCREENSHOT=str(shot), SMOKY_FICHIERS_DELAY="900",
                   XDG_DATA_DIRS=f"{Path(LIB).resolve().parents[1] / 'share'}:/usr/local/share:/usr/share",
                   SMOKY_FICHIERS_WIDTH=str(largeur), SMOKY_POLICE=police, **FONTS)
        r = subprocess.run([sys.executable, str(Path(__file__).with_name("scenarios_fenetre.py")), str(dossier)],
                           env=env, capture_output=True, text=True, timeout=90)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        etat = next((l for l in r.stderr.splitlines() if l.startswith("ÉTAT")), r.stderr[-1500:])
        return etat, [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]

    def test_corbeille_annulable_sans_defaut(self):
        """Juste après une mise à la corbeille : pilule « 3 éléments mis à la corbeille · Annuler », à la largeur
        minimale et à 1180 px, aux deux polices ; aucun défaut (bouton Annuler ≥ 44 px, texte entier)."""
        def prepare(home):
            base = home / "Documents" / "Cours"
            base.mkdir(parents=True)
            for n in NOMS:
                (base / n).write_bytes(b"x" * 2000)
            return base
        for largeur, police in ((MINI, "maquette"), (1180, "classique")):
            with self.subTest(largeur=largeur, police=police):
                etat, defauts = self.scenario("corbeille", largeur, police, prepare)
                self.assertIn("annuler=oui annulables=3", etat)
                self.assertEqual(defauts, [])

    def test_recherche_en_cours_sans_defaut(self):
        """Pendant une recherche longue : premiers résultats affichés (avec leur dossier), pilule « Recherche… »,
        fenêtre sans défaut aux deux polices."""
        def prepare(home):
            for i, n in enumerate(("Cours de réseaux", "Cours d'algèbre", "Projets")):
                (home / "Documents" / n).mkdir(parents=True)
                (home / "Documents" / n / f"cours-{i}-chapitre-introduction-et-exercices-corrigés.pdf").write_text("x")
            return home
        for largeur, police in ((770, "maquette"), (1180, "classique")):
            with self.subTest(largeur=largeur, police=police):
                etat, defauts = self.scenario("recherche", largeur, police, prepare)
                self.assertIn("recherche=True résultats=5", etat)
                self.assertIn("pilule=Recherche…", etat)
                self.assertEqual(defauts, [])

    def test_annoter_un_pdf(self):
        """Un PDF sélectionné : « Annoter » dans la barre (dans « ⋯ » en fenêtre étroite), qui le donne à Notes."""
        def prepare(home):
            (home / "Documents").mkdir(parents=True)
            (home / "Documents" / NOMS[1]).write_bytes(b"%PDF-1.7\n")
            (home / "Documents/notes.txt").write_text("x")
            return home / "Documents"
        for largeur, police in ((770, "maquette"), (960, "maquette"), (960, "classique"), (1180, "maquette")):
            with self.subTest(largeur=largeur, police=police):
                etat, defauts = self.scenario("annoter", largeur, police, prepare)
                self.assertIn(f"puce={largeur >= 940} menu={largeur < 940}", etat)
                self.assertIn(f"demandes [({NOMS[1]!r}, 'smoky-notes.desktop')] sélection=0", etat)
                self.assertEqual(defauts, [])

    def test_noms_longs_sans_defaut(self):
        for largeur in (MINI, 770, 960, 1180):
            for police in ("maquette", "classique"):
                for vue in ("grille", "liste"):
                    with self.subTest(largeur=largeur, police=police, vue=vue):
                        self.assertEqual(self.ouvrir(largeur, police, vue), [])


if __name__ == "__main__":
    unittest.main()
