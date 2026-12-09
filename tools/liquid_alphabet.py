"""Alphabet « Smoky Liquide » : lettres dessinées comme des traits de métal fondu.

Une seule source pour tout ce qui porte l'écriture liquide de SMOKY :
  - tools/gen-font.py      → la police vectorielle SmokyLiquide-Regular.ttf (titres de l'interface)
  - tools/gen-wordmark.py  → le logo et les fonds d'écran en chrome (rendu éclairé)

Unités : hauteur d'x = 1, ligne de base = 0, y vers le haut.
Chaque glyphe = liste de traits ; un trait = liste de points (x, y) lissés en courbe.
Un trait d'un seul point est une goutte (point du i, ponctuation).
Style (d'après la référence fournie) : traits très épais, extrémités en gouttes,
lignes qui tremblent légèrement, lettres « unicase » (les majuscules sont des minuscules
plus grandes, comme sur l'affiche).
"""
from __future__ import annotations

import math
import random

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

STROKE = 0.25          # épaisseur du trait (× hauteur d'x)
DROP = 1.7             # grossissement des extrémités en goutte
CAP = 1.26             # taille des majuscules par rapport aux minuscules
ASC, DESC = 1.70, -0.80

G: dict[str, tuple[float, list]] = {   # caractère → (chasse, traits)
    "a": (1.02, [[(0.80, 0.78), (0.50, 0.98), (0.18, 0.82), (0.08, 0.40), (0.30, 0.03), (0.62, 0.12), (0.80, 0.50)],
                 [(0.82, 0.98), (0.80, 0.40), (0.90, 0.00)]]),
    "b": (0.98, [[(0.16, 1.66), (0.12, 0.90), (0.12, 0.02)],
                 [(0.14, 0.60), (0.42, 0.97), (0.76, 0.80), (0.82, 0.36), (0.56, 0.02), (0.18, 0.10)]]),
    "c": (0.90, [[(0.78, 0.84), (0.48, 1.00), (0.16, 0.80), (0.10, 0.36), (0.36, 0.02), (0.76, 0.14)]]),
    "d": (1.00, [[(0.74, 0.80), (0.46, 0.98), (0.16, 0.78), (0.10, 0.36), (0.36, 0.02), (0.72, 0.16)],
                 [(0.76, 1.66), (0.76, 0.80), (0.84, 0.00)]]),
    "e": (0.96, [[(0.14, 0.50), (0.80, 0.58), (0.66, 0.94), (0.34, 0.99), (0.10, 0.66), (0.14, 0.20), (0.46, 0.00), (0.82, 0.14)]]),
    "f": (0.84, [[(0.86, 1.52), (0.60, 1.68), (0.38, 1.48), (0.34, 0.80), (0.34, 0.00)],
                 [(0.04, 0.94), (0.70, 0.98)]]),
    "g": (0.98, [[(0.76, 0.82), (0.46, 0.98), (0.14, 0.76), (0.14, 0.34), (0.44, 0.16), (0.76, 0.40)],
                 [(0.78, 0.98), (0.76, 0.10), (0.62, -0.52), (0.30, -0.70), (0.04, -0.46)]]),
    "h": (1.00, [[(0.16, 1.66), (0.12, 0.80), (0.12, 0.00)],
                 [(0.13, 0.60), (0.40, 0.97), (0.72, 0.84), (0.76, 0.36), (0.84, 0.00)]]),
    "i": (0.56, [[(0.28, 0.92), (0.26, 0.40), (0.32, 0.00)], [(0.30, 1.42)]]),
    "j": (0.66, [[(0.48, 0.92), (0.48, 0.00), (0.40, -0.52), (0.14, -0.66), (-0.02, -0.42)], [(0.50, 1.42)]]),
    "k": (0.96, [[(0.16, 1.70), (0.10, 1.20), (0.12, 0.60), (0.12, 0.00)],
                 [(0.74, 0.98), (0.42, 0.72), (0.14, 0.46)],
                 [(0.32, 0.58), (0.54, 0.30), (0.82, 0.00)]]),
    "l": (0.58, [[(0.24, 1.68), (0.20, 0.60), (0.28, 0.08), (0.50, 0.00)]]),
    "m": (1.50, [[(0.16, 0.98), (0.16, 0.50), (0.16, 0.00)],
                 [(0.17, 0.70), (0.40, 1.02), (0.64, 0.82), (0.64, 0.00)],
                 [(0.65, 0.70), (0.90, 1.02), (1.14, 0.82), (1.16, 0.20), (1.28, 0.00)]]),
    "n": (0.98, [[(0.10, 0.98), (0.10, 0.00)],
                 [(0.11, 0.62), (0.38, 0.97), (0.70, 0.84), (0.74, 0.36), (0.82, 0.00)]]),
    "o": (1.02, [[(0.50, 1.00), (0.16, 0.86), (0.06, 0.42), (0.30, 0.02), (0.68, 0.06), (0.88, 0.48), (0.78, 0.88), (0.50, 1.00), (0.24, 0.92)]]),
    "p": (0.98, [[(0.14, 0.98), (0.12, 0.20), (0.12, -0.72)],
                 [(0.14, 0.62), (0.42, 0.98), (0.76, 0.78), (0.80, 0.34), (0.52, 0.02), (0.16, 0.12)]]),
    "q": (1.02, [[(0.74, 0.80), (0.46, 0.98), (0.14, 0.76), (0.12, 0.34), (0.40, 0.02), (0.74, 0.16)],
                 [(0.76, 0.98), (0.76, 0.10), (0.80, -0.62), (1.00, -0.70)]]),
    "r": (0.84, [[(0.12, 0.98), (0.12, 0.00)],
                 [(0.13, 0.56), (0.34, 0.92), (0.62, 0.99), (0.78, 0.86)]]),
    "s": (0.92, [[(0.78, 0.86), (0.50, 1.02), (0.18, 0.86), (0.22, 0.58), (0.58, 0.46), (0.80, 0.24), (0.56, 0.02), (0.14, 0.10)]]),
    "t": (0.80, [[(0.36, 1.42), (0.32, 0.50), (0.40, 0.06), (0.72, 0.04)],
                 [(0.04, 0.92), (0.70, 0.96)]]),
    "u": (0.98, [[(0.10, 0.98), (0.10, 0.36), (0.30, 0.02), (0.62, 0.08), (0.76, 0.50)],
                 [(0.76, 0.98), (0.76, 0.30), (0.84, 0.00)]]),
    "v": (0.92, [[(0.04, 0.98), (0.24, 0.40), (0.44, 0.00), (0.62, 0.44), (0.86, 0.98)]]),
    "w": (1.20, [[(0.02, 0.98), (0.14, 0.30), (0.30, 0.00), (0.50, 0.62), (0.68, 0.00), (0.86, 0.30), (1.02, 0.98)]]),
    "x": (0.92, [[(0.06, 0.98), (0.42, 0.50), (0.82, 0.00)], [(0.80, 0.98), (0.42, 0.50), (0.04, 0.00)]]),
    "y": (0.94, [[(0.06, 0.98), (0.10, 0.50), (0.34, 0.24), (0.62, 0.40), (0.72, 0.98)],
                 [(0.70, 0.70), (0.66, 0.00), (0.52, -0.58), (0.22, -0.74), (0.04, -0.52)]]),
    "z": (0.90, [[(0.08, 0.94), (0.74, 0.98), (0.40, 0.46), (0.06, 0.04), (0.82, 0.02)]]),
    # chiffres (hauteur 1,34 : entre minuscule et majuscule, comme une plaque d'immatriculation fondue)
    "0": (0.94, [[(0.46, 1.34), (0.14, 1.10), (0.08, 0.50), (0.30, 0.02), (0.62, 0.04), (0.82, 0.60), (0.72, 1.16), (0.46, 1.34), (0.22, 1.22)]]),
    "1": (0.66, [[(0.10, 1.06), (0.40, 1.34), (0.38, 0.60), (0.42, 0.00)]]),
    "2": (0.90, [[(0.12, 1.08), (0.40, 1.34), (0.72, 1.18), (0.70, 0.80), (0.34, 0.38), (0.08, 0.02), (0.82, 0.04)]]),
    "3": (0.90, [[(0.12, 1.16), (0.44, 1.34), (0.72, 1.14), (0.56, 0.76), (0.30, 0.70)],
                 [(0.50, 0.74), (0.78, 0.44), (0.62, 0.06), (0.30, 0.00), (0.08, 0.16)]]),
    "4": (0.94, [[(0.62, 0.00), (0.60, 0.70), (0.62, 1.34), (0.30, 0.80), (0.06, 0.40), (0.86, 0.40)]]),
    "5": (0.90, [[(0.76, 1.32), (0.20, 1.30), (0.14, 0.78), (0.44, 0.84), (0.76, 0.56), (0.66, 0.10), (0.34, 0.00), (0.08, 0.14)]]),
    "6": (0.92, [[(0.70, 1.28), (0.40, 1.32), (0.14, 0.90), (0.10, 0.34), (0.36, 0.00), (0.70, 0.12), (0.76, 0.52), (0.46, 0.76), (0.14, 0.52)]]),
    "7": (0.86, [[(0.06, 1.30), (0.80, 1.32), (0.50, 0.70), (0.36, 0.00)]]),
    "8": (0.92, [[(0.46, 0.72), (0.18, 1.00), (0.40, 1.34), (0.70, 1.06), (0.46, 0.72), (0.12, 0.40), (0.30, 0.02), (0.66, 0.04), (0.78, 0.40), (0.46, 0.72)]]),
    "9": (0.92, [[(0.74, 0.86), (0.46, 1.32), (0.12, 1.08), (0.20, 0.68), (0.52, 0.62), (0.74, 0.86), (0.74, 0.40), (0.50, 0.00), (0.16, 0.06)]]),
    # ponctuation
    " ": (0.46, []),
    ".": (0.44, [[(0.22, 0.10)]]),
    ",": (0.44, [[(0.24, 0.14), (0.20, -0.06), (0.10, -0.24)]]),
    ":": (0.44, [[(0.22, 0.10)], [(0.22, 0.80)]]),
    ";": (0.44, [[(0.24, 0.14), (0.20, -0.06), (0.10, -0.24)], [(0.22, 0.80)]]),
    "·": (0.44, [[(0.22, 0.50)]]),
    "'": (0.40, [[(0.22, 1.62), (0.18, 1.26)]]),
    "’": (0.40, [[(0.24, 1.62), (0.22, 1.42), (0.12, 1.24)]]),
    "-": (0.70, [[(0.08, 0.50), (0.36, 0.54), (0.60, 0.50)]]),
    "–": (0.90, [[(0.08, 0.50), (0.46, 0.54), (0.80, 0.50)]]),
    "/": (0.70, [[(0.04, -0.10), (0.34, 0.70), (0.64, 1.50)]]),
    "!": (0.46, [[(0.24, 1.60), (0.22, 0.90), (0.22, 0.46)], [(0.22, 0.10)]]),
    "?": (0.80, [[(0.10, 1.30), (0.38, 1.60), (0.68, 1.40), (0.62, 1.00), (0.38, 0.80), (0.38, 0.46)], [(0.38, 0.10)]]),
    "%": (1.24, [[(0.30, 1.36), (0.04, 1.06), (0.30, 0.74), (0.56, 1.06), (0.30, 1.36), (0.10, 1.26)],
                 [(0.20, -0.04), (0.62, 0.66), (1.04, 1.36)],
                 [(0.94, 0.62), (0.68, 0.30), (0.94, -0.02), (1.20, 0.30), (0.94, 0.62), (0.74, 0.52)]]),
    "°": (0.56, [[(0.28, 1.56), (0.10, 1.38), (0.28, 1.18), (0.46, 1.38), (0.28, 1.56), (0.14, 1.50)]]),
    "+": (0.86, [[(0.08, 0.50), (0.78, 0.52)], [(0.42, 0.14), (0.44, 0.88)]]),
    "&": (1.04, [[(0.92, 0.02), (0.40, 0.66), (0.30, 1.04), (0.50, 1.32), (0.70, 1.08), (0.50, 0.80), (0.14, 0.50), (0.14, 0.12), (0.46, 0.00), (0.86, 0.44)]]),
    "€": (1.00, [[(0.88, 1.20), (0.58, 1.36), (0.24, 1.12), (0.14, 0.64), (0.30, 0.12), (0.62, 0.00), (0.90, 0.16)],
                 [(0.00, 0.82), (0.58, 0.84)], [(0.00, 0.52), (0.54, 0.54)]]),
    "−": (0.86, [[(0.08, 0.52), (0.42, 0.55), (0.76, 0.52)]]),
    "(": (0.54, [[(0.46, 1.56), (0.16, 1.00), (0.12, 0.30), (0.44, -0.30)]]),
    ")": (0.54, [[(0.08, 1.56), (0.38, 1.00), (0.42, 0.30), (0.10, -0.30)]]),
}

