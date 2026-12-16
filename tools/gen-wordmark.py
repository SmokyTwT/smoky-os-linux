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
    r = np.sqrt(((xx - W * 0.50) / W) ** 2 + ((yy - H * 0.47) / H) ** 2)
    v = 0.060 * np.exp(-(r / 0.40) ** 2) + 0.014
    col = np.array([0.95, 0.97, 1.05])
    bg = v[..., None] * col
    if ember:   # lueur braise montant du bas (comme la maquette BEAST)
        e = np.exp(-(((xx - W / 2) / (W * 0.7)) ** 2 + ((yy - H * 1.05) / (H * 0.45)) ** 2))
        bg += e[..., None] * np.array([0.30, 0.09, 0.05])
    bg += np.random.default_rng(1).normal(0, 0.005, bg.shape)          # grain discret
    return Image.fromarray((np.clip(bg, 0, 1) * 255).astype(np.uint8), "RGB").convert("RGBA")


def wallpaper(logo, W, H, ember=False, scale=0.58, cx_rel=0.50):
    """Fond : l'écriture occupe `scale` de la largeur, centrée."""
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
    wallpaper(logo, 400, 250, ember).save(wp / "contents/screenshot.jpg", quality=88)
    (wp / "metadata.json").write_text(json.dumps(
        {"KPlugin": {"Authors": [{"Name": "Smoky"}], "Id": folder, "License": "CC-BY-SA-4.0", "Name": name}},
        indent=4, ensure_ascii=False) + "\n")


# ---- fond fumée (l'œuvre d'origine de SMOKY OS, tools/art/fumee.jpg) ----
ART = ROOT / "tools/art/fumee.jpg"


# cadrage de la maquette (3 déc.) : « smoky » en grand, sur ~86 % de la largeur, un peu sous le milieu ;
# le « s » passe derrière les widgets de gauche, le bas s'assombrit sous le dock, bords en vignette.
LETTRES = (330, 330, 2260, 1000)        # boîte des lettres dans l'œuvre (mesurée : luminance > 90)


def fumee(W, H, braise=False, largeur=0.86, cx=0.49, cy=0.45):
    """L'œuvre fumée en W×H, cadrée comme la maquette. braise=True : la fumée devient braise (BEAST)."""
    art = Image.open(ART).convert("RGB")
    x0, y0, x1, y1 = LETTRES
    f = largeur * W / (x1 - x0)
    a = art.resize((round(art.width * f), round(art.height * f)), Image.LANCZOS)
    fond = tuple(int(v) for v in np.asarray(art)[:8].reshape(-1, 3).mean(0))
    img = Image.new("RGB", (W, H), fond)
    img.paste(a, (round(cx * W - (x0 + x1) / 2 * f), round(cy * H - (y0 + y1) / 2 * f)))
    x = np.asarray(img).astype(np.float32) / 255.0
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r = np.sqrt(((xx / W - 0.52) / 0.62) ** 2 + ((yy / H - 0.46) / 0.58) ** 2)
    vign = 1 - 0.55 * np.clip(r - 0.55, 0, 1) ** 1.4          # bords plus sombres
    bas = 1 - 0.35 * np.clip((yy / H - 0.78) / 0.22, 0, 1) ** 2  # pénombre sous le dock
    x = x * (vign * bas)[..., None]
    x = 0.93 * x * np.array([0.985, 0.99, 1.02], np.float32)   # argent un peu adouci et froid, comme la maquette
    img = Image.fromarray((np.clip(x, 0, 1) * 255).astype(np.uint8), "RGB")
    if braise:
        x = np.asarray(img).astype(np.float32) / 255.0
        lum = x.mean(-1, keepdims=True)
        t = np.clip((lum - 0.065) / 0.935, 0, 1)
        sombre, braisec, clair = np.array([0.05, 0.03, 0.03]), np.array([0.95, 0.36, 0.16]), np.array([1.0, 0.90, 0.80])
        y = np.where(t < 0.55, sombre + (braisec - sombre) * (t / 0.55), braisec + (clair - braisec) * ((t - 0.55) / 0.45))
        w = np.clip((lum - 0.09) / 0.12, 0, 1)                 # le fond reste neutre, seule la fumée rougeoie
        w = w * w * (3 - 2 * w)
        y = x * (1 - w) + y * w
        img = Image.fromarray((np.clip(y, 0, 1) * 255).astype(np.uint8), "RGB")
    return img


