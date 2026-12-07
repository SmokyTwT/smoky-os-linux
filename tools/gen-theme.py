#!/usr/bin/env python3
"""Génère les fichiers du thème Plasma « smoky » (verre fumé) et du thème d'icônes « Smoky ».

    python3 tools/gen-theme.py        # réécrit system/usr/share/plasma/desktoptheme/smoky et icons/Smoky

Les SVG produits sont versionnés : l'image n'a pas besoin de Python pour le thème.
Cadres Plasma = « 9 tranches » : chaque morceau (topleft, top, …, center) est un élément SVG
à part, dessiné sans clipPath (pas toujours géré par QtSvg). Les éléments mask-* servent au flou.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
THEME = ROOT / "system/usr/share/plasma/desktoptheme/smoky"
ICONS = ROOT / "system/usr/share/icons/Smoky"
HICOLOR = ROOT / "system/usr/share/icons/hicolor/scalable/apps"


def frame(r, fill, rim_top, rim, fill_opacity, hint=None):
    """Cadre arrondi en 9 morceaux de r×r (coins) disposés en grille, plus les masques."""
    m = 20  # taille des morceaux du milieu
    pos = {"topleft": (0, 0, r, r), "top": (r, 0, m, r), "topright": (r + m, 0, r, r),
           "left": (0, r, r, m), "center": (r, r, m, m), "right": (r + m, r, r, m),
           "bottomleft": (0, r + m, r, r), "bottom": (r, r + m, m, r), "bottomright": (r + m, r + m, r, r)}
    W = 2 * r + m
    out = []

    def piece(name, x, y, w, h, mask=False):
        f = "#000000" if mask else fill
        op = 1 if mask else fill_opacity
        gid = ("mask-" if mask else "") + name
        g = [f'<g id="{gid}">']
        # rectangle invisible : fixe la boîte de l'élément exactement sur la case
        g.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" stroke="none"/>')
        if name == "center":
            g.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{f}" fill-opacity="{op}"/>')
        elif name in ("top", "bottom", "left", "right"):
            g.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{f}" fill-opacity="{op}"/>')
            if not mask:
                c = rim_top if name == "top" else rim
                if name == "top":    g.append(f'<rect x="{x}" y="{y}" width="{w}" height="1" fill="{c}"/>')
                if name == "bottom": g.append(f'<rect x="{x}" y="{y + h - 1}" width="{w}" height="1" fill="{c}"/>')
                if name == "left":   g.append(f'<rect x="{x}" y="{y}" width="1" height="{h}" fill="{c}"/>')
                if name == "right":  g.append(f'<rect x="{x + w - 1}" y="{y}" width="1" height="{h}" fill="{c}"/>')
        else:
            # coin : quart de disque de rayon r, ouvert vers l'intérieur
            cx = x + (r if "left" in name else 0)
            cy = y + (r if "top" in name else 0)
            ox = x if "left" in name else x + r
            oy = y if "top" in name else y + r
            sx = -1 if "left" in name else 1
            sy = -1 if "top" in name else 1
            sweep = 0 if (sx * sy) > 0 else 1
            p = f"M{cx},{cy} L{cx + sx * r},{cy} A{r},{r} 0 0 {1 - sweep} {cx},{cy + sy * r} Z"
            g.append(f'<path d="{p}" fill="{f}" fill-opacity="{op}"/>')
            if not mask:
                # liseré = quart d'anneau rempli entre r-1 et r (un trait déborderait de la case)
                q = r - 1
                c = rim_top if "top" in name else rim
                a = (f"M{cx + sx * r},{cy} A{r},{r} 0 0 {1 - sweep} {cx},{cy + sy * r} "
                     f"L{cx},{cy + sy * q} A{q},{q} 0 0 {sweep} {cx + sx * q},{cy} Z")
                g.append(f'<path d="{a}" fill="{c}"/>')
        g.append("</g>")
        out.append("".join(g))

    for name, (x, y, w, h) in pos.items():
        piece(name, x, y, w, h)
    # masques décalés à droite pour ne pas chevaucher
    for name, (x, y, w, h) in pos.items():
        piece(name, x + W + 10, y, w, h, mask=True)
    hints = []
    if hint is not None:
        for side in ("top", "bottom", "left", "right"):
            hints.append(f'<rect id="hint-{side}-margin" x="{2 * W + 20}" y="0" width="{hint}" height="{hint}" fill="none"/>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{2 * W + 40}" height="{W}" '
           f'viewBox="0 0 {2 * W + 40} {W}">' + "".join(out) + "".join(hints) + "</svg>\n")
    return svg


FRAMES = {
    # barre du haut + dock : verre très fumé, liseré chromé en haut
    "widgets/panel-background.svg": frame(14, "#0c0c10", "#5a5a64", "#2a2a32", 0.62, hint=6),
    # menus, calendrier, notifications
    "dialogs/background.svg": frame(16, "#101014", "#4c4c56", "#26262e", 0.82, hint=10),
    # widgets posés sur le bureau (Énergie, Aujourd'hui)
    "widgets/background.svg": frame(20, "#0e0e12", "#4a4a54", "#24242c", 0.58, hint=12),
    "widgets/tooltip.svg": frame(10, "#121216", "#4c4c56", "#26262e", 0.9, hint=6),
}

METADATA = """{
    "KPlugin": {
        "Authors": [{ "Name": "Smoky" }],
        "Description": "Verre fumé noir et liseré chromé (SMOKY OS)",
        "Id": "smoky",
        "License": "GPL-2.0-or-later",
        "Name": "SMOKY",
        "Version": "0.8"
    },
    "X-Plasma-API": "5.0",
    "X-Plasma-FallbackTheme": "breeze-dark"
}
"""

PLASMARC = """[Settings]
FallbackTheme=breeze-dark

