"""Rapport de diagnostic (/usr/libexec/smoky/diag) : toutes les rubriques, rien de privé, jamais bloqué.
    python3 -m unittest discover -s tests/diag
"""
import os, stat, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = os.environ.get("SMOKY_DIAG_SCRIPT", str(ROOT / "system/usr/libexec/smoky/diag"))


class Diag(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="diagtest"))
        b = self.home / "bin"; b.mkdir()
        # faux outils : l'un affiche des données privées, l'autre ne répond jamais
        f = b / "free"
        f.write_text(f"#!/bin/sh\necho 'Mem: 15Gi  ip 192.168.1.42 mac aa:bb:cc:dd:ee:ff dossier {self.home}/secret steam-1.0.0.87-4'\n")
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
        g = b / "flatpak"; g.write_text("#!/bin/sh\nsleep 60\n"); g.chmod(0o755)
        self.env = dict(os.environ, HOME=str(self.home), PATH=f"{b}:/usr/bin:/bin", XDG_DOCUMENTS_DIR=str(self.home / "Documents"))

    def test_rubriques_et_vie_privee(self):
        r = subprocess.run(["bash", SCRIPT, "-"], env=self.env, capture_output=True, text=True, timeout=120)
        out = r.stdout
        for titre in ("Système", "Démarrage", "Services SMOKY", "Matériel ASUS", "Cartes graphiques", "Bluetooth",
                      "Énergie", "Thermique", "Écran", "Mémoire et disque", "Apparence et applis", "Erreurs"):
            self.assertIn(f"== {titre}", out)
        self.assertIn("Mem: 15Gi", out)
        self.assertNotIn("192.168.1.42", out); self.assertIn("<ip>", out)
        self.assertNotIn("aa:bb:cc:dd:ee:ff", out); self.assertIn("<mac>", out)
        self.assertNotIn(str(self.home), out); self.assertIn("~/secret", out)
        self.assertIn("steam-1.0.0.87-4", out)                    # un numéro de version n'est pas une IP
        self.assertIn("veille des cartes NVIDIA", out)

    def test_ecrit_dans_documents(self):
        r = subprocess.run(["bash", SCRIPT], env=self.env, capture_output=True, text=True, timeout=120)
        p = Path(r.stdout.strip())
        self.assertEqual(p.parent, self.home / "Documents")
        self.assertTrue(p.name.startswith("smoky-diag-") and p.read_text().startswith("SMOKY OS"))


if __name__ == "__main__":
    unittest.main()
