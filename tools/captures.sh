#!/usr/bin/env bash
# Captures de chaque appli SMOKY (sans écran), pour repérer une régression visuelle d'une version à l'autre.
#   tools/captures.sh [dossier]      → dossier/<appli>.png + dossier/planche.png (toutes côte à côte)
# Chaque appli tourne avec un dossier personnel vide (aucune donnée de l'utilisateur), sauf Planner
# qui reçoit une semaine d'exemple (un cours, un partiel) pour montrer son affichage.
set -u
RACINE=$(cd "$(dirname "$0")/.." && pwd)
SORTIE=${1:-$RACINE/captures}
mkdir -p "$SORTIE"
export QT_QPA_PLATFORM=offscreen SMOKY_MULTI_INSTANCE=1 SMOKY_POLICE=maquette
export SMOKY_QML_DIR="$RACINE/system/usr/lib/smoky-ui/qml" SMOKY_FONTS_DIR="$RACINE/system/usr/share/fonts/smoky"
LIB="$RACINE/system/usr/lib"
echec=0

capturer() {  # nom, variable de capture, commande…
  local nom=$1 var=$2; shift 2
  local maison; maison=$(mktemp -d)
  local png="$SORTIE/$nom.png"
  rm -f "$png"
  env HOME="$maison" XDG_CONFIG_HOME="$maison/.config" XDG_DATA_HOME="$maison/.local/share" \
      XDG_STATE_HOME="$maison/.local/state" XDG_RUNTIME_DIR="$maison" SMOKY_RUN_DIR="$maison" \
      "$var=$png" "${@}" >"$SORTIE/$nom.log" 2>&1 &
  local pid=$!
  ( sleep 60; kill "$pid" 2>/dev/null ) & local garde=$!
  wait "$pid" 2>/dev/null; kill "$garde" 2>/dev/null
  if [[ -s "$png" ]]; then echo "ok    $nom"; rm -f "$SORTIE/$nom.log"
  else echo "ÉCHEC $nom (journal : $nom.log)"; echec=1; fi
  rm -rf "$maison"
}

capturer helper      SMOKY_HELPER_SCREENSHOT      python3 "$RACINE/system/usr/libexec/smoky-helper/smoky_helper.py"
capturer xg-mobile   SMOKY_XG_SCREENSHOT          python3 "$RACINE/system/usr/libexec/smoky-helper/smoky_xg.py"
for a in campus nas visionneuse; do
  capturer "$a" "SMOKY_${a^^}_SCREENSHOT" env PYTHONPATH="$LIB/smoky-$a" python3 -m "smoky_$a.app"
done
# Applis en Rust : leur écran de démonstration
for a in budget fichiers jeux moniteur musique planner; do
  nice cargo build -q --manifest-path "$RACINE/Cargo.toml" --locked -p "smoky-$a" && "$RACINE/target/debug/smoky-$a" --capture "$SORTIE/$a.png" && echo "ok    $a" || { echo "ÉCHEC $a"; echec=1; }
done
capturer notes       SMOKY_NOTES_SCREENSHOT       env PYTHONPATH="$LIB/smoky-notes" python3 -m smoky_notes.main

# Planche : toutes les captures réduites sur une seule image
python3 - "$SORTIE" <<'EOF' || true
import sys
from pathlib import Path
from PIL import Image, ImageDraw
d = Path(sys.argv[1])
ims = [(p.stem, Image.open(p).convert("RGB")) for p in sorted(d.glob("*.png")) if p.name != "planche.png"]
if ims:
    W, H, col = 480, 330, 3
    rows = (len(ims) + col - 1) // col
    out = Image.new("RGB", (col * W, rows * (H + 24)), (8, 8, 10))
    dr = ImageDraw.Draw(out)
    for i, (nom, im) in enumerate(ims):
        im.thumbnail((W - 12, H - 6))
        x, y = (i % col) * W, (i // col) * (H + 24)
        out.paste(im, (x + 6, y + 24))
        dr.text((x + 8, y + 6), nom, fill=(200, 202, 210))
    out.save(d / "planche.png")
EOF
exit $echec
