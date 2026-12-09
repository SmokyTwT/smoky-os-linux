#!/usr/bin/env python3
"""Logo et fonds d'écran « smoky » en verre chrome liquide, générés par calcul.

    python3 tools/gen-wordmark.py            # réécrit les images SMOKY dans system/

Écriture : l'alphabet liquide partagé (tools/liquid_alphabet.py, le même que la police
« Smoky Liquide »). Éclairage façon verre chromé : carte de hauteur en tube → normales →
corps gris fumé (le noir transparaît), liseré blanc intérieur, caustique en bas, reflets
spéculaires, halo et petites étoiles d'éclat. Aucune image ni police extérieure.

Sorties :
  - fond d'écran par défaut « Smoky » (2560×1600 natif Z13, 1920×1200, 3840×2400)
  - variante « Smoky Braise » (reflets braise, pour BEAST)
  - l'ancien fond fumé reste disponible sous « Smoky Fumée »
  - logo transparent (Plymouth, écran de connexion, en-têtes), image du menu GRUB, bouton de la barre
"""
from __future__ import annotations

import json
import random
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).resolve().parent))
import liquid_alphabet as la  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WIDTH = 0.27          # épaisseur des traits du logo (plus gras que la police)


def sstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def chrome(alpha, unit):
    """Éclairage verre chromé → (luminance 0..1, carte spéculaire)."""
    inside = alpha > 0.5
    R = unit * WIDTH * 0.5
    dist = ndimage.distance_transform_edt(inside) / R
    h = np.sqrt(np.clip(1 - (1 - np.clip(dist, 0, 1)) ** 2, 0, 1))      # profil en tube
    h = ndimage.gaussian_filter(h, unit * 0.02)
    gy, gx = np.gradient(h * R)
    nz = 1 / np.sqrt(gx ** 2 + gy ** 2 + 1)
    nx, ny = -gx * nz, -gy * nz
    up = -ny
    g = 0.22 + 0.22 * sstep(-0.4, 0.7, up) + 0.10 * np.sin(up * 5.0 + nx * 2.0)       # corps fumé + reflets du studio
    g += 1.30 * np.exp(-((nz - 0.36) / 0.16) ** 2) * (0.65 + 0.35 * sstep(-0.6, 0.6, up))  # liseré blanc
    g -= 0.12 * np.exp(-((nz - 0.13) / 0.07) ** 2)                                   # contour sombre
    g += 0.42 * np.exp(-((nz - 0.78) / 0.08) ** 2) * sstep(0, 0.8, -up)              # caustique
    L = np.array([-0.45, -0.6, 0.66]); L /= np.linalg.norm(L)
    d1 = np.clip(nx * L[0] + ny * L[1] + nz * L[2], 0, 1)
    spec = d1 ** 60
    L2 = np.array([0.5, 0.45, 0.74]); L2 /= np.linalg.norm(L2)
    spec2 = np.clip(nx * L2[0] + ny * L2[1] + nz * L2[2], 0, 1) ** 30 * 0.5
    g = g + spec * 1.7 + spec2 + d1 ** 8 * 0.22
    return np.clip(g, 0, 1), spec


def star_layer(size, spec, alpha, count, unit, seed=3):
    """Étoiles à 4 branches posées sur les reflets les plus forts (masque « L »)."""
    r = random.Random(seed)
    ys, xs = np.where((spec > 0.8) & (alpha > 0.9))
    layer = Image.new("L", size, 0)
    if len(xs) == 0:
        return layer
    d = ImageDraw.Draw(layer)
    chosen = []
    for _ in range(count * 40):
        i = r.randrange(len(xs))
        x, y = int(xs[i]), int(ys[i])
        if all((x - a) ** 2 + (y - b) ** 2 > (unit * 0.9) ** 2 for a, b in chosen):
            chosen.append((x, y))
        if len(chosen) >= count:
            break
    for x, y in chosen:
        L = unit * r.uniform(0.16, 0.34)
        w = max(1.0, unit / 70)
        d.polygon([(x - L, y), (x, y - w), (x + L, y), (x, y + w)], fill=255)
        d.polygon([(x, y - L * 0.85), (x - w, y), (x, y + L * 0.85), (x + w, y)], fill=255)
        rr = unit * 0.045
        d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=255)
    return layer.filter(ImageFilter.GaussianBlur(unit / 200))


