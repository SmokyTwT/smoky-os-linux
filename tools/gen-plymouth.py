#!/usr/bin/env python3
"""Images de l'écran de démarrage (Plymouth) qui remplacent le texte : dans l'initrd, aucune police
ne contient « • » ni nos accents (le Z13 affichait « ▯▯▯ »). Une image s'affiche toujours.
    python3 tools/gen-plymouth.py
"""
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
T = ROOT / "system/usr/share/plymouth/themes/smoky"


def point(diam, halo):
    """Point de lumière blanc-fumée, halo doux."""
    n = diam + 2 * halo
    img = Image.new("L", (n * 4, n * 4), 0)
    ImageDraw.Draw(img).ellipse((halo * 4, halo * 4, (halo + diam) * 4, (halo + diam) * 4), fill=255)
    coeur = img.resize((n, n), Image.LANCZOS)
    a = np.maximum(np.asarray(coeur, float), np.asarray(coeur.filter(ImageFilter.GaussianBlur(halo * 0.7)), float) * 0.55)
    rgba = np.dstack([np.full((n, n), 238), np.full((n, n), 240), np.full((n, n), 246), np.clip(a, 0, 255)]).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


def texte(s, taille):
    f = ImageFont.truetype(str(ROOT / "system/usr/share/fonts/smoky/SmokyFumeeTexte-Regular.ttf"), taille)
    x0, y0, x1, y1 = f.getbbox(s)
    img = Image.new("RGBA", (x1 - x0 + 8, y1 - y0 + 8), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((4 - x0, 4 - y0), s, font=f, fill=(200, 202, 210, 255))
    return img


point(14, 6).save(T / "point.png")                 # points de progression (×3)
point(12, 4).save(T / "puce.png")                  # caractère tapé du mot de passe
texte("Mot de passe du disque", 30).save(T / "mot-de-passe.png")
print("plymouth : point.png, puce.png, mot-de-passe.png")
