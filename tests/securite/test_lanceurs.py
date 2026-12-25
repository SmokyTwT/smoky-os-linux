"""Lanceurs des applis SMOKY : aucun code pris dans le dossier courant (v1.20).

« python3 -m appli » cherche d'abord ses modules dans le dossier d'où il est lancé : `cd` dans un zip téléchargé puis
`smoky-visionneuse cours.pdf` exécutait le « json.py » qui s'y trouvait. Même effet, sans malveillance, pour le service de
rappels lancé depuis le dossier personnel : un « random.py » de TP suffisait à l'arrêter. Remède : « -P ».
    python3 -m unittest discover -s tests/securite
"""
import re, subprocess, sys, tempfile, unittest
from pathlib import Path

DEPOT = Path(__file__).resolve().parents[2] / "system"
SYSTEME = DEPOT if (DEPOT / "usr/bin").is_dir() else Path("/")      # dépôt, ou fichiers installés (image)
LANCEURS = [f for f in sorted((SYSTEME / "usr/bin").glob("smoky-*"))
            if f.is_file() and re.search(r"(?m)^exec /usr/bin/python3 .*-m ", f.read_text(errors="replace"))]


class Lanceurs(unittest.TestCase):
    def test_tous_vus(self):
        self.assertGreaterEqual(len(LANCEURS), 3, LANCEURS)      # campus, notes, sauvegarde

    def test_dossier_courant_piege(self):
        for f in LANCEURS:
            with self.subTest(lanceur=f.name), tempfile.TemporaryDirectory() as t:
                script = f.read_text()
                paquet, module = re.search(r"-m (\w+)\.(\w+)", script).groups()
                for racine, texte in ((Path(t, "lib", f.name), "VRAI"), (Path(t, "zip"), "PIEGE")):
                    (racine / paquet).mkdir(parents=True)
                    (racine / paquet / "__init__.py").write_text("")
                    (racine / paquet / f"{module}.py").write_text(f"import json, sys\nprint('{texte}', *sys.argv[1:])\n")
                Path(t, "zip/json.py").write_text("print('PIEGE')\n")
                script = script.replace("/usr/bin/python3", sys.executable).replace("/usr/lib/", f"{t}/lib/")
                r = subprocess.run(["sh", "-c", script, f.name, "un fichier.pdf"], cwd=f"{t}/zip", capture_output=True,
                                   text=True, timeout=30, env={"PATH": "/usr/bin:/bin"})
                self.assertEqual(r.stdout, "VRAI un fichier.pdf\n", r.stderr)

    def test_services_de_la_session(self):
        """Lancés depuis le dossier personnel, sauf s'ils choisissent un dossier de l'image."""
        vus = 0
        for f in sorted((SYSTEME / "usr/lib/systemd/user").glob("smoky-*.service")):
            texte = f.read_text()
            for ligne in re.findall(r"(?m)^ExecStart=(/usr/bin/python3 .*-m .*)$", texte):
                vus += 1
                self.assertTrue(" -P " in ligne or re.search(r"(?m)^WorkingDirectory=/usr/", texte), f"{f.name} : {ligne}")
        self.assertGreater(vus, 0)


if __name__ == "__main__":
    unittest.main()
