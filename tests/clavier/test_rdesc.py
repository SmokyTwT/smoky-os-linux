"""Clavier Inateck KB01105 : réparation du descripteur HID coupé à 512 octets.
La logique (system/usr/src/smoky-hid-bpf/rdesc_tronque.h) est la même que dans le programme HID-BPF ;
ici elle est compilée avec gcc et vérifiée sur un faux descripteur clavier + pavé tactile coupé comme
celui du Z13 (« item fetching failed at offset 509/512 »).
    python3 -m unittest discover -s tests/clavier
"""
import os, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = Path(os.environ.get("SMOKY_HID_BPF_SRC", ROOT / "system/usr/src/smoky-hid-bpf"))
OBJ = Path(os.environ.get("SMOKY_HID_BPF_OBJ", ROOT / "system/usr/lib/firmware/hid/bpf/smoky-inateck-kb01105.bpf.o"))

HARNAIS = r'''
#include <stdio.h>
#ifndef __always_inline
#define __always_inline inline __attribute__((always_inline))
#endif
#include "rdesc_tronque.h"
int main(void) {
    static unsigned char d[RDESC_MAX + 64];
    unsigned int n = 0, x;
    while (n < RDESC_MAX && scanf("%2x", &x) == 1) d[n++] = (unsigned char)x;
    int r = inateck_mode_souris(d, n);
    if (!r) r = rdesc_reparer(d, n, 1);
    printf("%d\n", r);
    for (int i = 0; i < (r ? r : (int)n); i++) printf("%02x", d[i]);
    printf("\n");
    return 0;
}
'''


def clavier_et_pave(cible=600):
    """Descripteur plausible : clavier, multimédia, pavé tactile (collections imbriquées), puis
    rapports constructeur jusqu'à dépasser 512 octets (comme une report map BLE trop longue)."""
    clavier = bytes.fromhex(
        "05010906a1018501050719e029e71500250175019508810295017508810195057501"
        "05081901290591029501750391019506750815002565050719002965810" "0c0")
    multimedia = bytes.fromhex("050c0901a1018502150025017501950309e909ea09e28102950581 01c0".replace(" ", ""))
    pave = bytes.fromhex(
        "050d0905a1018503 0922a102 0942 15002501 75019501 8102 0951 7507 9501 8102"
        " 0501 0930 0931 150026ff0f 7510 9502 8102 c0"
        " 050d 0956 1500 27ffff0000 7520 9501 8102"
        " 0954 2505 7508 9501 8102 c0".replace(" ", ""))
    d = bytearray(clavier + multimedia + pave)
    # rapports constructeur : Usage Page vendeur, collection d'application, éléments 4 octets
    d += bytes.fromhex("0600ff0901a1018510")
    while len(d) < cible:
        d += bytes.fromhex("0a0100 15002700ffff00 75089501b102".replace(" ", ""))
    d += bytes.fromhex("c0")
    return bytes(d)


def couper_comme_le_z13(d, taille=512, offset_coupe=509):
    """Garde le début réaliste, remplit jusqu'à 509, puis place un élément à 4 octets de données :
    il ne reste que 3 octets, le noyau échoue exactement comme sur le Z13."""
    tete = d[:d.index(bytes.fromhex("0600ff0901a1018510")) + 9]
    corps = bytearray(tete)
    while len(corps) < offset_coupe:
        corps += bytes.fromhex("7508") if offset_coupe - len(corps) >= 2 else bytes.fromhex("34")
    corps += bytes.fromhex("27ffff0000")           # Logical Maximum, 4 octets de données : coupé
    corps += bytes.fromhex("750895018102c0")
    return bytes(corps[:taille])


def items(d):
    """Lecture façon noyau (hid_parser) : None si un élément est coupé ou les collections déséquilibrées."""
    i, prof = 0, 0
    while i < len(d):
        b = d[i]
        if b == 0xFE:
            if i + 2 >= len(d):
                return None
            i += 3 + d[i + 1]
        else:
            t = b & 3
            i += 1 + (4 if t == 3 else t)
        if i > len(d):
            return None
        if b & 0xFC == 0xA0:
            prof += 1
        elif b & 0xFC == 0xC0:
            prof -= 1
            if prof < 0:
                return None
    return prof


