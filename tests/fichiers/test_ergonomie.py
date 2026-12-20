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
# + toucher pour ouvrir) au nom long, et une grande partition non montée comme le /var de 951 Go du Z13.
LSBLK = {"blockdevices": [{"name": "nvme0n1", "type": "disk", "children": [
    {"name": "nvme0n1p4", "path": "/dev/nvme0n1p4", "label": "Sauvegarde des cours et projets", "fstype": "ntfs",
     "mountpoints": [None], "size": 999_653_638_144, "type": "part", "parttypename": "Microsoft basic data"},
    {"name": "nvme0n1p5", "path": "/dev/nvme0n1p5", "label": None, "fstype": "ext4",
     "mountpoints": [None], "size": 1_021_313_069_056, "type": "part", "parttypename": "Linux filesystem"}]}]}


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

    def test_noms_longs_sans_defaut(self):
        for largeur in (MINI, 770, 960, 1180):
            for police in ("maquette", "classique"):
                for vue in ("grille", "liste"):
                    with self.subTest(largeur=largeur, police=police, vue=vue):
                        self.assertEqual(self.ouvrir(largeur, police, vue), [])


if __name__ == "__main__":
    unittest.main()
