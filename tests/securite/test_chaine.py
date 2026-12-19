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


if __name__ == "__main__":
    unittest.main()
