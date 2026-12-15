#!/usr/bin/env python3
"""Thème de curseurs « Smoky-cursors » (format Xcursor) : pointeur chromé de SMOKY OS.

- flèche : verre chromé (dégradé argent comme le logo), liseré noir fin et ombre douce, lisible sur
  une page blanche comme sur le fond fumée ;
- main (liens), barre de texte, attente (anneau chromé avec un éclat braise qui tourne), flèche + attente ;
- tout le reste (redimensionnement, glisser…) vient de Breeze (Inherits=breeze_cursors).
Tailles 24 à 72 px : l'écran du Z13 est à 125 %, Plasma demande alors 30 px.
Usage : tools/gen-curseurs.py [dossier du thème] [aperçu.png]
"""
import math
import os
import struct
import sys
from pathlib import Path

import cairocffi as cairo

RACINE = Path(__file__).resolve().parents[1]
SORTIE = Path(sys.argv[1]) if len(sys.argv) > 1 else RACINE / "system/usr/share/icons/Smoky-cursors"
TAILLES = (24, 30, 36, 48, 60, 72)
IMAGES_ATTENTE = 18          # images de l'animation d'attente
DELAI = 45                   # ms par image (~0,8 s par tour)

ARGENT = ((0.0, (0.98, 0.99, 1.00)), (0.45, (0.80, 0.84, 0.91)), (0.55, (0.60, 0.65, 0.74)),
          (1.0, (0.93, 0.95, 0.99)))
BRAISE = (1.0, 0.42, 0.27)
LISERE = (0.04, 0.04, 0.05)


# ---------------------------------------------------------------- encodeur Xcursor
def xcursor(images):
    """images : [(taille nominale, surface ARGB32, x du point actif, y, délai ms)]."""
    entete, toc = 16, 12 * len(images)
    pos = entete + toc
    blocs, entrees = [], []
    for nominal, surf, xh, yh, delai in images:
        surf.flush()
        w, h, pas = surf.get_width(), surf.get_height(), surf.get_stride()
        brut = bytes(surf.get_data())
        # cairo ARGB32 = ARGB prémultiplié en mots de 32 bits de l'ordre de la machine (petit-boutiste) :
        # exactement ce qu'attend Xcursor ; on retire seulement le bourrage de fin de ligne.
        px = b"".join(brut[y * pas:y * pas + 4 * w] for y in range(h))
        bloc = struct.pack("<9I", 36, 0xFFFD0002, nominal, 1, w, h, xh, yh, delai) + px
        entrees.append(struct.pack("<3I", 0xFFFD0002, nominal, pos))
        blocs.append(bloc)
        pos += len(bloc)
    return struct.pack("<4sIII", b"Xcur", entete, 0x10000, len(images)) + b"".join(entrees) + b"".join(blocs)


# ---------------------------------------------------------------- dessin (repère 32 × 32)
def toile(taille):
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, taille, taille)
    c = cairo.Context(s)
    c.scale(taille / 32, taille / 32)
    return s, c


def argent(c, x0, y0, x1, y1):
    g = cairo.LinearGradient(x0, y0, x1, y1)
    for t, rgb in ARGENT:
        g.add_color_stop_rgb(t, *rgb)
    return g


def ombre_et_corps(c, chemin, gradient, trait=1.3):
    """Ombre douce décalée, corps chromé, liseré noir, reflet blanc."""
    for d, a in ((1.6, 0.10), (1.1, 0.14), (0.6, 0.18)):
        c.save(); c.translate(0.5, 1.0); chemin(c)
        c.set_source_rgba(0, 0, 0, a); c.set_line_width(trait + 2 * d); c.set_line_join(cairo.LINE_JOIN_ROUND)
        c.stroke_preserve(); c.fill(); c.restore()
    chemin(c)
    c.set_source(gradient); c.fill_preserve()
    c.set_source_rgb(*LISERE); c.set_line_width(trait); c.set_line_join(cairo.LINE_JOIN_ROUND); c.stroke()


