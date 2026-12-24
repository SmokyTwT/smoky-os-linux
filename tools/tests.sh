#!/usr/bin/env bash
# Toutes les suites Python du dépôt, plusieurs à la fois (la CI lance ce script : une par une, elles dépassaient 20 min).
#   tools/tests.sh                 toutes, 3 à la fois
#   tools/tests.sh budget notes    seulement celles-là
#   EN_MEME_TEMPS=1 tools/tests.sh une par une
# Une ligne par suite ; pour un échec, la fin de son journal. Code 1 si une suite échoue.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 2
export QT_QPA_PLATFORM=${QT_QPA_PLATFORM:-offscreen}
journaux=$(mktemp -d); trap 'rm -rf "$journaux"' EXIT
export journaux

une() {
  local d=$1 debut log="$journaux/$1"
  debut=$(date +%s)
  if timeout 600 python3 -X faulthandler tests/lancer.py discover -s "tests/$d" >"$log" 2>&1; then
    echo "ok    $d : $(grep -o 'Ran [0-9]* tests*' "$log") en $(( $(date +%s) - debut )) s"
  else
    # un seul affichage par suite : deux échecs en même temps restent lisibles
    printf '%s\n' "::error::tests $d en échec après $(( $(date +%s) - debut )) s
$(tail -40 "$log")"
    return 1
  fi
}
export -f une

suites=("$@")
if [[ ${#suites[@]} -eq 0 ]]; then
  # Les plus longues d'abord, sinon la dernière lancée fait attendre toute seule
  longues=(diag planner notify session helper notes moniteur campus fichiers budget plasma krunner)
  mapfile -t toutes < <(for d in tests/*/; do compgen -G "${d}test_*.py" >/dev/null && basename "$d"; done)
  for l in "${longues[@]}"; do [[ -d tests/$l ]] && suites+=("$l"); done
  for t in "${toutes[@]}"; do [[ " ${longues[*]} " == *" $t "* ]] || suites+=("$t"); done
fi
printf '%s\n' "${suites[@]}" | xargs -P "${EN_MEME_TEMPS:-3}" -I{} bash -c 'une "$1"' _ {} || exit 1
echo "${#suites[@]} suites vertes"
