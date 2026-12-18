"""Lisibilité : contraste du texte (WCAG AA, au moins 4,5:1) sur les fonds SMOKY.
Les couleurs de la police fumée en couleur ignorent les gris de Qt : ce sont donc les couleurs du thème
qui doivent être lisibles par elles-mêmes.
    python3 -m unittest discover -s tests/contraste
"""
import glob, os, re, unittest
from pathlib import Path

ROOT = Path(os.environ.get("SMOKY_RACINE_SYSTEME", Path(__file__).resolve().parents[2] / "system"))
THEME = ROOT / "usr/lib/smoky-ui/qml/Smoky/Theme.qml"
TEXTES = ("ink", "silver", "dim", "faint", "glacier", "emberSoft", "ember", "mint", "amber")
FONDS = ("bg", "bar", "surface", "raised", "hover")


def lum(h):
    h = h.lstrip("#")[-6:]
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (f(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste(a, b):
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def couleurs():
    return dict(re.findall(r'readonly property color (\w+): "(#[0-9A-Fa-f]{6})"', THEME.read_text()))


class Theme(unittest.TestCase):
    def test_textes_du_theme_lisibles_sur_tous_les_fonds(self):
        c = couleurs()
        mauvais = [f"{t} sur {f} : {contraste(c[t], c[f]):.2f}" for t in TEXTES for f in FONDS
                   if contraste(c[t], c[f]) < 4.5]
        self.assertEqual(mauvais, [])


class Applis(unittest.TestCase):
    def test_pas_de_texte_gris_illisible_code_en_dur(self):
        """Un Text avec une couleur fixe trop sombre sur un champ (raised). Les textes sombres posés sur
        une pastille claire (✓ dans une case cochée) et les boutons désactivés ne sont pas concernés."""
        fond = couleurs()["raised"]
        fichiers = (glob.glob(str(ROOT / "usr/lib/smoky-*/smoky_*/*.qml"))
                    + glob.glob(str(ROOT / "usr/libexec/smoky-helper/*.qml"))
                    + glob.glob(str(ROOT / "usr/share/plasma/plasmoids/org.smoky.*/contents/ui/*.qml")))
        self.assertTrue(fichiers)
        mauvais = []
        for f in fichiers:
            for i, ligne in enumerate(Path(f).read_text().splitlines(), 1):
                if "Text" not in ligne or "enabled" in ligne:
                    continue
                for m in re.finditer(r'color:\s*"(#[0-9A-Fa-f]{6})"', ligne):
                    col = m.group(1)
                    if lum(col) > 0.02 and contraste(col, fond) < 4.5:
                        mauvais.append(f"{Path(f).relative_to(ROOT)}:{i} {col} ({contraste(col, fond):.2f})")
        self.assertEqual(mauvais, [])


# Ancienne palette « Chrome Smoke » (avant la charte Chrome liquide sombre, v0.88) : plus jamais en dur.
ANCIENNE = ("#050506", "#0E0E11", "#0F0F12", "#141418", "#1A1A20", "#1E1E24", "#24242B", "#1C1C22",
            "#9A9AA2", "#82828A", "#C8C8CE")


class Charte(unittest.TestCase):
    def test_plus_d_ancienne_palette_en_dur(self):
        fichiers = (glob.glob(str(ROOT / "usr/lib/smoky-*/smoky_*/*.qml"))
                    + glob.glob(str(ROOT / "usr/lib/smoky-*/smoky_*/*.py"))
                    + glob.glob(str(ROOT / "usr/libexec/smoky-helper/*.qml")))
        mauvais = []
        for f in fichiers:
            for i, ligne in enumerate(Path(f).read_text().splitlines(), 1):
                for col in ANCIENNE:
                    if col.lower() in ligne.lower():
                        mauvais.append(f"{Path(f).relative_to(ROOT)}:{i} {col}")
        self.assertEqual(mauvais, [], "utiliser les jetons de Theme.qml")

    def test_jetons_de_la_charte(self):
        c = couleurs()
        self.assertEqual((c["bg"], c["surface"], c["raised"], c["silver"], c["glacier"], c["ember"]),
                         ("#070709", "#111216", "#1A1C22", "#D1D5DB", "#9FB8FF", "#FF6A45"))
        t = THEME.read_text()
        for r in ("radiusSm: 12", "radiusMd: 16", "radiusLg: 22", "radiusXl: 26", "touch: 44", "titleBar: 44"):
            self.assertIn(r, t)
        self.assertIn("0.22, 1, 0.36, 1", t)


if __name__ == "__main__":
    unittest.main()
