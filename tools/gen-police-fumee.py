#!/usr/bin/env python3
"""Police « Smoky Fumée » (titres) tirée des planches dessinées de Smoky (tools/art/police-fumee/*.jpg).

    python3 tools/gen-police-fumee.py

Chaque caractère est découpé dans les planches (tools/police_planches.py), mis à l'échelle commune
(hauteur des capitales et des minuscules mesurée sur Œ/œ, présents sur la même planche), posé sur sa
ligne de base, puis tracé en couches de fumée de plus en plus lumineuses (COLRv1 : blanc translucide
superposé, du voile le plus diffus au cœur brillant). La forme de secours sans couleur (GRUB, moteurs
sans COLR) est la couche moyenne.
Quelques signes absents des planches sont composés à partir des autres (- ' " « » … ° –).
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables import otTables as ot
from PIL import Image
from scipy import ndimage
from skimage import measure

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import police_planches as pp  # noqa: E402

ROOT = HERE.parent
SORTIE = ROOT / "system/usr/share/fonts/smoky/SmokyFumee-Regular.ttf"
UPM = 1000
CAP = 700                      # hauteur des capitales (unités)
PX = 180                       # pixels de tracé pour une hauteur de capitale
NIVEAUX = (0.05, 0.11, 0.20, 0.32, 0.46, 0.62, 0.80)   # opacités cumulées visées, du voile au cœur
BASE_NIVEAU = 3                # couche servant de forme de secours

MAJ = set("ABCDEFGHIJKLMNOPQRSTUVWXYZÉÈÊËÀÂÄÇÙÛÜÎÏÔÖŒÆ0123456789")
X_REF = set("acemnorsuvwxz")


def hauteur(g):
    return g.bas - g.haut + 1


def echelles(gs):
    """Facteur pixels→unités par planche et rangée, et hauteur d'x (unités)."""
    acc = pp.PLANCHES["accents"]
    r = hauteur(gs["œ"]) / hauteur(gs["Œ"])
    xh = CAP * r
    ech = {}
    def med(chars):
        return float(np.median([hauteur(gs[c]) for c in chars]))
    ech["majuscules"] = CAP / med("ABCDEFGHIKLMNOPRSUVWX")
    ech["minuscules"] = xh / med([c for c in X_REF])
    ech["chiffres"] = CAP / med("0123456789")
    ech["accents_maj"] = CAP / med("ŒÆ")
    ech["accents_min"] = xh / med("œæ")
    ech["speciaux"] = CAP / med("!?")
    return ech, xh


def lignes_de_base(gs):
    """Ligne de base (pixels de la planche, dans la découpe de chaque caractère : on la garde par caractère)."""
    base = {}
    for nom, rangs in pp.PLANCHES.items():
        for k, chars in enumerate(rangs):
            if nom == "speciaux" and k == 1:
                ref = "<>"
            elif nom == "speciaux" and k == 3:
                ref = ".:€£"
            elif nom == "speciaux" and k == 2:
                ref = None
            else:
                ref = chars
            for c in chars:
                base[c] = None if ref is None else float(np.median([gs[x].bas + gs[x].y0 for x in ref]))
    return base


def niveaux(alpha):
    """Masques des couches : opacité ≥ seuil, lissés."""
    a = ndimage.gaussian_filter(alpha, 0.8)
    return [(a >= t).astype(float) for t in NIVEAUX]


def contours(m, f, x_off, y_base):
    """Contours TrueType d'un masque : (colonne, rangée) pixels → unités (y vers le haut)."""
    m = np.pad(m, 2)
    polys = []
    for c in measure.find_contours(m, 0.5):
        c = measure.approximate_polygon(c, tolerance=0.9)
        if len(c) < 4:
            continue
        row, col = c[:, 0] - 2, c[:, 1] - 2
        pts = np.stack([(col - x_off) * f, (y_base - row) * f], -1)
        pts = pts[:-1] if np.allclose(pts[0], pts[-1]) else pts
        aire = 0.5 * np.sum(pts[:, 0] * np.roll(pts[:, 1], -1) - np.roll(pts[:, 0], -1) * pts[:, 1])
        if abs(aire) < 60:
            continue
        polys.append(np.round(pts).astype(int))
    out = []
    from matplotlib.path import Path as MPath
    chemins = [MPath(p) for p in polys]
    for i, p in enumerate(polys):
        prof = sum(1 for j, q in enumerate(chemins) if j != i and q.contains_point(p[0]))
        aire = 0.5 * np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1])
        horaire = prof % 2 == 0
        if (aire > 0) == horaire:
            p = p[::-1]
        out.append(p)
    return out


