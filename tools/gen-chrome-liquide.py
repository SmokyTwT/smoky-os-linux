#!/usr/bin/env python3
"""SMOKY OS — fond « chrome liquide sombre », rendu procédural (aucune image source, aucune IA).

Des rubans de métal liquide (un champ de hauteur fait de quelques bandes courbes, déformées par un
bruit lent) sortent du noir #070709 depuis le bas à droite. Chaque point est éclairé comme un miroir :
la normale du ruban reflète un « studio » (bandes de lumière nettes sur fond noir), d'où le rendu chrome.
Zones calmes gardées : colonne des widgets à gauche, bande du dock en bas, haut de l'écran sous la barre.

    python3 tools/gen-chrome-liquide.py              → images dans system/usr/share/wallpapers/SmokyLiquide*
    python3 tools/gen-chrome-liquide.py --apercu D   → 1920×1200 des deux variantes dans le dossier D
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

NOIR = np.array([7, 7, 9], np.float32) / 255          # #070709


def bruit(W, H, echelle, graine):
    """Bruit lisse (somme de sinusoïdes de phases aléatoires) : déterministe, sans dépendance."""
    r = np.random.default_rng(graine)
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    x, y = x / W, y / W
    v = np.zeros((H, W), np.float32)
    for _ in range(6):
        a, f = r.uniform(0, 2 * np.pi), r.uniform(0.6, 1.4) * echelle
        p = r.uniform(0, 2 * np.pi)
        v += np.sin((x * np.cos(a) + y * np.sin(a)) * f * 2 * np.pi + p)
    return v / 6


def hauteur(W, H, beast):
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    u, v = x / W, y / H                                  # 0..1
    # déformation lente du domaine : des rubans qui ondulent sans se répéter
    du = bruit(W, H, 1.3, 3) * 0.05
    dv = bruit(W, H, 1.1, 7) * 0.05
    u2, v2 = u + du, v + dv
    h = np.zeros((H, W), np.float32)
    # rubans : (pente, décalage, courbure, largeur, amplitude) ; ils traversent du bas-gauche au haut-droit
    rubans = [(-0.55, 1.02, 0.16, 0.050, 1.00), (-0.62, 1.16, 0.12, 0.070, 0.85),
              (-0.48, 0.90, 0.20, 0.032, 0.70), (-0.70, 1.30, 0.10, 0.090, 0.60),
              (-0.40, 0.80, 0.24, 0.022, 0.45)]
    if beast:                                            # plus de rubans, plus serrés : plus dynamique
        rubans += [(-0.58, 1.08, 0.18, 0.018, 0.55), (-0.66, 1.22, 0.14, 0.026, 0.50)]
    for pente, dec, courb, larg, amp in rubans:
        centre = dec + pente * u2 + courb * np.sin(u2 * np.pi * 1.6 + dec * 3)
        d = (v2 - centre) / larg
        h += amp * np.exp(-d * d)                        # profil en cloche : un tube de métal
    return h


def lisse(a, b, x):
    """smoothstep : passage doux de 0 à 1 entre a et b (pas d'arête visible dans le métal)."""
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def calme(W, H):
    """Où le métal a le droit de briller : il naît du bas à droite ; colonne des widgets, dock et barre calmes."""
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    u, v = x / W, y / H
    presence = lisse(0.55, 1.15, u * 0.9 + v * 0.75)
    widgets = 1 - 0.85 * (1 - lisse(0.22, 0.34, u)) * (1 - lisse(0.70, 0.86, v))
    dock = 1 - 0.5 * lisse(0.84, 0.97, v) * (1 - lisse(0.18, 0.34, np.abs(u - 0.5)))
    barre = lisse(0.03, 0.10, v)
    return presence * widgets * dock * barre


def rendu(W, H, beast=False):
    h = hauteur(W, H, beast) * (W / 1920)
    gy, gx = np.gradient(h * (90 if beast else 70))
    n = np.stack([-gx, -gy, np.ones_like(h)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    # reflet d'un studio : vue de face (0,0,1) → r = 2 n·v n − v ; on lit l'environnement selon r
    r = 2 * n[..., 2:3] * n - np.array([0, 0, 1], np.float32)
    t = r[..., 1] * 0.8 + r[..., 0] * 0.35              # « hauteur » du reflet, légèrement diagonale
    nett = 36 if beast else 26                           # bandes plus nettes en BEAST
    env = (0.85 * np.exp(-((t - 0.32) * nett / 4) ** 2)              # grande bande de lumière
           + 0.55 * np.exp(-((t + 0.18) * nett / 3) ** 2)            # contre-jour
           + 0.30 * np.exp(-((t - 0.70) * nett / 6) ** 2)            # ciel doux
           + 0.06)
    lum = np.array([0.35, -0.55, 0.76], np.float32)
    lum /= np.linalg.norm(lum)
    spec = np.clip((n * lum).sum(-1), 0, 1) ** (140 if beast else 90)  # éclats blancs
    masque = lisse(0.02, 0.45, h / (W / 1920)) * calme(W, H)   # le métal sort du noir
    gain = 1.0 if beast else 0.72
    val = (env * (1.2 if beast else 0.9) + spec * (1.6 if beast else 0.7)) * masque * gain
    # teinte : argent froid ; BEAST : un liseré braise très discret venu du bas (signature du mode)
    froid = np.array([0.93, 0.95, 1.0], np.float32)
    img = NOIR + val[..., None] * froid
    if beast:
        braise = np.array([1.0, 0.42, 0.27], np.float32)
        yy = np.linspace(0, 1, H, dtype=np.float32)[:, None]
        rim = np.clip(-n[..., 1], 0, 1) ** 3 * masque * np.clip((yy - 0.35) / 0.65, 0, 1)
        img += (rim * 0.30)[..., None] * braise
    else:
        img *= 1 - 0.10 * np.clip(-n[..., 1], 0, 1)[..., None]   # SILENT : plus calme
    # vignette légère et grain fin (évite les paliers dans les dégradés sombres)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    vig = 1 - 0.35 * np.clip(np.hypot((xx / W - 0.55) / 0.75, (yy / H - 0.5) / 0.7) - 0.5, 0, 1)
    img = img * vig[..., None]
    img += np.random.default_rng(1).normal(0, 0.6 / 255, img.shape).astype(np.float32)
    return Image.fromarray((np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8), "RGB")


def apercu(source, cible):
    """Vignette 400×250 pour le sélecteur de fonds de Plasma."""
    Image.open(source).convert("RGB").resize((400, 250), Image.LANCZOS).save(cible, quality=88)


def main(argv):
    if "--apercu" in argv:
        d = Path(argv[argv.index("--apercu") + 1])
        d.mkdir(parents=True, exist_ok=True)
        for nom, b in (("silent", False), ("beast", True)):
            rendu(1920, 1200, b).save(d / f"chrome-{nom}.jpg", quality=92)
        return 0
    base = Path(__file__).resolve().parents[1] / "system/usr/share/wallpapers"
    for dossier, titre, b in (("SmokyLiquide", "Smoky Chrome liquide", False), ("SmokyLiquideBeast", "Smoky Chrome liquide BEAST", True)):
        imgs = base / dossier / "contents/images"
        imgs.mkdir(parents=True, exist_ok=True)
        for W, H in ((1920, 1200), (2560, 1600)):
            rendu(W, H, b).save(imgs / f"{W}x{H}.jpg", quality=92)
        apercu(imgs / "1920x1200.jpg", base / dossier / "contents/screenshot.jpg")
        (base / dossier / "metadata.json").write_text(
            '{\n "KPlugin": {\n  "Authors": [{"Name": "SMOKY OS"}],\n  "Id": "%s",\n  "License": "CC-BY-SA-4.0",\n'
            '  "Name": "%s"\n }\n}\n' % (dossier, titre))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
