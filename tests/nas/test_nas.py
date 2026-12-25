"""SMOKY NAS, synchro de fond : ce qui ne doit jamais arriver, et l'unité du minuteur. La fenêtre et la connexion : nas/tests (Rust).
    python3 -m unittest discover -s tests/nas
"""
import fcntl, json, os, shutil, subprocess, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from outils import NAS, ROOT, Bac  # noqa: E402


class Prudence(Bac):
    def ordres(self, cote="nouveau"):
        return [x["args"] for x in self.noté(cote) if x["args"][0] != "obscure"]

    def test_sauvegarde_ne_supprime_jamais_sur_le_nas(self):
        self.poser("nouveau", self.reglages(self.paire()))
        self.assertEqual(self.synchro().returncode, 0)
        (a,) = self.ordres()
        self.assertEqual((a[0], a[2]), ("copy", ":smb,host=192.168.1.50,user=smoky:Photos/Cours"))
        self.assertFalse([x for x in a if "delete" in x or x == "sync"])

    def test_sens_inconnu_ou_paire_abimee_ne_synchronise_rien(self):
        """L'ancien prenait tout sens inconnu pour « deux sens », et un dossier vide pour le dossier courant."""
        sans_dossier = self.paire(id="p3") | {"local": ""}
        self.poser("nouveau", self.reglages(self.paire(sens="miroir"), {"local": "/", "sens": "deux sens"}, sans_dossier, 3))
        self.assertEqual(self.synchro().returncode, 1)
        self.assertEqual(self.ordres(), [])
        e = self.lire("nouveau")
        self.assertIn("sens inconnu", e["p1"]["message"])
        self.assertEqual(e["p3"]["message"], "dossier du PC introuvable")

    def test_nom_d_utilisateur_avec_virgule(self):
        """Sans guillemets, rclone lirait « ,host=ailleurs » comme une option : le mot de passe partirait ailleurs."""
        r = self.reglages(self.paire())
        r["utilisateur"] = 'x,host=ailleurs"'
        self.poser("nouveau", r)
        self.synchro()
        self.assertEqual(self.ordres()[0][2], ':smb,host=192.168.1.50,user="x,host=ailleurs""":Photos/Cours')

    def test_une_seule_synchro_a_la_fois(self):
        """Le verrou est celui de l'ancienne version : le minuteur et l'appli ne se gênent pas."""
        self.poser("nouveau", self.reglages(self.paire()), {})
        with open(self.d / "nouveau/etat/smoky/nas.lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            p = self.synchro()
        self.assertEqual((p.returncode, p.stderr), (1, "SMOKY NAS : une synchronisation est déjà en cours\n"))
        self.assertEqual(self.ordres(), [])
        self.assertEqual(self.synchro().returncode, 0)

    def test_outils_absents(self):
        self.poser("nouveau", self.reglages(self.paire()))
        p = self.synchro(SMOKY_SECRET_TOOL="/absent")
        self.assertEqual((p.returncode, p.stderr), (1, "SMOKY NAS : le trousseau ne répond pas : déverrouille-le puis réessaie\n"))
        self.assertEqual(self.synchro(SMOKY_RCLONE="/absent").returncode, 1)
        self.assertEqual(self.lire("nouveau")["p1"]["message"], "rclone introuvable")

    def test_sans_configuration_ne_fait_rien(self):
        p = self.synchro()
        self.assertEqual((p.returncode, p.stdout + p.stderr), (0, ""))
        self.assertEqual(self.ordres(), [])

    def test_commande_inconnue(self):
        p = subprocess.run([NAS, "tout-effacer"], env=self.env("nouveau"), capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 2)


@unittest.skipUnless(os.environ.get("SMOKY_VRAI_RCLONE"), "SMOKY_VRAI_RCLONE=/chemin/rclone (1.66 ou plus)")
class VraiRclone(Bac):
    """Les mêmes options, avec le vrai rclone, sur deux dossiers de cette machine."""

    def setUp(self):
        super().setUp()
        (self.d / "bin/rclone").write_text(
            f'#!{sys.executable}\nimport os, sys\nv = {os.environ["SMOKY_VRAI_RCLONE"]!r}\n'
            'os.execv(v, [v] + [os.environ["HOME"] + "/nas/" + a.split(":", 2)[2] if a.startswith(":smb,") else a for a in sys.argv[1:]])\n')
        self.poser("nouveau", self.reglages(self.paire(sens="deux sens")))
        self.pc, self.nas = self.d / "pc/Cours", self.d / "nouveau/nas/Photos/Cours"
        self.nas.mkdir(parents=True)

    def passer(self):
        self.synchro(XDG_CACHE_HOME=str(self.d / "cache"))
        return self.lire("nouveau")["p1"]

    def test_etat_perdu_garde_le_plus_recent(self):
        (self.pc / "cours.txt").write_text("ancien, sur le PC")
        os.utime(self.pc / "cours.txt", (1e9, 1e9))
        (self.nas / "cours.txt").write_text("corrigé hier, sur le NAS")
        self.assertTrue(self.passer()["ok"])
        self.assertEqual((self.pc / "cours.txt").read_text(), "corrigé hier, sur le NAS")

    def test_verrou_d_une_synchro_coupee(self):
        (self.pc / "a.txt").write_text("a")
        self.assertTrue(self.passer()["ok"])
        base = next((self.d / "cache/rclone/bisync").glob("*.path1.lst"))
        verrou = base.with_name(base.name.removesuffix(".path1.lst") + ".lck")

        def coupee(expire):
            verrou.write_text(json.dumps({"Session": "x", "PID": "1", "TimeRenewed": "2020-12-01T10:00:00Z", "TimeExpires": expire}))
        (self.pc / "b.txt").write_text("b")
        coupee("2099-01-01T00:00:00Z")
        self.assertEqual(self.passer()["message"], "synchro précédente coupée, reprise au prochain passage")
        for nom in ("b.txt", "c.txt"):                       # sans avant-dernière liste (code 7), puis avec
            (self.pc / nom).write_text(nom)
            coupee("2020-12-01T10:02:00Z")
            st = self.passer()
            self.assertTrue(st["ok"] and st["initialise"], st)
            self.assertTrue((self.nas / nom).exists())
        (self.pc / "a.txt").unlink()                          # et une suppression passe de nouveau normalement
        self.assertTrue(self.passer()["ok"])
        self.assertFalse((self.nas / "a.txt").exists())


# Dans l'image construite, les tests sont lancés sans system/ à côté : prendre les unités installées.
UNITES = next(d for d in (ROOT / "system/usr/lib/systemd/user", Path("/usr/lib/systemd/user")) if (d / "smoky-nas-sync.service").is_file())


def cles(fichier: Path) -> dict:
    """Unité systemd → {(section, clé): [valeurs]} (commentaires ignorés)."""
    out, sec = {}, None
    for ln in fichier.read_text().splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        if ln.startswith("["):
            sec = ln.strip("[]")
        elif "=" in ln:
            k, v = ln.split("=", 1)
            out.setdefault((sec, k.strip()), []).append(v.strip())
    return out


class Minuteur(Bac):
    """Autonomie : NAS en pause (pas configuré) → systemd saute la synchro sans rien lancer."""

    def test_synchro_sautee_sans_configuration(self):
        u = cles(UNITES / "smoky-nas-sync.service")
        self.assertIn("%E/smoky/nas.json", u[("Unit", "ConditionPathExists")])       # %E = $XDG_CONFIG_HOME du compte
        self.assertEqual(u[("Service", "ExecStart")], ["/usr/bin/smoky-nas sync"])
        self.assertEqual(u[("Service", "Type")], ["oneshot"])

    def test_minuteur_groupe_ses_reveils(self):
        t = cles(UNITES / "smoky-nas-sync.timer")
        self.assertEqual(t[("Timer", "OnUnitActiveSec")], ["15min"])
        self.assertEqual(t[("Timer", "AccuracySec")], ["5min"])
        self.assertEqual(t[("Install", "WantedBy")], ["timers.target"])

    def test_condition_avec_systemd(self):
        """Évaluée par systemd lui-même (gestionnaire utilisateur) quand systemd-analyze est là."""
        if not shutil.which("systemd-analyze"):
            self.skipTest("systemd-analyze absent")
        (self.d / "run").mkdir(mode=0o700)
        env = dict(self.env("nouveau"), XDG_RUNTIME_DIR=str(self.d / "run"))

        def evalue():
            return subprocess.run(["systemd-analyze", "--user", "condition", "ConditionPathExists=%E/smoky/nas.json"], env=env,
                                  capture_output=True, text=True, timeout=30)
        r = evalue()
        if "Conditions" not in r.stdout + r.stderr:
            self.skipTest("gestionnaire utilisateur indisponible ici : " + (r.stderr.strip()[-200:]))
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.poser("nouveau", self.reglages())
        self.assertEqual(evalue().returncode, 0)


if __name__ == "__main__":
    unittest.main()
