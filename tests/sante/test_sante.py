"""Démarrage surveillé (/usr/libexec/smoky/sante) avec de faux grub2-editenv, bootc, systemctl et ostree.
    python3 -m unittest discover -s tests/sante
Scénarios : armer, succès, démarrage douteux, retour arrière, garder, réessayer, version ignorée.
"""
import json, os, subprocess, tempfile, textwrap, unittest
from pathlib import Path
SANTE = os.environ.get("SMOKY_SANTE", str(Path(__file__).resolve().parents[2] / "system/usr/libexec/smoky/sante"))
OLD, NEW = "sha256:ancienne", "sha256:nouvelle"

FAKES = {
    "grub2-editenv": r'''#!/usr/bin/python3
import sys
f, cmd = sys.argv[1], sys.argv[2]
try: env = dict(l.strip().split("=", 1) for l in open(f) if "=" in l)
except FileNotFoundError: env = {}
if cmd == "list": print("\n".join(f"{k}={v}" for k, v in env.items()))
elif cmd == "set": k, v = sys.argv[3].split("=", 1); env[k] = v
elif cmd == "unset": env.pop(sys.argv[3], None)
if cmd != "list": open(f, "w").write("".join(f"{k}={v}\n" for k, v in env.items()))
''',
    # pannes : nombre d'échecs avant de répondre
    "bootc": '''#!/bin/sh
n=$(cat "$FAKE/pannes" 2>/dev/null || echo 0)
if [ "$n" -gt 0 ]; then echo $((n-1)) > "$FAKE/pannes"; echo "error: occupé" >&2; exit 1; fi
cat "$FAKE/bootc.json"
''',
    "systemctl": '#!/bin/sh\ncase "$1" in is-active) cat "$FAKE/dm" ;; --failed) cat "$FAKE/failed" 2>/dev/null ;; esac\n',
    "ostree": '#!/bin/sh\nif [ "$2" = status ]; then cat "$FAKE/ostree-status"; else echo "$@" >> "$FAKE/ostree-appels"; fi\n',
}


def entry(dig, commit):
    return {"image": {"imageDigest": dig}, "ostree": {"checksum": commit, "deploySerial": 0, "stateroot": "default"}}


