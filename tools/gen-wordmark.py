#!/usr/bin/env python3
"""Logo « smoky » en chrome liquide (métal fondu, reflets, éclats), généré par calcul.

    python3 tools/gen-wordmark.py            # réécrit les images SMOKY dans system/

Lettres dessinées à la main sous forme de traits (pas de police), fusionnées comme du liquide
(flou + seuil), puis éclairées comme du chrome : carte de hauteur → normales → reflets
d'un studio photo + reflet spéculaire, halo et petites étoiles d'éclat.
Sorties :
  - logo transparent (Plymouth, en-tête des applis SMOKY, menu de démarrage, écran de connexion)
  - fond d'écran « Smoky Liquide »
"""
from __future__ import annotations

import math
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[1]
rng = random.Random(7)

# ---------------------------------------------------------------- lettres (unités : hauteur d'x = 1)
# Chaque lettre = liste de traits ; un trait = liste de points (x, y), y vers le haut.
LETTERS = {
    "s": [[(0.80, 0.86), (0.52, 1.02), (0.20, 0.86), (0.24, 0.58), (0.60, 0.46), (0.82, 0.24), (0.58, 0.02), (0.16, 0.10)]],
    "m": [[(0.04, -0.02), (0.05, 0.50), (0.12, 0.88), (0.28, 0.99), (0.46, 0.80), (0.46, 0.0)],
          [(0.47, 0.62), (0.68, 0.99), (0.88, 0.80), (0.90, 0.20), (1.02, -0.02)]],
    "o": [[(0.50, 1.00), (0.16, 0.86), (0.06, 0.42), (0.30, 0.02), (0.68, 0.06), (0.88, 0.48), (0.78, 0.88), (0.50, 1.00), (0.20, 0.90)]],
    "k": [[(0.14, 1.78), (0.08, 1.30), (0.10, 0.60), (0.10, -0.02)],
          [(0.70, 0.98), (0.40, 0.72), (0.14, 0.46)],
          [(0.30, 0.58), (0.52, 0.30), (0.78, 0.00)]],
    "y": [[(0.06, 0.98), (0.10, 0.50), (0.34, 0.24), (0.62, 0.40), (0.72, 0.98)],
          [(0.70, 0.70), (0.66, 0.00), (0.52, -0.58), (0.22, -0.74), (0.04, -0.52)]],
}
ADVANCE = {"s": 1.12, "m": 1.24, "o": 1.06, "k": 0.94, "y": 0.9}
BOUNCE = {"s": 0.06, "m": -0.04, "o": 0.10, "k": -0.02, "y": 0.08}   # ligne de base qui « danse »
TILT = 0.14                                                          # légère italique


def catmull(points, n=24):
    """Courbe lisse passant par les points (Catmull-Rom)."""
    pts = [points[0]] + list(points) + [points[-1]]
    out = []
    for i in range(1, len(pts) - 2):
        p0, p1, p2, p3 = (np.array(p, float) for p in pts[i - 1:i + 3])
        for t in np.linspace(0, 1, n, endpoint=False):
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    out.append(np.array(points[-1], float))
    return out


def word_mask(word: str, unit: int, width_u=0.23):
    """Masque binaire du mot (traits épais à bouts en goutte), plus marge pour le halo."""
    pad = 1.4
    total = sum(ADVANCE[c] for c in word) + 2 * pad
    W, H = int(total * unit), int((1.9 + 0.9 + 2 * pad) * unit)
    base_y = (pad + 1.9) * unit
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    x0 = pad
    for c in word:
        for stroke in LETTERS[c]:
            curve = catmull(stroke)
            n = len(curve)
            for i, p in enumerate(curve):
                bx = (x0 + p[0] + TILT * p[1]) * unit
                by = base_y - (p[1] + BOUNCE[c]) * unit
                # épaisseur vivante : plus fine au milieu, gouttes aux extrémités
                t = i / max(1, n - 1)
                w = width_u * (0.86 + 0.18 * math.sin(t * math.pi * 2.3 + x0))
                if t < 0.04 or t > 0.96:
                    w *= 1.65
                r = w * unit / 2
                d.ellipse((bx - r, by - r, bx + r, by + r), fill=255)
        x0 += ADVANCE[c]
    return np.asarray(img, float) / 255.0