def preparer(gs):
    """Pour chaque caractère : image d'opacité à l'échelle commune + position (x0, base) en pixels."""
    ech, xh = echelles(gs)
    base = lignes_de_base(gs)
    prets = {}
    for c, g in gs.items():
        if g.planche == "accents":
            k = "accents_maj" if c in MAJ else "accents_min"
        else:
            k = g.planche
        u = ech[k]                                  # unités par pixel source
        s = PX / CAP * u                            # pixels de tracé par pixel source
        a = np.asarray(Image.fromarray((g.alpha * 255).astype(np.uint8)).resize(
            (max(1, round(g.alpha.shape[1] * s)), max(1, round(g.alpha.shape[0] * s))), Image.LANCZOS), float) / 255
        f = CAP / PX                                # unités par pixel de tracé
        gauche, droite = g.gauche * s, g.droite * s
        if base[c] is None:                          # signes mathématiques : centrés sur l'axe
            centre = (g.haut + g.bas) / 2 * s
            axe = (0.36 if c in "/\\|" else 0.30) * CAP / f
            y_base = centre + axe
        else:
            y_base = (base[c] - g.y0) * s
        prets[c] = dict(a=a, f=f, gauche=gauche, droite=droite, base=y_base)
    return prets, xh


def composer(prets):
    """Signes absents des planches, faits à partir des autres."""
    def copie(src, sx=1.0, sy=1.0, dy=0.0, rot=False, n=1, ecart=0.0, haut=None):
        p = prets[src]
        a = p["a"]
        if rot:
            a = a[::-1, ::-1]
        if sx != 1 or sy != 1:
            a = np.asarray(Image.fromarray((a * 255).astype(np.uint8)).resize(
                (max(1, round(a.shape[1] * sx)), max(1, round(a.shape[0] * sy))), Image.LANCZOS), float) / 255
        h, w = a.shape
        gauche, droite = p["gauche"] * sx, p["droite"] * sx
        if rot:
            gauche, droite = w - 1 - p["droite"] * sx, w - 1 - p["gauche"] * sx
        larg = droite - gauche
        pas = larg + ecart
        out = np.zeros((h, int(w + pas * (n - 1)) + 2))
        for i in range(n):
            x = int(round(i * pas))
            out[:, x:x + w] = np.maximum(out[:, x:x + w], a)
        base = (h - 1 - p["base"] * sy) if rot else p["base"] * sy
        base += dy / p["f"]                                  # dy > 0 : monte
        if haut is not None:                                 # haut du signe posé à cette hauteur (unités)
            rangs = np.nonzero((out > 0.3).any(1))[0]
            base = rangs.min() + haut / p["f"]
        return dict(a=out, f=p["f"], gauche=gauche, droite=droite + pas * (n - 1), base=base)
    plus = {
        "-": copie("−", sx=0.62),
        "–": copie("−", sx=0.85),
        "—": copie("−", sx=1.35),
        "'": copie("’"),
        "\"": copie("“"),
        "‘": copie("’", rot=True, haut=CAP),
        "”": copie("“", rot=True, haut=CAP),
        "«": copie("<", sx=0.55, sy=0.55, dy=-CAP * 0.05, n=2, ecart=-12),
        "»": copie(">", sx=0.55, sy=0.55, dy=-CAP * 0.05, n=2, ecart=-12),
        "…": copie(".", n=3, ecart=30),
        "°": copie("o", sx=0.45, sy=0.45, haut=CAP),
        "·": copie(".", dy=CAP * 0.28),
    }
    prets.update(plus)


