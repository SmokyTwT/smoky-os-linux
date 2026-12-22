"""SMOKY NOTES (Qt Widgets) : cahiers aux noms longs, deux polices, détecteur partagé smoky_ui.capture
(defauts_widgets). Audit v0.97 : les 4 pastilles de couleur faisaient 30 × 30 px (cibles < 44).
v0.98 : la barre d'outils imposait ~1 270 px à la fenêtre (pas de demi-écran) ; elle passe maintenant sur 2 ou 3 lignes
et le volet des cahiers se replie sous 1 000 px (un appui le rouvre).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import os, re, subprocess, sys, tempfile, unittest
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
    def ouvrir(self, police, largeur=1180, cote=None, infinie=False):
        d = Path(tempfile.mkdtemp())
        # v1.12 : chaque cahier porte aussi une formule (outil Formule), dessinée dans la capture
        prep = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); from smoky_notes import model as m\n"
                "for n in sys.argv[3:]:\n    nb = m.Notebook.create(n, Path(sys.argv[2])); nb.add_page()\n"
                "    nb.pages[0].formulas.append(m.Formula(r'\\sum_{k=1}^{n} \\frac{1}{k^2} \\to \\frac{\\pi^2}{6}', 120, 200))\n"
                "    nb.pages[0].dirty = True; nb.save()\n"
                # v1.13 : volet avec dossiers (nom long élidé, cahier rangé en retrait, dossier vide replié)
                "fo = m.Folders.load(Path(sys.argv[2])); f = fo.create('Semestre 1 – Analyse, algèbre linéaire et probabilités')\n"
                "v = fo.create('Archives'); fo.set_open(v, False)\n"
                "fo.place(sorted(m.list_notebooks(Path(sys.argv[2])))[0][0], f); fo.save()"
                # v1.15 : le cahier ouvert (le plus récent) a une page infinie agrandie, élargie, écrite tout en bas
                + ("\nimport time; time.sleep(0.05); nb = m.Notebook.create('Mécanique – page infinie', Path(sys.argv[2]), "
                   "infinite=True); p = nb.pages[0]\n"
                   "p.strokes.append(m.Stroke('stylo', 'auto', 2.6, [(80 + 9 * i, 2600, .5) for i in range(100)]))\n"
                   "p.grow_to(980, 2610); p.dirty = True; nb.save()" if infinie else ""))
        subprocess.run([sys.executable, "-c", prep, LIB, str(d / "notes"), *CAHIERS], check=True, timeout=60)
        shot = d / "n.png"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=LIB, HOME=str(d), SMOKY_MULTI_INSTANCE="1",
                   SMOKY_NOTES_DIR=str(d / "notes"), SMOKY_NOTES_SCREENSHOT=str(shot), SMOKY_NOTES_WIDTH=str(largeur),
                   SMOKY_POLICE=police, **FONTS)
        if cote is not None:
            env["SMOKY_NOTES_COTE"] = "1" if cote else "0"
        r = subprocess.run([sys.executable, "-m", "smoky_notes.main"], env=env, capture_output=True, text=True, timeout=60)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        f = re.search(r"fenêtre : (\d+)×(\d+)", r.stderr)
        self.assertIsNotNone(f, r.stderr[-1500:])
        self.assertLessEqual(int(f.group(1)), largeur + 2, f"fenêtre plus large que demandé : {f.group(0)}")
        if cote is not None:
            self.assertIn(f"volet : {'oui' if cote else 'non'}", r.stderr)
        return [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]

    def ouvrir_brut(self, largeur):
        d = Path(tempfile.mkdtemp())
        shot = d / "n.png"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=LIB, HOME=str(d), SMOKY_MULTI_INSTANCE="1",
                   SMOKY_NOTES_DIR=str(d / "notes"), SMOKY_NOTES_SCREENSHOT=str(shot), SMOKY_NOTES_WIDTH=str(largeur),
                   **FONTS)
        return subprocess.run([sys.executable, "-m", "smoky_notes.main"], env=env, capture_output=True, text=True,
                              timeout=60).stderr

    def test_cahiers_sans_defaut(self):
        for police in ("maquette", "classique"):
            with self.subTest(police=police):
                self.assertEqual(self.ouvrir(police), [])

    def test_demi_ecran_et_tablette(self):
        # demi-écran du Z13 à 125 % : 768 px ; volet replié par défaut, ou rouvert à la main
        for largeur in (760, 960, 1180):
            for police in ("maquette", "classique"):
                for cote in (False, True):
                    with self.subTest(largeur=largeur, police=police, cote=cote):
                        self.assertEqual(self.ouvrir(police, largeur, cote), [])

    def test_page_infinie_sans_defaut(self):
        for largeur in (760, 960, 1180):
            for police in ("maquette", "classique"):
                with self.subTest(largeur=largeur, police=police):
                    self.assertEqual(self.ouvrir(police, largeur, infinie=True), [])

    def test_volet_replie_seul_en_fenetre_etroite(self):
        d = self.ouvrir_brut(760)
        self.assertIn("volet : non", d)
        self.assertIn("volet : oui", self.ouvrir_brut(1180))

    def test_plein_ecran_du_z13_une_seule_ligne(self):
        # 1920 px à 125 % = 1536 px : la barre reste sur une ligne, comme avant (pas de place perdue pour écrire)
        d = self.ouvrir_brut(1536)
        self.assertIn("volet : oui", d)
        self.assertIn("barre : 1 ligne(s)", d)


if __name__ == "__main__":
    unittest.main()
