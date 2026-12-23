"""Chaîne de construction : tout logiciel tiers téléchargé pendant la construction de l'image est figé
(version + empreinte SHA-256, ou commit), pour qu'un fichier remplacé en amont ne puisse pas entrer dans
l'image signée qui part sur le Z13.

    python3 -m unittest discover -s tests/securite
"""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

DEPOT = Path(__file__).resolve().parents[2]
BUILD = DEPOT / "build" / "build.sh"
COINS = DEPOT / "build" / "coins-arrondis.sh"


def lignes_logiques(texte: str) -> list[str]:
    """Lignes du script, avec les suites « \\ » recollées et les commentaires retirés."""
    texte = re.sub(r"\\\n\s*", " ", texte)
    return [l.strip() for l in texte.splitlines() if l.strip() and not l.strip().startswith("#")]


class ChaineDeConstruction(unittest.TestCase):
    def setUp(self):
        self.build = BUILD.read_text()
        self.lignes = lignes_logiques(self.build)

    def test_mode_strict(self):
        # sans « set -e » + pipefail, un « sha256sum -c » raté ne stopperait pas la construction
        self.assertRegex(self.build, r"(?m)^set -[a-z]*e[a-z]*o pipefail")

    def test_jamais_de_derniere_version_flottante(self):
        for f in (BUILD, COINS):
            self.assertNotIn("releases/latest", f.read_text(), f"{f.name} : version flottante")

    def test_pas_d_installation_rpm_directe_depuis_github(self):
        for l in self.lignes:
            if re.search(r"\bdnf5?\b.*\binstall\b", l):
                self.assertNotRegex(l, r"https://github\.com/", f"RPM installé depuis GitHub sans empreinte : {l}")

    def test_chaque_telechargement_github_est_verifie(self):
        telecharges = []
        for l in self.lignes:
            if l.startswith("curl ") and "github.com/" in l:
                m = re.search(r"-o\s+(\S+)", l)
                self.assertIsNotNone(m, f"téléchargement sans fichier de sortie : {l}")
                telecharges.append(m.group(1))
        self.assertGreaterEqual(len(telecharges), 2, "OmniRCM et Prism attendus")
        verifs = [l for l in self.lignes if "sha256sum -c" in l]
        for chemin in telecharges:
            self.assertTrue(any(chemin in v for v in verifs), f"{chemin} téléchargé sans « sha256sum -c »")

    def test_empreintes_bien_formees_et_utilisees(self):
        empreintes = dict(re.findall(r"(?m)^([A-Z_]+_SHA256)=(\S+)$", self.build))
        self.assertEqual(set(empreintes), {"OMNIRCM_SHA256", "PRISM_SHA256"})
        for nom, valeur in empreintes.items():
            self.assertRegex(valeur, r"^[0-9a-f]{64}$", nom)
            self.assertTrue(any(f"${{{nom}}}" in l and "sha256sum -c" in l for l in self.lignes), f"{nom} jamais vérifiée")

    def test_empreinte_gardee_dans_l_image(self):
        self.assertIn("/usr/share/smoky/tiers.sha256", self.build)
        verif = (DEPOT / "tests" / "verifier-image.sh").read_text()
        self.assertIn("sha256sum -c /usr/share/smoky/tiers.sha256", verif)

    def test_coins_arrondis_fige_par_commit(self):
        texte = COINS.read_text()
        self.assertRegex(texte, r"(?m)^COMMIT=[0-9a-f]{40}\b")
        self.assertIn('git rev-parse HEAD)" == "$COMMIT"', texte)

    def test_une_empreinte_fausse_arrete_la_construction(self):
        """Même enchaînement que build.sh (set -euo pipefail, echo … | sha256sum -c -) sur un fichier modifié."""
        empreinte = re.search(r"(?m)^OMNIRCM_SHA256=(\S+)$", self.build).group(1)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "OmniRCM"
            f.write_bytes(b"\x7fELF binaire remplace en amont")
            script = f'set -euo pipefail\necho "{empreinte}  {f}" | sha256sum -c -\necho ARRIVE_ICI\n'
            r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertNotIn("ARRIVE_ICI", r.stdout)
            # et le bon fichier passe
            f.write_bytes(b"contenu attendu")
            bonne = subprocess.run(["sha256sum", str(f)], capture_output=True, text=True).stdout.split()[0]
            script = f'set -euo pipefail\necho "{bonne}  {f}" | sha256sum -c -\necho ARRIVE_ICI\n'
            r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("ARRIVE_ICI", r.stdout)


class ActionsGitHub(unittest.TestCase):
    """La CI construit, publie et signe l'image (droits packages:write et id-token:write) : une action tirée
    par une étiquette mobile (« @v4 ») pourrait être remplacée en amont et exécuter n'importe quoi avec ces
    droits. Chaque action est figée sur un commit (40 caractères hexadécimaux), l'étiquette en commentaire."""

    def test_actions_figees_sur_un_commit(self):
        vues = 0
        for wf in sorted((DEPOT / ".github" / "workflows").glob("*.yml")):
            for n, ligne in enumerate(wf.read_text().splitlines(), 1):
                m = re.search(r"uses:\s*([^\s#]+)", ligne)
                if not m or m.group(1).startswith("./"):
                    continue
                vues += 1
                with self.subTest(fichier=wf.name, ligne=n):
                    self.assertRegex(m.group(1), r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$", ligne.strip())
                    self.assertRegex(ligne, r"#\s*v\d", "l'étiquette lisible en commentaire : " + ligne.strip())
        self.assertGreater(vues, 0)

    def test_droits_minimaux_du_jeton(self):
        build = (DEPOT / ".github/workflows/build.yml").read_text()
        entete, jobs = build.split("\njobs:\n", 1)
        self.assertRegex(entete, r"(?m)^permissions:\n  contents: read\n(?! )")     # rien d'autre par défaut
        tests, construction = jobs.split("\n  build:\n", 1)
        self.assertNotIn("permissions:", tests)        # paquets pip et apt : lecture seule
        for droit in ("contents: read", "packages: write", "id-token: write"):
            self.assertIn(f"\n      {droit}", construction.split("steps:", 1)[0])

    def test_jeton_jamais_colle_dans_un_script(self):
        # « ${{ secrets.X }} » dans un « run: » écrit le secret dans le script exécuté : il passe par l'environnement
        for wf in (DEPOT / ".github" / "workflows").glob("*.yml"):
            texte = wf.read_text()
            for ligne in texte.splitlines():
                if "secrets." in ligne:
                    self.assertRegex(ligne, r"^\s+[A-Z_]+: \$\{\{ secrets\.\w+ \}\}$", wf.name)
            self.assertEqual(texte.count("actions/checkout@"), texte.count("persist-credentials: false"), wf.name)

    def test_signature_de_la_base_controlee_avant_la_construction(self):
        build = (DEPOT / ".github/workflows/build.yml").read_text()
        ordre = [build.index(x) for x in ("- name: Choisir la base", "cosign-installer@", "- name: Signature de la base",
                                          "- name: Construire l'image", "- name: Publier sur ghcr.io", "- name: Signer l'image")]
        self.assertEqual(ordre, sorted(ordre))
        bases = re.search(r"for base in (.*?); do", build).group(1).split()
        for base in bases:                             # chaque base possible a sa clé
            motif, cle = next(m for m in re.findall(r"(ghcr\.io/\S+/)\*\)\s+cle=(\S+)", build) if base.startswith(m[0]))
            self.assertIn("BEGIN PUBLIC KEY", (DEPOT / cle).read_text(), motif)


if __name__ == "__main__":
    unittest.main()
