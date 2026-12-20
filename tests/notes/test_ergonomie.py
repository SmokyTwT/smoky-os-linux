"""SMOKY NOTES (Qt Widgets) : cahiers aux noms longs, deux polices, détecteur partagé smoky_ui.capture
(defauts_widgets). Audit v0.97 : les 4 pastilles de couleur faisaient 30 × 30 px (cibles < 44).
Limite connue : la barre d'outils impose ~1 300 px de large à la fenêtre (pas de demi-écran) — non corrigé ici.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_NOTES_LIB", str(ROOT / "system/usr/lib/smoky-notes"))
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))
from smoky_ui.capture import DEFAUTS  # noqa: E402

_FONTS = ROOT / "system/usr/share/fonts/smoky"
FONTS = {"SMOKY_FONTS_DIR": str(_FONTS)} if _FONTS.is_dir() else {}
CAHIERS = ("Analyse numérique et optimisation – cours magistral", "Algèbre linéaire", "Physique quantique (TD)")


class Ergonomie(unittest.TestCase):
    def ouvrir(self, police):
        d = Path(tempfile.mkdtemp())
        prep = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); from smoky_notes import model as m\n"
                "for n in sys.argv[3:]:\n    nb = m.Notebook.create(n, Path(sys.argv[2])); nb.add_page(); nb.save()")
        subprocess.run([sys.executable, "-c", prep, LIB, str(d / "notes"), *CAHIERS], check=True, timeout=60)
        shot = d / "n.png"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=LIB, HOME=str(d), SMOKY_MULTI_INSTANCE="1",
                   SMOKY_NOTES_DIR=str(d / "notes"), SMOKY_NOTES_SCREENSHOT=str(shot), SMOKY_NOTES_WIDTH="1180",
                   SMOKY_POLICE=police, **FONTS)
        r = subprocess.run([sys.executable, "-m", "smoky_notes.main"], env=env, capture_output=True, text=True, timeout=60)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        return [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]

    def test_cahiers_sans_defaut(self):
        for police in ("maquette", "classique"):
            with self.subTest(police=police):
                self.assertEqual(self.ouvrir(police), [])


if __name__ == "__main__":
    unittest.main()
