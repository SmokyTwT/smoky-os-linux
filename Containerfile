# SMOKY OS — image système (Fedora atomique « bootc », bureau KDE Plasma / KWin, pilote NVIDIA)
# pour ASUS ROG Flow Z13 GZ301ZE + XG Mobile RTX 3080.
#
# Étape 1 : compiler smokyd/smokyctl (Rust) et lancer leurs tests.
# Étape 1 (suite) : compiler SMOKY Musique, SMOKY Jeux et le service de session (Rust : socle/, musique/, jeux/, session/), à part : smokyd reste sans dépendance externe.
# Étape 1 bis : compiler l'effet KWin des coins arrondis contre le KWin de la base.
# Étape 1 ter : sbverify, pour refuser à la fin une image que le Secure Boot du Z13 refuserait (build/signatures.py).
# Étape 2 : partir de la base « maison », ajouter les outils ASUS, l'identité SMOKY et smokyd.
#
# La base (Kinoite + NVIDIA + correctifs de Fedora) est construite à part et rarement : Containerfile.base, build/maison.sh.
# En local (avec podman) :  podman build -f Containerfile.base -t localhost/smoky-base:maison . && podman build -t smoky-os .
ARG BASE_MAISON=localhost/smoky-base:maison

FROM docker.io/library/rust:1-bookworm AS smokyd
COPY smokyd/ /src/
WORKDIR /src
RUN cargo test --release && cargo build --release

# Applis Rust à fenêtre (Musique, Jeux, Moniteur, Budget, Fichiers, NAS, Visionneuse, Planner) : une seule compilation, versions figées par Cargo.lock (librespot à un commit précis) ;
# leurs tests passent dans la CI, job « applis-rust ». smokyd n'est ici qu'une bibliothèque pour Jeux, Moniteur et Planner.
# libpulse, xkbcommon et fontconfig servent à la compilation ici, et à l'exécution dans l'image (vérifiées par tests/verifier-image.sh).
FROM docker.io/library/rust:1-bookworm AS applis
RUN apt-get update -q && apt-get install -y -q --no-install-recommends libpulse-dev libxkbcommon-dev libfontconfig-dev pkg-config
COPY Cargo.toml Cargo.lock /src/
COPY smokyd/ /src/smokyd/
COPY socle/ /src/socle/
COPY musique/ /src/musique/
COPY jeux/ /src/jeux/
COPY session/ /src/session/
COPY moniteur/ /src/moniteur/
COPY helper/ /src/helper/
COPY budget/ /src/budget/
COPY bureau/ /src/bureau/
COPY planner/ /src/planner/
COPY campus/ /src/campus/
COPY fichiers/ /src/fichiers/
COPY nas/ /src/nas/
COPY visionneuse/ /src/visionneuse/
COPY system/usr/share/icons/hicolor/scalable/apps/smoky-*.svg /src/system/usr/share/icons/hicolor/scalable/apps/
WORKDIR /src
RUN cargo build --release --locked

# Étape 1 bis : effet KWin « coins arrondis », compilé ici contre le KWin de la base mise à jour (voir build/coins-arrondis.sh)
FROM ${BASE_MAISON} AS coins
COPY build/coins-arrondis.sh /tmp/
RUN bash /tmp/coins-arrondis.sh

# Étape 1 ter : seul le programme sbverify passe dans l'image finale, le temps du contrôle (/tmp, vidé par build.sh)
FROM ${BASE_MAISON} AS outils
RUN dnf5 -y install sbsigntools && install -D -m 0755 "$(command -v sbverify)" /out/sbverify

FROM ${BASE_MAISON}
ARG SMOKY_VERSION="locale"

COPY --from=smokyd /src/target/release/smokyd /src/target/release/smokyctl /src/target/release/smoky-jeu /src/target/release/smoky-lanceur /usr/bin/
COPY --from=applis /src/target/release/smoky-musique /src/target/release/smoky-jeux /src/target/release/smoky-moniteur /src/target/release/smoky-budget /src/target/release/smoky-fichiers /src/target/release/smoky-nas /src/target/release/smoky-visionneuse /src/target/release/smoky-planner /src/target/release/smoky-campus /src/target/release/smoky-helper /src/target/release/smoky-session /src/target/release/smoky-bureau /usr/bin/
COPY --from=coins /out/ /
COPY system/ /
COPY --from=outils /out/sbverify /tmp/
COPY build/build.sh build/apps.py build/signatures.py build/cles/ublue-noyau.pem build/base/maj-paquets.sh /tmp/

RUN SMOKY_VERSION="${SMOKY_VERSION}" bash /tmp/build.sh && rm -f /tmp/build.sh && ostree container commit
