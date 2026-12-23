#!/usr/bin/python3
"""SMOKY OS — refuse une image que le Secure Boot du Z13 refuserait (lancé par build.sh, à la toute fin).

Le Z13 n'accepte que les noyaux et modules signés par une clé déjà enregistrée dans son micrologiciel (MOK) : celle
d'Universal Blue, « ublue kernel » (build/cles/ublue-noyau.pem). Une image signée par une autre clé, même valable
ailleurs, ne démarrerait pas, ou démarrerait sans carte NVIDIA. Contrôles, tous bloquants :
  1. un seul noyau dans l'image ;
  2. vmlinuz porte une signature valable de cette clé (sbverify) ;
  3. nvidia, nvidia-drm, nvidia-modeset et nvidia-uvm sont là, faits pour CE noyau, et leur signature, recalculée
     sur leur contenu (openssl), est celle de cette clé : le nom écrit dans le module ne suffit pas.
Si Universal Blue change ou ajoute une clé, la construction échoue ici : enregistrer d'abord la nouvelle clé sur le Z13
(mokutil), démarrer une fois avec, et seulement ensuite changer le certificat attendu.
"""
import argparse
import gzip
import json
import lzma
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

REPERE = b"~Module signature appended~\n"
PILOTES = ("nvidia", "nvidia-drm", "nvidia-modeset", "nvidia-uvm")      # sans eux : pas d'écran externe, pas de jeu
FACULTATIFS = ("nvidia-peermem",)


class Refus(Exception):
    pass


def lancer(*cmd):
    try:
        return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, errors="replace")
    except OSError as e:
        raise Refus(f"outil de contrôle introuvable : {cmd[0]} ({e.strerror})") from None


def empreinte(pem: Path) -> str:
    r = lancer("openssl", "x509", "-in", pem, "-noout", "-fingerprint", "-sha256")
    if r.returncode or "=" not in r.stdout:
        raise Refus(f"certificat illisible : {pem}")
    return r.stdout.split("=", 1)[1].strip().replace(":", "").lower()


def noyau_unique(modules: Path) -> str:
    noyaux = sorted(p.parent.name for p in modules.glob("*/vmlinuz"))
    if len(noyaux) != 1:
        raise Refus(f"un seul noyau attendu dans {modules}, trouvé : {', '.join(noyaux) or 'aucun'}")
    return noyaux[0]


def verifier_noyau(vmlinuz: Path, cle: Path, sbverify: str):
    r = lancer(sbverify, "--cert", cle, vmlinuz)
    if r.returncode or "Signature verification OK" not in r.stdout + r.stderr:
        liste = lancer(sbverify, "--list", vmlinuz)
        signataires = re.findall(r"subject: (.*)", liste.stdout) or ["aucune signature"]
        raise Refus(f"noyau {vmlinuz.parent.name} non signé par la clé attendue ; signé par : {' | '.join(signataires)}")


def decompresser(module: Path) -> bytes:
    brut = module.read_bytes()
    if module.suffix == ".xz":
        return lzma.decompress(brut)
    if module.suffix == ".gz":
        return gzip.decompress(brut)
    if module.suffix == ".zst":
        r = subprocess.run(["zstd", "-dcq", str(module)], capture_output=True)
        if r.returncode:
            raise Refus(f"{module.name} : décompression impossible")
        return r.stdout
    return brut


def separer(donnees: bytes, nom: str):
    """Contenu et signature d'un module : contenu | signature PKCS#7 | struct module_signature (12 octets) | repère."""
    if not donnees.endswith(REPERE):
        raise Refus(f"{nom} : module sans signature")
    fin = len(donnees) - len(REPERE) - 12
    if fin < 0:
        raise Refus(f"{nom} : signature tronquée")
    longueur = struct.unpack(">I", donnees[fin + 8:fin + 12])[0]
    if donnees[fin + 2] != 2 or not 0 < longueur <= fin:                     # 2 = PKEY_ID_PKCS7
        raise Refus(f"{nom} : signature illisible")
    return donnees[:fin - longueur], donnees[fin - longueur:fin]


