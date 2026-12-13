#!/usr/bin/env python3
"""Fabrique la police « Smoky Fumée Texte » (système ; « Smoky Fumée », les titres, vient des planches
dessinées de Smoky : tools/gen-police-fumee.py), assortie au fond
d'écran fumée de SMOKY OS : lettres en ruban de pinceau effilé, volutes de fumée qui s'échappent
des traits et s'enroulent, halo doux, quelques étincelles.

    python3 tools/gen-font-fumee.py

Même squelette de lettres que Smoky Liquide (tools/liquid_alphabet.py), autre rendu :
  base    : le ruban (forme de secours sans couleur : GRUB, terminaux, moteurs sans COLR)
  coeur   : le centre lumineux du ruban
  clair   : liseré blanc côté haut-gauche
  volute1/volute2 : fumée qui sort du trait et s'enroule au-delà des extrémités
  halo    : anneaux transparents (brume autour des lettres)
  etincelle : quelques points de lumière
Couleur en COLRv1 (Qt 6.7+, Firefox, Chromium, FreeType/Cairo).
"""
from __future__ import annotations

import importlib.util
import math
import random
import sys
from pathlib import Path

import numpy as np
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables import otTables as ot
from PIL import Image, ImageDraw
from scipy import ndimage

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import liquid_alphabet as la  # noqa: E402

_spec = importlib.util.spec_from_file_location("genfont", HERE / "gen-font.py")
gf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gf)

ROOT = HERE.parent
FONTS = ROOT / "system/usr/share/fonts/smoky"
RES = gf.RES
UPM = 1000

STYLES = {
    # titres, grands chiffres, logo : fumée généreuse
    "Smoky Fumée": dict(file="SmokyFumee-Regular.ttf", xh=470, track=0.12, width=0.27, mince=0.30,
                        volutes=2, queue=0.70, ampl=0.17, alpha=(0.62, 0.40), tilt=0.14, wobble=0.03,
                        asc=1.95, desc=0.95, weight=600, cap=1.30, etincelles=3, fil=0.085),
    # texte système : ruban plus régulier, une seule volute discrète (lisible en petit)
    "Smoky Fumée Texte": dict(file="SmokyFumeeTexte-Regular.ttf", xh=540, track=0.11, width=0.20, mince=0.62,
                              volutes=1, queue=0.24, ampl=0.05, alpha=(0.34,), tilt=0.07, wobble=0.012,
                              asc=1.66, desc=0.66, weight=500, cap=1.36, etincelles=0, fil=0.05),
}
ST = STYLES["Smoky Fumée"]


def _stamp(d, x, y, rad):
    d.ellipse((x - rad, y - rad, x + rad, y + rad), fill=255)


def _courbe(stroke, r):
    pts = [(x + r.uniform(-ST["wobble"], ST["wobble"]), y + r.uniform(-ST["wobble"], ST["wobble"])) for x, y in stroke]
    return np.array(la.catmull(pts)) if len(pts) > 1 else np.array(pts, float)


def _normales(c):
    t = np.gradient(c, axis=0)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
    return t, np.stack([-t[:, 1], t[:, 0]], 1)


def _queue(p, t, longueur, sens, n=48):
    """Volute qui prolonge le trait et s'enroule (spirale qui se resserre, vers le haut)."""
    pts, ang = [], math.atan2(t[1], t[0])
    pas = longueur / n
    x, y = p
    for i in range(n):
        ang += sens * (0.06 + 0.16 * i / n)                   # s'enroule…
        x += math.cos(ang) * pas * (1 - 0.4 * i / n) + 0.012 * math.sin(i / 4.0)   # ondule…
        y += math.sin(ang) * pas * (1 - 0.4 * i / n) + 0.009   # …et monte un peu, comme de la fumée
        pts.append((x, y))
    return np.array(pts)