def render(text="smoky", unit=220, tint=(1.0, 1.0, 1.03), stars=6, glow=1.0, seed=3, tracking=0.22, wide=True):
    """Écriture chromée RGBA sur fond transparent, halo compris (non rogné)."""
    a, _ = la.text_mask(text, unit, tracking=tracking, width=WIDTH, pad=2.6 if glow and wide else 0.9)
    g, spec = chrome(a, unit)
    H, W = a.shape
    # halo : deux flous, calculés sur toute la surface (jamais de bord carré)
    halo = ((ndimage.gaussian_filter(a, unit * 0.40) * 0.34 if wide else 0) + ndimage.gaussian_filter(a, unit * 0.09) * 0.30) * glow
    stars_l = np.asarray(star_layer((W, H), spec, a, stars, unit, seed), float) / 255
    star_glow = ndimage.gaussian_filter(stars_l, unit * 0.06) * 1.4
    lum = np.clip(g * a + stars_l + star_glow, 0, 1)
    al = np.clip(a + halo + stars_l + star_glow, 0, 1)
    col = np.where(al[..., None] > 0, lum[..., None] / np.maximum(al, 1e-6)[..., None], 0)
    # le halo est blanc doux ; le corps garde sa luminance
    col = np.clip(np.where(a[..., None] > 0.02, col, 0.92), 0, 1) * np.array(tint)
    rgba = np.dstack([np.clip(col, 0, 1), al]) * 255
    img = Image.fromarray(rgba.astype(np.uint8), "RGBA")
    if glow and wide:
        return img          # pas de rognage : le halo large s'éteint seul avant le bord
    return img.crop(img.getchannel("A").getbbox())


def backdrop(W, H, ember=False):
    yy, xx = np.mgrid[0:H, 0:W]
    r = np.sqrt(((xx - W * 0.57) / W) ** 2 + ((yy - H * 0.47) / H) ** 2)
    v = 0.060 * np.exp(-(r / 0.40) ** 2) + 0.014
    col = np.array([0.95, 0.97, 1.05])
    bg = v[..., None] * col
    if ember:   # lueur braise montant du bas (comme la maquette BEAST)
        e = np.exp(-(((xx - W / 2) / (W * 0.7)) ** 2 + ((yy - H * 1.05) / (H * 0.45)) ** 2))
        bg += e[..., None] * np.array([0.30, 0.09, 0.05])
    bg += np.random.default_rng(1).normal(0, 0.005, bg.shape)          # grain discret
    return Image.fromarray((np.clip(bg, 0, 1) * 255).astype(np.uint8), "RGB").convert("RGBA")


def wallpaper(logo, W, H, ember=False, scale=0.58, cx_rel=0.57):
    """Fond : l'écriture occupe `scale` de la largeur, un peu à droite du centre pour rester
    visible à côté de la colonne de widgets (Énergie, Aujourd'hui) posée à gauche."""
    img = backdrop(W, H, ember)
    box = logo.getchannel("A").point(lambda v: 255 if v > 160 else 0).getbbox()   # le métal, sans le halo
    f = W * scale / (box[2] - box[0])
    lg = logo.resize((max(1, round(logo.width * f)), max(1, round(logo.height * f))), Image.LANCZOS)
    cx, cy = (box[0] + box[2]) / 2 * f, (box[1] + box[3]) / 2 * f
    _paste(img, lg, int(W * cx_rel - cx), int(H * 0.47 - cy))
    return img.convert("RGB")


