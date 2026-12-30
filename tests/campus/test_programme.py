"""SMOKY Campus (en Rust, campus/), le programme installé : échéances relues sans fenêtre contre un faux Moodle, trousseau simulé,
captures. Le moteur et la fenêtre sont essayés dans campus/tests/ (croise.rs les compare à l'ancienne appli, anciens/).

Le programme éprouvé : SMOKY_CAMPUS, sinon celui qui vient d'être construit, sinon /usr/bin/smoky-campus. Absent, c'est une erreur, jamais
un test sauté : `cargo build -p smoky-campus`.
"""
import json, os, re, shutil, stat, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_moodle  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
_construits = [ROOT / "target" / p / "smoky-campus" for p in ("debug", "release")]
CAMPUS = os.environ.get("SMOKY_CAMPUS") or max((str(p) for p in _construits if p.is_file()), default=None, key=os.path.getmtime) \
    or shutil.which("smoky-campus")
if not CAMPUS:
    raise RuntimeError("smoky-campus pas construit : cargo build -p smoky-campus")
SYSTEME = next(d for d in (ROOT / "system", Path("/")) if (d / "usr/lib/systemd/user/smoky-campus-echeances.service").is_file())
OUVERT = """echo 'aoao 1 "/org/freedesktop/secrets/collection/kdewallet/1" 0'"""


class Programme(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.srv, self.url = fake_moodle.start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.c = self.d / ".local/share/smoky-campus"
        self.c.mkdir(parents=True)
        self.outil("busctl", OUVERT)
        self.outil("secret-tool", f"echo {fake_moodle.TOKEN}")

    def outil(self, nom, corps):
        f = self.d / nom
        f.write_text(f"#!/bin/sh\necho \"$*\" >> {self.d}/{nom}.appels\n{corps}\n")
        f.chmod(0o755)

    def lancer(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("SMOKY_", "XDG_"))}
        env.update(HOME=str(self.d), SMOKY_BUSCTL=str(self.d / "busctl"), SMOKY_SECRET_TOOL=str(self.d / "secret-tool"), no_proxy="*")
        return subprocess.run([CAMPUS, *map(str, args)], capture_output=True, text=True, env=env, timeout=240)

    def connecte(self):
        (self.c / "cache.json").write_text(json.dumps({"site": self.url, "fetched": 5, "userid": 42, "courses": [{"id": 7}, {"id": 9}],
                                                       "contents": {"7": ["garde"]}, "assignments": []}))

    def test_echeances_relues_puis_trouvees_dans_planner(self):
        """Dossiers habituels, sans aucune variable : ceux de Planner, de la recherche et de la sauvegarde."""
        self.connecte()
        r = self.lancer("--actualiser")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        planner = json.loads((self.d / ".local/share/smoky-planner/planner.json").read_text())
        self.assertEqual(sorted(h["title"] for h in planner["homework"]), ["Leçon piégée", "Quiz 1", "TD 1 à rendre"])
        self.assertEqual(sorted(p.name for p in self.c.iterdir() if p.suffix == ".json"), ["cache.json", "echeances.json", "liens-planner.json"])
        for f in self.d.rglob("*.json*"):
            self.assertNotIn(fake_moodle.TOKEN, f.read_text(), f.name)
            self.assertEqual(stat.S_IMODE(f.stat().st_mode) & 0o077, 0, f.name)
        self.assertNotIn(fake_moodle.TOKEN, (self.d / "secret-tool.appels").read_text())

    def test_codes_connus_du_service(self):
        unite = (SYSTEME / "usr/lib/systemd/user/smoky-campus-echeances.service").read_text()
        self.assertIn("ExecStart=/usr/bin/smoky-campus --actualiser\n", unite)
        connus = {int(x) for x in re.search(r"(?m)^SuccessExitStatus=(.*)$", unite)[1].split()}
        vus = [self.lancer("--actualiser").returncode]                      # jamais connecté
        self.connecte()
        self.outil("busctl", "echo 'aoao 0 0'")                             # trousseau fermé : rien n'est demandé
        vus.append(self.lancer("--actualiser").returncode)
        self.assertEqual((self.srv.appels, (self.d / "secret-tool.appels").exists()), ([], False))
        self.outil("busctl", OUVERT)
        self.srv.pannes.add("core_enrol_get_users_courses")
        r = self.lancer("--actualiser")
        vus.append(r.returncode)
        self.assertNotIn("127.0.0.1", r.stderr)
        self.assertEqual((vus, set(vus)), ([3, 4, 1], connus))

    def test_captures_et_commande(self):
        for ecran, taille in (("cours", "1180x820"), ("a-rendre", "768x900"), ("connexion", "760x560")):
            f = self.d / f"{ecran}.png"
            r = self.lancer("--capture", f, ecran, taille)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(f.read_bytes()[:4], b"\x89PNG")
        self.assertEqual(list(self.c.iterdir()), [])                        # rien d'écrit chez la personne
        self.assertEqual(self.lancer("https://moodle.example").returncode, 64)
        bureau = (SYSTEME / "usr/share/applications/smoky-campus.desktop").read_text()
        self.assertIn("Exec=smoky-campus %u\n", bureau)                     # retour de la page de l'université
        self.assertIn("x-scheme-handler/smokycampus", bureau)


if __name__ == "__main__":
    unittest.main()