def verifier_module(module: Path, noyau: str, cle: Path) -> str:
    """Vérifie un module ; renvoie sa version (vide si absente)."""
    donnees = decompresser(module)
    contenu, signature = separer(donnees, module.name)
    pour = re.search(rb"vermagic=([^ \0]+) ", contenu)
    if not pour or pour.group(1).decode(errors="replace") != noyau:
        raise Refus(f"{module.name} : fait pour le noyau {pour.group(1).decode(errors='replace') if pour else '?'}, "
                    f"l'image a {noyau}")
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "contenu").write_bytes(contenu)
        (d / "signature").write_bytes(signature)
        # -nointern : seul NOTRE certificat compte, jamais un certificat glissé dans la signature
        r = lancer("openssl", "cms", "-verify", "-binary", "-inform", "DER", "-in", d / "signature",
                   "-content", d / "contenu", "-certfile", cle, "-nointern", "-noverify", "-out", "/dev/null")
    if r.returncode:
        raise Refus(f"{module.name} : signature refusée pour la clé attendue ({(r.stderr.strip().splitlines() or ['?'])[-1]})")
    version = re.search(rb"[^a-z]version=(\d[\d.]+)\0", contenu)
    return version.group(1).decode() if version else ""


def pilotes(dossier: Path) -> dict:
    trouves = {}
    for f in sorted(dossier.rglob("*.ko*")):
        nom = f.name.split(".ko")[0].replace("_", "-")
        if nom in PILOTES + FACULTATIFS:
            if nom in trouves:
                raise Refus(f"module {nom} présent deux fois : {trouves[nom]} et {f}")
            trouves[nom] = f
    absents = [p for p in PILOTES if p not in trouves]
    if absents:
        raise Refus(f"pilote NVIDIA incomplet, absents : {', '.join(absents)}")
    return trouves


def controler(racine: Path, cle: Path, sbverify: str) -> dict:
    attendue = empreinte(cle)
    livree = racine / "etc/pki/akmods/certs/akmods-ublue.der"       # celle que « ujust enroll-secure-boot-key » enregistre
    if livree.exists():
        r = lancer("openssl", "x509", "-inform", "DER", "-in", livree, "-noout", "-fingerprint", "-sha256")
        if attendue not in r.stdout.replace(":", "").lower():
            print("ATTENTION : la base livre une autre clé que celle du Z13 (akmods-ublue.der) : rotation de clé en cours ?")
    modules = racine / "usr/lib/modules"
    noyau = noyau_unique(modules)
    verifier_noyau(modules / noyau / "vmlinuz", cle, sbverify)
    print(f"  noyau {noyau} : signé par la clé attendue")
    versions = {}
    for nom, f in pilotes(modules / noyau).items():
        versions[nom] = verifier_module(f, noyau, cle)
        print(f"  {nom} {versions[nom] or '(version inconnue)'} : signé par la clé attendue, fait pour ce noyau")
    return {"noyau": noyau, "nvidia": versions["nvidia"], "cle_sha256": attendue}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--racine", type=Path, default=Path("/"))
    p.add_argument("--cle", type=Path, required=True, help="certificat attendu (PEM)")
    p.add_argument("--sbverify", default="sbverify")
    p.add_argument("--trace", type=Path, help="fichier JSON écrit si tout est bon (noyau, pilote, empreinte de la clé)")
    a = p.parse_args()
    try:
        bilan = controler(a.racine, a.cle, a.sbverify)
    except Refus as e:
        print(f"ERREUR : IMAGE REFUSÉE (Secure Boot du Z13) : {e}", file=sys.stderr)
        return 1
    if a.trace:
        a.trace.write_text(json.dumps(bilan) + "\n")
    print("SMOKY : noyau et pilote NVIDIA signés par la clé enregistrée dans le Z13")
    return 0


if __name__ == "__main__":
    sys.exit(main())
