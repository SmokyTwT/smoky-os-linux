"""Script de mise à jour (/usr/libexec/smoky/maj) avec un faux bootc : prête, à jour, erreur, batterie."""
import json, os, subprocess, tempfile, textwrap, unittest
from pathlib import Path
MAJ = os.environ.get("SMOKY_MAJ", str(Path(__file__).resolve().parents[2] / "system/usr/libexec/smoky/maj"))


class Maj(unittest.TestCase):
    def run_maj(self, staged, rc=0, ac="1", auto=False, sante_rc=0):
        d = Path(tempfile.mkdtemp())
        (d / "bin").mkdir()
        sante = d / "bin/sante"
        sante.write_text(f"#!/bin/sh\necho \"$@\" >> {d}/sante-appels\nexit {sante_rc}\n")
        sante.chmod(0o755)
        (d / "bin/rpm-ostree").write_text(f"#!/bin/sh\necho \"$@\" >> {d}/rpm-ostree-appels\n")
        (d / "bin/rpm-ostree").chmod(0o755)
        st = {"status": {"booted": {"image": {"imageDigest": "sha256:old", "timestamp": "2026-12-01T10:00:00Z"}},
                         "staged": {"image": {"imageDigest": staged}} if staged else None}}
        (d / "status.json").write_text(json.dumps(st))
        fake = d / "bin/bootc"
        fake.write_text(textwrap.dedent(f"""\
            #!/bin/sh
            echo "$@" >> {d}/appels
            if [ "$1" = upgrade ]; then [ {rc} -eq 0 ] || {{ echo "error: réseau injoignable" >&2; exit {rc}; }}; exit 0; fi
            cat {d}/status.json
            """))
        fake.chmod(0o755)
        ps = d / "sys/class/power_supply/ADP0"; ps.mkdir(parents=True)
        (ps / "type").write_text("Mains\n"); (ps / "online").write_text(ac + "\n")
        env = {**os.environ, "PATH": f"{d}/bin:{os.environ['PATH']}", "SMOKY_RUN_DIR": str(d / "run"), "SMOKY_SYSFS_ROOT": str(d),
               "SMOKY_SANTE": str(sante)}
        r = subprocess.run(["python3", MAJ] + (["--auto"] if auto else []), env=env, capture_output=True, text=True)
        up = d / "run/update.json"
        return r, (json.loads(up.read_text()) if up.exists() else None), d

    def test_prete(self):
        r, up, d = self.run_maj("sha256:new")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(up["state"], "ready")
        self.assertEqual(up["staged"]["digest"], "sha256:new")
        self.assertEqual(oct((d / "run/update.json").stat().st_mode & 0o777), "0o644")
        self.assertNotIn("--apply", (d / "appels").read_text())   # jamais de redémarrage automatique

    def test_prete_arme_le_demarrage_surveille(self):
        _, up, d = self.run_maj("sha256:new")
        self.assertEqual((d / "sante-appels").read_text().split(), ["arme", "sha256:new"])
        self.assertTrue(up["watched"])

    def test_version_ratee_ignoree(self):
        _, up, d = self.run_maj("sha256:new", sante_rc=3)
        self.assertEqual(up["state"], "ignored")
        self.assertIn("cleanup", (d / "rpm-ostree-appels").read_text())

    def test_decision_en_attente(self):
        _, up, _ = self.run_maj("sha256:new", sante_rc=4)
        self.assertEqual(up["state"], "waiting")

    def test_a_jour(self):
        _, up, _ = self.run_maj(None)
        self.assertEqual(up["state"], "up-to-date")

    def test_erreur(self):
        r, up, _ = self.run_maj(None, rc=1)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(up["state"], "error")
        self.assertIn("réseau", up["message"])

    def test_batterie_auto(self):
        r, up, d = self.run_maj("sha256:new", ac="0", auto=True)
        self.assertEqual(r.returncode, 0)
        self.assertIsNone(up)
        self.assertFalse((d / "appels").exists())

    def test_batterie_manuel(self):
        _, up, _ = self.run_maj("sha256:new", ac="0")
        self.assertEqual(up["state"], "ready")


if __name__ == "__main__":
    unittest.main()
