"""Découpe les planches de la police fumée de Smoky (tools/art/police-fumee/*.jpg) en caractères.

Chaque planche : un titre en haut, puis des rangées de caractères régulièrement espacés sur fond noir.
On sépare la fumée du fond (lumière au-dessus du fond local), on trouve les rangées et les colonnes
(k-moyennes sur les pixels lumineux, nombre de caractères connu), puis on coupe chaque caractère
avec sa fumée, sa ligne de base et sa hauteur de référence (pour mettre toutes les planches à la même échelle).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

ART = Path(__file__).resolve().parent / "art/police-fumee"

# rangées de chaque planche (dans l'ordre de lecture)
PLANCHES = {
    "majuscules": ["ABCDEFG", "HIJKLMN", "OPQRSTU", "VWXYZ"],
    "minuscules": ["abcdefg", "hijklmn", "opqrstu", "vwxyz"],
    "chiffres": ["01234", "56789"],
    "accents": ["ÉÈÊËÀÂÄÇ", "ÙÛÜÎÏÔÖŒÆ", "éèêëàâäç", "ùûüîïôöœæ"],
    "speciaux": ["!?@#$%&*", "()[]{}<>", "+−=×÷/\\|", ",.:;“’~_€£"],
}


@dataclass
class Glyphe:
    ch: str
    alpha: np.ndarray        # opacité 0..1 de la fumée (fond retiré), découpe du caractère
    base: float              # ligne de base, en pixels dans la découpe
    haut: float              # haut du corps lumineux (pixels dans la découpe)
    bas: float               # bas du corps lumineux
    gauche: float
    droite: float
    planche: str
    y0: int = 0              # haut de la rangée dans la planche


def signal(img: Image.Image) -> np.ndarray:
    """Opacité de la fumée : lumière au-dessus du fond local, ramenée à 0..1."""
    l = np.asarray(img.convert("L"), np.float32)
    petit = l[::8, ::8]
    fond = ndimage.minimum_filter(petit, 9)
    fond = ndimage.gaussian_filter(fond, 6)
    fond = np.kron(fond, np.ones((8, 8), np.float32))[: l.shape[0], : l.shape[1]]
    s = np.clip((l - fond - 6) / 215.0, 0, 1)
    return s


def kmeans_1d(x, w, k, it=60):
    c = np.quantile(x, (np.arange(k) + 0.5) / k)
    for _ in range(it):
        lab = np.argmin(np.abs(x[:, None] - c[None, :]), 1)
        for j in range(k):
            m = lab == j
            if m.any():
                c[j] = np.average(x[m], weights=w[m])
    return np.sort(c)


def colonnes(m: np.ndarray, n: int, W: int) -> list[int]:
    """Limites des n caractères d'une rangée : coupe au milieu des n-1 plus larges bandes vides
    (les caractères sont inégalement espacés : les k-moyennes coupaient « ! ? » ensemble et « @ » en deux)."""
    lab, k = ndimage.label(m)
    if k:
        tailles = ndimage.sum(m, lab, range(1, k + 1))
        m = np.isin(lab, [j + 1 for j, t in enumerate(tailles) if t >= 80])   # sans les étincelles
    masse = ndimage.uniform_filter1d(m.sum(0).astype(float), 5)
    p = masse > 0
    blocs = []                                         # [début, fin, masse] des zones lumineuses
    debut = None
    for x in range(len(p) + 1):
        if x < len(p) and p[x] and debut is None:
            debut = x
        elif (x == len(p) or not p[x]) and debut is not None:
            blocs.append([debut, x - 1, masse[debut:x].sum()])
            debut = None
    # trop de blocs : on réunit la paire voisine la plus « légère », écart × racine de la plus petite masse
    # (une étincelle, les deux virgules de « “ » : proches ou légers ; « , » et « . » : loin, restent séparés)
    while len(blocs) > n:
        med = float(np.median([b_[2] for b_ in blocs]))
        def cout(i):
            ecart = blocs[i + 1][0] - blocs[i][1]
            return ecart * np.sqrt(min(blocs[i][2], blocs[i + 1][2]) / med)
        i = min(range(len(blocs) - 1), key=cout)
        blocs[i] = [blocs[i][0], blocs[i + 1][1], blocs[i][2] + blocs[i + 1][2]]
        del blocs[i + 1]
    if len(blocs) < n:
        raise RuntimeError(f"rangée : {len(blocs)} caractères trouvés au lieu de {n}")
    x0, x1 = blocs[0][0], blocs[-1][1]
    coupes = [(blocs[i][1] + blocs[i + 1][0]) // 2 for i in range(n - 1)]
    marge = 60
    return [max(0, x0 - marge)] + coupes + [min(W, x1 + marge)]


def decouper(nom: str) -> list[Glyphe]:
    img = Image.open(ART / f"{nom}.jpg")
    s = signal(img)
    H, W = s.shape
    fort = s > 0.45                                   # cœur lumineux des caractères
    fort[: int(H * 0.17)] = False                     # pas le titre
    rangs = PLANCHES[nom]
    ys, xs = np.nonzero(fort)
    cy = kmeans_1d(ys.astype(float), np.ones(len(ys)), len(rangs))
    lim_y = [int(H * 0.17)] + [int((cy[i] + cy[i + 1]) / 2) for i in range(len(cy) - 1)] + [H]
    out = []
    for r, chars in enumerate(rangs):
        y0, y1 = lim_y[r], lim_y[r + 1]
        m = fort[y0:y1]
        yy, xx = np.nonzero(m)
        lim_x = colonnes(m, len(chars), W)
        for i, ch in enumerate(chars):
            x0, x1 = lim_x[i], lim_x[i + 1]
            a = s[y0:y1, x0:x1].copy()
            f = fort[y0:y1, x0:x1]
            # garder le corps (plus grande composante forte et voisines proches) : enlève les étincelles isolées
            lab, n = ndimage.label(ndimage.binary_dilation(f, iterations=6))
            if n:
                tailles = ndimage.sum(f, lab, range(1, n + 1))
                garder = [j + 1 for j, t in enumerate(tailles) if t >= max(40, 0.04 * tailles.max())]
                corps = np.isin(lab, garder) & f
            else:
                corps = f
            # la fumée autour du corps : tout ce qui est à moins de ~0,35 hauteur du corps
            if corps.any():
                # étendue du caractère : seulement ses gros morceaux (une étincelle ne l'élargit pas)
                if n:
                    gros = [j + 1 for j, t in enumerate(tailles) if t >= 0.15 * tailles.max()]
                    etendue = np.isin(lab, gros) & f
                else:
                    etendue = corps
                yb, xb = np.nonzero(etendue)
                h = yb.max() - yb.min() + 1
                zone = ndimage.distance_transform_edt(~corps) < max(12, 0.35 * h)
                a *= ndimage.gaussian_filter(zone.astype(np.float32), 4)
                out.append(Glyphe(ch, a, base=float(yb.max()), haut=float(yb.min()), bas=float(yb.max()),
                                  gauche=float(xb.min()), droite=float(xb.max()), planche=nom, y0=y0))
    return out


def toutes() -> dict[str, Glyphe]:
    g = {}
    for nom in PLANCHES:
        for x in decouper(nom):
            g[x.ch] = x
    return g


if __name__ == "__main__":
    import sys
    gs = toutes()
    print(len(gs), "caractères")
    # planche de contrôle
    cases = []
    for ch, g in gs.items():
        im = Image.fromarray((g.alpha * 255).astype(np.uint8))
        im.thumbnail((120, 120))
        c = Image.new("L", (130, 150), 30)
        c.paste(im, ((130 - im.width) // 2, 5))
        cases.append((ch, c))
    cols = 16
    rows = (len(cases) + cols - 1) // cols
    from PIL import ImageDraw, ImageFont
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 18)
    o = Image.new("L", (cols * 130, rows * 150), 0)
    d = ImageDraw.Draw(o)
    for k, (ch, c) in enumerate(cases):
        x, y = (k % cols) * 130, (k // cols) * 150
        o.paste(c, (x, y))
        d.text((x + 4, y + 128), ch, fill=255, font=f)
    o.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/decoupe.png")
