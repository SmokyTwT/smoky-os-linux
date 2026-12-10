#!/usr/bin/env python3
"""Fabrique la police vectorielle « Smoky Liquide » à partir de l'alphabet liquide.

    python3 tools/gen-font.py      # écrit system/usr/share/fonts/smoky/SmokyLiquide-Regular.ttf

Chaque glyphe est dessiné en traits, fondu (flou + seuil, comme du métal liquide), puis
vectorisé : contours tracés au demi-niveau du masque, simplifiés, orientés selon la règle
TrueType (extérieur dans le sens horaire, trous dans l'autre). Résultat : une vraie police,
utilisable par Qt/KDE pour les titres et grands chiffres ; l'effet chrome est ajouté à
l'affichage (composant QML ChromeText).
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from PIL import Image, ImageDraw
from skimage import measure

sys.path.insert(0, str(Path(__file__).resolve().parent))
import liquid_alphabet as la  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
UPM = 1000
FONTS = ROOT / "system/usr/share/fonts/smoky"
RES = 140                 # pixels par hauteur d'x pour le tracé

# Deux styles tirés du même alphabet :
#  - « Smoky Liquide »       : titres et grands chiffres, traits gras et gouttes (≥ 22 px)
#  - « Smoky Liquide Texte » : police système, réglée pour être lisible en petit
#    (trait fin, grand œil, lettres droites, approche large, fusion légère)
STYLES = {
    "Smoky Liquide": dict(file="SmokyLiquide-Regular.ttf", xh=460, track=0.06, width=la.STROKE, wobble=0.025,
                          drop=la.DROP, vary=0.12, melt=0.05, tilt=0.10, asc=1.95, desc=0.95, weight=700, cap=la.CAP),
    "Smoky Liquide Texte": dict(file="SmokyLiquideTexte-Regular.ttf", xh=540, track=0.15, width=0.150, wobble=0.008,
                                drop=1.28, vary=0.04, melt=0.03, tilt=0.04, asc=1.62, desc=0.62, weight=400, cap=1.40),
}
XH, TRACK, ST = 460, 0.06, STYLES["Smoky Liquide"]


def area(poly):
    x, y = poly[:, 0], poly[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def inside(pt, poly):
    x, y = pt
    xs, ys = poly[:, 0], poly[:, 1]
    j = len(poly) - 1
    c = False
    for i in range(len(poly)):
        if (ys[i] > y) != (ys[j] > y) and x < (xs[j] - xs[i]) * (y - ys[i]) / (ys[j] - ys[i] + 1e-12) + xs[i]:
            c = not c
        j = i
    return c


def outline(ch: str):
    """Contours (en unités de police) d'un caractère, ou [] pour l'espace."""
    g = la.glyph(ch, ST["cap"])
    adv, strokes = g
    if not strokes:
        return adv, []
    pad = 0.9
    top = la.ASC * la.CAP + 0.4
    W, H = int((adv + 2 * pad + 0.4) * RES), int((top - la.DESC + 2 * pad) * RES)
    base_y = (pad + top) * RES
    ox = pad * RES
    img = Image.new("L", (W, H), 0)
    la.draw_strokes(ImageDraw.Draw(img), strokes, ox, base_y, RES, seed=ord(ch) * 13 + 5,
                    width=ST["width"], tilt=ST["tilt"], wobble=ST["wobble"], drop=ST["drop"], vary=ST["vary"])
    m = la.liquid(np.asarray(img, float) / 255.0, RES, melt=ST["melt"])
    m = np.pad(m, 2)
    polys = []
    for c in measure.find_contours(m, 0.5):
        c = measure.approximate_polygon(c, tolerance=0.7)
        if len(c) < 4:
            continue
        row, col = c[:, 0] - 2, c[:, 1] - 2
        pts = np.stack([(col - ox) / RES * XH, (base_y - row) / RES * XH], -1)
        pts = pts[:-1] if np.allclose(pts[0], pts[-1]) else pts
        if abs(area(pts)) < 40:
            continue
        polys.append(np.round(pts).astype(int))
    out = []
    for i, p in enumerate(polys):
        depth = sum(1 for j, q in enumerate(polys) if j != i and inside(p[0], q))
        a = area(p)
        want_cw = depth % 2 == 0
        if (a > 0) == want_cw:          # aire > 0 = sens anti-horaire (y vers le haut)
            p = p[::-1]
        out.append(p)
    return adv, out


def build(family: str):
    global XH, TRACK, ST
    ST = STYLES[family]
    XH, TRACK = ST["xh"], ST["track"]
    OUT = FONTS / ST["file"]
    ps = family.replace(" ", "") + "-Regular"
    chars = sorted(set(la.G) - {"ı"} | set(la.COMPOSED) | {c.upper() for c in la.G if c.isalpha() and c != "ı"}
                   | {c.upper() for c in la.COMPOSED})
    names = {c: (f"uni{ord(c):04X}" if c != " " else "space") for c in chars}
    order = [".notdef"] + [names[c] for c in chars]
    glyphs, metrics, cmap = {}, {}, {}
    pen = TTGlyphPen(None)
    glyphs[".notdef"] = pen.glyph()
    metrics[".notdef"] = (int(0.6 * XH), 0)
    for c in chars:
        adv, polys = outline(c)
        pen = TTGlyphPen(None)
        for p in polys:
            pen.moveTo(tuple(p[0]))
            for q in p[1:]:
                pen.lineTo(tuple(q))
            pen.closePath()
        gl = pen.glyph()
        glyphs[names[c]] = gl
        width = int(round((adv + TRACK) * XH))
        lsb = min((int(p[:, 0].min()) for p in polys), default=0)
        metrics[names[c]] = (width, lsb)
        cmap[ord(c)] = names[c]
    cmap[0x00A0] = cmap[0x202F] = cmap[0x2009] = "space"     # espaces insécables (milliers, « 6 h 40 »)
    asc, desc = int(ST["asc"] * XH), int(-ST["desc"] * XH)
    fb = FontBuilder(UPM, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=asc, descent=desc)
    fb.setupNameTable({"familyName": family, "styleName": "Regular",
                       "uniqueFontIdentifier": "SMOKY:" + ps, "fullName": family,
                       "psName": ps, "version": "Version 1.1",
                       "copyright": "SMOKY OS, dessin génératif", "licenseDescription": "SIL Open Font License 1.1"})
    fb.setupOS2(sTypoAscender=asc, sTypoDescender=desc, sTypoLineGap=0, usWinAscent=asc, usWinDescent=-desc,
                sxHeight=XH, sCapHeight=int(XH * ST["cap"]), achVendID="SMKY", fsType=0, usWeightClass=ST["weight"])
    fb.setupPost()
    fb.setupHead(unitsPerEm=UPM)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fb.save(str(OUT))
    print(f"police : {OUT.relative_to(ROOT)} ({len(chars)} caractères, {OUT.stat().st_size // 1024} Kio)")


def main():
    for family in STYLES:
        build(family)


if __name__ == "__main__":
    main()