def ecrire_fumee(folder, name, braise=False):
    wp = ROOT / "system/usr/share/wallpapers" / folder
    if (wp / "contents/images").exists():
        shutil.rmtree(wp / "contents/images")
    (wp / "contents/images").mkdir(parents=True)
    for W, H in ((2560, 1600), (1920, 1200), (3840, 2400)):
        fumee(W, H, braise).save(wp / f"contents/images/{W}x{H}.jpg", quality=92)
    fumee(400, 250, braise).save(wp / "contents/screenshot.jpg", quality=88)
    (wp / "metadata.json").write_text(json.dumps(
        {"KPlugin": {"Authors": [{"Name": "Smoky"}], "Id": folder, "License": "CC-BY-SA-4.0", "Name": name}},
        indent=4, ensure_ascii=False) + "\n")


def logo_fumee():
    """« smoky » découpé dans l'œuvre fumée, sur fond transparent (lumière → opacité)."""
    art = np.asarray(Image.open(ART).convert("RGB")).astype(np.float32)
    lum = art.mean(-1)
    alpha = np.clip((lum - 22) / 150, 0, 1)
    ys, xs = np.where(alpha > 0.25)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    m = int(0.03 * art.shape[1])
    y0, x0 = max(0, y0 - m), max(0, x0 - m)
    y1, x1 = min(art.shape[0], y1 + m), min(art.shape[1], x1 + m)
    rgb = np.clip(art / np.maximum(alpha[..., None], 1e-3), 0, 255)        # couleur sans le fond noir
    rgba = np.dstack([rgb, alpha * 255]).astype(np.uint8)[y0:y1, x0:x1]
    return Image.fromarray(rgba, "RGBA")


def main():
    walls = ROOT / "system/usr/share/wallpapers"
    shutil.rmtree(walls / "SmokyLiquide", ignore_errors=True)
    shutil.rmtree(walls / "SmokyFumee", ignore_errors=True)        # la fumée est redevenue le fond par défaut
    # fond par défaut (suit le mode : Smoky, SmokyBraise en BEAST) : la fumée
    ecrire_fumee("Smoky", "Smoky")
    ecrire_fumee("SmokyBraise", "Smoky Braise", braise=True)
    # le chrome liquide reste au choix dans les fonds d'écran
    big = render(unit=240, stars=7)
    write_wallpaper("SmokyChrome", "Smoky Chrome", big)

    # logo seul (Plymouth, écran de connexion) : la fumée découpée
    lg = logo_fumee(); lg.thumbnail((1000, 1000), Image.LANCZOS)
    lg.save(ROOT / "system/usr/share/plymouth/themes/smoky/logo.png", optimize=True)
    lg.save(ROOT / "system/usr/share/sddm/themes/smoky/logo.png", optimize=True)
    # menu de démarrage GRUB : logo fumée en haut, le menu dessous (theme.txt : top = 56 %)
    W, H = 1920, 1200
    g = Image.new("RGBA", (W, H), (14, 14, 15, 255))
    t = logo_fumee(); t.thumbnail((int(W * 0.52), int(H * 0.40)), Image.LANCZOS)
    g.alpha_composite(t, ((W - t.width) // 2, int(H * 0.29 - t.height / 2)))
    g.convert("RGB").save(ROOT / "system/usr/share/smoky/grub/themes/smoky/background.png", optimize=True)
    # bouton de la barre du haut
    b = logo_fumee()
    b = b.resize((round(b.width * 56 / b.height), 56), Image.LANCZOS)
    bar = ROOT / "system/usr/share/smoky/barre"; bar.mkdir(parents=True, exist_ok=True)
    b.save(bar / "smoky.png", optimize=True)
    print("fumée : fonds Smoky et Smoky Braise, logo, GRUB, barre ; chrome : fond Smoky Chrome")


if __name__ == "__main__":
    main()
