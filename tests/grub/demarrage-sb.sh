#!/bin/bash
# Menu de démarrage SMOKY avec le vrai shim + GRUB signés de Fedora (tirés de l'image) et le démarrage
# sécurisé activé (OVMF aux clés Microsoft), comme sur le Z13. Capture d'écran du menu.
#   tests/grub/demarrage-sb.sh <image> <dossier de sortie>
# À lancer sur la machine de CI (qemu-system-x86, ovmf). Informatif : ne bloque jamais la publication.
set -u
IMG=$1; OUT=$2
mkdir -p "$OUT"; W=$(mktemp -d)
c=$(sudo podman create "$IMG") || exit 0
sudo podman cp "$c:/usr/lib/bootupd/updates/EFI" "$W/EFI-image" 2>/dev/null \
  || sudo podman cp "$c:/usr/lib/efi" "$W/EFI-image" 2>/dev/null
sudo podman cp "$c:/usr/share/smoky/grub" "$W/smoky-grub"
sudo podman rm "$c" >/dev/null
sudo chown -R "$(id -u)" "$W"
shim=$(find "$W/EFI-image" -iname 'shimx64.efi' | head -1)
grub=$(find "$W/EFI-image" -iname 'grubx64.efi' | head -1)
echo "shim : ${shim#$W/}"; echo "grub : ${grub#$W/}"
if [[ -z "$shim" || -z "$grub" ]]; then echo "NON TESTABLE : shim ou grub introuvable dans l'image"; exit 0; fi
E=$W/esp/EFI
mkdir -p "$E/BOOT" "$E/fedora/themes"
cp "$shim" "$E/BOOT/BOOTX64.EFI"; cp "$grub" "$E/BOOT/grubx64.efi"
cp "$shim" "$E/fedora/shimx64.efi"; cp "$grub" "$E/fedora/grubx64.efi"
cp -r "$W/smoky-grub/themes/smoky" "$E/fedora/themes/"
ls "$E/fedora/themes/smoky"
for d in "$E/BOOT" "$E/fedora"; do
  { echo 'set timeout=-1'
    echo 'set prefix=($root)/EFI/fedora'
    echo "menuentry 'SMOKY OS 0.40 (ostree:0)' { true }"
    echo "menuentry 'SMOKY OS 0.39 (ostree:1)' { true }"
    sed 's/^set timeout=3$//' "$W/smoky-grub/custom.cfg"
  } > "$d/grub.cfg"
done
CODE=/usr/share/OVMF/OVMF_CODE_4M.ms.fd; VARS=/usr/share/OVMF/OVMF_VARS_4M.ms.fd
[[ -f $CODE ]] || CODE=/usr/share/OVMF/OVMF_CODE_4M.secboot.fd
cp "$VARS" "$W/vars.fd"
KVM=""; [[ -w /dev/kvm ]] && KVM="-enable-kvm -cpu host"
echo "accélération : ${KVM:-aucune (lent)}"
qemu-system-x86_64 -machine q35,smm=on -global driver=cfi.pflash01,property=secure,value=on $KVM \
  -m 1024 -display none -vga std \
  -drive if=pflash,format=raw,unit=0,readonly=on,file=$CODE -drive if=pflash,format=raw,unit=1,file=$W/vars.fd \
  -drive file=fat:rw:$W/esp,format=raw -monitor unix:$W/mon,server,nowait -serial file:$OUT/serie.log &
q=$!
for t in 25 50; do
  sleep 25
  python3 - "$W/mon" "$OUT/menu-$t.ppm" <<'PY'
import socket, sys, time
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); time.sleep(0.3); s.recv(4096)
s.send(("screendump %s\n" % sys.argv[2]).encode()); time.sleep(2)
PY
done
python3 - "$W/mon" <<'PY'
import socket, sys
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.send(b"quit\n")
PY
wait $q 2>/dev/null
for f in "$OUT"/*.ppm; do python3 -c "from PIL import Image; import sys; im=Image.open(sys.argv[1]); print(sys.argv[1], im.size); im.save(sys.argv[1][:-4]+'.png')" "$f" 2>/dev/null || echo "conversion impossible : $f"; done
tail -c 1500 "$OUT/serie.log" | tr -d '\033' | tail -15
# miniature lisible dans le journal de la CI (les captures complètes sont dans l'artefact)
for f in "$OUT"/menu-50.png; do
  [[ -f $f ]] && python3 -c "
import sys, io, base64
from PIL import Image
im = Image.open(sys.argv[1]).convert('RGB'); im.thumbnail((800, 500))
b = io.BytesIO(); im.save(b, 'JPEG', quality=70); print('MINIATURE ' + base64.b64encode(b.getvalue()).decode())" "$f"
done
exit 0
