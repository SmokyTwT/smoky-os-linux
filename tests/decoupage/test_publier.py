"""« latest » jamais sur une image non signée (build/publier.sh, build.yml, iso.yml) : faux cosign, faux skopeo.

Avant (v1.19) : l'image prenait « latest », puis était signée si Sigstore répondait ; sinon le Z13 la recevait sans signature.
"""
import hashlib
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

DEPOT = Path(__file__).resolve().parents[2]
SCRIPT = DEPOT / "build" / "publier.sh"
if not SCRIPT.exists():
    raise unittest.SkipTest("outils de construction absents (tests lancés dans l'image)")

IMAGE = "ghcr.io/x/smoky"
MOI = "https://github.com/X/smoky/.github/workflows/build.yml@refs/heads/main"
# $REG : le registre, un fichier par étiquette ou empreinte ; « signees » : « empreinte identité » par ligne.
# PANNES : nombre d'appels à Sigstore qui échouent d'abord. FAUSSE : référence pour laquelle le registre ment.
FAUX = r'''#!/usr/bin/env python3
import hashlib, os, sys
from pathlib import Path
R = Path(os.environ["REG"]); a = sys.argv[1:]; nom = Path(sys.argv[0]).name
with open(R / "journal", "a") as j: j.write(nom + " " + " ".join(a) + "\n")
def fichier(ref):
    ref = ref.removeprefix("docker://").rsplit("/", 1)[1]
    return R / (ref.split("@")[1] if "@" in ref else ref.split(":")[1])
if nom == "cosign":
    n = int((R / "pannes").read_text())
    if n: (R / "pannes").write_text(str(n - 1)); sys.exit("Sigstore injoignable")
    if a[0] == "sign":
        with open(R / "signees", "a") as f: f.write(a[-1].split("@")[1] + " " + os.environ["MOI"] + "\n")
    else:
        voulue = a[1].split("@")[1] + " " + a[a.index("--certificate-identity") + 1]
        if voulue not in (R / "signees").read_text().splitlines(): sys.exit("no matching signatures")
elif a[0] == "inspect":
    ref = a[-1]
    sys.stdout.write("autre" if os.environ.get("FAUSSE") and ref.endswith(os.environ["FAUSSE"]) else fichier(ref).read_text())
elif a[0] == "copy": fichier(a[-1]).write_text(fichier(a[-2]).read_text())
'''


