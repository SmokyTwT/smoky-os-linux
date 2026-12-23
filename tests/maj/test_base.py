"""Image de base et Secure Boot : une seule base figée, et une image signée par une autre clé que celle du Z13 est refusée.

Le contrôle (build/signatures.py) tourne ici sur de faux modules signés avec de vraies clés jetables, comme le fait
Universal Blue (openssl cms -sign, puis structure module_signature). Rien de tout cela n'est dans l'image : ces tests ne
tournent que dans le dépôt.
"""
import json
import lzma
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

DEPOT = Path(__file__).resolve().parents[2]
CONTROLE = DEPOT / "build/signatures.py"
CLE_UBLUE = DEPOT / "build/cles/ublue-noyau.pem"
NOYAU = "7.2.15-200.fc44.x86_64"
PILOTES = ("nvidia", "nvidia-drm", "nvidia-modeset", "nvidia-uvm")


def openssl(*args):
    return subprocess.run(["openssl", *map(str, args)], check=True, capture_output=True, text=True).stdout


@unittest.skipUnless(CONTROLE.exists(), "dépôt absent (tests lancés dans l'image)")
class Base(unittest.TestCase):
    def test_une_seule_base_figee_et_identique_partout(self):
        workflow = (DEPOT / ".github/workflows/build.yml").read_text()
        maison = (DEPOT / "Containerfile.base").read_text()
        conteneur = (DEPOT / "Containerfile").read_text()
        bases = re.search(r"for base in (.*?); do", workflow).group(1).split()
        self.assertEqual(len(bases), 1, "une base de secours peut porter une autre clé : le Z13 ne démarrerait plus")
        self.assertRegex(bases[0], r"^ghcr\.io/ublue-os/[a-z-]+@sha256:[0-9a-f]{64}$")
        self.assertEqual(re.findall(r"(?m)^ARG BASE=(\S+)$", maison), bases)
        self.assertEqual(set(re.findall(r"(?m)^FROM (\S+)", conteneur)),              # tout part de la base mise à jour,
                         {"docker.io/library/rust:1-bookworm", "${BASE_MAISON}"})      # KWin des coins arrondis compris
        for texte in (workflow, conteneur, maison):
            for ligne in texte.splitlines():
                if "blue-build" in ligne:
                    self.fail(f"BlueBuild signe avec une autre clé : {ligne.strip()}")

    def test_le_controle_est_la_derniere_etape_avant_le_menage(self):
        build = (DEPOT / "build/build.sh").read_text()
        controle = build.index("python3 -I /tmp/signatures.py --cle /tmp/ublue-noyau.pem")
        for avant in ("dracut --no-hostonly", "python3 /tmp/apps.py", "-m compileall", "bash /tmp/maj-paquets.sh verifier"):
            self.assertLess(build.index(avant), controle)
        self.assertLess(controle, build.index("dnf5 clean all"))
        self.assertNotRegex(build[controle:].splitlines()[0], r"\|\||;|\|")            # jamais « … || true »
        conteneur = (DEPOT / "Containerfile").read_text()
        self.assertRegex(conteneur, r"(?m)^COPY build/build\.sh .*build/signatures\.py build/cles/ublue-noyau\.pem ")

    def test_cle_attendue(self):
        # certs/public_key.der d'ublue-os/akmods (KSIGN_20240711), relu le 23 déc. 2026 : la seule clé de production
        lu = openssl("x509", "-in", CLE_UBLUE, "-noout", "-serial", "-subject")
        self.assertIn("serial=7DF87AF5DEE738D9FAC2F8A38219374BE0A180A7", lu)
        self.assertRegex(lu, r"CN ?= ?ublue kernel")


