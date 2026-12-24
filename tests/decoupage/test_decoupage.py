"""Redécoupage de l'image (build/decouper.sh, build/decoupage.py) : faux podman et faux skopeo, vrais fichiers.

Le vrai rpm-ostree ne tourne que dans la CI. Ici : une image modifiée, incomplète ou sans ses étiquettes n'est jamais
publiée, l'image contrôlée est bien celle qui part, et l'interrupteur rend la publication d'avant.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

DEPOT = Path(__file__).resolve().parents[2]
SCRIPT = DEPOT / "build" / "decouper.sh"
if not SCRIPT.exists():
    raise unittest.SkipTest("outils de construction absents (tests lancés dans l'image)")
spec = importlib.util.spec_from_file_location("decoupage", DEPOT / "build" / "decoupage.py")
D = importlib.util.module_from_spec(spec)
spec.loader.exec_module(D)

BASE = "ghcr.io/ublue-os/kinoite-nvidia@sha256:" + "6" * 64
ETIQUETTES = {"ostree.commit": "vieux", "ostree.final-diffid": "sha256:vieux", "containers.bootc": "1",
              "ostree.linux": "7.2.15-200.fc44.x86_64", "ostree.bootable": "true", "rpmostree.inputhash": "abc",
              "org.opencontainers.image.version": "44.20261107.0", "org.opencontainers.image.title": "SMOKY OS"}

# Faux podman et skopeo : l'état est un dossier ($ETAT) ; ARBRE = image construite, NEUF = image redécoupée.
FAUX = r'''#!/usr/bin/env python3
import hashlib, json, os, shutil, sys
from pathlib import Path
E = Path(os.environ["ETAT"]); T = Path(os.environ["SMOKY_DECOUPE"]); panne = os.environ.get("PANNE", "")
a = sys.argv[1:]; nom = Path(sys.argv[0]).name
with open(E / "journal", "a") as j: j.write(nom + " " + " ".join(a) + "\n")
etiquette = E / "id"                                   # identifiant de localhost/smoky-os:build
def blob(donnees):
    s = hashlib.sha256(donnees).hexdigest(); (T / "oci/blobs/sha256" / s).write_bytes(donnees)
    return {"digest": "sha256:" + s, "size": len(donnees)}
if nom == "skopeo" and a[0] == "inspect":
    if panne == "reseau": print("{", end=""); sys.exit(1)
    print((E / "publie.json").read_text(), end="")
elif nom == "skopeo" and a[0] == "copy":
    Path(a[a.index("--digestfile") + 1]).write_text(json.loads((T / "oci/index.json").read_text())["manifests"][0]["digest"])
elif a[:2] == ["image", "inspect"]:
    if "--format" in a: print(etiquette.read_text())
    else: print(json.dumps([json.loads((E / "inspection.json").read_text())]))
elif a[:2] == ["image", "mount"]: print(E / ("ARBRE" if a[2] == "a" * 64 else "NEUF"))
elif a[0] == "run":
    if panne == "outil": sys.exit(1)
    shutil.copytree(E / "ARBRE", E / "NEUF", symlinks=True)
    if panne == "fichier": (E / "NEUF/usr/lib/modules/7/vmlinuz").write_text("autre noyau")
    (T / "oci/blobs/sha256").mkdir(parents=True)
    et = dict(json.loads((E / "inspection.json").read_text())["Config"]["Labels"], **{"ostree.commit": "neuf", "ostree.final-diffid": "sha256:n"})
    notes = {"ostree.commit": "neuf", "containers.bootc": "1"}
    notes.update(x.split("=", 1) for x in (a[i + 1] for i, v in enumerate(a) if v == "--label"))
    if panne == "etiquette": del et["ostree.linux"]
    config = blob(json.dumps({"architecture": "amd64", "os": "linux", "config": {"Labels": et, "Cmd": ["/sbin/init"]}}).encode())
    couches = [blob(b"commit")] + [dict(blob(p.encode()), annotations={"ostree.components": p}) for p in ("glibc", "qt6,kwin", "")]
    if panne == "annotations": del couches[2]["annotations"]
    m = blob(json.dumps({"config": config, "layers": couches, "annotations": notes}).encode())
    if panne == "couche": (T / "oci/blobs/sha256" / couches[1]["digest"][7:]).unlink()
    (T / "oci/index.json").write_text(json.dumps({"manifests": [dict(m, annotations={"org.opencontainers.image.ref.name": "smoky-decoupee"})]}))
elif a[0] == "pull":
    m = json.loads((T / "oci/index.json").read_text())["manifests"][0]["digest"][7:]
    print(json.loads((T / "oci/blobs/sha256" / m).read_text())["config"]["digest"][7:])
elif a[0] == "tag": etiquette.write_text(a[1])
elif a[0] == "push": Path(a[a.index("--digestfile") + 1]).write_text("sha256:pousse")
elif a[0] == "rmi" or a[:2] == ["image", "unmount"]: pass
else: sys.exit("faux podman : " + " ".join(a))
'''


def couche(nom, taille, paquets=None):
    c = {"digest": "sha256:" + nom, "size": taille}
    return c if paquets is None else dict(c, annotations={"ostree.components": paquets})


class Chaine(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = Path(t.name)
        self.etat, self.travail, bac = self.t / "etat", self.t / "travail", self.t / "bin"
        arbre = self.etat / "ARBRE"
        for chemin, texte in {"usr/lib/modules/7/vmlinuz": "noyau", "usr/lib/modules/7/initramfs.img": "initramfs",
                              "usr/lib/efi/shim/EFI/fedora/shimx64.efi": "shim", "etc/shadow": "x",
                              "sysroot/ostree/repo/config": "depot"}.items():
            (arbre / chemin).parent.mkdir(parents=True, exist_ok=True)
            (arbre / chemin).write_text(texte)
        # la CI lance les tests sans droits d'administrateur (la vraie étape en a) : fermé à tous seulement pour root
        (arbre / "etc/shadow").chmod(0o000 if os.geteuid() == 0 else 0o400)
        (arbre / "lib").symlink_to("usr/lib")
        bac.mkdir()
        for nom in ("podman", "skopeo"):
            (bac / nom).write_text(FAUX)
            (bac / nom).chmod(0o755)
        (self.etat / "id").write_text("a" * 64)
        (self.etat / "inspection.json").write_text(json.dumps(
            {"Architecture": "amd64", "Os": "linux", "Config": {"Labels": ETIQUETTES, "Cmd": ["/sbin/init"]}}))
        self.publier_avant([couche("x", 5), couche("y", 9)])
        self.env = dict(os.environ, ETAT=str(self.etat), SMOKY_DECOUPE=str(self.travail), SMOKY_ATTENTE="0",
                        PATH=f"{bac}:{os.environ['PATH']}")

    def publier_avant(self, couches):
        self.brut = json.dumps({"config": couche("c", 1), "layers": couches})
        (self.etat / "publie.json").write_text(self.brut)

    def lancer(self, *args, panne=""):
        return subprocess.run(["bash", str(SCRIPT), *args], env=dict(self.env, PANNE=panne), text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)

    def decouper(self, choix="oui", panne=""):
        return self.lancer("decouper", "localhost/smoky-os:build", BASE, "ghcr.io/x/smoky:latest", choix, panne=panne)

    def publier(self, etiquette="candidate-test"):
        return self.lancer("publier", "localhost/smoky-os:build", f"ghcr.io/x/smoky:{etiquette}", str(self.t / "digest"))

    def journal(self):
        return (self.etat / "journal").read_text()

    def identifiant(self):
        return (self.etat / "id").read_text()

    def test_image_redecoupee_puis_publiee_telle_quelle(self):
        r = self.decouper()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotEqual(self.identifiant(), "a" * 64)            # verifier-image.sh voit la nouvelle image
        for attendu in ("0 différence(s)", "identique", "tous gardés", "taille totale"):
            self.assertIn(attendu, r.stdout)
        j = self.journal()
        for option in ("--bootc", "--format-version=2", "--from=localhost/smoky-os:build", "--pull=never", BASE,
                       "--output=oci:/sortie/oci:", "--label ostree.linux=7.2.15-200.fc44.x86_64",
                       "--label org.opencontainers.image.title=SMOKY OS"):
            self.assertIn(option, j)
        self.assertNotIn("--label ostree.commit", j)
        r = self.publier()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("podman push", self.journal())
        manifeste = (self.travail / "apres.json").read_bytes()
        self.assertEqual((self.t / "digest").read_text(), "sha256:" + hashlib.sha256(manifeste).hexdigest())

    def test_plan_de_la_version_davant_jamais_repris(self):
        self.publier_avant([couche("x", 5), couche("y", 9, "glibc"), couche("z", 1, "")])
        r = self.decouper()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn(f"--previous-build docker://{BASE} ", self.journal())       # rpm-ostree s'arrête sur les paquets 32 bits
        self.assertNotIn("--previous-build docker://ghcr.io/x/smoky", self.journal())

    def test_toute_panne_arrete_sans_toucher_a_limage(self):
        for panne in ("reseau", "outil", "fichier", "etiquette", "annotations", "couche"):
            with self.subTest(panne=panne):
                shutil.rmtree(self.etat / "NEUF", ignore_errors=True)
                r = self.decouper(panne=panne)
                self.assertNotEqual(r.returncode, 0, r.stdout)
                self.assertEqual(self.identifiant(), "a" * 64)
                self.assertFalse((self.travail / "pret").exists())

    def test_interrupteur(self):
        r = self.decouper("non")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("podman", self.journal())
        self.assertEqual(self.publier().returncode, 0)
        self.assertIn("podman push", self.journal())                 # comme avant le redécoupage
        self.assertEqual(self.decouper("non", panne="reseau").returncode, 0)
        self.assertNotEqual(self.decouper("Non").returncode, 0)      # une faute de frappe ne choisit pas à sa place

    def test_jamais_une_etiquette_definitive(self):
        """L'image n'est pas encore signée : « latest » et les autres viennent de build/publier.sh, dans les deux chemins."""
        for choix in ("non", "oui"):
            self.assertEqual(self.decouper(choix).returncode, 0)
            for etiquette in ("latest", "test", "20261223", "candidate-"):
                r = self.publier(etiquette)
                self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertNotRegex(self.journal(), "podman push|skopeo copy")

    def test_image_changee_apres_les_controles_jamais_publiee(self):
        self.assertEqual(self.decouper().returncode, 0)
        (self.etat / "id").write_text("b" * 64)
        self.assertNotEqual(self.publier().returncode, 0)
        self.assertNotIn("skopeo copy", self.journal())


class Empreinte(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.r = Path(t.name)
        (self.r / "usr").mkdir()
        (self.r / "usr/ping").write_text("ping")
        (self.r / "sysroot/ostree").mkdir(parents=True)
        self.avant = D.empreinte(self.r)

    def ecarts(self):
        return D.differences(self.avant, D.empreinte(self.r))

    def test_depot_ostree_et_dates_ignores(self):
        (self.r / "sysroot/ostree/nouveau").write_text("x")
        os.utime(self.r / "usr/ping", (0, 0))
        (self.r / "var/tmp").mkdir(parents=True)
        self.assertEqual([x for x in self.ecarts() if "/var/tmp" in x], [])
        self.assertEqual(self.ecarts(), ["AJOUTÉ  /var"])

    def test_droits_contenu_et_retrait_vus(self):
        (self.r / "usr/ping").chmod(0o4755)
        self.assertIn("droits", self.ecarts()[0])
        (self.r / "usr/ping").write_text("pong")
        self.assertIn("sha256", self.ecarts()[0])
        (self.r / "usr/ping").unlink()
        self.assertEqual(self.ecarts(), ["PERDU  /usr/ping"])

    def test_attributs_etendus_vus(self):
        try:
            os.setxattr(self.r / "usr/ping", "user.essai", b"1")
        except OSError:
            self.skipTest("système de fichiers sans attributs étendus")
        self.assertIn("attributs", self.ecarts()[0])

    def test_capacites_vues(self):
        capacite = bytes.fromhex("0100000200200000000000000000000000000000")   # cap_net_raw=ep
        try:
            os.setxattr(self.r / "usr/ping", "security.capability", capacite)
        except OSError:
            self.skipTest("il faut être root")
        self.assertIn("security.capability", self.ecarts()[0])


class Mesure(unittest.TestCase):
    def test_octets_a_telecharger(self):
        avant = {"layers": [couche("a", 100), couche("b", 50)]}
        apres = {"layers": [couche("k", 1), couche("b", 50, "qt6"), couche("c", 70, "glibc,kwin"), couche("c", 70, "glibc,kwin")]}
        m = D.mesure(avant, apres)
        self.assertEqual((m["total"], m["total_avant"], m["grosse"], m["a_telecharger"], m["nouvelles"]), (121, 150, 70, 71, 2))
        self.assertIn("glibc", m["quoi"])
        self.assertTrue(m["decoupee"])
        self.assertEqual(D.mesure(apres, apres)["a_telecharger"], 0)

    def test_reperes_comme_rpm_ostree(self):
        self.assertFalse(D.reperes({"layers": [couche("a", 1), couche("b", 1)]}))
        self.assertTrue(D.reperes({"layers": [couche("a", 1), couche("b", 1, "")]}))
        self.assertFalse(D.reperes({"layers": []}))


class Workflow(unittest.TestCase):
    def test_ordre_et_image_unique(self):
        build = (DEPOT / ".github/workflows/build.yml").read_text()
        ordre = [build.index(x) for x in ("- name: Construire l'image", "decouper.sh decouper", "/tests/verifier-image.sh | tee",
                                          "decouper.sh publier", "- name: Signer l'image", "decouper.sh mesurer")]
        self.assertEqual(ordre, sorted(ordre))
        self.assertNotIn("podman push", build)                       # une seule porte de sortie, qui revérifie l'image
        self.assertIn("DECOUPER: ${{ vars.DECOUPER || 'oui' }}", build)
        etape = build[build.index("- name: Redécouper"):build.index("- name: Vérifier l'image")]
        self.assertIn("set -o pipefail", etape)                      # sinon « tee » cache l'échec
        self.assertNotIn("continue-on-error", etape)

    def test_outils_absents_de_limage(self):
        self.assertNotIn("decoup", (DEPOT / "Containerfile").read_text())


if __name__ == "__main__":
    unittest.main()