def liquid(mask, unit):
    """Fusion « liquide » : flou puis seuil doux → contours ronds qui se rejoignent."""
    b = ndimage.gaussian_filter(mask, unit * 0.045)
    return np.clip((b - 0.42) / 0.12, 0, 1)


def chrome(alpha, unit):
    """Éclairage chrome à partir du masque : renvoie (gris 0..1, alpha)."""
    inside = alpha > 0.5
    dist = ndimage.distance_transform_edt(inside) / (unit * 0.13)
    h = np.sqrt(np.clip(1 - (1 - np.clip(dist, 0, 1)) ** 2, 0, 1))          # profil en tube arrondi
    h = ndimage.gaussian_filter(h, unit * 0.025)
    gy, gx = np.gradient(h * unit * 0.13)
    nz = 1.0 / np.sqrt(gx ** 2 + gy ** 2 + 1)
    nx, ny = -gx * nz, -gy * nz
    up = -ny                                                # normale tournée vers le haut de l'image
    # reflet d'un studio : centre du tube gris fumé, bords hauts clairs, bas sombres, une bande sombre
    env = 0.40 + 0.36 * np.tanh(up * 2.2) + 0.10 * np.sin(nx * 4.0 - up * 3.0)
    band = np.exp(-((nz - 0.80) / 0.07) ** 2) * 0.22          # anneau sombre qui dessine le volume
    fres = np.clip(1 - nz, 0, 1) ** 3 * 0.9                   # liseré lumineux sur la silhouette
    L = np.array([-0.5, -0.62, 0.6]); L /= np.linalg.norm(L)
    spec = np.clip(nx * L[0] + ny * L[1] + nz * L[2], 0, 1) ** 90
    L2 = np.array([0.55, 0.35, 0.76]); L2 /= np.linalg.norm(L2)
    spec2 = np.clip(nx * L2[0] + ny * L2[1] + nz * L2[2], 0, 1) ** 40 * 0.6
    g = env - band + fres + spec * 1.4 + spec2
    return np.clip(g, 0, 1), alpha, spec


def sparkles(img: Image.Image, spec, alpha, count, unit, seed=3):
    """Petites étoiles à 4 branches sur les reflets les plus forts."""
    r = random.Random(seed)
    ys, xs = np.where((spec > 0.85) & (alpha > 0.9))
    if len(xs) == 0:
        return img
    layer = Image.new("L", img.size, 0)
    d = ImageDraw.Draw(layer)
    picks = [r.randrange(len(xs)) for _ in range(count * 6)]
    chosen = []
    for i in picks:
        x, y = int(xs[i]), int(ys[i])
        if all((x - a) ** 2 + (y - b) ** 2 > (unit * 1.1) ** 2 for a, b in chosen):
            chosen.append((x, y))
        if len(chosen) >= count:
            break
    for x, y in chosen:
        L = unit * r.uniform(0.18, 0.32)
        w = max(1, unit // 60)
        d.polygon([(x - L, y), (x, y - w), (x + L, y), (x, y + w)], fill=255)
        d.polygon([(x, y - L * 0.8), (x - w, y), (x, y + L * 0.8), (x + w, y)], fill=255)
        rr = unit * 0.05
        d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=255)
    layer = layer.filter(ImageFilter.GaussianBlur(unit / 160))
    glow = layer.filter(ImageFilter.GaussianBlur(unit / 18))
    out = img.copy()
    white = Image.new("RGBA", img.size, (255, 255, 255, 255))
    out = Image.composite(white, out, Image.eval(glow, lambda v: int(v * 0.7)))
    return Image.composite(white, out, layer)


