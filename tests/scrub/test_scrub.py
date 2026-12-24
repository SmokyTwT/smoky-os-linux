"""v1.25 : contrôle mensuel du disque (/usr/libexec/smoky/scrub) avec un faux btrfs : rythme, secteur, jeu, reprise, erreurs.
    python3 -m unittest discover -s tests/scrub
"""
import json, os, shutil, signal, subprocess, sys, tempfile, time, unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
from pont import Pont  # noqa: E402

R = Path(__file__).resolve().parents[2] / "system"
SYSTEME = R if R.exists() else Path("/")
SCRUB = SYSTEME / "usr/libexec/smoky/scrub"
UNITES = SYSTEME / "usr/lib/systemd/system"

# Le faux garde son état comme le vrai (/var/lib/btrfs) ; textes et codes de sortie : btrfs-progs 6.17, cmds/scrub.c
BTRFS = r'''#!/usr/bin/python3
import json, os, sys, time
from pathlib import Path
d = Path(os.environ["FAUX"]); e = d / "btrfs.json"
lire = lambda: json.loads(e.read_text())
def poser(**k): t = d / f"t{os.getpid()}"; t.write_text(json.dumps({**lire(), **k})); os.replace(t, e)
a = sys.argv[2:]
with open(d / "appels", "a") as f: f.write(" ".join(a) + "\n")
if a == ["start", "--help"]:
    print("usage: btrfs scrub start" + ("\n --limit SIZE" if lire()["limite"] else "")); sys.exit()
if a[0] == "status":
    x = lire()
    print("UUID:             0-1\nScrub started:    Thu Dec 24\nStatus:           %s\nDuration:         0:20:00" % x["etat"])
    print("\tdata_bytes_scrubbed: 300000000000\n\ttree_bytes_scrubbed: 2000000000")
    for c, n in x["erreurs"].items(): print(f"\t{c}: {n}")
    sys.exit()
if a[0] == "cancel":
    if lire()["etat"] != "running": sys.exit(2)
    poser(etat="aborted"); print("scrub cancelled"); sys.exit()
x = lire()
if a[0] == "resume" and x["etat"] not in ("aborted", "interrupted"):
    print("scrub: nothing to resume"); sys.exit(2)
if x["panne"]: print("ERROR: " + x["panne"]); sys.exit(1)
poser(etat="running")
(d / "parti").touch()
fin = time.monotonic() + x["duree"]
while time.monotonic() < fin:
    time.sleep(0.02)
    if lire()["etat"] != "running": print("scrub canceled"); sys.exit(1)
poser(etat="finished")
if x["erreurs"].get("uncorrectable_errors"): print("ERROR: there are uncorrectable errors"); sys.exit(3)
'''