# accents posés au-dessus du centre de la lettre (décalage relatif au centre)
ACCENTS = {
    "acute": [[(-0.08, 1.22), (0.12, 1.46)]],
    "grave": [[(-0.12, 1.46), (0.08, 1.22)]],
    "circ": [[(-0.20, 1.22), (0.00, 1.44), (0.20, 1.22)]],
    "trema": [[(-0.17, 1.32)], [(0.17, 1.32)]],
    "cedil": [[(0.02, 0.02), (0.06, -0.20), (-0.14, -0.36)]],
}
COMPOSED = {
    "é": ("e", "acute"), "è": ("e", "grave"), "ê": ("e", "circ"), "ë": ("e", "trema"),
    "à": ("a", "grave"), "â": ("a", "circ"), "ä": ("a", "trema"),
    "ù": ("u", "grave"), "û": ("u", "circ"), "ü": ("u", "trema"),
    "ô": ("o", "circ"), "ö": ("o", "trema"),
    "î": ("ı", "circ"), "ï": ("ı", "trema"),
    "ç": ("c", "cedil"),
}
G["ı"] = (0.56, [G["i"][1][0]])           # i sans point (pour î, ï)


def glyph(ch: str):
    """(chasse, traits) pour un caractère ; majuscules = minuscules agrandies (unicase)."""
    upper = ch != ch.lower() and ch.lower() in G or ch.lower() in COMPOSED and ch != ch.lower()
    c = ch.lower() if upper else ch
    if c in COMPOSED:
        base, acc = COMPOSED[c]
        adv, strokes = G[base]
        cx = adv / 2
        extra = [[(cx + x, y) for x, y in s] for s in ACCENTS[acc]]
        strokes = strokes + extra
    elif c in G:
        adv, strokes = G[c]
    else:
        return None
    if upper:
        # majuscule : plus grande ; un accent reste au-dessus de la lettre agrandie
        strokes = [[(x * CAP, y * CAP if y < 1.15 or c not in COMPOSED else y + (CAP - 1) * 1.0 + 0.04) for x, y in s] for s in strokes]
        adv *= CAP
    return adv, strokes


