# SMOKY OS — image système (Fedora atomique « bootc », bureau KDE Plasma / KWin, pilote NVIDIA)
# pour ASUS ROG Flow Z13 GZ301ZE + XG Mobile RTX 3080.
#
# Étape 1 : compiler smokyd/smokyctl (Rust) et lancer leurs tests.
# Étape 1 bis : compiler l'effet KWin des coins arrondis contre le KWin de la base.
# Étape 1 ter : sbverify, pour refuser à la fin une image que le Secure Boot du Z13 refuserait (build/signatures.py).
# Étape 2 : partir de Kinoite + NVIDIA, ajouter les outils ASUS, l'identité SMOKY et smokyd.
#
# En local (avec podman) :  podman build -t smoky-os .
#
# Une seule base, figée par son empreinte (kinoite-nvidia:latest du 7 nov. 2026, la dernière publiée ; noyau 7.2.15) :
# la même ligne que dans .github/workflows/build.yml (vérifié par tests/maj). Pas de base de secours : BlueBuild signe
# le noyau et les modules avec SA clé, que le Z13 ne connaît pas (Secure Boot).
ARG BASE=ghcr.io/ublue-os/kinoite-nvidia@sha256:64e88b062afef86b16f3b4a42a99ae6b4089170e93118a96fa7797b4d3a71df0

FROM docker.io/library/rust:1-bookworm AS smokyd
COPY smokyd/ /src/
WORKDIR /src
RUN cargo test --release && cargo build --release

# Étape 1 bis : effet KWin « coins arrondis », compilé ici contre le KWin de la base (voir build/coins-arrondis.sh)
FROM ${BASE} AS coins
COPY build/coins-arrondis.sh /tmp/
RUN bash /tmp/coins-arrondis.sh

# Étape 1 ter : seul le programme sbverify passe dans l'image finale, le temps du contrôle (/tmp, vidé par build.sh)
FROM ${BASE} AS outils
RUN dnf5 -y install sbsigntools && install -D -m 0755 "$(command -v sbverify)" /out/sbverify

FROM ${BASE}
ARG SMOKY_VERSION="locale"

COPY --from=smokyd /src/target/release/smokyd /src/target/release/smokyctl /usr/bin/
COPY --from=coins /out/ /
COPY system/ /
COPY --from=outils /out/sbverify /tmp/
COPY build/build.sh build/apps.py build/signatures.py build/cles/ublue-noyau.pem /tmp/

RUN SMOKY_VERSION="${SMOKY_VERSION}" bash /tmp/build.sh && rm -f /tmp/build.sh && ostree container commit