def _paste(dst, src, x, y):
    """Collage alpha même quand la source dépasse du cadre (coordonnées négatives)."""
    sx, sy = max(0, -x), max(0, -y)
    dx, dy = max(0, x), max(0, y)
    w = min(src.width - sx, dst.width - dx)
    h = min(src.height - sy, dst.height - dy)
    if w > 0 and h > 0:
        dst.alpha_composite(src.crop((sx, sy, sx + w, sy + h)), (dx, dy))
    return dst


def write_wallpaper(folder: str, name: str, logo, ember=False):
    wp = ROOT / "system/usr/share/wallpapers" / folder
    if (wp / "contents/images").exists():
        shutil.rmtree(wp / "contents/images")
    (wp / "contents/images").mkdir(parents=True)
    for W, H in ((2560, 1600), (1920, 1200), (3840, 2400)):
        wallpaper(logo, W, H, ember).save(wp / f"contents/images/{W}x{H}.jpg", quality=92)
    wallpaper(logo, 400, 250, ember, cx_rel=0.5).save(wp / "contents/screenshot.jpg", quality=88)
    (wp / "metadata.json").write_text(json.dumps(
        {"KPlugin": {"Authors": [{"Name": "Smoky"}], "Id": folder, "License": "CC-BY-SA-4.0", "Name": name}},
        indent=4, ensure_ascii=False) + "\n")


def main():
    walls = ROOT / "system/usr/share/wallpapers"
    # l'ancien fond fumé devient une variante (une seule fois)
    old = walls / "Smoky/contents/images/2576x1438.jpg"
    if old.exists() and not (walls / "SmokyFumee").exists():
        (walls / "SmokyFumee/contents/images").mkdir(parents=True)
        shutil.copy(old, walls / "SmokyFumee/contents/images/2576x1438.jpg")
        Image.open(old).resize((400, 223), Image.LANCZOS).save(walls / "SmokyFumee/contents/screenshot.jpg", quality=88)
        (walls / "SmokyFumee/metadata.json").write_text(json.dumps(
            {"KPlugin": {"Authors": [{"Name": "Smoky"}], "Id": "SmokyFumee", "License": "CC-BY-SA-4.0",
                         "Name": "Smoky Fumée"}}, indent=4, ensure_ascii=False) + "\n")
    shutil.rmtree(walls / "SmokyLiquide", ignore_errors=True)       # remplacé par le fond par défaut

    big = render(unit=240, stars=7)
    write_wallpaper("Smoky", "Smoky", big)
    warm = render(unit=240, stars=7, tint=(1.0, 0.93, 0.88), seed=5)
    write_wallpaper("SmokyBraise", "Smoky Braise", warm, ember=True)

    # logo seul (Plymouth, écran de connexion) : halo léger, quelques éclats
    lg = render(unit=200, stars=4, glow=0.8, wide=False); lg.thumbnail((1000, 1000), Image.LANCZOS)
    lg.save(ROOT / "system/usr/share/plymouth/themes/smoky/logo.png", optimize=True)
    lg.save(ROOT / "system/usr/share/sddm/themes/smoky/logo.png", optimize=True)
    # menu de démarrage GRUB : logo en haut, le menu dessous (theme.txt : top = 56 %)
    W, H = 1920, 1200
    g = backdrop(W, H)
    t = lg.copy(); t.thumbnail((int(W * 0.40), int(H * 0.34)), Image.LANCZOS)
    g.alpha_composite(t, ((W - t.width) // 2, int(H * 0.30 - t.height / 2)))
    g.convert("RGB").save(ROOT / "system/usr/share/smoky/grub/themes/smoky/background.png", optimize=True)
    # bouton de la barre du haut : net, sans halo (petite taille)
    b = render(unit=120, stars=0, glow=0.0)
    b = b.resize((round(b.width * 56 / b.height), 56), Image.LANCZOS)
    bar = ROOT / "system/usr/share/smoky/barre"; bar.mkdir(parents=True, exist_ok=True)
    b.save(bar / "smoky.png", optimize=True)
    print("écriture chrome liquide : fonds, logo, GRUB, barre")


if __name__ == "__main__":
    main()
