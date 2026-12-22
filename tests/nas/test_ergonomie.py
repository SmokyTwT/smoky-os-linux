"""SMOKY NAS : NAS enregistré avec deux synchros (dossiers longs, une en échec avec le message de rclone), aux
largeurs du Z13 et aux deux polices (v0.97, détecteur partagé smoky_ui.capture). rclone et secret-tool : faux.
Audit v0.97 : à 760 px, « Ajouter », « Retirer » et le dossier du NAS sortaient de la fenêtre ; l'heure et la fin du
message d'erreur étaient coupées ; puce « ↻ » de 41 px de large.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/nas
"""
import json, os, re, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_NAS_LIB", str(ROOT / "system/usr/lib/smoky-nas"))
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))
from smoky_ui.capture import DEFAUTS  # noqa: E402

_FONTS = ROOT / "system/usr/share/fonts/smoky"
FONTS = {"SMOKY_FONTS_DIR": str(_FONTS)} if _FONTS.is_dir() else {}
MINI = int(re.search(r"minimumWidth:\s*(\d+)", (Path(LIB) / "smoky_nas/main.qml").read_text()).group(1))


class Ergonomie(unittest.TestCase):
    def ouvrir(self, largeur, police, hauteur=720):
        d = Path(tempfile.mkdtemp())
        docs = d / "Documents"; docs.mkdir()
        photos = d / "Images" / "Photos du téléphone et captures d'écran"; photos.mkdir(parents=True)
        il_y_a_30_jours = int(time.time()) - 30 * 86400
        (d / "cfg" / "smoky").mkdir(parents=True)
        (d / "cfg" / "smoky" / "nas.json").write_text(json.dumps({
            "adresse": "nas-ugreen-dxp2800.local", "utilisateur": "smoky", "web": "", "paires": [
                {"id": "a1", "local": str(docs), "partage": "Sauvegardes", "dossier": "SMOKY/Documents",
                 "sens": "sauvegarde", "cree": il_y_a_30_jours},
                {"id": "b2", "local": str(photos), "partage": "Photos et vidéos de famille",
                 "dossier": "Téléphone/2026/Décembre", "sens": "deux sens", "cree": il_y_a_30_jours}]}, ensure_ascii=False))
        (d / "state" / "smoky").mkdir(parents=True)
        (d / "state" / "smoky" / "nas.json").write_text(json.dumps({
            "a1": {"ok": True, "quand": time.time() - 3600, "message": "à jour"},
            "b2": {"ok": False, "quand": time.time() - 9 * 86400,
                   "message": "ERROR : connexion perdue pendant la copie (NT_STATUS_IO_TIMEOUT)"}}))
        shot = d / "n.png"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=LIB, HOME=str(d), XDG_CONFIG_HOME=str(d / "cfg"),
                   XDG_STATE_HOME=str(d / "state"), SMOKY_RCLONE="/bin/false", SMOKY_SECRET_TOOL="/bin/false",
                   SMOKY_NAS_SCREENSHOT=str(shot), SMOKY_NAS_WIDTH=str(largeur), SMOKY_NAS_HEIGHT=str(hauteur), SMOKY_POLICE=police, **FONTS)
        r = subprocess.run([sys.executable, "-m", "smoky_nas.app"], env=env, capture_output=True, text=True, timeout=60)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        return [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]

    def test_synchros_sans_defaut(self):
        for largeur in (MINI, 770, 960, 1180):
            for police in ("maquette", "classique"):
                with self.subTest(largeur=largeur, police=police):
                    self.assertEqual(self.ouvrir(largeur, police), [])

    def test_fenetre_la_plus_basse(self):
        # v1.15 : à 520 px de haut (clavier tactile ouvert), la liste des synchros n'avait plus de hauteur, « Parcourir »
        # et « Oublier ce NAS » sortaient de la fenêtre sans pouvoir être atteints
        for largeur in (MINI, 1180):
            for police in ("maquette", "classique"):
                with self.subTest(largeur=largeur, police=police):
                    self.assertEqual(self.ouvrir(largeur, police, hauteur=520), [])


if __name__ == "__main__":
    unittest.main()