def render(word="smoky", unit=220, glow=True):
    """Logo RGBA transparent, recadré."""
    alpha = liquid(word_mask(word, unit), unit)
    g, a, spec = chrome(alpha, unit)
    # léger bleu glacier dans les ombres, blanc chaud dans les reflets (chrome « fumé »)
    rgb = np.stack([g * 0.97 + 0.02, g * 0.98 + 0.02, g * 1.0 + 0.03], -1)
    rgba = np.dstack([np.clip(rgb, 0, 1), a]) * 255
    img = Image.fromarray(rgba.astype(np.uint8), "RGBA")
    if glow:
        halo = Image.fromarray((a * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(unit * 0.25))
        halo = Image.eval(halo, lambda v: int(v * 0.35))
        back = Image.new("RGBA", img.size, (230, 232, 240, 0))
        back.putalpha(halo)
        img = Image.alpha_composite(back, img)
    img = sparkles(img, spec, a, count=3, unit=unit)
    # recadrage serré (le halo très léger ne compte pas), petite marge pour les éclats
    box = img.getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox()
    m = unit // 6
    return img.crop((max(0, box[0] - m), max(0, box[1] - m), min(img.width, box[2] + m), min(img.height, box[3] + m)))


def fit(img, w, h):
    """Place l'image au centre d'un canevas w×h transparent, sans déformer."""
    im = img.copy()
    im.thumbnail((w, h), Image.LANCZOS)
    c = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    c.paste(im, ((w - im.width) // 2, (h - im.height) // 2), im)
    return c


def wallpaper(logo, W=2576, H=1438):
    bg = np.zeros((H, W, 3), float)
    yy, xx = np.mgrid[0:H, 0:W]
    r = np.sqrt(((xx - W / 2) / W) ** 2 + ((yy - H * 0.48) / H) ** 2)
    v = 0.075 * np.exp(-(r / 0.42) ** 2) + 0.018
    bg[...] = v[..., None] * np.array([0.95, 0.97, 1.05])
    # grain discret
    bg += np.random.default_rng(1).normal(0, 0.006, bg.shape)
    img = Image.fromarray((np.clip(bg, 0, 1) * 255).astype(np.uint8), "RGB").convert("RGBA")
    lg = logo.copy()
    lg.thumbnail((int(W * 0.62), int(H * 0.62)), Image.LANCZOS)
    img.alpha_composite(lg, ((W - lg.width) // 2, int(H * 0.47 - lg.height / 2)))
    return img.convert("RGB")


def main():
    big = render(unit=260)
    # Plymouth + en-tête des applis (même fichier, 1000×392 comme avant)
    lg = big.copy(); lg.thumbnail((1000, 1000), Image.LANCZOS)
    lg.save(ROOT / "system/usr/share/plymouth/themes/smoky/logo.png")
    # Écran de connexion
    sddm = ROOT / "system/usr/share/sddm/themes/smoky"
    lg.save(sddm / "logo.png")
    # Fond d'écran « Smoky Liquide »
    wp = ROOT / "system/usr/share/wallpapers/SmokyLiquide"
    (wp / "contents/images").mkdir(parents=True, exist_ok=True)
    wall = wallpaper(big)
    wall.save(wp / "contents/images/2576x1438.jpg", quality=92)
    wall.resize((400, 223), Image.LANCZOS).save(wp / "contents/screenshot.jpg", quality=88)
    (wp / "metadata.json").write_text(
        '{\n    "KPlugin": {\n        "Authors": [{ "Name": "Smoky" }],\n        "Id": "SmokyLiquide",\n'
        '        "License": "CC-BY-SA-4.0",\n        "Name": "Smoky Liquide"\n    }\n}\n')
    # Menu de démarrage (GRUB) : logo en haut, le menu s'affiche dessous (theme.txt : top = 56 %)
    W, H = 1920, 1200
    g = wallpaper(Image.new("RGBA", (1, 1), (0, 0, 0, 0)), W, H).convert("RGBA")
    lg = big.copy(); lg.thumbnail((int(W * 0.40), int(H * 0.34)), Image.LANCZOS)
    g.alpha_composite(lg, ((W - lg.width) // 2, int(H * 0.30 - lg.height / 2)))
    g.convert("RGB").save(ROOT / "system/usr/share/smoky/grub/themes/smoky/background.png", optimize=True)
    # Bouton du menu dans la barre du haut (mot « smoky » à gauche, comme la maquette)
    bar = ROOT / "system/usr/share/smoky/barre"; bar.mkdir(parents=True, exist_ok=True)
    b = lg.copy(); b = b.resize((round(b.width * 56 / b.height), 56), Image.LANCZOS); b.save(bar / "smoky.png", optimize=True)
    big.save("/tmp/smoky-wordmark.png")
    print("logo chrome liquide généré")


if __name__ == "__main__":
    main()