def dessiner(strokes, ox, base_y, seed):
    """Masques (0..1) du ruban et des volutes, en pixels."""
    W, H = dessiner.taille
    r = random.Random(seed)
    img = Image.new("L", (W, H), 0)
    vols = [Image.new("L", (W, H), 0) for _ in range(ST["volutes"])]
    d, dv = ImageDraw.Draw(img), [ImageDraw.Draw(v) for v in vols]
    px = lambda p: (ox + (p[0] + ST["tilt"] * p[1]) * RES, base_y - p[1] * RES)
    bouts = []
    for k, s in enumerate(strokes):
        c = _courbe(s, r)
        n = len(c)
        if n == 1:                                          # point (i, j, ponctuation) : goutte de fumée
            x, y = px(c[0])
            _stamp(d, x, y, ST["width"] * RES * 0.62)
            continue
        tan, nor = _normales(c)
        phase = r.uniform(0, 6.28)
        for i, p in enumerate(c):
            t = i / (n - 1)
            prof = math.sin(math.pi * t) ** 0.6              # pinceau : effilé aux deux bouts
            w = ST["width"] * (ST["mince"] + (1 - ST["mince"]) * prof) * (1 + 0.10 * math.sin(6 * t + phase))
            x, y = px(p)
            _stamp(d, x, y, max(0.6, w * RES / 2))
        # volutes : fils de fumée qui ondulent autour du ruban, puis s'échappent et s'enroulent
        for j, dd in enumerate(dv):
            amp = ST["ampl"] * (1 + 0.6 * j)
            f = r.uniform(1.2, 2.4)
            ph = r.uniform(0, 6.28)
            fil = c + nor * (amp * np.sin(2 * np.pi * f * np.linspace(0, 1, n) + ph)[:, None]) * np.linspace(0.3, 1.2, n)[:, None]
            sens = 1 if (k + j) % 2 == 0 else -1
            fil = np.concatenate([fil, _queue(fil[-1], tan[-1], ST["queue"] * (1 - 0.25 * j), sens)])
            if j == 0 and ST["queue"] > 0.4:              # volute du départ aussi, plus courte
                fil = np.concatenate([_queue(fil[0], -tan[0], ST["queue"] * 0.45, -sens)[::-1], fil])
            m = len(fil)
            for i, p in enumerate(fil):
                t = i / (m - 1)
                w = ST["fil"] * (1 - 0.65 * t) * (1.0 if j == 0 else 0.7)
                x, y = px(p)
                _stamp(dd, x, y, max(0.7, w * RES / 2))
        bouts.append(px(c[-1]))
    m = ndimage.gaussian_filter(np.asarray(img, float) / 255.0, RES * 0.018)
    m = np.clip((m - 0.38) / 0.24, 0, 1)
    vm = [np.clip((ndimage.gaussian_filter(np.asarray(v, float) / 255.0, RES * 0.012) - 0.30) / 0.3, 0, 1) for v in vols]
    return m, vm, bouts


def outline(ch: str):
    g = la.glyph(ch, ST["cap"])
    adv, strokes = g
    if not strokes:
        return adv, {}
    pad = 1.4                                             # les volutes dépassent de la lettre
    top = la.ASC * la.CAP + 0.4
    W, H = int((adv + 2 * pad + 0.4) * RES), int((top - la.DESC + 2 * pad) * RES)
    base_y = (pad + top) * RES
    ox = pad * RES
    dessiner.taille = (W, H)
    m, vm, bouts = dessiner(strokes, ox, base_y, seed=ord(ch) * 17 + 3)
    inside_ = m > 0.5
    R = ST["width"] * RES / 2
    dist = ndimage.distance_transform_edt(inside_)
    soft = lambda b: ndimage.gaussian_filter(b.astype(float), max(0.6, R * 0.12))
    coeur = soft(dist > R * 0.38)
    s = max(1, int(round(R * 0.30)))
    cb = coeur > 0.5
    clair = soft(cb & ~ndimage.shift(cb, (s, s), order=0, cval=False))
    dehors = ndimage.distance_transform_edt(~inside_)
    halos = [soft(dehors < R * k) for k in (0.35, 0.80, 1.40)]
    vol = []                                              # chaque volute : voile large, nappe, fil (bords doux)
    for v in vm:
        b = v > 0.5
        for k, seuil in ((3.2, 0.10), (1.6, 0.30), (0, 0.5)):
            f = ndimage.gaussian_filter(b.astype(float), R * 0.22 * k) if k else v
            vol.append((f > seuil) & ~inside_ if k else (f > seuil) & ~inside_)
    etin = np.zeros_like(m)
    if ST["etincelles"] and (ord(ch) * 5) % ST["etincelles"] == 0 and bouts:
        rr = random.Random(ord(ch))
        im = Image.new("L", (W, H), 0)
        d = ImageDraw.Draw(im)
        bx, by = bouts[0]
        for _ in range(5):
            x, y = bx + rr.uniform(-1, 1) * R * 3.2, by - rr.uniform(0.2, 1.6) * R * 2.2
            _stamp(d, x, y, R * rr.uniform(0.07, 0.16))
        etin = ndimage.gaussian_filter(np.asarray(im, float) / 255.0, 0.8)
    tr = lambda a: gf.trace(a, ox, base_y)
    layers = {"base": tr(m), "halo": [tr(h) for h in halos], "coeur": tr(coeur), "clair": tr(clair),
              "volutes": [tr(v) for v in vol], "etincelle": tr(etin) if etin.any() else []}
    return adv, layers


# ---- couleurs : fumée blanche lumineuse, gris de cendre, braise très discrète des étincelles
PALETTE = [(1.0, 1.0, 1.0, 1.0), (0.86, 0.87, 0.90, 1.0), (0.62, 0.63, 0.67, 1.0), (0.42, 0.43, 0.47, 1.0),
           (1.0, 0.86, 0.72, 1.0)]
