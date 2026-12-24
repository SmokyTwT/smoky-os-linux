#!/usr/bin/env python3
"""Génère les fichiers du thème Plasma « smoky » (verre fumé) et du thème d'icônes « Smoky ».

    python3 tools/gen-theme.py        # réécrit system/usr/share/plasma/desktoptheme/smoky et icons/Smoky

Les SVG produits sont versionnés : l'image n'a pas besoin de Python pour le thème.
Cadres Plasma = « 9 tranches » : chaque morceau (topleft, top, …, center) est un élément SVG
à part, dessiné sans clipPath (pas toujours géré par QtSvg). Les éléments mask-* servent au flou.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
THEME = ROOT / "system/usr/share/plasma/desktoptheme/smoky"
ICONS = ROOT / "system/usr/share/icons/Smoky"
HICOLOR = ROOT / "system/usr/share/icons/hicolor/scalable/apps"


def frame(r, fill, rim_top, rim, fill_opacity, hint=None, rim_top_op=1.0, rim_op=1.0):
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
                o = f' fill-opacity="{rim_top_op if name == "top" else rim_op}"'
                if name == "top":    g.append(f'<rect x="{x}" y="{y}" width="{w}" height="1" fill="{c}"{o}/>')
                if name == "bottom": g.append(f'<rect x="{x}" y="{y + h - 1}" width="{w}" height="1" fill="{c}"{o}/>')
                if name == "left":   g.append(f'<rect x="{x}" y="{y}" width="1" height="{h}" fill="{c}"{o}/>')
                if name == "right":  g.append(f'<rect x="{x + w - 1}" y="{y}" width="1" height="{h}" fill="{c}"{o}/>')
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
                o = rim_top_op if "top" in name else rim_op
                a = (f"M{cx + sx * r},{cy} A{r},{r} 0 0 {1 - sweep} {cx},{cy + sy * r} "
                     f"L{cx},{cy + sy * q} A{q},{q} 0 0 {sweep} {cx + sx * q},{cy} Z")
                g.append(f'<path d="{a}" fill="{c}" fill-opacity="{o}"/>')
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
    # verre de la maquette (.glass) : rgba(16,16,20,.58), bord blanc à 10 %, arête du haut blanche à 18 %
    # barre du haut + dock (dock de la maquette : bord à 12 %, arête à 20 %)
    "widgets/panel-background.svg": frame(18, "#101014", "#FFFFFF", "#FFFFFF", 0.58, hint=6, rim_top_op=0.20, rim_op=0.12),
    # menus, calendrier, notifications (plus opaques : texte lisible sur n'importe quel fond)
    "dialogs/background.svg": frame(20, "#101014", "#FFFFFF", "#FFFFFF", 0.86, hint=10, rim_top_op=0.18, rim_op=0.10),
    # widgets posés sur le bureau (Énergie, Aujourd'hui) : rayon 22 comme la maquette
    "widgets/background.svg": frame(22, "#101014", "#FFFFFF", "#FFFFFF", 0.58, hint=12, rim_top_op=0.18, rim_op=0.10),
    "widgets/tooltip.svg": frame(12, "#101014", "#FFFFFF", "#FFFFFF", 0.92, hint=6, rim_top_op=0.18, rim_op=0.10),
}

METADATA = """{
    "KPlugin": {
        "Authors": [{ "Name": "Smoky" }],
        "Description": "Verre fumé de la maquette SMOKY OS",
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
DecorationFocus=200,210,232
DecorationHover=200,210,232

[Colors:View]
BackgroundNormal=12,12,15
ForegroundNormal=242,242,244
ForegroundInactive=142,142,150
DecorationFocus=200,210,232
DecorationHover=200,210,232

[Colors:Button]
BackgroundNormal=28,28,34
ForegroundNormal=242,242,244
DecorationFocus=200,210,232
DecorationHover=200,210,232

[Colors:Selection]
BackgroundNormal=70,84,124
ForegroundNormal=255,255,255

[Colors:Complementary]
BackgroundNormal=8,8,10
ForegroundNormal=242,242,244
DecorationFocus=200,210,232
DecorationHover=200,210,232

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
                '<path d="M38 52l12 10-12 10" fill="none" stroke="#C8D2E8" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>'
                '<path d="M58 76h28" stroke="url(#chrome)" stroke-width="5" stroke-linecap="round"/>',
    # engrenage
    "settings": '<g transform="translate(64 64)" fill="none" stroke="url(#chrome)" stroke-width="6">'
                '<circle r="14"/>'
                + "".join(f'<path d="M0 -30v10" transform="rotate({a})" stroke-linecap="round"/>' for a in range(0, 360, 45)) +
                '<circle r="24" stroke-width="5"/></g>',
    # globe générique (navigateur)
    "web": '<g fill="none" stroke="url(#chrome)" stroke-width="4"><circle cx="64" cy="64" r="34"/>'
           '<ellipse cx="64" cy="64" rx="14" ry="34"/><path d="M30 64h68M36 46h56M36 82h56"/></g>'
           '<circle cx="64" cy="64" r="34" fill="#C8D2E8" fill-opacity="0.08"/>',
    # lanceur : S de fumée
    "start": '<path d="M82 40c-8-8-30-8-34 4s10 14 18 16 20 6 16 18-26 12-36 4" fill="none" '
             'stroke="url(#chrome)" stroke-width="9" stroke-linecap="round"/>'
             '<circle cx="86" cy="36" r="3" fill="#C8D2E8"/>',
    # corbeille, horloge… restent ceux de Breeze sombre (héritage)
}

ICON_NAMES = {
    "folder": ["system-file-manager", "org.kde.dolphin"],
    "terminal": ["utilities-terminal", "org.kde.konsole"],
    "settings": ["preferences-system", "systemsettings"],
    "web": ["web-browser", "firefox", "org.mozilla.firefox"],
    "start": ["start-here", "start-here-kde", "start-here-kde-plasma"],
}

# ---------- icônes du dock, style de la maquette : tuile de verre clair + icône au trait blanc ----------
DOCK_PATHS = {   # tracés de la maquette (grille 24)
    "editeur": "M5 3h9l5 5v13H5zM14 3v5h5M8 13h8M8 17h5",
    "capture": "M3 8V5a2 2 0 0 1 2-2h3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3M8 21H5a2 2 0 0 1-2-2v-3"
               "M12 9a3 3 0 1 0 0 6a3 3 0 1 0 0-6",
    "logitheque": "M5 8h14l-1.2 12H6.2zM9 8V6a3 3 0 0 1 6 0v2",
    "telephone": "M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zM11 18h2",
    "lecteur": "M3 5h6a3 3 0 0 1 3 3v12a2 2 0 0 0-2-2H3zM21 5h-6a3 3 0 0 0-3 3v12a2 2 0 0 1 2-2h7z",
    "calcul": "M6 3h12v18H6zM9 7h6M9 12h.01M12 12h.01M15 12h.01M9 16h.01M12 16h.01M15 16h.01",
    "notes": "M4 20h4L19 9l-4-4L4 16v4zM14 6l4 4",
    "planner": "M4 6h16v14H4zM4 10h16M8 3v5M16 3v5",
    "budget": "M3 8h18v11H3zM16 13.5h2M5 8l3-4h8l3 4",
    "campus": "M2 9l10-5 10 5-10 5zM6 11v5c3 2 9 2 12 0v-5",
    "files": "M3 6h6l2 2h10v11H3z",
    "web": "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
    "term": "M4 5h16v14H4zM7 10l3 2-3 2M12 15h5",
    "gear": "M12 9a3 3 0 1 0 0 6a3 3 0 1 0 0-6zM12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2",
    "helper": "M13 2L4 14h7l-1 8 9-12h-7z",
    "viewer": "M3 5h18v14H3zM3 16l5-5 4 4 3-3 6 6M16 9h.01",
    # applis tierces : pictogrammes SMOKY génériques (pas les logos des marques)
    "nas": "M4 4h16v7H4zM4 13h16v7H4zM7.5 7.5h.01M7.5 16.5h.01M12 7.5h5M12 16.5h5",
    "moniteur": "M3 12h4l2-6 4 12 3-9 2 3h3",
    "claude": "M8 7l-5 5 5 5M16 7l5 5-5 5M13.5 4.5l-3 15",
    "steam": "M7 8h10a5 5 0 0 1 5 5v1a3 3 0 0 1-5.4 1.8L15 14H9l-1.6 1.8A3 3 0 0 1 2 14v-1a5 5 0 0 1 5-5zM7 10.5v4M5 12.5h4M16 11.5h.01M18 13.5h.01",
    "epic": "M8 4h8v5a4 4 0 0 1-8 0zM8 6H5a3 3 0 0 0 3 4M16 6h3a3 3 0 0 1-3 4M12 13v4M8 20h8M10 17h4",
    # prisme qui décompose un trait en flèche vers le bas : Prism (téléchargements)
    "prism": "M12 3l8 14H4zM12 9v8M9 14l3 3 3-3M4 21h16",
    # console portable générique + éclair (injection) : OmniRCM
    # cube de blocs au-dessus d'une ligne d'horizon : Horizon (Minecraft en Rust, v1.03)
    "horizon": "M12 3l7 4v8l-7 4-7-4V7zM5 7l7 4 7-4M12 11v8M2 21h20",
    # console portable vue de face, flèche au-dessus : Ounce2NX (jeux Switch 2 sur Switch 1, v1.09)
    "ounce2nx": "M4 9h16a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-6a2 2 0 0 1 2-2zM7 11v6M17 11v6M9 11h6v6H9zM8 5h8M13 2l3 3-3 3",
    # manette dans un cadre de bibliothèque : SMOKY Jeux
    "jeux": "M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M8 9h8a4 4 0 0 1 4 4v3a2.5 2.5 0 0 1-4.5 1.5L14 15h-4l-1.5 2.5A2.5 2.5 0 0 1 4 16v-3a4 4 0 0 1 4-4zM8.5 11v3M7 12.5h3M14.5 13.5h.01M16.5 11.5h.01",
    # note de musique : SMOKY Musique ; ondes sonores : Spotify officiel (dessin générique, pas le logo de la marque)
    "musique": "M9 18V6l10-2v12M9 18a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM19 16a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z",
    "ondes": "M4 9c5-2 11-2 16 1M5 13c4-1.5 9-1.5 13 1M6.5 17c3-1 7-1 10 .8",
    "omnircm": "M7 5H5a3 3 0 0 0-3 3v8a3 3 0 0 0 3 3h2zM17 5h2a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3h-2zM7 5h10v14H7zM4.5 10h.01M19.5 14h.01M12.5 8l-2 4h3l-2 4",
}
DOCK_NAMES = {
    "notes": ["smoky-notes"], "planner": ["smoky-planner"], "budget": ["smoky-budget"], "campus": ["smoky-campus"],
    "files": ["smoky-fichiers", "system-file-manager", "org.kde.dolphin"],
    "web": ["web-browser", "firefox", "org.mozilla.firefox"],
    "term": ["utilities-terminal", "org.kde.konsole"],
    "gear": ["preferences-system", "systemsettings"],
    "helper": ["smoky-helper"], "viewer": ["smoky-visionneuse"],
    "nas": ["smoky-nas"], "claude": ["smoky-claude"], "moniteur": ["smoky-moniteur"],
    "steam": ["steam", "com.valvesoftware.Steam"],
    "epic": ["com.epicgames.launcher"],
    "omnircm": ["smoky-omnircm"], "jeux": ["smoky-jeux"],
    "omnircm": ["smoky-omnircm"],
    "musique": ["smoky-musique"], "ondes": ["com.spotify.Client", "spotify-client"],
    "horizon": ["horizon", "horizon-launcher"],
    "ounce2nx": ["ounce2nx"],
    "prism": ["prism"],
    # applis restantes du menu (v0.63)
    "editeur": ["org.kde.kate", "kate", "accessories-text-editor"],
    "capture": ["org.kde.spectacle", "spectacle", "applets-screenshooter"],
    "logitheque": ["plasmadiscover", "org.kde.discover"],
    "telephone": ["kdeconnect", "org.kde.kdeconnect.app", "org.kde.kdeconnect"],
    "lecteur": ["okular", "org.kde.okular"],
    "calcul": ["accessories-calculator", "org.kde.kcalc", "kcalc"],
}


def dock_icon(path_d: str) -> str:
    # tuile 128 : comme la maquette (.tile : 56 px, rayon 16, icône 26 px, trait #EDEDF0 de 1,5, bouts ronds)
    k = 128 / 56
    icon = 26 * k
    off = (128 - icon) / 2
    sc = icon / 24
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
<defs>
<linearGradient id="t" x1="0" y1="0" x2="0.45" y2="1"><stop offset="0" stop-color="#ffffff" stop-opacity="0.16"/><stop offset="1" stop-color="#ffffff" stop-opacity="0.03"/></linearGradient>
<linearGradient id="r" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff" stop-opacity="0.22"/><stop offset="0.08" stop-color="#ffffff" stop-opacity="0.13"/><stop offset="1" stop-color="#ffffff" stop-opacity="0.10"/></linearGradient>
</defs>
<rect x="1.5" y="1.5" width="125" height="125" rx="{16 * k:.1f}" fill="#141418" fill-opacity="0.55"/>
<rect x="1.5" y="1.5" width="125" height="125" rx="{16 * k:.1f}" fill="url(#t)" stroke="url(#r)" stroke-width="2.3"/>
<g transform="translate({off:.2f} {off:.2f}) scale({sc:.4f})" fill="none" stroke="#EDEDF0" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="{path_d}"/></g>
</svg>
"""


# Dossiers (v0.89) : argent de la charte au lieu du bleu de Breeze, liseré glacier en haut du rabat,
# pictogramme au trait (grille 24, même tracé que le dock) pour les dossiers types.
FOLDER_GLYPHS = {
    None: ("folder", "folder-open", "inode-directory", "folder-root", "folder-temp", "folder-recent"),
    "M5 11 12 5l7 6M7 10v9h10v-9": ("user-home", "folder-home"),
    "M4 5h16v10H4zM9 19h6M12 15v4": ("user-desktop", "folder-desktop"),
    "M7 3h7l4 4v14H7zM14 3v4h4M10 12h5M10 16h5": ("folder-documents", "folder-text"),
    "M12 4v11M7 10l5 5 5-5M5 20h14": ("folder-download", "folder-downloads"),
    "M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9.5h.01": ("folder-pictures", "folder-image", "folder-images"),
    "M9 18V6l10-2v12M9 18a2 2 0 1 1-4 0 2 2 0 0 1 4 0zM19 16a2 2 0 1 1-4 0 2 2 0 0 1 4 0z": ("folder-music", "folder-sound"),
    "M8 5l11 7-11 7z": ("folder-videos", "folder-video"),
    "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z": ("folder-templates",),
    "M12 15V4M8 8l4-4 4 4M5 13v7h14v-7": ("folder-publicshare", "folder-public"),
    "M7 9h10a4 4 0 0 1 0 8l-2-2H9l-2 2a4 4 0 0 1 0-8zM9 11v3M7.5 12.5h3": ("folder-games",),
}


def folder_icon(glyph: str | None) -> str:
    """Dossier 128 : dos argent foncé avec onglet, rabat argent clair, liseré glacier, pictogramme sombre."""
    g = ""
    if glyph:
        sc = 30 / 24                     # pictogramme de 30 px centré sur le rabat
        g = (f'<g transform="translate({64 - 12 * sc:.2f} {78 - 12 * sc:.2f}) scale({sc:.4f})" fill="none" '
             f'stroke="#2A2D35" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="{glyph}"/></g>')
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
<defs>
<linearGradient id="dos" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8E95A2"/><stop offset="1" stop-color="#5E6470"/></linearGradient>
<linearGradient id="rabat" x1="0" y1="0" x2="0.35" y2="1"><stop offset="0" stop-color="#E6E8EC"/><stop offset="1" stop-color="#B4B9C3"/></linearGradient>
</defs>
<path d="M14 30a8 8 0 0 1 8-8h26l10 10h48a8 8 0 0 1 8 8v58a8 8 0 0 1-8 8H22a8 8 0 0 1-8-8z" fill="url(#dos)"/>
<rect x="10" y="44" width="108" height="66" rx="10" fill="url(#rabat)"/>
<path d="M20 45h88" stroke="#9FB8FF" stroke-width="2.5" stroke-linecap="round"/>
{g}</svg>
"""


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


THEME_BRAISE = ROOT / "system/usr/share/plasma/desktoptheme/smoky-braise"


def braise():
    """Variante « SMOKY Braise » pour le mode BEAST (choisie par smoky-notify) : copie complète du thème,
    barre et dock avec un verre teinté braise et un liseré braise. Copie complète plutôt qu'un thème de
    repli : les couleurs (fichier colors) ne passent pas toujours d'un thème à l'autre."""
    import shutil
    shutil.rmtree(THEME_BRAISE, ignore_errors=True)
    shutil.copytree(THEME, THEME_BRAISE)
    (THEME_BRAISE / "widgets/panel-background.svg").write_text(
        frame(18, "#140b09", "#FF8A6B", "#FF6A45", 0.66, hint=6, rim_top_op=0.55, rim_op=0.45))   # dockRim BEAST de la maquette
    (THEME_BRAISE / "metadata.json").write_text(
        METADATA.replace('"Id": "smoky"', '"Id": "smoky-braise"')
                .replace('"Name": "SMOKY"', '"Name": "SMOKY Braise"')
                .replace("Verre fumé de la maquette SMOKY OS", "Verre fumé, liseré braise (mode BEAST)"))


def main():
    for rel, svg in FRAMES.items():
        p = THEME / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(svg)
    (THEME / "metadata.json").write_text(METADATA)
    (THEME / "plasmarc").write_text(PLASMARC)
    (THEME / "colors").write_text(COLORS)
    braise()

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
    # dock façon maquette : remplace les tuiles des applis du dock (thème Smoky et icônes des applis SMOKY)
    for key, names in DOCK_NAMES.items():
        svg = dock_icon(DOCK_PATHS[key])
        for n in names:
            (apps / f"{n}.svg").write_text(svg)
            if n.startswith("smoky-"):
                (HICOLOR / f"{n}.svg").write_text(svg)
    # lanceur (logo du menu) : le « s » de fumée, au trait, dans la même tuile (v0.73 : plus de chrome)
    start = dock_icon("M15.4 7.5c-1.5-1.5-5.6-1.5-6.4.8s1.9 2.6 3.4 3 3.8 1.1 3 3.4-4.9 2.2-6.8.8")
    for n in ("start-here", "start-here-kde", "start-here-kde-plasma", "start-here-kde-symbolic", "smoky-start"):
        (apps / f"{n}.svg").write_text(start)
        (ICONS / "places/scalable" / f"{n}.svg").write_text(start)
    (HICOLOR / "smoky-start.svg").write_text(start)
    for glyph, names in FOLDER_GLYPHS.items():
        svg = folder_icon(glyph)
        for n in names:
            (ICONS / "places/scalable" / f"{n}.svg").write_text(svg)
    print("thème et icônes générés")


if __name__ == "__main__":
    main()