class Sante(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "bin").mkdir()
        for n, body in FAKES.items():
            p = self.d / "bin" / n; p.write_text(body); p.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{self.d}/bin:{os.environ['PATH']}", "FAKE": str(self.d),
                    "SMOKY_GRUBENV": str(self.d / "grubenv"), "SMOKY_SANTE_STATE": str(self.d / "var/sante.json"),
                    "SMOKY_RUN_DIR": str(self.d / "run"), "SMOKY_SANTE_WAIT": "0", "SMOKY_SANTE_PAS": "0"}
        self.dm("active")
        self.booted(OLD)

    def dm(self, state): (self.d / "dm").write_text(state + "\n")

    def booted(self, dig, rollback=None, staged=None):
        st = {"booted": entry(dig, "c-" + dig[7:])}
        if staged:
            st["staged"] = entry(staged, "c-" + staged[7:])
        if rollback:
            st["rollback"] = entry(rollback, "c-" + rollback[7:])
        (self.d / "bootc.json").write_text(json.dumps({"status": st}))

    def run_s(self, *args):
        r = subprocess.run(["python3", SANTE, *args], env=self.env, capture_output=True, text=True)
        pub = json.loads((self.d / "run/sante.json").read_text()) if (self.d / "run/sante.json").exists() else {}
        return r.returncode, pub

    def counter(self):
        f = self.d / "grubenv"
        env = dict(l.strip().split("=", 1) for l in f.read_text().splitlines() if "=" in l) if f.exists() else {}
        return env.get("smoky_essais")

    def grub_boot(self):
        """Ce que fait custom.cfg au démarrage : 2 → 1 → 0 ; à 0, GRUB lance l'entrée 1 (version précédente)."""
        c = self.counter()
        nxt = {"2": "1", "1": "0"}.get(c)
        if nxt:
            subprocess.run(["grub2-editenv", str(self.d / "grubenv"), "set", f"smoky_essais={nxt}"], env=self.env)
        return 1 if c == "0" else 0

    def test_succes(self):
        self.assertEqual(self.run_s("arme", NEW)[0], 0)
        self.assertEqual(self.counter(), "2")
        self.assertEqual(self.grub_boot(), 0)
        self.booted(NEW, rollback=OLD)
        rc, pub = self.run_s("verifie")
        self.assertEqual((rc, pub["state"]), (0, "ok"))
        self.assertIsNone(self.counter())
        self.assertNotIn("attendu", json.loads((self.d / "var/sante.json").read_text()))

    def test_demarrage_douteux_garde_le_compteur(self):
        self.run_s("arme", NEW); self.grub_boot()
        self.booted(NEW, rollback=OLD); self.dm("failed")
        rc, pub = self.run_s("verifie")
        self.assertEqual((rc, pub["state"]), (1, "douteux"))
        self.assertEqual(self.counter(), "1")

    def test_pas_encore_redemarre(self):
        self.run_s("arme", NEW)
        self.booted(OLD, staged=NEW)
        rc, pub = self.run_s("verifie")
        self.assertEqual(pub["state"], "en_attente")
        self.assertEqual(self.counter(), "2")

    def retour(self):
        self.run_s("arme", NEW)
        self.assertEqual(self.grub_boot(), 0)   # essai 1 : planté avant la vérification
        self.assertEqual(self.grub_boot(), 0)   # essai 2 : planté aussi
        self.assertEqual(self.grub_boot(), 1)   # GRUB lance la version précédente
        self.booted(OLD, rollback=NEW)
        return self.run_s("verifie")

    def test_retour_arriere_constate(self):
        rc, pub = self.retour()
        self.assertEqual((rc, pub["state"]), (2, "retour"))
        self.assertEqual(pub["rate"], NEW)
        self.assertEqual(self.counter(), "0")    # GRUB continue de lancer la version précédente
        self.assertFalse((self.d / "ostree-appels").exists())   # rien n'est supprimé sans demande
        # pendant ce temps, une nouvelle mise à jour n'est pas armée
        self.assertEqual(self.run_s("arme", "sha256:autre")[0], 4)

    def test_garder(self):
        self.retour()
        (self.d / "ostree-status").write_text(textwrap.dedent("""\
              default c-nouvelle.0
                origin: <unknown origin type>
            * default c-ancienne.0 (rollback)
                origin: <unknown origin type>
            """))
        rc, pub = self.run_s("garder")
        self.assertEqual((rc, pub["state"]), (0, "ok"), pub)
        self.assertEqual((self.d / "ostree-appels").read_text().split(), ["admin", "undeploy", "0"])
        self.assertIsNone(self.counter())
        self.assertEqual(self.run_s("arme", NEW)[0], 3)        # la version ratée est ignorée ensuite
        self.assertEqual(self.run_s("arme", "sha256:corrigee")[0], 0)

    def test_garder_refuse_si_position_inconnue(self):
        self.retour()
        (self.d / "ostree-status").write_text("* default autre.0\n")
        rc, pub = self.run_s("garder")
        self.assertEqual(rc, 1)
        self.assertFalse((self.d / "ostree-appels").exists())

    def test_reessayer(self):
        self.retour()
        rc, pub = self.run_s("reessayer")
        self.assertEqual((rc, pub["state"]), (0, "armee"))
        self.assertEqual(self.counter(), "2")

    def test_remplacee_avant_de_demarrer(self):
        # rapport du 16 déc. : « maj » arme NEW, puis « sudo bootc upgrade » installe une version plus récente
        self.run_s("arme", NEW)
        self.booted(OLD, staged="sha256:plus-recente")
        rc, pub = self.run_s("verifie")
        self.assertEqual((rc, pub["state"]), (0, "ok"))
        self.assertIsNone(self.counter())                      # GRUB ne reviendra pas en arrière
        self.assertNotIn("attendu", json.loads((self.d / "var/sante.json").read_text()))

    def test_remplacee_et_deja_demarree(self):
        self.run_s("arme", NEW); self.grub_boot()
        self.booted("sha256:plus-recente", rollback=OLD)
        rc, pub = self.run_s("verifie")
        self.assertEqual((rc, pub["state"]), (0, "ok"))
        self.assertIsNone(self.counter())

    def test_reessayer_une_version_disparue(self):
        self.retour()
        self.booted(OLD, rollback="sha256:plus-recente")       # la version ratée n'existe plus
        rc, pub = self.run_s("reessayer")
        self.assertEqual(pub["state"], "ok")
        self.assertIsNone(self.counter())

    def test_arret_brutal_avant_l_installation(self):
        """ostree installe à l'extinction : après un arrêt brutal, la version d'avant redémarre et rien n'attend."""
        self.run_s("arme", NEW, OLD); self.grub_boot()
        self.booted(OLD)
        rc, pub = self.run_s("verifie")
        self.assertEqual((rc, pub["state"]), (0, "ok"))
        self.assertIn("pas installée", pub["message"])
        self.assertIsNone(self.counter())

    def test_remplacee_garde_son_message(self):
        self.run_s("arme", NEW, OLD)
        self.booted(OLD, staged="sha256:plus-recente")
        self.assertIn("remplacée", self.run_s("verifie")[1]["message"])

    def test_bootc_occupe_au_demarrage(self):
        """Un échec passager laissait le compteur : deux démarrages plus tard, GRUB revenait en arrière sans raison."""
        self.run_s("arme", NEW); self.grub_boot()
        self.booted(NEW, rollback=OLD)
        (self.d / "pannes").write_text("2")
        rc, pub = self.run_s("verifie")
        self.assertEqual((rc, pub.get("state")), (0, "ok"))
        self.assertIsNone(self.counter())

    def test_bootc_en_panne(self):
        self.run_s("arme", NEW); self.grub_boot()
        (self.d / "pannes").write_text("9")
        rc, pub = self.run_s("verifie")
        self.assertEqual((rc, pub["state"]), (1, "erreur"))
        self.assertEqual(self.counter(), "1")                  # dans le doute, la surveillance continue

    def test_etat_illisible_ne_bloque_rien(self):
        """Un sante.json abîmé (JSON valide, mais pas un objet) plantait « arme » et « verifie » : compteur jamais effacé."""
        (self.d / "var").mkdir(exist_ok=True)
        for abime in ("[]", "null", '"x"', "{", ""):
            (self.d / "var/sante.json").write_text(abime)
            subprocess.run(["grub2-editenv", str(self.d / "grubenv"), "set", "smoky_essais=1"], env=self.env)
            rc, pub = self.run_s("verifie")
            self.assertEqual((rc, pub.get("state"), self.counter()), (0, "ok", None), abime)
            (self.d / "var/sante.json").write_text(abime)
            self.assertEqual(self.run_s("arme", NEW)[0], 0, abime)
            self.booted(OLD, staged=NEW)

    def test_compteur_orphelin_nettoye(self):
        subprocess.run(["grub2-editenv", str(self.d / "grubenv"), "set", "smoky_essais=1"], env=self.env)
        rc, pub = self.run_s("verifie")
        self.assertEqual(pub["state"], "ok")
        self.assertIsNone(self.counter())


if __name__ == "__main__":
    unittest.main()