class Controle(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        (self.d / "bin").mkdir()
        (self.d / "bin/btrfs").write_text(BTRFS)
        (self.d / "bin/btrfs").chmod(0o755)
        self.faux()
        self.secteur(1)
        self.jeu(False)
        self.env = {**os.environ, "PATH": f"{self.d}/bin:{os.environ['PATH']}", "FAUX": str(self.d), "SMOKY_SYSFS_ROOT": str(self.d),
                    "SMOKY_RUN_DIR": str(self.d / "run"), "SMOKY_SCRUB_ETAT": str(self.d / "etat/scrub.json"), "SMOKY_SCRUB_PAS": "0.05"}

    def faux(self, etat="", duree=0, limite=True, panne="", **erreurs):
        (self.d / "btrfs.json").write_text(json.dumps(
            {"etat": etat, "duree": duree, "limite": limite, "panne": panne, "erreurs": erreurs}))

    def secteur(self, n):
        p = self.d / "sys/class/power_supply/ADP0"
        p.mkdir(parents=True, exist_ok=True)
        (p / "type").write_text("Mains\n"); (p / "online").write_text(f"{n}\n")

    def jeu(self, oui):
        (self.d / "run").mkdir(exist_ok=True)
        (self.d / "run/state.json").write_text(json.dumps({"game": {"active": oui}}))

    def lancer(self, *args, pendant=None):
        (self.d / "appels").unlink(missing_ok=True); (self.d / "parti").unlink(missing_ok=True)
        p = subprocess.Popen([sys.executable, str(SCRUB), *(args or ["--auto"])], env=self.env, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(p.kill)
        if pendant:
            for _ in range(400):
                if (self.d / "parti").exists():
                    break
                time.sleep(0.02)
            pendant(p)
        out = p.communicate(timeout=30)[0]
        self.assertNotIn("Traceback", out)
        return p.returncode, out

    def appels(self):
        """Ordres donnés à btrfs, sans les lectures."""
        f = self.d / "appels"
        return [l for l in f.read_text().splitlines() if not l.startswith("status") and "--help" not in l] if f.exists() else []

    def etat(self):
        return json.loads((self.d / "etat/scrub.json").read_text())

    def test_sans_erreur_puis_rien_pendant_30_jours(self):
        self.assertEqual(self.lancer()[0], 0)
        self.assertEqual(self.appels(), ["start -B -c 3 --limit 200m /var"])
        f = self.etat()["fini"]
        self.assertEqual((f["erreurs"], f["perdus"], f["octets"]), (0, 0, 302_000_000_000))
        self.assertEqual(oct((self.d / "etat/scrub.json").stat().st_mode & 0o777), "0o644")
        self.lancer()
        self.assertFalse((self.d / "appels").exists())             # btrfs même pas lancé
        self.assertIn("302 Go relus, aucune erreur", self.lancer("etat")[1])
        vieux = {"fini": {**f, "quand": (datetime.now().astimezone() - timedelta(days=31)).isoformat()}}
        (self.d / "etat/scrub.json").write_text(json.dumps(vieux))
        self.lancer()
        self.assertEqual(len(self.appels()), 1)

    def test_btrfs_ancien_sans_limite(self):
        self.faux(limite=False)
        self.lancer()
        self.assertEqual(self.appels(), ["start -B -c 3 /var"])

    def test_jamais_sur_batterie_ni_en_jeu(self):
        self.secteur(0)
        self.assertIn("sur batterie", self.lancer()[1])
        self.assertIn("sur batterie", self.lancer("maintenant")[1])
        self.secteur(1); self.jeu(True)
        self.assertIn("partie en cours", self.lancer()[1])
        self.assertFalse((self.d / "etat/scrub.json").exists())
        self.assertEqual(self.appels(), [])

    def test_debranche_puis_repris_au_meme_endroit(self):
        for raison, couper, rendre in (("sur batterie", lambda p: self.secteur(0), lambda: self.secteur(1)),
                                       ("partie en cours", lambda p: self.jeu(True), lambda: self.jeu(False)),
                                       ("arrêt du PC", lambda p: p.send_signal(signal.SIGTERM), lambda: None)):
            with self.subTest(raison):
                shutil.rmtree(self.d / "etat", True)
                self.faux(duree=20)
                debut = time.monotonic()
                code, out = self.lancer(pendant=couper)
                self.assertLess(time.monotonic() - debut, 10)
                self.assertEqual((code, self.etat()["pause"]), (0, raison), out)
                self.assertIn("cancel /var", self.appels())
                self.assertNotIn("fini", self.etat())
                rendre()
                self.faux(etat="aborted")
                self.lancer()
                self.assertEqual(self.appels(), ["resume -B -c 3 --limit 200m /var"])
                self.assertEqual(list(self.etat()), ["fini"])

    def test_pc_coupe_net(self):
        """Tué sans prévenir : le passage suivant reprend, ou recommence si btrfs n'a rien gardé."""
        self.faux(duree=20)
        self.lancer(pendant=lambda p: p.kill())
        self.assertIn("coupé", self.etat()["pause"])
        self.faux(etat="")
        self.lancer()
        self.assertEqual([a.split()[0] for a in self.appels()], ["resume", "start"])
        self.assertIn("fini", self.etat())

    def test_veille_pendant_le_controle(self):
        """Le noyau l'interrompt : ni erreur ni alerte, repris au passage suivant."""
        def veille(p):
            x = json.loads((self.d / "btrfs.json").read_text())
            (self.d / "btrfs.json").write_text(json.dumps({**x, "etat": "interrupted"}))
        self.faux(duree=20)
        self.assertEqual(self.lancer(pendant=veille)[0], 0)
        self.assertEqual(self.etat()["pause"], "interrompu")
        self.assertNotIn("fini", self.etat())

    def test_erreurs(self):
        self.faux(csum_errors=3, uncorrectable_errors=3, corrected_errors=0)
        self.assertEqual(self.lancer()[0], 0)                      # l'unité n'est pas « en échec » : le contrôle a bien marché
        self.assertEqual((self.etat()["fini"]["erreurs"], self.etat()["fini"]["perdus"]), (3, 3))
        self.assertIn("non réparables", self.lancer("etat")[1])

    def test_panne_garde_le_dernier_resultat(self):
        vieux = {"quand": "2026-01-01T10:00:00+01:00", "octets": 1, "erreurs": 0, "perdus": 0}
        (self.d / "etat").mkdir()
        (self.d / "etat/scrub.json").write_text(json.dumps({"fini": vieux}))
        self.faux(etat="finished", panne="not a btrfs filesystem")
        self.assertEqual(self.lancer()[0], 1)
        self.assertEqual((self.etat()["fini"], self.etat()["panne"]), (vieux, "ERROR: not a btrfs filesystem"))

    def test_deja_lance_a_la_main(self):
        self.faux(etat="running")
        self.assertIn("déjà en cours", self.lancer()[1])
        self.assertEqual(self.appels(), [])

    def test_unites(self):
        s = (UNITES / "smoky-scrub.service").read_text()
        for l in ("ConditionACPower=true", "Slice=smokyfond.slice", "IOSchedulingClass=idle", "StateDirectory=btrfs", "KillMode=mixed"):
            self.assertIn(l, s)
        if shutil.which("systemd-analyze") and SYSTEME == Path("/"):
            r = subprocess.run(["systemd-analyze", "verify", "--man=no", "smoky-scrub.timer"], capture_output=True, text=True)
            self.assertNotIn("smoky-scrub", r.stderr)


class Avis(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        p = mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.d / "e"), "SMOKY_SCRUB_ETAT": str(self.d / "scrub.json"),
                                         "XDG_RUNTIME_DIR": str(self.d)})
        p.start(); self.addCleanup(p.stop)
        self.m = Pont()
        self.addCleanup(self.m.fermer)

    def fini(self, quand, erreurs, perdus):
        (self.d / "scrub.json").write_text(json.dumps({"fini": {"quand": quand, "erreurs": erreurs, "perdus": perdus}}))

    def test_seulement_s_il_y_a_des_erreurs_et_une_fois(self):
        self.assertIsNone(self.m.erreurs_disque())
        self.fini("a", 0, 0)
        self.assertIsNone(self.m.erreurs_disque())
        self.fini("b", 3, 2)
        self.assertEqual([self.m.erreurs_disque() for _ in range(3)], [(2, 3), None, None])
        self.fini("c", 3, 2)
        self.assertEqual(self.m.erreurs_disque(), (2, 3))

    def test_textes(self):
        for args, attendu in (((0, 4), "rien n'est perdu"), ((1, 1), "1 endroit du disque ne se relit pas"),
                              ((2, 2), "2 endroits du disque ne se relisent pas")):
            f = self.d / "notify-send"
            f.write_text(f'#!/bin/sh\nshift $(($# - 1)); echo "$1" > {self.d}/corps\n'); f.chmod(0o755)
            with mock.patch.dict(os.environ, PATH=f"{self.d}:{os.environ['PATH']}"):
                self.m("alerte_disque", *args)
            self.assertIn(attendu, (self.d / "corps").read_text())


if __name__ == "__main__":
    unittest.main()
