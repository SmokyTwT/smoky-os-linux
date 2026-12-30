#!/usr/bin/env bash
# Lance ici, avant de pousser, les suites que tests/verifier-image.sh lance DANS l'image : system/usr et system/etc sont
# posés par-dessus /usr et /etc (overlay en lecture seule, espace de montage isolé : rien n'est modifié sur la machine)
# et les tests sont copiés ailleurs, sans « system/ » à côté. Un test qui dépend du dépôt échoue ici, pas en CI.
#   sudo tools/simuler-image.sh                      toutes les suites, 4 à la fois
#   sudo tools/simuler-image.sh notes budget         seulement celles-là
#   sudo tools/simuler-image.sh --controles v1.15    les lignes « check » de cette version (« v » : toutes ; celles qui
#                                                    demandent rpm, KWin ou NVIDIA échouent ici, c'est normal)
set -euo pipefail
racine=$(cd "$(dirname "$0")/.." && pwd)
if [[ ${SMOKY_SIMULATION:-} != 1 ]]; then
  [[ $EUID = 0 ]] || { echo "Il faut root (montage isolé)." >&2; exit 2; }
  SMOKY_SIMULATION=1 exec unshare -m --propagation private "$0" "$@"
fi
travail=$(mktemp -d); trap 'rm -rf "$travail"' EXIT
mkdir "$travail/tests"
tar -C "$racine/tests" --exclude=__pycache__ -cf - . | tar -C "$travail/tests" -xf -
mkdir -p "$travail/construit/bin"                  # smokyd s'il est compilé (cd smokyd && cargo build --release)
for b in smokyd smokyctl smoky-jeu smoky-lanceur; do cp "$racine/smokyd/target/release/$b" "$travail/construit/bin/" 2>/dev/null || true; done
for b in smoky-musique smoky-jeux smoky-moniteur smoky-budget smoky-fichiers smoky-nas smoky-visionneuse smoky-planner smoky-campus smoky-helper smoky-session smoky-bureau; do cp "$racine/target/release/$b" "$travail/construit/bin/" 2>/dev/null || true; done   # idem (à la racine)
mount -t overlay image-usr -o "lowerdir=$travail/construit:$racine/system/usr:/usr" /usr
mount -t overlay image-etc -o "lowerdir=$racine/system/etc:/etc" /etc
script="$travail/verifier.sh"
sed "s#/tests/#$travail/tests/#g" "$racine/tests/verifier-image.sh" > "$script"
export QML_IMPORT_PATH=/usr/lib/smoky-ui/qml      # build.sh met le module Smoky dans les modules QML de Qt
cd "$travail"                                      # jamais dans le dépôt : un chemin relatif y trouverait system/
entete='set -uo pipefail; echec=0; ok() { echo "  ok    $1"; }; ko() { echo "  ÉCHEC $1"; echec=1; }'
if [[ ${1:-} = --controles ]]; then
  { echo "$entete"; grep '^check() ' "$script"; awk -v v="check \"$2$([[ $2 = v ]] || echo ' ')" 'index($0, v) == 1 {p=1} !index($0, v) && /^(check |if [[][[]|#|$)/ {p=0} p' "$script"; echo 'exit $echec'; } > controles.sh
  exec_code=0; bash controles.sh || exec_code=$?; exit "$exec_code"
fi
suites=("$@"); [[ ${#suites[@]} -gt 0 ]] || mapfile -t suites < <(grep -oP "^if \[\[ -d $travail/tests/\K[a-z]+" "$script" | sort -u)
for s in "${suites[@]}"; do
  { echo "$entete"; echo 'tmp=$(mktemp -d)'
    awk -v d="$travail/tests/$s " 'index($0, "if [[ -d " d) == 1 {p=1} p {print} p && /^fi$/ {p=0}' "$script"
    echo 'rm -rf "$tmp"; exit $echec'; } > "suite-$s.sh"
  grep -qE 'unittest|lancer\.py' "suite-$s.sh" || { echo "  ÉCHEC $s : pas lancée par verifier-image.sh"; exit 1; }
done
printf '%s\n' "${suites[@]}" | xargs -P 4 -I{} bash suite-{}.sh
