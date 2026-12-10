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
from fontTools.ttLib.tables import otTables as ot
from PIL import Image, ImageDraw
from scipy import ndimage
from skimage import measure

sys.path.insert(0, str(Path(__file__).resolve().parent))
import liquid_alphabet as la  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
UPM = 1000
FONTS = ROOT / "system/usr/share/fonts/smoky"
RES = 140                 # pixels par hauteur d'x pour le tracé

# Deux styles tirés du même alphabet :
#  - « Smoky Liquide »       : titres et grands chiffres, traits gras et gouttes (≥ 22 px)
#  - « Smoky Liquide Texte » : police système, même métal fondu que l'affiche de référence
#    (trait gras, gouttes) mais avec un grand œil et une approche large pour rester lisible en petit
# Les deux sont en couleur (COLRv1) : chrome dessiné dans la police elle-même, donc partout.
STYLES = {
    "Smoky Liquide": dict(file="SmokyLiquide-Regular.ttf", xh=460, track=0.10, width=0.30, wobble=0.045,
                          drop=2.0, vary=0.20, melt=0.06, tilt=0.12, asc=1.95, desc=0.95, weight=700, cap=la.CAP),
    "Smoky Liquide Texte": dict(file="SmokyLiquideTexte-Regular.ttf", xh=540, track=0.13, width=0.235, wobble=0.022,
                                drop=1.75, vary=0.12, melt=0.046, tilt=0.08, asc=1.66, desc=0.66, weight=600, cap=1.36),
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


def trace(m, ox, base_y):
    """Contours TrueType (unités de police, sens corrects) d'un masque 0..1 tracé au demi-niveau."""
    m = np.pad(m, 2)
    polys = []
    for c in measure.find_contours(m, 0.5):
        c = measure.approximate_polygon(c, tolerance=0.7)
        if len(c) < 4:
            continue
        row, col = c[:, 0] - 2, c[:, 1] - 2
        pts = np.stack([(col - ox) / RES * XH, (base_y - row) / RES * XH], -1)
        pts = pts[:-1] if np.allclose(pts[0], pts[-1]) else pts
        if abs(area(pts)) < 30:
            continue
        polys.append(np.round(pts).astype(int))
    out = []
    for i, p in enumerate(polys):
        depth = sum(1 for j, q in enumerate(polys) if j != i and inside(p[0], q))
        want_cw = depth % 2 == 0
        if (area(p) > 0) == want_cw:          # aire > 0 = sens anti-horaire (y vers le haut)
            p = p[::-1]
        out.append(p)
    return out


def outline(ch: str):
    """Couches d'un caractère (unités de police) : la lettre entière et les couches du verre chromé.
    base : silhouette (aussi la forme de secours sans couleur) · coeur : verre fumé au centre du tube
    clair : liseré blanc en haut à gauche · reflet : liseré plus doux en bas à droite."""
    g = la.glyph(ch, ST["cap"])
    adv, strokes = g
    if not strokes:
        return adv, {}
    pad = 0.9
    top = la.ASC * la.CAP + 0.4
    W, H = int((adv + 2 * pad + 0.4) * RES), int((top - la.DESC + 2 * pad) * RES)
    base_y = (pad + top) * RES
    ox = pad * RES
    img = Image.new("L", (W, H), 0)
    la.draw_strokes(ImageDraw.Draw(img), strokes, ox, base_y, RES, seed=ord(ch) * 13 + 5,
                    width=ST["width"], tilt=ST["tilt"], wobble=ST["wobble"], drop=ST["drop"], vary=ST["vary"])
    m = la.liquid(np.asarray(img, float) / 255.0, RES, melt=ST["melt"])
    inside_ = m > 0.5
    R = ST["width"] * RES / 2                      # demi-épaisseur du tube, en pixels
    dist = ndimage.distance_transform_edt(inside_)
    soft = lambda b: ndimage.gaussian_filter(b.astype(float), R * 0.10)
    core = soft(dist > R * 0.42)
    s = max(1, int(round(R * 0.34)))
    core_b = core > 0.5
    hi = soft(core_b & ~ndimage.shift(core_b, (s, s), order=0, cval=False))      # bord haut-gauche du coeur
    lo = soft(core_b & ~ndimage.shift(core_b, (-s, -s), order=0, cval=False))    # bord bas-droit du coeur
    inner = dist > R * 0.72
    s2 = max(1, int(round(R * 0.16)))
    glint = soft(inner & ~ndimage.shift(inner, (s2, s2), order=0, cval=False))   # reflet fin dans le verre
    layers = {"base": trace(m, ox, base_y), "coeur": trace(core, ox, base_y),
              "clair": trace(hi, ox, base_y), "reflet": trace(lo, ox, base_y), "eclat": trace(glint, ox, base_y)}
    return adv, layers


# ---- verre chromé (COLRv1) : une palette, quatre peintures en dégradé vertical par lettre
PALETTE = [(1.0, 1.0, 1.0, 1.0), (0.83, 0.84, 0.87, 1.0), (0.56, 0.57, 0.61, 1.0), (0.95, 0.96, 0.98, 1.0),
           (0.55, 0.57, 0.61, 1.0), (0.22, 0.23, 0.26, 1.0), (0.36, 0.37, 0.41, 1.0), (0.78, 0.80, 0.86, 1.0)]
#          0 blanc        1 argent clair           2 horizon sombre        3 reflet du sol
#          4 acier          5 verre fumé foncé       6 verre fumé            7 glace
CHROME = [(0.00, 0, 1.0), (0.34, 1, 1.0), (0.50, 2, 1.0), (0.60, 3, 1.0), (1.00, 4, 1.0)]
PAINTS = {
    "coeur": [(0.0, 6, 0.55), (0.55, 5, 0.62), (1.0, 6, 0.45)],     # centre du tube : le fond transparaît
    "clair": [(0.0, 0, 1.0), (1.0, 0, 0.55)],                         # liseré blanc vif
    "reflet": [(0.0, 7, 0.45), (1.0, 7, 0.85)],
    "eclat": [(0.0, 0, 0.85), (1.0, 0, 0.35)],                         # reflet fin à l'intérieur du tube                       # liseré doux, côté sol
}


def paint_glyph(glyph_name, stops, _kind):
    """Remplit une forme d'un dégradé vertical, calé sur la hauteur des lettres (du haut des
    majuscules au bas des jambages) : les bandes du chrome restent alignées sur toute la ligne."""
    top, bottom = int(1.35 * XH), int(-0.35 * XH)
    return {
        "Format": ot.PaintFormat.PaintGlyph,
        "Glyph": glyph_name,
        "Paint": {
            "Format": ot.PaintFormat.PaintLinearGradient,
            "ColorLine": {"Extend": "pad", "ColorStop": [{"StopOffset": o, "PaletteIndex": i, "Alpha": a} for o, i, a in stops]},
            "x0": 0, "y0": top, "x1": 0, "y1": bottom, "x2": XH, "y2": top,
        },
    }


def build(family: str):
    global XH, TRACK, ST
    ST = STYLES[family]
    XH, TRACK = ST["xh"], ST["track"]
    OUT = FONTS / ST["file"]
    ps = family.replace(" ", "") + "-Regular"
    chars = sorted(set(la.G) - {"ı"} | set(la.COMPOSED) | {c.upper() for c in la.G if c.isalpha() and c != "ı"}
                   | {c.upper() for c in la.COMPOSED})
    names = {c: (f"uni{ord(c):04X}" if c != " " else "space") for c in chars}
    LAYERS = ("coeur", "clair", "reflet", "eclat")
    order = [".notdef"] + [names[c] for c in chars]
    glyphs, metrics, cmap, colr = {}, {}, {}, {}

    def make(polys):
        pen = TTGlyphPen(None)
        for p in polys:
            pen.moveTo(tuple(p[0]))
            for q in p[1:]:
                pen.lineTo(tuple(q))
            pen.closePath()
        return pen.glyph()

    glyphs[".notdef"] = make([])
    metrics[".notdef"] = (int(0.6 * XH), 0)
    for c in chars:
        adv, layers = outline(c)
        n = names[c]
        base = layers.get("base", [])
        glyphs[n] = make(base)
        width = int(round((adv + TRACK) * XH))
        lsb = min((int(p[:, 0].min()) for p in base), default=0)
        metrics[n] = (width, lsb)
        cmap[ord(c)] = n
        if base:
            paints = [paint_glyph(n, CHROME, "chrome")]
            for k in LAYERS:
                if layers[k]:
                    ln = f"{n}.{k}"
                    order.append(ln)
                    glyphs[ln] = make(layers[k])
                    metrics[ln] = (width, min(int(p[:, 0].min()) for p in layers[k]))
                    paints.append(paint_glyph(ln, PAINTS[k], k))
            colr[n] = {"Format": ot.PaintFormat.PaintColrLayers, "Layers": paints}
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
    # couleur : COLRv1 (dégradés), lu par Qt 6.7+, FreeType/Cairo/Pango (GTK), Firefox, Chromium.
    # Un moteur sans couleur dessine la silhouette « base » dans la couleur du texte.
    fb.setupCPAL([PALETTE])
    fb.setupCOLR(colr, version=1)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fb.save(str(OUT))
    print(f"police : {OUT.relative_to(ROOT)} ({len(chars)} caractères, {OUT.stat().st_size // 1024} Kio)")


def main():
    for family in STYLES:
        build(family)


if __name__ == "__main__":
    main()