[ContrastEffect]
enabled=true
contrast=0.25
intensity=0.9
saturation=1.6

[BlurBehindEffect]
enabled=true

[AdaptiveTransparency]
enabled=true
"""

COLORS = """[Colors:Window]
BackgroundNormal=12,12,15
ForegroundNormal=242,242,244
ForegroundInactive=142,142,150
DecorationFocus=159,184,255
DecorationHover=159,184,255

[Colors:View]
BackgroundNormal=12,12,15
ForegroundNormal=242,242,244
ForegroundInactive=142,142,150
DecorationFocus=159,184,255
DecorationHover=159,184,255

[Colors:Button]
BackgroundNormal=28,28,34
ForegroundNormal=242,242,244
DecorationFocus=159,184,255
DecorationHover=159,184,255

[Colors:Selection]
BackgroundNormal=70,84,124
ForegroundNormal=255,255,255

[Colors:Complementary]
BackgroundNormal=8,8,10
ForegroundNormal=242,242,244
DecorationFocus=159,184,255
DecorationHover=159,184,255

[Colors:Tooltip]
BackgroundNormal=16,16,20
ForegroundNormal=242,242,244
"""

# ---------- icônes : tuiles de verre comme les applis SMOKY ----------
DEFS = """<defs>
<linearGradient id="chrome" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#ffffff"/><stop offset="0.35" stop-color="#9a9aa2"/>
<stop offset="0.55" stop-color="#ececf0"/><stop offset="0.8" stop-color="#5e5e66"/>
<stop offset="1" stop-color="#d8d8de"/></linearGradient>
<linearGradient id="glass" x1="0" y1="0" x2="0" y2="1">
<stop offset="0" stop-color="#1b1b20"/><stop offset="1" stop-color="#070708"/></linearGradient>
</defs>"""
TILE = '<rect x="6" y="6" width="116" height="116" rx="28" fill="url(#glass)" stroke="#2c2c34" stroke-width="2"/>'

GLYPHS = {
    # dossier chromé
    "folder": '<path d="M28 42a6 6 0 0 1 6-6h18l8 8h34a6 6 0 0 1 6 6v36a6 6 0 0 1-6 6H34a6 6 0 0 1-6-6z" '
              'fill="#141418" stroke="url(#chrome)" stroke-width="4" stroke-linejoin="round"/>'
              '<path d="M30 54h70" stroke="#2c2c34" stroke-width="2"/>',
    # invite de commande
    "terminal": '<rect x="24" y="32" width="80" height="64" rx="10" fill="#0c0c0f" stroke="#2c2c34" stroke-width="2"/>'
                '<path d="M38 52l12 10-12 10" fill="none" stroke="#9FB8FF" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>'
                '<path d="M58 76h28" stroke="url(#chrome)" stroke-width="5" stroke-linecap="round"/>',
    # engrenage
    "settings": '<g transform="translate(64 64)" fill="none" stroke="url(#chrome)" stroke-width="6">'
                '<circle r="14"/>'
                + "".join(f'<path d="M0 -30v10" transform="rotate({a})" stroke-linecap="round"/>' for a in range(0, 360, 45)) +
                '<circle r="24" stroke-width="5"/></g>',
    # globe générique (navigateur)
    "web": '<g fill="none" stroke="url(#chrome)" stroke-width="4"><circle cx="64" cy="64" r="34"/>'
           '<ellipse cx="64" cy="64" rx="14" ry="34"/><path d="M30 64h68M36 46h56M36 82h56"/></g>'
           '<circle cx="64" cy="64" r="34" fill="#9FB8FF" fill-opacity="0.08"/>',
    # lanceur : S de fumée
    "start": '<path d="M82 40c-8-8-30-8-34 4s10 14 18 16 20 6 16 18-26 12-36 4" fill="none" '
             'stroke="url(#chrome)" stroke-width="9" stroke-linecap="round"/>'
             '<circle cx="86" cy="36" r="3" fill="#9FB8FF"/>',
    # corbeille, horloge… restent ceux de Breeze sombre (héritage)
}

ICON_NAMES = {
    "folder": ["system-file-manager", "org.kde.dolphin"],
    "terminal": ["utilities-terminal", "org.kde.konsole"],
    "settings": ["preferences-system", "systemsettings"],
    "web": ["web-browser", "firefox", "org.mozilla.firefox"],
    "start": ["start-here", "start-here-kde", "start-here-kde-plasma"],
}

INDEX = """[Icon Theme]
Name=Smoky
Comment=Tuiles de verre fumé de SMOKY OS (le reste vient de Breeze sombre)
Inherits=breeze-dark,hicolor
Directories=apps/scalable,places/scalable
ScaledDirectories=apps/scalable,places/scalable

[apps/scalable]
Size=128
MinSize=16
MaxSize=512
Type=Scalable
Context=Applications

[places/scalable]
Size=128
MinSize=16
MaxSize=512
Type=Scalable
Context=Places
"""


def main():
    for rel, svg in FRAMES.items():
        p = THEME / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(svg)
    (THEME / "metadata.json").write_text(METADATA)
    (THEME / "plasmarc").write_text(PLASMARC)
    (THEME / "colors").write_text(COLORS)

    apps = ICONS / "apps/scalable"
    apps.mkdir(parents=True, exist_ok=True)
    (ICONS / "places/scalable").mkdir(parents=True, exist_ok=True)
    (ICONS / "index.theme").write_text(INDEX)
    for glyph, names in ICON_NAMES.items():
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">{DEFS}{TILE}{GLYPHS[glyph]}</svg>\n'
        for n in names:
            d = apps if glyph != "start" else ICONS / "places/scalable"
            (d / f"{n}.svg").write_text(svg)
    for src in sorted(HICOLOR.glob("smoky-*.svg")):
        (apps / src.name).write_text(src.read_text())
    print("thème et icônes générés")


if __name__ == "__main__":
    main()