class Publication(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.reg, bac = Path(t.name, "registre"), Path(t.name, "bin")
        self.reg.mkdir(), bac.mkdir()
        for nom in ("cosign", "skopeo"):
            (bac / nom).write_text(FAUX)
            (bac / nom).chmod(0o755)
        self.neuve = "sha256:" + hashlib.sha256(b"neuve").hexdigest()
        for nom, texte in {self.neuve: "neuve", "candidate-latest": "neuve", "latest": "ancienne", "signees": "", "pannes": "0"}.items():
            (self.reg / nom).write_text(texte)
        self.env = dict(os.environ, REG=str(self.reg), MOI=MOI, SKOPEO="skopeo", SMOKY_ATTENTE="0",
                        PATH=f"{bac}:{os.environ['PATH']}", GITHUB_WORKFLOW_REF=MOI.removeprefix("https://github.com/"))
        self.env.pop("IDENTITE", None)
        # le dépôt sur GitHub, et la copie d'un seul commit que fait actions/checkout
        self.github, self.copie = Path(t.name, "github"), Path(t.name, "copie")
        self.git("init", "-q", "-b", "main", str(self.github), ou=Path(t.name))
        self.pousser("system/appli", "1")
        self.git("clone", "-q", "--depth=1", f"file://{self.github}", str(self.copie), ou=Path(t.name))
        self.env["SMOKY_DEPOT"] = str(self.copie)

    def git(self, *args, ou=None):
        subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@x", "-c", "commit.gpgsign=false", *args], cwd=ou or self.github,
                       check=True, capture_output=True, text=True)

    def pousser(self, nom, texte):
        f = self.github / nom
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(texte)
        self.git("add", "-A")
        self.git("commit", "-qm", nom)

    def lancer(self, *args, **env):
        return subprocess.run(["bash", str(SCRIPT), *args], env=dict(self.env, **env), text=True, capture_output=True, timeout=60)

    def etiqueter(self, *etiquettes, **env):
        return self.lancer("etiqueter", IMAGE, self.neuve, *(etiquettes or ("20261223", "latest")), **env)

    def lire(self, etiquette):
        f = self.reg / etiquette
        return f.read_text() if f.exists() else None

    def refusee(self, r):
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("::error::", r.stderr)
        self.assertEqual(self.lire("latest"), "ancienne")

    def test_signee_puis_etiquetee_sans_reconstruire(self):
        self.assertEqual(self.lancer("signer", f"{IMAGE}@{self.neuve}").returncode, 0)
        self.assertEqual(self.lire("latest"), "ancienne")            # signer ne pose aucune étiquette
        r = self.etiqueter()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.lire("latest"), self.lire("20261223")), ("neuve", "neuve"))
        copies = [x for x in (self.reg / "journal").read_text().splitlines() if x.startswith("skopeo copy")]
        self.assertEqual([x.rsplit(":", 1)[1] for x in copies], ["20261223", "latest"])      # « latest » en dernier
        for c in copies:                                             # de registre à registre, par empreinte, tel quel
            self.assertIn(f"--preserve-digests docker://{IMAGE}@{self.neuve} docker://{IMAGE}:", c)

    def test_sigstore_momentanement_injoignable(self):
        (self.reg / "pannes").write_text("3")
        r = self.lancer("signer", f"{IMAGE}@{self.neuve}")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("essai 3 sur 5", r.stderr)

    def test_signature_impossible(self):
        (self.reg / "pannes").write_text("99")
        self.refusee(self.lancer("signer", f"{IMAGE}@{self.neuve}"))
        self.refusee(self.etiqueter())                               # même si l'étape suivante était lancée quand même
        self.assertNotIn("skopeo", (self.reg / "journal").read_text())

    def test_image_non_signee(self):
        self.refusee(self.etiqueter())
        self.assertIsNone(self.lire("20261223"))

    def test_signee_depuis_une_autre_branche(self):
        (self.reg / "signees").write_text(f"{self.neuve} {MOI.replace('main', 'essai')}\n")
        self.refusee(self.etiqueter())

    def test_empreinte_differente(self):
        self.lancer("signer", f"{IMAGE}@{self.neuve}")
        self.refusee(self.etiqueter(FAUSSE="@" + self.neuve))
        self.assertIsNone(self.lire("20261223"))
        self.refusee(self.etiqueter(FAUSSE=":20261223"))             # vu sur la première étiquette : « latest » pas touchée

    def test_ancienne_execution_relancee(self):
        """« gh run rerun » d'une exécution d'hier reconstruit et signe l'image d'hier : « latest » ne recule pas."""
        self.lancer("signer", f"{IMAGE}@{self.neuve}")
        self.pousser("system/appli", "2")
        self.refusee(self.lancer("a_jour"))
        r = self.etiqueter()
        self.refusee(r)
        self.assertIn("n'est plus la pointe de main", r.stderr)
        self.assertIsNone(self.lire("20261223"))
        self.assertEqual(self.etiqueter("test").returncode, 0)       # branche d'essai : rien à comparer à main

    def test_derniere_execution_relancee(self):
        """Des commits qui ne lancent aucune construction (documentation) ne rendent pas la dernière exécution périmée."""
        self.lancer("signer", f"{IMAGE}@{self.neuve}")
        for nom in ("README.md", "docs/plan.txt", "system/usr/LISEZ-MOI.md", "iso.toml", ".github/workflows/iso.yml", "build/installer/a/b"):
            self.pousser(nom, "x")
        r = self.etiqueter()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.lire("latest"), "neuve")

    def test_retour_en_arriere_voulu(self):
        """« git revert » puis pousser : main redonne l'ancien contenu, il peut être publié."""
        self.pousser("system/appli", "2")
        self.pousser("system/appli", "1")
        self.lancer("signer", f"{IMAGE}@{self.neuve}")
        self.assertEqual(self.etiqueter().returncode, 0)

    def test_main_illisible(self):
        self.lancer("signer", f"{IMAGE}@{self.neuve}")
        self.github.rename(self.github.with_name("ailleurs"))
        self.refusee(self.etiqueter())

    def test_arguments_refuses(self):
        for args in (("signer", f"{IMAGE}:latest"), ("etiqueter", IMAGE, "sha256:court", "latest"),
                     ("etiqueter", IMAGE, "", "latest"), ("etiqueter", IMAGE, self.neuve, "Latest"), ("etiqueter", IMAGE, self.neuve)):
            with self.subTest(args=args):
                self.assertNotEqual(self.lancer(*args).returncode, 0)
        self.assertEqual(self.lire("latest"), "ancienne")

    def test_image_de_l_iso(self):
        self.assertNotEqual(self.lancer("verifiee", f"{IMAGE}:candidate-latest").returncode, 0)
        self.lancer("signer", f"{IMAGE}@{self.neuve}")
        r = self.lancer("verifiee", f"{IMAGE}:candidate-latest", IDENTITE=MOI, GITHUB_WORKFLOW_REF="X/smoky/.github/workflows/iso.yml@x")
        self.assertEqual((r.returncode, r.stdout), (0, f"{IMAGE}@{self.neuve}\n"), r.stderr)