def fleche(c):
    c.move_to(4, 3)
    c.line_to(4, 24.5)
    c.line_to(9.2, 19.6)
    c.line_to(12.9, 27.6)
    c.line_to(16.6, 25.9)
    c.line_to(12.9, 18.2)
    c.line_to(20.2, 18.2)
    c.close_path()


def dessiner_fleche(c):
    ombre_et_corps(c, fleche, argent(c, 4, 3, 18, 27))
    # reflet : fin filet blanc le long du bord gauche
    c.move_to(5.4, 6.2); c.line_to(5.4, 20.8)
    c.set_source_rgba(1, 1, 1, 0.85); c.set_line_width(0.9); c.stroke()


def main_lien(c):
    # main stylisée : index tendu, paume arrondie
    c.new_path()
    c.move_to(11, 14.5)
    c.line_to(11, 5.2)
    c.curve_to(11, 3.2, 14.2, 3.2, 14.2, 5.2)
    c.line_to(14.2, 12.6)
    c.curve_to(14.2, 11.0, 17.2, 11.0, 17.2, 12.8)
    c.curve_to(17.2, 11.4, 20.2, 11.4, 20.2, 13.4)
    c.curve_to(20.2, 12.2, 23.2, 12.4, 23.2, 14.4)
    c.line_to(23.2, 20.5)
    c.curve_to(23.2, 25.5, 20.6, 28.5, 16.6, 28.5)
    c.line_to(15.4, 28.5)
    c.curve_to(12.6, 28.5, 11.4, 27.2, 10.0, 25.0)
    c.line_to(6.6, 19.6)
    c.curve_to(5.6, 18.0, 7.6, 16.2, 9.2, 17.6)
    c.close_path()


def dessiner_main(c):
    ombre_et_corps(c, main_lien, argent(c, 6, 3, 23, 29), 1.2)
    c.set_source_rgba(0, 0, 0, 0.55); c.set_line_width(0.8)
    for x in (17.2, 20.2):
        c.move_to(x, 13.2); c.line_to(x, 17.0); c.stroke()
    c.move_to(12.2, 5.6); c.line_to(12.2, 12.5)
    c.set_source_rgba(1, 1, 1, 0.8); c.set_line_width(0.8); c.stroke()


def barre_texte(c):
    c.new_path()
    for y in (4, 26):        # empattements haut et bas
        c.move_to(11, y); c.line_to(21, y)
    c.move_to(16, 4); c.line_to(16, 28 - 2)


def dessiner_texte(c):
    for largeur, couleur in ((5.2, (0, 0, 0, 0.28)), (3.4, LISERE + (1,))):
        barre_texte(c); c.set_source_rgba(*couleur); c.set_line_width(largeur)
        c.set_line_cap(cairo.LINE_CAP_ROUND); c.stroke()
    barre_texte(c); c.set_source(argent(c, 0, 4, 0, 26)); c.set_line_width(1.6)
    c.set_line_cap(cairo.LINE_CAP_ROUND); c.stroke()


def dessiner_anneau(c, phase, cx=16, cy=16, r=9.0, epais=3.4):
    """Anneau chromé + éclat braise qui tourne (phase de 0 à 1)."""
    c.new_path(); c.arc(cx, cy, r, 0, 2 * math.pi)
    c.set_source_rgba(0, 0, 0, 0.30); c.set_line_width(epais + 2.4); c.stroke()
    c.arc(cx, cy, r, 0, 2 * math.pi)
    c.set_source_rgb(*LISERE); c.set_line_width(epais + 1.2); c.stroke()
    c.arc(cx, cy, r, 0, 2 * math.pi)
    c.set_source(argent(c, cx - r, cy - r, cx + r, cy + r)); c.set_line_width(epais); c.stroke()
    debut = phase * 2 * math.pi - math.pi / 2
    for i in range(10):      # traînée braise qui s'estompe
        a0 = debut - i * 0.16
        c.arc(cx, cy, r, a0 - 0.17, a0)
        c.set_source_rgba(*BRAISE, 1 - i / 10); c.set_line_width(epais - 0.6)
        c.set_line_cap(cairo.LINE_CAP_ROUND if i == 0 else cairo.LINE_CAP_BUTT); c.stroke()


