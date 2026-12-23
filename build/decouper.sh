#!/bin/bash
# Redécoupe l'image SMOKY en couches par paquets, entre « podman build » et tests/verifier-image.sh.
#
# Sans ça, l'image = les couches de la base + une couche SMOKY : un fichier retiré ou remplacé reste dans la base, donc
# téléchargé et gardé sur le disque du Z13. Ici, rpm-ostree relit l'arbre final et l'écrit en couches rangées par
# paquets. Le plan de découpage de l'image publiée d'avant est repris : un paquet qui ne change pas garde sa couche.
#
#   decouper.sh decouper IMAGE OUTIL REFERENCE oui|non    remplace IMAGE (podman) par sa version redécoupée
#   decouper.sh publier  IMAGE DESTINATION FICHIER        envoie IMAGE, écrit l'empreinte publiée dans FICHIER
#   decouper.sh mesurer  DESTINATION@EMPREINTE            compare avec la version publiée d'avant (informatif)
#
# OUTIL est la base maison : elle contient rpm-ostree, podman et skopeo, et elle est figée par l'empreinte de sa recette.
# Tout échec arrête la construction avant la publication ; IMAGE n'est remplacée qu'une fois tous les contrôles passés.
# Interrupteur : « non » (variable DECOUPER du dépôt GitHub) publie comme avant, sans rien d'autre à changer.
set -euo pipefail

ICI=$(cd "$(dirname "$0")" && pwd)
TRAVAIL=${SMOKY_DECOUPE:-/var/tmp/smoky-decoupe}   # sur le disque de la machine : ~20 Go le temps du redécoupage
STOCKAGE=/var/lib/containers/storage
NOM=smoky-decoupee
# Durée : 13 min 21 s pour l'image SMOKY avec le même outil sur la même machine (workflow iso du 9 déc. 2026).
# 260 couches aujourd'hui (base 259 + SMOKY), déjà acceptées par la CI, ghcr.io et le Z13 : on reste en dessous.
COUCHES=200

outil() { python3 -I "$ICI/decoupage.py" "$@"; }
etape() { echo "== $* (à $((SECONDS / 60)) min $((SECONDS % 60)) s ; libre : $(df -h --output=avail "$TRAVAIL" | tail -1 | tr -d ' '))"; }
erreur() { echo "::error::$*"; exit 1; }

manifeste() { # référence, fichier : trois essais, jamais un fichier à moitié écrit
  local essai
  for essai in 1 2 3; do
    if skopeo inspect --raw "docker://$1" > "$2.tmp"; then mv "$2.tmp" "$2"; return 0; fi
    rm -f "$2.tmp"; sleep $((essai * ${SMOKY_ATTENTE:-10}))
  done
  return 1
}

relever() { # image, fichier : empreinte de tous les fichiers, l'image montée en lecture seule
  local racine
  racine=$(podman image mount "$1")
  outil empreinte "$racine" "$2"
  podman image unmount "$1" >/dev/null
}

