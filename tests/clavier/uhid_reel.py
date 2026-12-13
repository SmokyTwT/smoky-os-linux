"""Test sur un vrai noyau (CI, conteneur privilégié) : un faux clavier Inateck KB01105 créé par uhid,
avec un descripteur coupé à 512 octets comme celui du Z13.
  1. sans correctif : le noyau le refuse (aucun pilote), comme sur le Z13 ;
  2. udev-hid-bpf charge smoky-inateck-kb01105.bpf.o : le clavier reçoit un pilote.
Si le noyau de la machine de test n'a pas HID-BPF (struct_ops) ou pas /dev/uhid : « non testable », code 0.
    sudo python3 tests/clavier/uhid_reel.py
"""
import glob, os, struct, subprocess, sys, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rdesc import clavier_et_pave, couper_comme_le_z13  # noqa: E402

OBJ = os.environ.get("SMOKY_HID_BPF_OBJ", "/usr/lib/firmware/hid/bpf/smoky-inateck-kb01105.bpf.o")
UHID_DESTROY, UHID_CREATE2 = 1, 11
UHID_GET_REPORT, UHID_GET_REPORT_REPLY, UHID_SET_REPORT, UHID_SET_REPORT_REPLY = 9, 10, 13, 14
EV_SIZE = 4 + 4372


def non_testable(pourquoi):
    print(f"NON TESTABLE : {pourquoi}")
    sys.exit(0)


def creer(fd, rdesc):
    nom = b"Inateck KB01105 (test SMOKY)"
    req = struct.pack("<I128s64s64sHHIIII", UHID_CREATE2, nom, b"", b"", len(rdesc), 0x05, 0x3373, 0x7713, 1, 0)
    req += rdesc.ljust(4096, b"\0")
    os.write(fd, req.ljust(EV_SIZE, b"\0"))


def repondre(fd, stop):
    """Répond « erreur » aux demandes de rapport du pilote, pour qu'il n'attende pas 5 s."""
    while not stop.is_set():
        try:
            ev = os.read(fd, EV_SIZE)
        except BlockingIOError:
            time.sleep(0.02)
            continue
        except OSError:
            return
        if len(ev) < 8:
            continue
        typ, ident = struct.unpack_from("<II", ev)
        if typ == UHID_GET_REPORT:
            os.write(fd, struct.pack("<IIHH", UHID_GET_REPORT_REPLY, ident, 5, 0).ljust(EV_SIZE, b"\0"))
        elif typ == UHID_SET_REPORT:
            os.write(fd, struct.pack("<IIH", UHID_SET_REPORT_REPLY, ident, 5).ljust(EV_SIZE, b"\0"))


def appareil(attente=10):
    fin = time.time() + attente
    while time.time() < fin:
        trouves = glob.glob("/sys/bus/hid/devices/0005:3373:7713.*")
        if trouves:
            return trouves[-1]
        time.sleep(0.1)
    return None


def pilote(chemin):
    lien = Path(chemin, "driver")
    return os.path.basename(os.readlink(lien)) if lien.is_symlink() else None


def main():
    if not os.path.exists("/dev/uhid"):
        non_testable("/dev/uhid absent (module uhid)")
    btf = Path("/sys/kernel/btf/vmlinux")
    if not btf.exists() or b"hid_bpf_ops" not in btf.read_bytes():
        non_testable("ce noyau n'a pas HID-BPF en struct_ops (Linux 6.11 et plus)")
    if not Path(OBJ).exists():
        print(f"ÉCHEC : {OBJ} absent")
        return 1
    vrai = Path(__file__).resolve().parent / "inateck-kb01105-512.hex"
    rdesc = bytes.fromhex(vrai.read_text().strip()) if vrai.exists() else couper_comme_le_z13(clavier_et_pave())
    fd = os.open("/dev/uhid", os.O_RDWR | os.O_NONBLOCK)
    stop = threading.Event()
    threading.Thread(target=repondre, args=(fd, stop), daemon=True).start()
    code = 1
    try:
        creer(fd, rdesc)
        dev = appareil()
        if not dev:
            print("ÉCHEC : le faux clavier n'apparaît pas")
            return 1
        time.sleep(1.5)
        avant = pilote(dev)
        print(f"sans correctif : pilote={avant or 'AUCUN'}  (attendu : AUCUN, comme sur le Z13)")
        # journal détaillé (journal du vérificateur du noyau) si l'outil le permet
        r = subprocess.run(["udev-hid-bpf", "--debug", "add", dev, OBJ], capture_output=True, text=True, timeout=60)
        if "unexpected argument" in r.stderr or "unrecognized" in r.stderr:
            r = subprocess.run(["udev-hid-bpf", "add", dev, OBJ], capture_output=True, text=True, timeout=60)
        sortie = (r.stdout + r.stderr).strip()
        print(sortie[-1500:])
        fin = time.time() + 10
        apres = None
        while time.time() < fin:
            dev2 = appareil(1) or dev
            apres = pilote(dev2)
            if apres:
                break
            time.sleep(0.2)
        taille = len(Path(dev2, "report_descriptor").read_bytes()) if Path(dev2, "report_descriptor").exists() else -1
        print(f"avec correctif : pilote={apres or 'AUCUN'}  descripteur={taille} octets")
        noms = sorted(Path(p).read_text().strip() for p in glob.glob(dev2 + "/input/input*/name"))
        print("périphériques créés : " + ", ".join(noms))
        if avant is None and apres:
            print("OK : le descripteur coupé est réparé et le clavier reçoit un pilote")
            code = 0 if not vrai.exists() or any("Mouse" in n for n in noms) else 1
            if code:
                print("ÉCHEC : pas de souris (le pavé tactile ne marcherait pas)")
        elif avant:
            print("NON CONCLUANT : ce noyau accepte déjà le descripteur coupé")
            code = 0
        else:
            print("ÉCHEC : toujours aucun pilote après le correctif")
            print(sortie[-6000:])
            print(subprocess.run(["udev-hid-bpf", "--help"], capture_output=True, text=True).stdout[:800])
        subprocess.run(["udev-hid-bpf", "remove", dev2], capture_output=True, timeout=30)
    finally:
        try:
            os.write(fd, struct.pack("<I", UHID_DESTROY).ljust(EV_SIZE, b"\0"))
        except OSError:
            pass
        stop.set()
        os.close(fd)
    return code


if __name__ == "__main__":
    sys.exit(main())
