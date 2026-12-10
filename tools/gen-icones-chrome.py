#!/usr/bin/env python3
"""Icônes du dock en chrome liquide : le pictogramme de chaque appli devient un tube de métal fondu
(même éclairage verre chromé que le logo « smoky »), posé sur une tuile de verre sombre au liseré chromé,
avec un halo doux et une étoile d'éclat.

    python3 tools/gen-icones-chrome.py      # à lancer APRÈS tools/gen-theme.py (il remplace ses icônes du dock)

Les icônes restent des .svg du thème « Smoky » (une image PNG 256 px embarquée), donc mêmes noms,
même dossier : rien à changer dans le dock ni dans les fichiers .desktop.
"""
from __future__ import annotations

import base64
import importlib.util
import io
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QByteArray, QRectF  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import liquid_alphabet as la  # noqa: E402

_spec = importlib.util.spec_from_file_location("wm", ROOT / "tools/gen-wordmark.py")
wm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wm)
_th = importlib.util.spec_from_file_location("th", ROOT / "tools/gen-theme.py")
th = importlib.util.module_from_spec(_th)
_th.loader.exec_module(th)

S = 256                 # taille de l'image embarquée
GLYPH = 178             # côté du pictogramme dans la tuile (px)
STROKE = 2.9            # épaisseur du trait sur la grille 24 (gras, comme du métal fondu)
APP = QGuiApplication.instance() or QGuiApplication([])


