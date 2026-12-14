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


def point(diam, halo, rgb=(238, 240, 246)):
    """Point de lumière (blanc-fumée, ou braise en BEAST), halo doux."""
    n = diam + 2 * halo
    img = Image.new("L", (n * 4, n * 4), 0)
    ImageDraw.Draw(img).ellipse((halo * 4, halo * 4, (halo + diam) * 4, (halo + diam) * 4), fill=255)
    coeur = img.resize((n, n), Image.LANCZOS)
    a = np.maximum(np.asarray(coeur, float), np.asarray(coeur.filter(ImageFilter.GaussianBlur(halo * 0.7)), float) * 0.55)
    rgba = np.dstack([np.full((n, n), rgb[0]), np.full((n, n), rgb[1]), np.full((n, n), rgb[2]), np.clip(a, 0, 255)]).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


def texte(s, taille, rgb=(200, 202, 210), lueur=False):
    f = ImageFont.truetype(str(ROOT / "system/usr/share/fonts/smoky/SmokyFumeeTexte-Regular.ttf"), taille)
    x0, y0, x1, y1 = f.getbbox(s)
    m = 24 if lueur else 4
    img = Image.new("RGBA", (x1 - x0 + 2 * m, y1 - y0 + 2 * m), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((m - x0, m - y0), s, font=f, fill=(*rgb, 255))
    if lueur:  # halo braise doux derrière les lettres
        halo = img.getchannel("A").filter(ImageFilter.GaussianBlur(10)).point(lambda v: int(v * 0.55))
        fond = Image.new("RGBA", img.size, (255, 106, 69, 0))
        fond.putalpha(halo)
        img = Image.alpha_composite(fond, img)
    return img


point(14, 6).save(T / "point.png")                 # points de progression (×3)
point(12, 4).save(T / "puce.png")                  # caractère tapé du mot de passe
texte("Mot de passe du disque", 30).save(T / "mot-de-passe.png")
# Changement de carte graphique au démarrage (statuts envoyés par smokyd boot)
point(14, 6, (255, 138, 107)).save(T / "point-braise.png")
texte("Activation de la RTX 3080", 34, (255, 170, 140), lueur=True).save(T / "rtx.png")
texte("Mise en veille de la RTX 3080", 30).save(T / "eco.png")
print("plymouth : point.png, puce.png, mot-de-passe.png, point-braise.png, rtx.png, eco.png")
