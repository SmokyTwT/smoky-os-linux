#!/usr/bin/env python3
"""Icônes de la zone de notification (Wi-Fi, Bluetooth, son, batterie, notifications…) en chrome.

Plasma dessine ces icônes à partir des fichiers icons/*.svg(z) du thème Plasma actif. On repart de ceux
de Breeze installés dans l'image (mêmes noms d'éléments que ceux que demande la version de Plasma
installée, donc rien ne manque) et on remplace la couleur unie du texte par un dégradé chromé,
comme les icônes du dock. Rouge (muet, erreur) → braise ; orange (attention) → ambre.

    chrome-icones-tray.py SOURCE DESTINATION [--braise]
SOURCE : dossier d'icônes d'un thème Plasma (…/desktoptheme/default/icons). --braise : reflets cuivrés
(variante « SMOKY Braise » du mode BEAST).

    chrome-icones-tray.py --theme-icones BREEZE_SOMBRE THEME_SMOKY
Batterie, réseau, son, Bluetooth et notifications du thème d'icônes (status/<taille>/…) : copiés en
chrome dans le thème d'icônes « Smoky » (liens symboliques conservés), et ses dossiers déclarés dans
index.theme. Les autres icônes continuent de venir de Breeze sombre.
"""
import gzip
import re
import sys
from pathlib import Path

CHROME = ("#FAFBFF", "#D4DAE6", "#9AA3B5", "#E6EAF3")
CUIVRE = ("#FFF1EA", "#F2C3B2", "#C98A76", "#FFE0D4")
BRAISE, AMBRE = "#FF6A45", "#F0B46E"


def degrade(couleurs):
    a, b, c, d = couleurs
    return ('<linearGradient id="smoky-chrome" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0" stop-color="{a}"/><stop offset=".45" stop-color="{b}"/>'
            f'<stop offset=".58" stop-color="{c}"/><stop offset="1" stop-color="{d}"/></linearGradient>')


def chromer(svg: str, couleurs=CHROME) -> str:
    """Remplace currentColor selon la classe de la balise (ou de son groupe parent le plus proche)."""
    sortie, pile, pos = [], [], 0
    balise = re.compile(r"<(/?)([\w:]+)([^>]*?)(/?)>", re.S)
    for m in balise.finditer(svg):
        sortie.append(svg[pos:m.start()])
        fermante, nom, attrs, auto = m.group(1), m.group(2), m.group(3), m.group(4)
        if fermante:
            if pile:
                pile.pop()
            sortie.append(m.group(0))
            pos = m.end()
            continue
        cl = re.search(r'class="([^"]*)"', attrs)
        classe = cl.group(1) if cl else (pile[-1] if pile else "")
        if "currentColor" in attrs:
            if "NegativeText" in classe:
                remplace = BRAISE
            elif "NeutralText" in classe:
                remplace = AMBRE
            elif "Text" in classe or "Highlight" in classe or not classe:
                remplace = "url(#smoky-chrome)"
            else:
                remplace = None
            if remplace:
                attrs = attrs.replace("currentColor", remplace)
        sortie.append(f"<{nom}{attrs}{auto}>")
        if not auto and not nom.startswith("?") and not nom.startswith("!"):
            pile.append(classe)
        pos = m.end()
    sortie.append(svg[pos:])
    texte = "".join(sortie)
    if "url(#smoky-chrome)" in texte:
        if re.search(r"<defs[^>]*/>", texte):
            texte = re.sub(r"<defs([^>]*)/>", lambda m: f"<defs{m.group(1)}>{degrade(couleurs)}</defs>", texte, count=1)
        elif "<defs" in texte:
            texte = re.sub(r"(<defs[^>]*>)", lambda m: m.group(1) + degrade(couleurs), texte, count=1)
        else:
            texte = re.sub(r"(<svg[^>]*>)", lambda m: m.group(1) + f"<defs>{degrade(couleurs)}</defs>", texte, count=1)
    return texte


def lire(f: Path) -> str:
    data = f.read_bytes()
    return (gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data).decode("utf-8")


MOTIF_ETAT = re.compile(r"^(battery|network-|audio-volume|audio-on|bluetooth|notification|preferences-system-bluetooth"
                        r"|nm-|microphone-sensitivity|input-keyboard-virtual)")


def theme_icones(src: Path, dst: Path):
    dossiers, n = [], 0
    for d in sorted((src / "status").iterdir()) if (src / "status").is_dir() else []:
        if not d.is_dir():
            continue
        sortie = dst / "status" / d.name
        sortie.mkdir(parents=True, exist_ok=True)
        for f in sorted(d.iterdir()):
            if not (MOTIF_ETAT.match(f.name) and f.suffix == ".svg"):
                continue
            cible = sortie / f.name
            if cible.is_symlink() or cible.exists():
                cible.unlink()
            if f.is_symlink():
                lien = Path(f.readlink() if hasattr(f, "readlink") else f.resolve().name)
                if "/" not in str(lien):          # lien dans le même dossier : on le garde tel quel
                    cible.symlink_to(lien)
                    continue
            try:
                cible.write_text(chromer(lire(f)))
                n += 1
            except (OSError, UnicodeDecodeError):
                pass
        if any(sortie.iterdir()):
            dossiers.append(d.name)
    # déclaration des dossiers dans index.theme (taille = nom du dossier, @2x = mise à l'échelle)
    idx = dst / "index.theme"
    texte = idx.read_text()
    texte = re.sub(r"\n\[status/[^\]]*\][^\[]*", "\n", texte)              # anciennes déclarations
    noms = [f"status/{d}" for d in dossiers]
    def ajouter(cle, valeurs):
        nonlocal texte
        m = re.search(rf"^{cle}=(.*)$", texte, re.M)
        base = [v for v in (m.group(1).split(",") if m else []) if v and not v.startswith("status/")]
        ligne = f"{cle}=" + ",".join(base + valeurs)
        texte = re.sub(rf"^{cle}=.*$", ligne, texte, flags=re.M) if m else texte.replace("[Icon Theme]\n", f"[Icon Theme]\n{ligne}\n", 1)
    ajouter("Directories", [n_ for n_ in noms if "@" not in n_])
    ajouter("ScaledDirectories", [n_ for n_ in noms if "@" in n_])
    for d in dossiers:
        taille, _, echelle = d.partition("@")
        texte = texte.rstrip("\n") + (f"\n\n[status/{d}]\nSize={taille}\n" + (f"Scale={echelle.rstrip('x')}\n" if echelle else "")
                                       + "Context=Status\nType=Fixed\n")
    idx.write_text(texte + "\n")
    print(f"icônes d'état en chrome : {n} fichiers dans {len(dossiers)} tailles → {dst}")


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--theme-icones":
        theme_icones(Path(sys.argv[2]), Path(sys.argv[3]))
        return
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    couleurs = CUIVRE if "--braise" in sys.argv else CHROME
    dst.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in sorted(list(src.glob("*.svg")) + list(src.glob("*.svgz"))):
        try:
            svg = chromer(lire(f), couleurs)
        except (OSError, UnicodeDecodeError, gzip.BadGzipFile):
            continue
        (dst / (f.name.removesuffix("z") if f.suffix == ".svgz" else f.name)).write_text(svg)
        n += 1
    print(f"icônes de la barre en chrome : {n} fichiers → {dst}")


if __name__ == "__main__":
    main()