decouper() {
  local image=$1 base=$2 reference=$3 choix=$4 ancienne nouvelle empreinte option=() etiquette
  local etiquettes=()
  case "$choix" in oui | non) ;; *) erreur "DECOUPER doit valoir « oui » ou « non », pas « $choix »" ;; esac
  rm -rf "$TRAVAIL"; mkdir -p "$TRAVAIL/tmp"; chmod 1777 "$TRAVAIL/tmp"

  # La version publiée d'avant : référence du découpage et de la mesure
  if [[ "$choix" == non ]]; then
    manifeste "$reference" "$TRAVAIL/avant.json" || echo "::warning::$reference illisible : pas de mesure"
    echo "Redécoupage coupé (DECOUPER=non) : image publiée comme avant."; return 0
  fi
  manifeste "$reference" "$TRAVAIL/avant.json" || erreur "version publiée d'avant illisible : $reference"

  etape "Empreinte de l'image construite"
  ancienne=$(podman image inspect --format '{{.Id}}' "$image")
  podman image inspect "$image" > "$TRAVAIL/inspection.json"
  relever "$ancienne" "$TRAVAIL/fichiers-avant.json"

  if outil reperes "$TRAVAIL/avant.json"; then
    empreinte="sha256:$(sha256sum "$TRAVAIL/avant.json" | cut -d' ' -f1)"
    option=(--previous-build "docker://${reference%:*}@$empreinte")
    echo "Découpage repris de $reference ($empreinte)"
  else
    # Donnée quand même : sans elle, rpm-ostree cherche une image dans le dossier de sortie, encore vide
    option=(--previous-build "docker://$reference")
    echo "La version publiée d'avant n'est pas redécoupée : nouveau plan, le prochain téléchargement sera complet."
  fi
  while IFS= read -r etiquette; do
    if [[ -n "$etiquette" ]]; then etiquettes+=(--label "$etiquette"); fi
  done < <(outil etiquettes "$TRAVAIL/inspection.json")

  etape "Redécoupage"
  # --privileged et le stockage de podman : l'outil monte lui-même l'image (documentation de build-chunked-oci).
  # Sortie en dossier OCI, pas dans le stockage : podman y perd les annotations des couches (containers/podman#27796),
  # donc le plan que la version suivante doit reprendre.
  podman run --rm --privileged --pull=never \
    -v "$STOCKAGE:$STOCKAGE" -v "$TRAVAIL:/sortie" -v "$TRAVAIL/tmp:/var/tmp" "$base" \
    rpm-ostree compose build-chunked-oci --bootc --format-version=2 --max-layers="$COUCHES" \
    "${option[@]}" "${etiquettes[@]}" --from="$image" --output="oci:/sortie/oci:$NOM"

  etape "Contrôle de l'image redécoupée"
  outil oci "$TRAVAIL/oci" "$NOM" "$TRAVAIL"
  outil config "$TRAVAIL/inspection.json" "$TRAVAIL/oci" "$NOM"
  nouvelle=$(podman pull -q "oci:$TRAVAIL/oci:$NOM")
  [[ "$nouvelle" == "$(cat "$TRAVAIL/empreinte-config")" ]] || erreur "image relue différente de l'image écrite : $nouvelle"
  relever "$nouvelle" "$TRAVAIL/fichiers-apres.json"
  outil comparer "$TRAVAIL/fichiers-avant.json" "$TRAVAIL/fichiers-apres.json" \
    || erreur "le redécoupage a changé des fichiers : rien n'est publié"

  podman tag "$nouvelle" "$image"
  touch "$TRAVAIL/pret"
  rm -rf "$TRAVAIL/tmp" "$TRAVAIL"/fichiers-*.json
  podman rmi "$ancienne" >/dev/null || true         # place disque seulement
  etape "Image redécoupée : $image = $(cat "$TRAVAIL/empreinte-manifeste")"
  outil mesure "$TRAVAIL/avant.json" "$TRAVAIL/apres.json"
}

publier() {
  local image=$1 destination=$2 fichier=$3
  # Rien n'est encore signé : « latest », « test » et la date ne sont posées que par build/publier.sh, après la signature
  [[ "$destination" =~ :candidate-[a-z]+$ ]] || erreur "étiquette provisoire attendue (candidate-…) : $destination"
  if [[ ! -e "$TRAVAIL/pret" ]]; then
    podman push --digestfile "$fichier" "$image" "docker://$destination"; return
  fi
  # L'image contrôlée par verifier-image.sh et celle du dossier OCI ont la même empreinte : c'est elle qui part, telle quelle.
  [[ "$(podman image inspect --format '{{.Id}}' "$image")" == "$(cat "$TRAVAIL/empreinte-config")" ]] \
    || erreur "$image n'est plus l'image redécoupée : rien n'est publié"
  skopeo copy --retry-times 3 --preserve-digests --digestfile "$fichier" "oci:$TRAVAIL/oci:$NOM" "docker://$destination"
  [[ "$(cat "$fichier")" == "$(cat "$TRAVAIL/empreinte-manifeste")" ]] || erreur "empreinte publiée inattendue : $(cat "$fichier")"
}

mesurer() {
  manifeste "$1" "$TRAVAIL/publiee.json"
  outil mesure "$TRAVAIL/avant.json" "$TRAVAIL/publiee.json"
}

case "${1:-}:$#" in
  decouper:5 | publier:4 | mesurer:2) "$@" ;;
  *) sed -n '2,/^set /p' "$0" | sed '$d'; exit 2 ;;
esac