class Workflows(unittest.TestCase):
    build = (DEPOT / ".github/workflows/build.yml").read_text()
    iso = (DEPOT / ".github/workflows/iso.yml").read_text()

    def test_envoyer_signer_etiqueter(self):
        ordre = [self.build.index(x) for x in ("cosign-installer@", "/tests/verifier-image.sh | tee", 'publier localhost/smoky-os:build "$IMAGE:candidate-$TAG"',
                                               'publier.sh signer "$IMAGE@$DIGEST"', 'publier.sh etiqueter "$IMAGE" "$DIGEST"')]
        self.assertEqual(ordre, sorted(ordre))
        for nom in ("Publier sur ghcr.io", "Signer l'image", "Poser les étiquettes"):
            etape = self.build.split(f"- name: {nom}", 1)[1].split("\n      - ", 1)[0]
            self.assertNotIn("continue-on-error", etape, nom)
            self.assertNotIn("if:", re.sub(r"(?s)run: \|.*", "", etape), nom)

    def test_une_seule_porte_vers_latest(self):
        # aucun « push » ni « copy » direct dans les workflows : seul publier.sh pose une étiquette définitive
        for texte in (self.build, self.iso):
            self.assertNotRegex(texte, r"podman push|skopeo copy|podman manifest push")
        self.assertEqual(self.build.count("decouper.sh publier"), 1)
        self.assertEqual(self.build.count("publier.sh etiqueter"), 1)

    def test_memes_fichiers_sans_construction(self):
        """Un fichier que build.yml ignore mais que publier.sh compare bloquerait la relance de la dernière exécution."""
        ignores = re.findall(r"'([^']+)'", re.search(r"paths-ignore: \[(.*)\]", self.build)[1])
        lus = re.search(r"(?m)^SANS_CONSTRUCTION=\((.*)\)$", SCRIPT.read_text())[1].replace("'", "").split()
        self.assertEqual(lus, ignores)

    def test_iso_outils_privilegies_sans_droit_d_ecriture(self):
        entete, jobs = self.iso.split("\njobs:\n", 1)
        self.assertRegex(entete, r"(?m)^permissions:\n  contents: read$")
        construire, publier = jobs.split("\n  publier:\n", 1)
        self.assertNotIn(": write", construire)
        self.assertNotIn("--privileged", publier)
        self.assertIn("contents: write", publier)
        self.assertLess(construire.index("publier.sh verifiee"), construire.index("podman pull"))
        self.assertIn("build.yml@refs/heads/main", construire)
        self.assertRegex(construire, r"ghcr\.io/osbuild/image-builder-cli@sha256:[0-9a-f]{64} ")


if __name__ == "__main__":
    unittest.main()