#          0 blanc   1 fumée claire   2 cendre   3 cendre sombre   4 étincelle
RUBAN = [(0.0, 1, 0.85), (0.35, 0, 0.80), (0.62, 1, 0.72), (0.85, 2, 0.70), (1.0, 3, 0.70)]
PAINTS = {
    "coeur": [(0.0, 0, 0.95), (0.6, 0, 0.75), (1.0, 1, 0.55)],
    "clair": [(0.0, 0, 1.0), (1.0, 0, 0.85)],
}
HALO_ALPHA = (0.10, 0.06, 0.035)


def build(family: str):
    global ST
    ST = STYLES[family]
    gf.XH = XH = ST["xh"]
    OUT = FONTS / ST["file"]
    ps = family.replace(" ", "").replace("é", "e") + "-Regular"
    chars = sorted(set(la.G) - {"ı"} | set(la.COMPOSED) | {c.upper() for c in la.G if c.isalpha() and c != "ı"}
                   | {c.upper() for c in la.COMPOSED})
    names = {c: (f"uni{ord(c):04X}" if c != " " else "space") for c in chars}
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

    def lsb(polys):
        return min((int(p[:, 0].min()) for p in polys), default=0)

    def couche(nom, polys, width, paint):
        order.append(nom)
        glyphs[nom] = make(polys)
        metrics[nom] = (width, lsb(polys))
        return {"Format": ot.PaintFormat.PaintGlyph, "Glyph": nom, "Paint": paint}

    def degrade(stops):
        top, bottom = int(1.35 * XH), int(-0.35 * XH)
        return {"Format": ot.PaintFormat.PaintLinearGradient,
                "ColorLine": {"Extend": "pad", "ColorStop": [{"StopOffset": o, "PaletteIndex": i, "Alpha": a} for o, i, a in stops]},
                "x0": 0, "y0": top, "x1": 0, "y1": bottom, "x2": XH, "y2": top}

    solide = lambda i, a: {"Format": ot.PaintFormat.PaintSolid, "PaletteIndex": i, "Alpha": a}
    glyphs[".notdef"] = make([])
    metrics[".notdef"] = (int(0.6 * XH), 0)
    for c in chars:
        adv, L = outline(c)
        n = names[c]
        base = L.get("base", [])
        glyphs[n] = make(base)
        width = int(round((adv + ST["track"]) * XH))
        metrics[n] = (width, lsb(base))
        cmap[ord(c)] = n
        if not base:
            continue
        paints = []
        for j, ring in reversed(list(enumerate(L["halo"]))):
            if ring:
                paints.append(couche(f"{n}.halo{j}", ring, width, solide(0, HALO_ALPHA[j])))
        for j, v in enumerate(L["volutes"]):          # par volute : voile, nappe, fil
            if v:
                a = ST["alpha"][j // 3] * (0.22, 0.45, 1.0)[j % 3]
                paints.append(couche(f"{n}.volute{j}", v, width, solide(1, a)))
        paints.append({"Format": ot.PaintFormat.PaintGlyph, "Glyph": n, "Paint": degrade(RUBAN)})
        for k in ("coeur", "clair"):
            if L[k]:
                paints.append(couche(f"{n}.{k}", L[k], width, degrade(PAINTS[k])))
        if L["etincelle"]:
            paints.append(couche(f"{n}.etincelle", L["etincelle"], width, solide(4, 0.9)))
        colr[n] = {"Format": ot.PaintFormat.PaintColrLayers, "Layers": paints}
    cmap[0x00A0] = cmap[0x202F] = cmap[0x2009] = "space"
    asc, desc = int(ST["asc"] * XH), int(-ST["desc"] * XH)
    fb = FontBuilder(UPM, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=asc, descent=desc)
    fb.setupNameTable({"familyName": family, "styleName": "Regular", "uniqueFontIdentifier": "SMOKY:" + ps,
                       "fullName": family, "psName": ps, "version": "Version 1.0",
                       "copyright": "SMOKY OS, dessin génératif", "licenseDescription": "SIL Open Font License 1.1"})
    fb.setupOS2(sTypoAscender=asc, sTypoDescender=desc, sTypoLineGap=0, usWinAscent=asc, usWinDescent=-desc,
                sxHeight=XH, sCapHeight=int(XH * ST["cap"]), achVendID="SMKY", fsType=0, usWeightClass=ST["weight"])
    fb.setupPost()
    fb.setupHead(unitsPerEm=UPM)
    fb.setupCPAL([PALETTE])
    fb.setupCOLR(colr, version=1)
    fb.save(str(OUT))
    print(f"police : {OUT.relative_to(ROOT)} ({len(chars)} caractères, {OUT.stat().st_size // 1024} Kio)")


def main():
    # « Smoky Fumée » (titres) vient désormais des planches dessinées de Smoky : tools/gen-police-fumee.py.
    # Ici, par défaut, seulement la police du texte système.
    for family in (sys.argv[1:] or ["Smoky Fumée Texte"]):
        build(family)


if __name__ == "__main__":
    main()