@unittest.skipUnless(CONTROLE.exists() and shutil.which("openssl"), "dépôt ou openssl absent")
class Signatures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dossier = tempfile.TemporaryDirectory()
        cls.cles = Path(cls.dossier.name)
        for nom in ("z13", "autre", "tierce"):       # même nom affiché pour les deux : seul le calcul doit les distinguer
            openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-set_serial", f"0x7{len(nom)}{nom.encode().hex():0<36.36}", "-days", "2", "-subj", "/O=Essai/CN=ublue kernel",
                    "-keyout", cls.cles / f"{nom}.key", "-out", cls.cles / f"{nom}.pem")

    @classmethod
    def tearDownClass(cls):
        cls.dossier.cleanup()

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.racine = Path(d.name)
        self.noyau = self.racine / "usr/lib/modules" / NOYAU
        (self.noyau / "extra/nvidia").mkdir(parents=True)
        (self.noyau / "vmlinuz").write_text("signé par z13")
        # le vrai sbverify n'est pas partout : celui-ci accepte le noyau si son contenu nomme la clé demandée
        self.sbverify = self.racine / "sbverify"
        self.sbverify.write_text('#!/bin/bash\n[[ "$1" == --list ]] && { echo " - subject: /CN=BlueBuild"; exit 0; }\n'
                                 'grep -q "signé par $(basename "$2" .pem)" "$3" && echo "Signature verification OK"\n')
        self.sbverify.chmod(0o755)
        for nom in PILOTES:
            self.module(nom)

    def module(self, nom, cles=("z13",), noyau=NOYAU, alterer=False, signer=True):
        contenu = b"\x7fELF" + nom.encode() + b"\0version=620.70.06\0vermagic=" + noyau.encode() + b" SMP preempt \0"
        if signer:
            brut, sig = self.racine / "brut", self.racine / "sig"
            brut.write_bytes(contenu)
            signataires = [x for c in cles for x in ("-signer", self.cles / f"{c}.pem", "-inkey", self.cles / f"{c}.key")]
            openssl("cms", "-sign", *signataires, "-binary", "-in", brut, "-outform", "DER", "-out", sig,
                    "-nocerts", "-noattr", "-nosmimecap")
            s = sig.read_bytes()
            if alterer:
                contenu = contenu.replace(b"ELF", b"ELG")
            contenu += s + struct.pack(">BBBBBxxxI", 0, 0, 2, 0, 0, len(s)) + b"~Module signature appended~\n"
        (self.noyau / f"extra/nvidia/{nom}.ko.xz").write_bytes(lzma.compress(contenu))

    def controle(self):
        return subprocess.run(["python3", "-I", str(CONTROLE), "--racine", str(self.racine), "--cle", str(self.cles / "z13.pem"),
                               "--sbverify", str(self.sbverify), "--trace", str(self.racine / "trace.json")],
                              capture_output=True, text=True)

    def refusee(self, motif):
        r = self.controle()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("IMAGE REFUSÉE", r.stderr)
        self.assertRegex(r.stderr, motif)
        self.assertFalse((self.racine / "trace.json").exists())

    def test_image_attendue_acceptee(self):
        r = self.controle()
        self.assertEqual(r.returncode, 0, r.stderr)
        trace = json.loads((self.racine / "trace.json").read_text())
        self.assertEqual((trace["noyau"], trace["nvidia"]), (NOYAU, "620.70.06"))
        self.assertRegex(trace["cle_sha256"], "^[0-9a-f]{64}$")

    def test_noyau_signe_par_une_autre_cle(self):
        (self.noyau / "vmlinuz").write_text("signé par autre")
        self.refusee("non signé par la clé attendue ; signé par : /CN=BlueBuild")

    def test_module_signe_par_une_autre_cle_du_meme_nom(self):
        self.module("nvidia-uvm", cles=("autre",))
        self.refusee(r"nvidia-uvm\.ko\.xz : signature refusée")

    def test_double_signature_comme_universal_blue(self):
        """Comme le noyau : une signature valable de la clé du Z13 suffit, l'autre clé n'a pas à être connue."""
        for cles in (("z13", "autre"), ("autre", "z13")):
            for nom in PILOTES:
                self.module(nom, cles=cles)
            r = self.controle()
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_double_signature_sans_la_cle_du_z13(self):
        self.module("nvidia", cles=("autre", "tierce"))
        self.refusee(r"nvidia\.ko\.xz : signature refusée .*clé absente.*signé par : 'ublue kernel' n° .* \| 'ublue kernel' n° ")

    def test_double_signature_module_modifie(self):
        self.module("nvidia", cles=("z13", "autre"), alterer=True)
        self.refusee(r"nvidia\.ko\.xz : signature refusée .*ne correspond pas au contenu")

    def test_identite_copiee_sans_la_cle(self):
        """Émetteur et numéro du certificat du Z13 recopiés dans la signature d'une autre clé : le calcul tranche."""
        self.module("nvidia", cles=("autre",))
        f = self.noyau / "extra/nvidia/nvidia.ko.xz"
        lu = lambda c: bytes.fromhex(openssl("x509", "-in", self.cles / f"{c}.pem", "-noout", "-serial").strip().split("=")[1])
        brut, vrai, faux = lzma.decompress(f.read_bytes()), lu("z13"), lu("autre")
        self.assertEqual((len(vrai), brut.count(faux)), (len(faux), 1))
        f.write_bytes(lzma.compress(brut.replace(faux, vrai)))
        self.refusee("ne correspond pas au contenu")

    def test_signature_abimee(self):
        f = self.noyau / "extra/nvidia/nvidia.ko.xz"
        brut = bytearray(lzma.decompress(f.read_bytes()))
        debut = brut.index(b"SMP preempt \0") + 13
        for i in range(debut, debut + 60):                    # chaque octet de l'en-tête : refusé, jamais une trace Python
            essai = bytearray(brut); essai[i] ^= 0xFF
            f.write_bytes(lzma.compress(bytes(essai), preset=0))
            r = self.controle()
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn(r.returncode, (0, 1))

    def test_module_modifie_apres_signature(self):
        self.module("nvidia", alterer=True)
        self.refusee(r"nvidia\.ko\.xz : signature refusée")

    def test_module_sans_signature(self):
        self.module("nvidia-drm", signer=False)
        self.refusee("module sans signature")

    def test_module_d_un_autre_noyau(self):
        self.module("nvidia", noyau="7.3.6-200.fc44.x86_64")
        self.refusee("fait pour le noyau 7.3.6")

    def test_pilote_absent(self):
        (self.noyau / "extra/nvidia/nvidia-modeset.ko.xz").unlink()
        self.refusee("incomplet, absents : nvidia-modeset")

    def test_deux_noyaux(self):
        (self.racine / "usr/lib/modules/7.3.6-200.fc44.x86_64").mkdir()
        (self.racine / "usr/lib/modules/7.3.6-200.fc44.x86_64/vmlinuz").write_text("signé par z13")
        self.refusee("un seul noyau attendu")

    def test_outil_absent(self):
        self.sbverify.unlink()
        self.refusee("outil de contrôle introuvable")


if __name__ == "__main__":
    unittest.main()