def construire():
    gs = pp.toutes()
    prets, xh = preparer(gs)
    composer(prets)
    chars = sorted(prets)
    noms = {c: f"uni{ord(c):04X}" for c in chars}
    ordre = [".notdef", "space"] + [noms[c] for c in chars]
    glyphes, metriques, cmap, colr = {}, {}, {0x20: "space", 0xA0: "space"}, {}
    vide = TTGlyphPen(None).glyph()
    glyphes[".notdef"] = glyphes["space"] = vide
    metriques[".notdef"] = (int(CAP * 0.6), 0)
    metriques["space"] = (int(CAP * 0.32), 0)
    marge = CAP * 0.015          # écriture liée : lettres proches, comme sur les planches

    def glyphe_de(polys):
        pen = TTGlyphPen(None)
        for p in polys:
            pen.moveTo(tuple(map(int, p[0])))
            for q in p[1:]:
                pen.lineTo(tuple(map(int, q)))
            pen.closePath()
        return pen.glyph()

    # opacité de chaque couche pour que la superposition donne les opacités cumulées visées
    alphas, avant = [], 0.0
    for t in NIVEAUX:
        alphas.append(round(1 - (1 - t) / (1 - avant), 3))
        avant = t
    for c in chars:
        p = prets[c]
        f = p["f"]
        x_off = p["gauche"] - marge / f
        couches = [contours(m, f, x_off, p["base"]) for m in niveaux(p["a"])]
        n = noms[c]
        larg = int(round((p["droite"] - p["gauche"]) * f + 2 * marge))
        glyphes[n] = glyphe_de(couches[BASE_NIVEAU])
        metriques[n] = (larg, 0)
        cmap[ord(c)] = n
        peintures = []
        for k, polys in enumerate(couches):
            if not polys:
                continue
            nc = f"{n}.f{k}"
            ordre.append(nc)
            glyphes[nc] = glyphe_de(polys)
            metriques[nc] = (larg, 0)
            peintures.append({"Format": ot.PaintFormat.PaintGlyph, "Glyph": nc,
                              "Paint": {"Format": ot.PaintFormat.PaintSolid, "PaletteIndex": 0 if k < 5 else 1,
                                        "Alpha": alphas[k]}})
        if peintures:
            colr[n] = {"Format": ot.PaintFormat.PaintColrLayers, "Layers": peintures}
    asc, desc = int(CAP * 1.45), int(-CAP * 0.55)
    fb = FontBuilder(UPM, isTTF=True)
    fb.setupGlyphOrder(ordre)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphes)
    # lsb réel de chaque glyphe
    glyf = fb.font["glyf"]
    metriques = {k: (v[0], getattr(glyf[k], "xMin", 0) or 0) for k, v in metriques.items()}
    fb.setupHorizontalMetrics(metriques)
    fb.setupHorizontalHeader(ascent=asc, descent=desc)
    fb.setupNameTable({"familyName": "Smoky Fumée", "styleName": "Regular", "uniqueFontIdentifier": "SMOKY:SmokyFumee-Regular",
                       "fullName": "Smoky Fumée", "psName": "SmokyFumee-Regular", "version": "Version 2.0",
                       "copyright": "SMOKY OS, d'après les planches dessinées de Smoky", "licenseDescription": "SIL Open Font License 1.1"})
    fb.setupOS2(sTypoAscender=asc, sTypoDescender=desc, sTypoLineGap=0, usWinAscent=asc, usWinDescent=-desc,
                sxHeight=int(xh), sCapHeight=CAP, achVendID="SMKY", fsType=0, usWeightClass=500)
    fb.setupPost()
    fb.setupHead(unitsPerEm=UPM)
    fb.setupCPAL([[(0.97, 0.97, 0.99, 1.0), (1.0, 1.0, 1.0, 1.0)]])
    fb.setupCOLR(colr, version=1)
    fb.save(str(SORTIE))
    print(f"police : {SORTIE.relative_to(ROOT)} ({len(chars) + 1} caractères, {SORTIE.stat().st_size // 1024} Kio, x/cap = {xh / CAP:.2f})")


if __name__ == "__main__":
    construire()
