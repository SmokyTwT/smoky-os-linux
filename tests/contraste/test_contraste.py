"""Lisibilité : contraste du texte (WCAG AA, au moins 4,5:1) sur les fonds SMOKY.
Les couleurs de la police fumée en couleur ignorent les gris de Qt : ce sont donc les couleurs du thème
qui doivent être lisibles par elles-mêmes.
    python3 -m unittest discover -s tests/contraste
"""
import glob, os, re, unittest
from pathlib import Path

ROOT = Path(os.environ.get("SMOKY_RACINE_SYSTEME", Path(__file__).resolve().parents[2] / "system"))
THEME = ROOT / "usr/lib/smoky-ui/qml/Smoky/Theme.qml"
TEXTES = ("ink", "dim", "faint", "glacier", "emberSoft", "ember", "mint", "amber")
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


if __name__ == "__main__":
    unittest.main()
