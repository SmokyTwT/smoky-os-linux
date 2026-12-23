"""Diag, rubrique « Sécurité » : signature des mises à jour, ports à l'écoute. Lecture seule, sans adresse IP.
    python3 -m unittest discover -s tests/diag
"""
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = os.environ.get("SMOKY_DIAG_SCRIPT", str(Path(__file__).resolve().parents[2] / "system/usr/libexec/smoky/diag"))
ACCEPTE, REFUSE = [{"type": "insecureAcceptAnything"}], [{"type": "reject"}]
SIGNE = [{"type": "sigstoreSigned", "keyPath": "/etc/pki/containers/smoky-os.pub", "signedIdentity": {"type": "matchRepository"}}]
# politique livrée par la base Universal Blue (ublue-os-signing, relue le 22 déc. 2026) : rien n'est exigé pour SMOKY OS
UBLUE = {"default": REFUSE, "transports": {"docker": {"ghcr.io/ublue-os": SIGNE, "": ACCEPTE}}}
NON_SIGNEE = "ostree-unverified-registry:ghcr.io/smokytwt/smoky-os-linux:latest"


class Signature(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = Path(t.name)
        (self.t / "registres").mkdir()
        self.code = re.search(r"SMOKY_REGISTRES:-.*?<<'PY'[^\n]*\n(.*?)\nPY\n", Path(SCRIPT).read_text(), re.S).group(1)

    def lit(self, politique, origine=NON_SIGNEE, yaml=""):
        (self.t / "p.json").write_text(json.dumps(politique))
        (self.t / "registres/smoky.yaml").write_text(yaml)
        r = subprocess.run(["python3", "-I", "-", self.t / "p.json", self.t / "registres", origine], input=self.code,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_politique_de_la_base_actuelle(self):
        s = self.lit(UBLUE)
        self.assertIn("signature exigée : NON (règle « docker » pour toutes les adresses : tout est accepté)", s)
        self.assertIn("bootc : ostree-unverified-registry", s)
        # l'origine « signée » ne suffit pas : la règle par défaut est « reject », donc bootc ne refuse pas cette politique
        self.assertIn("signature exigée : NON", self.lit(UBLUE, "ostree-image-signed:docker://ghcr.io/smokytwt/smoky-os-linux:latest"))

    def test_signature_exigee(self):
        p = {"default": REFUSE, "transports": {"docker": {"ghcr.io/smokytwt/smoky-os-linux": SIGNE, "": ACCEPTE}}}
        s = self.lit(p, yaml="docker:\n  ghcr.io/smokytwt:\n    use-sigstore-attachments: true\n")
        self.assertIn("signature exigée : oui, sigstoreSigned (règle « docker » pour ghcr.io/smokytwt/smoky-os-linux)", s)
        self.assertNotIn("ATTENTION", s)
        self.assertIn("non activée", self.lit(p))                        # sans registries.d, aucune signature n'est trouvée

    def test_autres_politiques(self):
        self.assertIn("NON (règle par défaut", self.lit({"default": ACCEPTE}))
        self.assertIn("mises à jour bloquées", self.lit({"default": REFUSE, "transports": {"docker": {"quay.io": ACCEPTE}}}))
        self.assertIn("oui, sigstoreSigned (règle « docker » pour *.io)",
                      self.lit({"default": REFUSE, "transports": {"docker": {"*.io": SIGNE, "": ACCEPTE}}}))
        # politique illisible : le script échoue sans rien afficher, et diag écrit « ? »
        r = subprocess.run(["python3", "-I", "-", self.t / "absente.json", self.t, ""], input=self.code, capture_output=True, text=True)
        self.assertEqual((r.returncode != 0, r.stdout), (True, ""))
        self.assertIn("|| echo \"signature exigée : ? (politique illisible)\"", Path(SCRIPT).read_text())
        self.assertIn("pour ghcr.io/smokytwt/smoky-os-linux:latest)",
                      self.lit({"default": REFUSE, "transports": {"docker": {"ghcr.io/smokytwt/smoky-os-linux:latest": SIGNE, "": ACCEPTE}}}, ""))


class Rapport(unittest.TestCase):
    def test_rubrique(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "bin").mkdir()
            for nom, sortie in {
                "ss": 'udp UNCONN 0 0 0.0.0.0:5353 0.0.0.0:*\nudp UNCONN 0 0 192.168.1.42%wlan0:68 0.0.0.0:*\n'
                      'tcp LISTEN 0 50 *:1716 *:* users:(("kdeconnectd",pid=1234,fd=17))\n'
                      'tcp LISTEN 0 128 127.0.0.1:631 0.0.0.0:*\ntcp LISTEN 0 128 [::1]:631 [::]:*\ntcp LISTEN 0 128 [::]:22 [::]:*\n',
                "rpm-ostree": f"State: idle\n* {NON_SIGNEE}\n    Digest: sha256:abc\n",
            }.items():
                (t / "sortie").mkdir(exist_ok=True)
                (t / "sortie" / nom).write_text(sortie)
                (t / "bin" / nom).write_text(f"#!/bin/sh\ncat '{t}/sortie/{nom}'\n")
                (t / "bin" / nom).chmod(0o755)
            (t / "policy.json").write_text(json.dumps(UBLUE))
            env = dict(os.environ, HOME=str(t), PATH=f"{t}/bin:/usr/bin:/bin", SMOKY_POLITIQUE=str(t / "policy.json"))
            r = subprocess.run(["bash", SCRIPT, "-"], env=env, capture_output=True, text=True, timeout=120).stdout
            secu = r.split("== Sécurité ==", 1)[1].split("\n== ", 1)[0]
            self.assertIn("signature exigée : NON", secu)
            ports = secu.split("ports à l'écoute", 1)[1].split("\nserveurs", 1)[0].splitlines()[1:]
            self.assertEqual(ports, ["tcp 22 (autre compte)", "tcp 1716 (kdeconnectd)", "udp 68 (autre compte)", "udp 5353 (autre compte)"])
            self.assertNotIn("192.168", secu)


if __name__ == "__main__":
    unittest.main()
