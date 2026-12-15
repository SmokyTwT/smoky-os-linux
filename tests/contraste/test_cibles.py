"""Tablette : chaque bouton fait au moins 44 px de haut (cible tactile), sauf hauteur calculée.
Lecture des fichiers QML : un bouton (Button, ToolButton, Chip, ConfirmButton…) dont toutes les hauteurs
écrites en dur sont sous 44 px est signalé. Theme.touch (44) ou une hauteur calculée passent.
    python3 -m unittest discover -s tests/contraste
"""
import glob, os, re, unittest
from pathlib import Path

ROOT = Path(os.environ.get("SMOKY_RACINE_SYSTEME", Path(__file__).resolve().parents[2] / "system"))
BOUTON = re.compile(r"\s*(\w*Button|Chip)\s*\{")
HAUTEUR = re.compile(r"(?:Layout\.preferredHeight|Layout\.minimumHeight|implicitHeight|height)\s*:\s*(\d+)\b")


class Cibles(unittest.TestCase):
    def test_boutons_44_px(self):
        fichiers = (glob.glob(str(ROOT / "usr/lib/smoky-*/smoky_*/*.qml"))
                    + glob.glob(str(ROOT / "usr/libexec/smoky-helper/*.qml"))
                    + glob.glob(str(ROOT / "usr/lib/smoky-ui/qml/Smoky/*.qml")))
        self.assertTrue(fichiers)
        petits = []
        for f in fichiers:
            lignes = Path(f).read_text().splitlines()
            for i, l in enumerate(lignes):
                if not BOUTON.match(l):
                    continue
                prof, j, hauteurs = l.count("{") - l.count("}"), i, []
                while prof > 0 and j + 1 < len(lignes):
                    j += 1
                    if prof == 1:
                        hauteurs += [int(h) for h in HAUTEUR.findall(lignes[j])]
                    prof += lignes[j].count("{") - lignes[j].count("}")
                if hauteurs and max(hauteurs) < 44:
                    petits.append(f"{Path(f).relative_to(ROOT)}:{i + 1} {hauteurs}")
        self.assertEqual(petits, [])


if __name__ == "__main__":
    unittest.main()
