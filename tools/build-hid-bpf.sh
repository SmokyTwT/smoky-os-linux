#!/bin/sh
# Compile les correctifs HID-BPF de SMOKY OS (objets rangés dans le dépôt, chargés par udev-hid-bpf).
#   tools/build-hid-bpf.sh
set -eu
cd "$(dirname "$0")/.."
src=system/usr/src/smoky-hid-bpf
out=system/usr/lib/firmware/hid/bpf
mkdir -p "$out"
for f in "$src"/*.bpf.c; do
  o="$out/$(basename "${f%.c}").o"
  clang -O2 -g -target bpf -mcpu=v3 -Wall -Werror -I"$src" -c "$f" -o "$o"
  llvm-strip -g --keep-section=.BTF --keep-section=.BTF.ext "$o" 2>/dev/null || true
  echo "$o"
done
