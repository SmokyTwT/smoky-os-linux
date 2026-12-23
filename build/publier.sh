#!/bin/bash
# Signature et étiquettes de l'image SMOKY : « latest » n'est posée que sur une empreinte signée et vérifiée.
# L'image est déjà sur ghcr.io sous une étiquette provisoire (candidate-…, build/decouper.sh publier). Un échec ici arrête la
# construction : « latest » garde l'image d'avant, le Z13 sa version. Relancer : gh run rerun --failed.
#
#   publier.sh signer    IMAGE@EMPREINTE               signe (Sigstore, sans clé) puis relit la signature
#   publier.sh etiqueter IMAGE EMPREINTE ÉTIQUETTE…    revérifie la signature, puis pose les étiquettes, dans l'ordre donné
#   publier.sh verifiee  IMAGE:ÉTIQUETTE               affiche IMAGE@EMPREINTE si elle est signée (iso.yml)
#
# IDENTITE : le workflow et la branche qui doivent avoir signé ; par défaut, l'exécution en cours. Une image signée depuis
# une branche d'essai ne peut donc pas devenir « latest ».
set -euo pipefail
SKOPEO=${SKOPEO:-sudo skopeo}             # « podman login » est fait en root dans les workflows
ATTENTE=${SMOKY_ATTENTE:-15}              # secondes avant le 2e essai, doublées ensuite : 15, 30, 60, 120
IDENTITE=${IDENTITE:-https://github.com/${GITHUB_WORKFLOW_REF:-}}
erreur() { echo "::error::$*" >&2; exit 1; }

verifier() {
  timeout 120 cosign verify "$1" --certificate-identity "$IDENTITE" \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com >/dev/null
}

essayer() { # commande… : cinq essais (Sigstore ou ghcr.io momentanément injoignable)
  local essai pause=$ATTENTE
  for essai in 1 2 3 4 5; do
    if "$@"; then return 0; fi
    [[ $essai -lt 5 ]] || return 1
    echo "::warning::$1 : essai $essai sur 5 raté, nouvel essai dans $pause s" >&2
    sleep "$pause"; pause=$((pause * 2))
  done
}

empreinte() { # référence : celle du manifeste que le registre donne maintenant
  local manifeste
  manifeste=$(mktemp)
  # shellcheck disable=SC2086  # SKOPEO vaut « sudo skopeo » : deux mots
  $SKOPEO inspect --retry-times 3 --raw "docker://$1" > "$manifeste" || { rm -f "$manifeste"; return 1; }
  echo "sha256:$(sha256sum "$manifeste" | cut -d' ' -f1)"
  rm -f "$manifeste"
}

signer_et_relire() { timeout 120 cosign sign --yes "$1" && verifier "$1"; }

signer() {
  [[ "$1" =~ @sha256:[0-9a-f]{64}$ ]] || erreur "une image se signe par son empreinte : $1"
  essayer signer_et_relire "$1" || erreur "image non signée : aucune étiquette posée, « latest » reste sur l'image d'avant ($1)"
  echo "Signée et vérifiée : $1"
}

etiqueter() {
  local image=$1 attendue=$2 etiquette lue
  shift 2
  [[ "$attendue" =~ ^sha256:[0-9a-f]{64}$ ]] || erreur "empreinte illisible : $attendue"
  for etiquette in "$@"; do
    [[ "$etiquette" =~ ^(latest|test|[0-9]{8})$ ]] || erreur "étiquette inattendue : $etiquette"
  done
  essayer verifier "$image@$attendue" || erreur "signature non vérifiée, aucune étiquette posée : $image@$attendue"
  lue=$(empreinte "$image@$attendue") || erreur "image illisible sur le registre, aucune étiquette posée"
  [[ "$lue" == "$attendue" ]] || erreur "le registre donne une autre image ($lue), aucune étiquette posée"
  for etiquette in "$@"; do
    # Même dépôt : les couches y sont déjà, seul le manifeste est écrit sous le nouveau nom, octet pour octet
    # shellcheck disable=SC2086
    $SKOPEO copy -q --retry-times 3 --preserve-digests "docker://$image@$attendue" "docker://$image:$etiquette"
    lue=$(empreinte "$image:$etiquette") || erreur "$image:$etiquette illisible après publication"
    [[ "$lue" == "$attendue" ]] || erreur "$image:$etiquette donne $lue au lieu de $attendue"
    echo "Publiée : $image:$etiquette = $attendue"
  done
}

verifiee() {
  local ref
  ref=$(empreinte "$1") || erreur "image illisible : $1"
  ref="${1%:*}@$ref"
  essayer verifier "$ref" || erreur "signature non vérifiée : $ref (signataire attendu : $IDENTITE)"
  echo "$ref"
}

case "${1:-}:$#" in
  signer:2 | verifiee:2 | etiqueter:[4-9]) "$@" ;;
  *) sed -n '2,/^set /p' "$0" | sed '$d'; exit 2 ;;
esac
