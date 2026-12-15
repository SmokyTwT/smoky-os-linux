# SMOKY OS — image système (Fedora atomique « bootc », bureau KDE Plasma / KWin, pilote NVIDIA)
# pour ASUS ROG Flow Z13 GZ301ZE + XG Mobile RTX 3080.
#
# Étape 1 : compiler smokyd/smokyctl (Rust) et lancer leurs tests.
# Étape 1 bis : compiler l'effet KWin des coins arrondis contre le KWin de la base.
# Étape 2 : partir de Kinoite + NVIDIA, ajouter les outils ASUS, l'identité SMOKY et smokyd.
#
# En local (avec podman) :  podman build -t smoky-os .
# Autre base possible     :  podman build --build-arg BASE=ghcr.io/blue-build/base-images/fedora-kinoite-nvidia:latest -t smoky-os .

ARG BASE=ghcr.io/ublue-os/kinoite-nvidia:latest

FROM docker.io/library/rust:1-bookworm AS smokyd
COPY smokyd/ /src/
WORKDIR /src
RUN cargo test --release && cargo build --release

# Étape 1 bis : effet KWin « coins arrondis », compilé ici contre le KWin de la base (voir build/coins-arrondis.sh)
FROM ${BASE} AS coins
COPY build/coins-arrondis.sh /tmp/
RUN bash /tmp/coins-arrondis.sh

FROM ${BASE}
ARG SMOKY_VERSION="locale"

COPY --from=smokyd /src/target/release/smokyd /src/target/release/smokyctl /usr/bin/
COPY --from=coins /out/ /
COPY system/ /
COPY build/build.sh build/apps.py tools/chrome-icones-tray.py /tmp/

RUN SMOKY_VERSION="${SMOKY_VERSION}" bash /tmp/build.sh && rm -f /tmp/build.sh && ostree container commit