def glyph_mask(path_d: str) -> np.ndarray:
    """Masque 0..1 du pictogramme (trait épais à bouts ronds), centré dans S×S."""
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{path_d}" fill="none" '
           f'stroke="#fff" stroke-width="{STROKE}" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    r = QSvgRenderer(QByteArray(svg.encode()))
    img = QImage(S, S, QImage.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    off = (S - GLYPH) / 2
    r.render(p, QRectF(off, off, GLYPH, GLYPH))
    p.end()
    ptr = img.constBits()
    a = np.frombuffer(ptr, np.uint8).reshape(S, S, 4)[..., 3].astype(float) / 255
    return a


def letter_mask(ch: str) -> np.ndarray:
    """Masque d'une lettre de l'alphabet liquide (icône du menu : le « s » de smoky)."""
    m, _ = la.text_mask(ch, 80, width=wm.WIDTH, pad=0.6)
    im = Image.fromarray((m * 255).astype(np.uint8))
    box = im.getbbox()
    im = im.crop(box)
    im.thumbnail((int(GLYPH * 1.05), int(GLYPH * 1.05)), Image.LANCZOS)
    out = Image.new("L", (S, S), 0)
    out.paste(im, ((S - im.width) // 2, (S - im.height) // 2))
    return np.asarray(out, float) / 255


def tile() -> Image.Image:
    """Tuile de verre sombre, liseré chromé (blanc en haut, gris au milieu, blanc en bas)."""
    k = 4
    big = S * k
    rad = int(S * 0.27 * k)
    t = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    yy = np.linspace(0, 1, big)[:, None]
    body = np.zeros((big, big, 4))
    body[..., 0:3] = (0.10 + 0.05 * (1 - yy))[..., None] * np.array([1.0, 1.0, 1.08])
    body[..., 3] = 0.86
    body_img = Image.fromarray((body * 255).astype(np.uint8), "RGBA")
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((2 * k, 2 * k, big - 2 * k, big - 2 * k), rad, fill=255)
    t.paste(body_img, (0, 0), mask)
    # liseré : anneau rempli d'un dégradé chrome vertical
    ring = Image.new("L", (big, big), 0)
    d = ImageDraw.Draw(ring)
    d.rounded_rectangle((2 * k, 2 * k, big - 2 * k, big - 2 * k), rad, fill=255)
    d.rounded_rectangle((5 * k, 5 * k, big - 5 * k, big - 5 * k), rad - 3 * k, fill=0)
    stops = [(0.0, 1.0), (0.18, 0.86), (0.46, 0.42), (0.52, 0.95), (0.80, 0.55), (1.0, 0.85)]
    v = np.interp(np.linspace(0, 1, big), [s for s, _ in stops], [c for _, c in stops])
    chrome = np.dstack([np.repeat(v[:, None], big, 1)] * 3 + [np.full((big, big), 0.95)])
    t.paste(Image.fromarray((chrome * 255).astype(np.uint8), "RGBA"), (0, 0), ring)
    # reflet du verre sur la moitié haute
    sheen = Image.new("L", (big, big), 0)
    ImageDraw.Draw(sheen).rounded_rectangle((6 * k, 6 * k, big - 6 * k, big * 0.46), rad - 4 * k, fill=30)
    t.alpha_composite(Image.merge("RGBA", [Image.new("L", (big, big), 255)] * 3 + [sheen]))
    return t.resize((S, S), Image.LANCZOS)


def chrome_glyph(a: np.ndarray, stroke_px: float, seed: int) -> Image.Image:
    """Pictogramme en chrome liquide : fusion, éclairage verre chromé, halo, étoile d'éclat."""
    unit = stroke_px / wm.WIDTH
    a = la.liquid(a, unit, melt=0.03)
    g, spec = wm.chrome(a, unit)
    halo = ndimage.gaussian_filter(a, unit * 0.12) * 0.55
    stars = np.asarray(wm.star_layer((S, S), spec, a, 1, unit, seed), float) / 255
    sglow = ndimage.gaussian_filter(stars, unit * 0.08) * 1.2
    lum = np.clip(g * a + stars + sglow, 0, 1)
    al = np.clip(a + halo + stars + sglow, 0, 1)
    col = np.where(a > 0.02, lum / np.maximum(al, 1e-6), 1.0)
    rgba = np.dstack([np.clip(col, 0, 1)] * 3 + [al]) * 255
    return Image.fromarray(rgba.astype(np.uint8), "RGBA")


def svg_wrap(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'viewBox="0 0 128 128" width="128" height="128">\n'
            f'<image width="128" height="128" xlink:href="data:image/png;base64,{b64}"/>\n</svg>\n')


def main():
    base = tile()
    out_dirs = [ROOT / "system/usr/share/icons/Smoky/apps/scalable"]
    stroke_px = STROKE / 24 * GLYPH
    jobs = [(key, names, glyph_mask(th.DOCK_PATHS[key])) for key, names in th.DOCK_NAMES.items()]
    jobs.append(("start", ["start-here", "start-here-kde", "start-here-kde-plasma", "start-here-kde-symbolic",
                           "smoky-start"], letter_mask("s")))
    for i, (key, names, mask) in enumerate(jobs):
        icon = base.copy()
        icon.alpha_composite(chrome_glyph(mask, stroke_px if key != "start" else GLYPH * 0.13, seed=i * 5 + 1))
        svg = svg_wrap(icon)
        for n in names:
            for d in out_dirs:
                (d / f"{n}.svg").write_text(svg)
            if n.startswith("smoky-"):
                h = ROOT / "system/usr/share/icons/hicolor/scalable/apps"
                h.mkdir(parents=True, exist_ok=True)
                (h / f"{n}.svg").write_text(svg)
        if key == "notes":
            icon.save("/tmp/icone-chrome-notes.png")
    # planche d'aperçu (docs/, ne déclenche pas de build)
    sheet = Image.new("RGBA", (len(jobs) * 140 + 20, 160), (12, 12, 15, 255))
    for i, (key, names, _) in enumerate(jobs):
        im = Image.open(io.BytesIO(base64.b64decode(
            (out_dirs[0] / f"{names[0]}.svg").read_text().split("base64,")[1].split('"')[0]))).resize((120, 120), Image.LANCZOS)
        sheet.alpha_composite(im, (20 + i * 140, 20))
    sheet.convert("RGB").save(ROOT / "docs/captures/icones-chrome.png")
    print(f"icônes chrome liquide : {len(jobs)} pictogrammes")


if __name__ == "__main__":
    main()
