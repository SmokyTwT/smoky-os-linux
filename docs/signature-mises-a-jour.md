# Exiger la signature des mises à jour (plan, **rien n'est activé**)

Décision de Smoky : aujourd'hui l'image est signée, mais le Z13 ne le vérifie pas (`diag`, rubrique Sécurité :
« signature exigée : NON »). Il fait confiance à HTTPS et au compte GitHub. Ce document dit comment l'exiger sans risquer
de bloquer les mises à jour, et ce qui empêche de le faire aujourd'hui.

## Ce qui bloque aujourd'hui

La CI signe **sans clé** (Sigstore, identité du workflow GitHub). C'est vérifiable avec `cosign verify`, mais **pas par
`bootc upgrade`** : la règle `sigstoreSigned` de `/etc/containers/policy.json` compare une **adresse e-mail**
(`subjectEmail`, obligatoire), alors que le certificat d'un workflow GitHub contient une **URL**
(containers/image, `signature/fulcio_cert.go`, relu le 22 déc. 2026). Exiger la signature actuelle refuserait donc
toutes les mises à jour. Il faut ajouter une signature **avec clé**, comme Universal Blue.

## Étapes, dans cet ordre

1. **Clé** (Smoky, une fois) : `skopeo generate-sigstore-key --output-prefix smoky-os` (`cosign` n'est plus dans l'image
   depuis la v1.20). `smoky-os.private` et son mot de passe vont dans les secrets du dépôt
   GitHub (`COSIGN_PRIVATE_KEY`, `COSIGN_PASSWORD`) **et** dans une copie hors ligne ; jamais dans le dépôt. En faire deux :
   la seconde, gardée hors ligne, sert de secours (`keyPaths` accepte les deux clés publiques).
2. **CI** : signer aussi avec la clé (`cosign sign --key env://COSIGN_PRIVATE_KEY`), au format « attachments » (étiquette
   `sha256-….sig`), le seul que lit `use-sigstore-attachments`. La signature sans clé reste. Cette étape devient
   obligatoire (sans `continue-on-error`) : une image publiée non signée serait refusée par le Z13.
3. **Image, sans effet** : clés publiques dans `/etc/pki/containers/smoky-os.pub` et `smoky-os-secours.pub`, et
   `/etc/containers/registries.d/smoky-os.yaml` (`docker: ghcr.io/smokytwt/smoky-os-linux: use-sigstore-attachments: true`).
4. **Essai sans risque sur le Z13**, avec une politique à part (rien n'est installé) :
   `skopeo copy --policy essai.json docker://ghcr.io/smokytwt/smoky-os-linux:latest dir:/var/tmp/essai`
   doit réussir, et échouer avec une autre clé ou avec une image d'avant l'étape 2.
5. **Activation, après accord de Smoky** et au moins deux versions signées : la règle ci-dessous dans le
   `policy.json` de l'image. Le `default` et les autres règles de la base ne changent pas.

```json
"ghcr.io/smokytwt/smoky-os-linux": [{ "type": "sigstoreSigned",
  "keyPaths": ["/etc/pki/containers/smoky-os.pub", "/etc/pki/containers/smoky-os-secours.pub"],
  "signedIdentity": { "type": "matchRepository" } }]
```

Si `policy.json` a déjà été modifié sur le Z13, ostree garde cette version : la règle n'arriverait pas. `diag` le montre
(il lit le fichier réellement utilisé).

## Si une mise à jour est refusée

Le système installé continue de démarrer : seule la mise à jour échoue. `diag` dit si la lecture des signatures n'est pas
activée. Retour arrière : choisir la version précédente au démarrage (son `/etc` revient avec elle), ou retirer la règle de
`/etc/containers/policy.json`. Clé perdue : signer avec la clé de secours. Clé volée : la retirer de `keyPaths`
**dans une image signée avec l'autre**, puis changer le secret GitHub.
