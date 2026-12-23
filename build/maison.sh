#!/usr/bin/env bash
# SMOKY OS — base « maison » (Containerfile.base) : construite et publiée une fois par recette, réutilisée ensuite.
#   maison.sh etiquette          affiche l'étiquette : <préfixe>-<empreinte de Containerfile.base et build/base/>
#   maison.sh chercher           la base de cette recette est-elle déjà publiée ? (la télécharge si oui)
#   maison.sh construire         construit puis publie (après « podman login »)
# Variables : IMAGE (dépôt ghcr.io), PREFIXE (base, base-essai), GITHUB_ENV (reçoit MAISON, MAISON_DIGEST, MAISON_ETAT).
# Jamais d'autre étiquette que <préfixe>-<empreinte> : « latest » et « test » sont impossibles ici.
set -euo pipefail
cd "$(dirname "$0")/.."
PREFIXE=${PREFIXE:-base}
PODMAN=${PODMAN:-sudo podman}
FICHIER_DIGEST=${FICHIER_DIGEST:-/tmp/digest-maison}
arret() { echo "::error::$*"; exit 1; }
[[ "$PREFIXE" =~ ^base(-[a-z]+)?$ ]] || arret "Préfixe interdit : $PREFIXE"

etiquette() { echo "$PREFIXE-$(LC_ALL=C sha256sum Containerfile.base build/base/* | sha256sum | cut -c1-12)"; }
noter() { printf '%s\n' "$@" >> "${GITHUB_ENV:-/dev/null}"; }

# 0 : téléchargée ; 3 : le registre répond qu'elle n'existe pas ; 1 : injoignable (échec, jamais « absente » par erreur)
prendre() {
  local essai sortie
  for essai in 1 2 3; do
    if sortie=$($PODMAN pull -q "$1" 2>&1); then return 0; fi
    echo "$sortie"
    if grep -qiE 'manifest unknown|name unknown' <<<"$sortie"; then return 3; fi
    echo "::warning::Injoignable (essai $essai sur 3) : $1"; sleep $((essai * 20))
  done
  return 1
}

chercher() {
  local ref rc=0
  ref="$IMAGE:$(etiquette)"
  prendre "$ref" || rc=$?
  case $rc in
    0) noter "MAISON=$ref" "MAISON_ETAT=publiee" "MAISON_DIGEST=$($PODMAN image inspect --format '{{.Digest}}' "$ref")"
       echo "Base maison déjà publiée : $ref" ;;
    3) noter "MAISON=$ref" "MAISON_ETAT=absente"; echo "Base maison à construire : $ref" ;;
    *) arret "Registre injoignable : construction arrêtée ($ref)" ;;
  esac
}

construire() {
  local ref source sources
  ref="$IMAGE:$(etiquette)"
  mapfile -t sources < <(sed -nE 's/^ARG (BASE|AKMODS)=//p' Containerfile.base)
  [[ ${#sources[@]} -ge 1 ]] || arret "Aucune base dans Containerfile.base"
  for source in "${sources[@]}"; do
    [[ "$source" =~ ^ghcr\.io/ublue-os/[a-z-]+@sha256:[0-9a-f]{64}$ ]] || arret "Source non figée ou d'une autre clé : $source"
    prendre "$source" || arret "Indisponible, construction arrêtée, rien d'autre n'est essayé : $source"
  done
  $PODMAN build --pull=missing --layers=false -f Containerfile.base \
    --label org.opencontainers.image.source="https://github.com/${GITHUB_REPOSITORY:-SmokyTwT/smoky-os-linux}" \
    --label org.opencontainers.image.title="SMOKY OS, base maison (ne pas installer)" -t "$ref" .
  $PODMAN push --digestfile "$FICHIER_DIGEST" "$ref" "docker://$ref"
  noter "MAISON_DIGEST=$(cat "$FICHIER_DIGEST")"
  echo "Base maison publiée : $ref"
}

case "${1:-}" in
  etiquette|chercher|construire) "$1" ;;
  *) arret "usage : $0 etiquette|chercher|construire" ;;
esac
