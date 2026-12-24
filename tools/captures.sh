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

# Planner : une semaine d'exemple
planner_dir=$(mktemp -d)
SMOKY_PLANNER_NOW=2026-12-15T10:00 PYTHONPATH="$LIB/smoky-planner" SMOKY_PLANNER_DIR="$planner_dir" python3 - <<'EOF'
from smoky_planner import model as m
p = m.Planner()
p.add_session(title="TD Allemand", start="2026-12-14T10:15", end="2026-12-14T12:15", room="B204", weekly_until="2027-01-19")
p.add_session(title="CM Mécanique", start="2026-12-15T08:00", end="2026-12-15T10:00", room="Amphi B", weekly_until="2027-01-19")
p.add_session(title="TP SolidWorks", start="2026-12-16T13:30", end="2026-12-16T16:30", room="Salle info 2")
p.add_session(title="Partiel Allemand", start="2026-12-18T09:00", end="2026-12-18T11:00", room="Amphi A")
p.add_homework("Exercices 3 à 7", "TD Maths", "2026-12-16")
p.save()
EOF

capturer helper      SMOKY_HELPER_SCREENSHOT      python3 "$RACINE/system/usr/libexec/smoky-helper/smoky_helper.py"
capturer xg-mobile   SMOKY_XG_SCREENSHOT          python3 "$RACINE/system/usr/libexec/smoky-helper/smoky_xg.py"
capturer planner     SMOKY_PLANNER_SCREENSHOT     env PYTHONPATH="$LIB/smoky-planner" SMOKY_PLANNER_DIR="$planner_dir" \
                                                      SMOKY_PLANNER_NO_SYNC=1 SMOKY_PLANNER_NOW=2026-12-15T09:30 python3 -m smoky_planner.app
for a in campus fichiers visionneuse; do
  capturer "$a" "SMOKY_${a^^}_SCREENSHOT" env PYTHONPATH="$LIB/smoky-$a" python3 -m "smoky_$a.app"
done
# Applis en Rust : leur écran de démonstration
for a in budget jeux moniteur musique nas; do
  nice cargo build -q --manifest-path "$RACINE/Cargo.toml" --locked -p "smoky-$a" && "$RACINE/target/debug/smoky-$a" --capture "$SORTIE/$a.png" && echo "ok    $a" || { echo "ÉCHEC $a"; echec=1; }
done
capturer notes       SMOKY_NOTES_SCREENSHOT       env PYTHONPATH="$LIB/smoky-notes" python3 -m smoky_notes.main
rm -rf "$planner_dir"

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
