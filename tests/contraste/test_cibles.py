"""Tablette : chaque bouton fait au moins 44 × 44 px (cible tactile), sauf taille calculée.
Lecture des fichiers QML : un bouton (Button, ToolButton, Chip, ConfirmButton…) dont toutes les hauteurs
(ou toutes les largeurs) écrites en dur sont sous 44 px est signalé. Theme.touch (44) ou une taille calculée
passent. v0.93 : aussi « delegate: Chip { » et les boutons écrits sur une seule ligne (l'audit a trouvé des
puces de 36 px et des boutons − / + de 40 px de large que l'ancienne lecture ne voyait pas).
    python3 -m unittest discover -s tests/contraste
"""
import glob, os, re, unittest
from pathlib import Path

ROOT = Path(os.environ.get("SMOKY_RACINE_SYSTEME", Path(__file__).resolve().parents[2] / "system"))
BOUTON = re.compile(r"^\s*(?:\w+\s*:\s*)?(\w*Button|Chip)\s*\{")
HAUTEUR = re.compile(r"(?<![\w.])(?:Layout\.preferredHeight|Layout\.minimumHeight|implicitHeight|height)\s*:\s*(\d+)\b")
LARGEUR = re.compile(r"(?<![\w.])(?:Layout\.preferredWidth|Layout\.minimumWidth|implicitWidth|width)\s*:\s*(\d+)\b")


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
                prof, j = l.count("{") - l.count("}"), i
                corps = [l[l.index("{") + 1:]] if prof == 0 else []          # bouton sur une seule ligne
                while prof > 0 and j + 1 < len(lignes):
                    j += 1
                    if prof == 1:
                        corps.append(lignes[j])
                    prof += lignes[j].count("{") - lignes[j].count("}")
                remplit = any("Layout.fillWidth: true" in c for c in corps)   # largeur = part de la rangée
                for nom, motif in (("hauteur", HAUTEUR), ("largeur", LARGEUR)):
                    if nom == "largeur" and remplit:
                        continue
                    tailles = [int(h) for c in corps for h in motif.findall(c)]
                    if tailles and max(tailles) < 44:
                        petits.append(f"{Path(f).relative_to(ROOT)}:{i + 1} {nom} {tailles}")
        self.assertEqual(petits, [])


if __name__ == "__main__":
    unittest.main()