def dessiner_progression(c, phase):
    dessiner_fleche(c)
    c.save(); c.translate(15.5, 15.5); c.scale(0.6, 0.6)
    dessiner_anneau(c, phase, 16, 16, 8.5, 3.6)
    c.restore()


# ---------------------------------------------------------------- thème
CURSEURS = {
    # nom : (dessin, point actif (repère 32), animé, autres noms)
    "left_ptr": (dessiner_fleche, (4, 3), False, ["default", "arrow", "top_left_arrow", "left-arrow"]),
    "pointer": (dessiner_main, (12.6, 3.8), False, ["hand", "hand1", "hand2", "pointing_hand",
                                                    "e29285e634086352946a0e7090d73106",
                                                    "9d800788f1b08800ae810202380a0822"]),
    "text": (dessiner_texte, (16, 16), False, ["xterm", "ibeam"]),
    "wait": (dessiner_anneau, (16, 16), True, ["watch", "clock"]),
    "progress": (dessiner_progression, (4, 3), True, ["left_ptr_watch", "half-busy",
                                                      "00000000000000020006000e7e9ffc3f",
                                                      "3ecb610c1bf2410f44200f48c40d3599",
                                                      "08e8e1c95fe2fc01f976f1e063a24ccd"]),
}


def images(dessin, point, anime):
    out = []
    for t in TAILLES:
        xh, yh = round(point[0] * t / 32), round(point[1] * t / 32)
        if anime:
            for k in range(IMAGES_ATTENTE):
                s, c = toile(t); dessin(c, k / IMAGES_ATTENTE)
                out.append((t, s, xh, yh, DELAI))
        else:
            s, c = toile(t); dessin(c)
            out.append((t, s, xh, yh, 0))
    return out


def main():
    dossier = SORTIE / "cursors"
    dossier.mkdir(parents=True, exist_ok=True)
    for f in dossier.iterdir():
        f.unlink()
    for nom, (dessin, point, anime, alias) in CURSEURS.items():
        (dossier / nom).write_bytes(xcursor(images(dessin, point, anime)))
        for a in alias:
            os.symlink(nom, dossier / a)
    (SORTIE / "index.theme").write_text(
        "[Icon Theme]\nName=SMOKY\nComment=Pointeur chromé de SMOKY OS (le reste vient de Breeze)\n"
        "Inherits=breeze_cursors\n")
    (SORTIE / "cursor.theme").write_text("[Icon Theme]\nName=SMOKY\nInherits=Smoky-cursors\n")
    if len(sys.argv) > 2:      # aperçu : chaque curseur en 48 px sur fond clair et fond sombre
        W = 48
        ap = cairo.ImageSurface(cairo.FORMAT_ARGB32, (len(CURSEURS) + 2) * (W + 24), 2 * (W + 24))
        c = cairo.Context(ap)
        for ligne, fond in enumerate(((0.97, 0.97, 0.98), (0.07, 0.07, 0.08))):
            c.rectangle(0, ligne * (W + 24), ap.get_width(), W + 24); c.set_source_rgb(*fond); c.fill()
            col = 0
            for nom, (dessin, point, anime, _) in CURSEURS.items():
                for ph in ((0.0, 0.5) if anime else (None,)):
                    s, cc = toile(W)
                    dessin(cc, ph) if anime else dessin(cc)
                    c.set_source_surface(s, 12 + col * (W + 24), 12 + ligne * (W + 24)); c.paint()
                    col += 1
        ap.write_to_png(sys.argv[2])
    print(f"curseurs : {', '.join(CURSEURS)} → {SORTIE}")


if __name__ == "__main__":
    main()