def catmull(points, n=20):
    """Courbe lisse passant par les points (Catmull-Rom)."""
    if len(points) == 1:
        return [np.array(points[0], float)]
    pts = [points[0]] + list(points) + [points[-1]]
    out = []
    for i in range(1, len(pts) - 2):
        p0, p1, p2, p3 = (np.array(p, float) for p in pts[i - 1:i + 3])
        seg = max(4, int(n * np.linalg.norm(p2 - p1) / 0.4))
        for t in np.linspace(0, 1, seg, endpoint=False):
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    out.append(np.array(points[-1], float))
    return out


def draw_strokes(d: ImageDraw.ImageDraw, strokes, ox: float, base_y: float, unit: float, seed: int,
                 width=STROKE, tilt=0.10, wobble=0.025):
    """Dessine les traits d'un glyphe (disques le long des courbes) sur un masque PIL « L »."""
    r = random.Random(seed)
    for k, stroke in enumerate(strokes):
        pts = [(x + r.uniform(-wobble, wobble), y + r.uniform(-wobble, wobble)) for x, y in stroke]
        curve = catmull(pts)
        n = len(curve)
        phase = r.uniform(0, 6.28)
        for i, p in enumerate(curve):
            bx = ox + (p[0] + tilt * p[1]) * unit
            by = base_y - p[1] * unit
            if n == 1:
                w = width * 1.55            # goutte isolée (point, ponctuation)
            else:
                t = i / (n - 1)
                w = width * (0.90 + 0.12 * math.sin(t * math.pi * 1.4 + phase))   # trait vivant
                end = min(t, 1 - t) * (n - 1) / max(1.0, n / 12)                 # distance aux bouts
                if end < 1.0:
                    w *= 1 + (DROP - 1) * (1 - end) ** 1.5                        # gouttes aux extrémités
            rad = w * unit / 2
            d.ellipse((bx - rad, by - rad, bx + rad, by + rad), fill=255)


def liquid(mask: np.ndarray, unit: float) -> np.ndarray:
    """Fusion liquide : flou puis seuil doux → contours ronds, les traits proches se soudent."""
    b = ndimage.gaussian_filter(mask, unit * 0.05)
    return np.clip((b - 0.40) / 0.12, 0, 1)


def text_mask(text: str, unit: float, tracking=0.04, pad=1.2, width=STROKE):
    """Masque (0..1) d'un texte en écriture liquide + position de la ligne de base."""
    items = [glyph(c) for c in text]
    items = [it for it in items if it]
    total = sum(a for a, _ in items) + tracking * max(0, len(items) - 1) + 2 * pad
    top = ASC * CAP + 0.2
    W, H = int(total * unit), int((top - DESC + 2 * pad) * unit)
    base_y = (pad + top) * unit
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    x = pad * unit
    for i, (adv, strokes) in enumerate(items):
        draw_strokes(d, strokes, x, base_y, unit, seed=i * 31 + 7, width=width)
        x += (adv + tracking) * unit
    return liquid(np.asarray(img, float) / 255.0, unit), base_y