@unittest.skipUnless(shutil.which("gcc") or shutil.which("cc"), "compilateur C absent")
class Reparation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        (cls.dir / "h.c").write_text(HARNAIS)
        cc = shutil.which("gcc") or shutil.which("cc")
        subprocess.run([cc, "-O2", "-I", str(SRC), "-o", str(cls.dir / "h"), str(cls.dir / "h.c")], check=True)

    def reparer(self, d):
        r = subprocess.run([str(self.dir / "h")], input=d.hex(), capture_output=True, text=True, check=True)
        taille, hexa = r.stdout.split("\n")[:2]
        return int(taille), bytes.fromhex(hexa)

    def test_coupe_comme_le_z13(self):
        d = couper_comme_le_z13(clavier_et_pave())
        self.assertEqual(len(d), 512)
        self.assertIsNone(items(d), "le faux descripteur doit être coupé comme celui du Z13")
        taille, rep = self.reparer(d)
        self.assertGreater(taille, 0)
        self.assertEqual(items(rep), 0, "réparé : éléments complets et collections fermées")
        self.assertEqual(rep[:509], d[:509], "rien n'est changé avant la coupure")
        self.assertEqual(set(rep[509:]), {0xC0})

    def test_clavier_garde_ses_touches(self):
        d = couper_comme_le_z13(clavier_et_pave())
        _, rep = self.reparer(d)
        clavier = bytes.fromhex("05010906a101")      # Generic Desktop / Keyboard / Application
        self.assertTrue(rep.startswith(clavier))

    def test_descripteur_complet_intouche(self):
        d = clavier_et_pave(300)
        self.assertEqual(items(d), 0)
        taille, rep = self.reparer(d)
        self.assertEqual(taille, 0)
        self.assertEqual(rep, d)

    def test_element_long_coupe(self):
        d = bytes.fromhex("05010906a101") + bytes.fromhex("fe0a01") + bytes(4)   # élément long de 10 octets coupé
        taille, rep = self.reparer(d)
        self.assertEqual(rep, bytes.fromhex("05010906a101c0"))

    def test_vrai_inateck_mode_souris(self):
        """Vrai descripteur du KB01105 (relevé sur le Z13) : pavé de précision incomplet retiré,
        clavier, multimédia et souris gardés, collections équilibrées."""
        d = bytes.fromhex((Path(__file__).parent / "inateck-kb01105-512.hex").read_text().strip())
        self.assertEqual(len(d), 512)
        self.assertIsNone(items(d))
        taille, rep = self.reparer(d)
        self.assertEqual(taille, 231)
        self.assertEqual(items(rep), 0)
        self.assertIn(bytes.fromhex("05010906a1018501"), rep)      # clavier
        self.assertIn(bytes.fromhex("05010902a1018502"), rep)      # souris (le pavé en mode souris)
        self.assertNotIn(bytes.fromhex("050d0905"), rep)           # pavé de précision incomplet retiré

    def test_vide(self):
        self.assertEqual(self.reparer(b"")[0], 0)


class Regle(unittest.TestCase):
    """La règle udev doit donner à udev-hid-bpf le vrai chemin du clavier. « $sys_path » n'existe pas
    pour udev (il lit « $sys » puis « _path » → « /sys_path ») : c'est ce qui a empêché le correctif
    de se charger sur le Z13 en 0.41."""
    REGLE = Path(os.environ.get("SMOKY_REGLE_INATECK", ROOT / "system/usr/lib/udev/rules.d/82-smoky-inateck.rules"))

    def test_chemin_du_peripherique(self):
        r = self.REGLE.read_text()
        self.assertNotIn("$sys_path", r)
        self.assertIn("$sys$devpath", r)
        import re
        for var in re.findall(r"\$([a-z_]+)", r):
            self.assertIn(var, {"sys", "devpath", "kernel", "env", "attr", "driver", "name", "id", "number", "major", "minor", "result", "parent", "links", "root", "devnode", "tempnode"},
                          f"substitution udev inconnue : ${var}")


class Objet(unittest.TestCase):
    def test_objet_bpf_present(self):
        o = OBJ.read_bytes()
        self.assertEqual(o[:4], b"\x7fELF")
        for s in (b"struct_ops/hid_rdesc_fixup", b".struct_ops.link", b".hid_bpf_config", b".BTF", b"GPL"):
            self.assertIn(s, o)


if __name__ == "__main__":
    unittest.main()
