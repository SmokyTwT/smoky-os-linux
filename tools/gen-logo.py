#!/usr/bin/env python3
"""Logo « smoky » de SMOKY OS, comme la maquette : Unbounded Bold, dégradé argent (v0.86, remplace la fumée).

    python3 tools/gen-logo.py

Écrit :
  - system/usr/share/plymouth/themes/smoky/logo.png   écran de démarrage, et logo des applis SMOKY
  - system/usr/share/sddm/themes/smoky/logo.png       écran de connexion
  - system/usr/share/smoky/barre/smoky.png            bouton du lanceur (56 px de haut)
  - system/usr/share/smoky/grub/themes/smoky/background.png   menu de démarrage (logo en haut, menu dessous)
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
POLICE = ROOT / "system/usr/share/fonts/smoky/Unbounded-Bold.ttf"
# dégradé de la maquette (Main.dc.html, h1) : blanc → acier → clair → sombre → clair, en diagonale
ARRETS = [(0.00, (255, 255, 255)), (0.30, (154, 154, 162)), (0.52, (236, 236, 240)),
          (0.78, (94, 94, 102)), (1.00, (216, 216, 222))]


def degrade(w, h):
    """Dégradé argent à 100° (presque horizontal, légèrement incliné), en uint8."""
    x = np.linspace(0, 1, w)[None, :]
    y = np.linspace(0, 1, h)[:, None]
    t = np.clip(0.92 * x + 0.08 * y, 0, 1)
    pos = np.array([p for p, _ in ARRETS])
    out = np.zeros((h, w, 3), np.uint8)
    for c in range(3):
        out[..., c] = np.interp(t, pos, [col[c] for _, col in ARRETS]).astype(np.uint8)
    return out


def logo(hauteur_police=360, marge=24):
    """« smoky » en lettres argent sur fond transparent, rogné au plus près (marge comprise)."""
    f = ImageFont.truetype(str(POLICE), hauteur_police)
    x0, y0, x1, y1 = f.getbbox("smoky")
    w, h = x1 - x0 + 2 * marge, y1 - y0 + 2 * marge
    masque = Image.new("L", (w, h), 0)
    ImageDraw.Draw(masque).text((marge - x0, marge - y0), "smoky", font=f, fill=255)
    rgba = np.dstack([degrade(w, h), np.asarray(masque)])
    return Image.fromarray(rgba, "RGBA")


def main():
    lg = logo()
    lg.thumbnail((1000, 1000), Image.LANCZOS)
    for cible in ("system/usr/share/plymouth/themes/smoky/logo.png", "system/usr/share/sddm/themes/smoky/logo.png"):
        lg.save(ROOT / cible)
    b = logo(hauteur_police=120, marge=6)
    b = b.resize((round(b.width * 56 / b.height), 56), Image.LANCZOS)
    barre = ROOT / "system/usr/share/smoky/barre"
    barre.mkdir(parents=True, exist_ok=True)
    b.save(barre / "smoky.png")
    # GRUB : logo en haut, le menu dessous (theme.txt : top = 56 %)
    W, H = 1920, 1200
    g = Image.new("RGBA", (W, H), (7, 7, 9, 255))
    t = logo(); t.thumbnail((int(W * 0.40), int(H * 0.30)), Image.LANCZOS)
    g.alpha_composite(t, ((W - t.width) // 2, int(H * 0.29 - t.height / 2)))
    g.convert("RGB").save(ROOT / "system/usr/share/smoky/grub/themes/smoky/background.png")
    print(f"logo « smoky » (Unbounded) : {lg.size[0]}×{lg.size[1]}, barre {b.size[0]}×56, GRUB {W}×{H}")


if __name__ == "__main__":
    main()
