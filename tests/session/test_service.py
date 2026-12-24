"""Le service de session en vrai : démarrage sans smokyd ni Plasma, fichiers abîmés, rappels de cours pendant le silence, agendas à
relire, sobriété. Le reste est éprouvé par tests/notify et tests/planner, et comparé à la v1.26 par test_equivalence.py.
    python3 -m unittest discover -s tests/session
"""
import json, os, shutil, signal, subprocess, sys, tempfile, time, unittest
from datetime import datetime, timedelta
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path[:0] = [str(ICI), str(ICI.parent / "notify")]
from pont import SESSION, SYSTEME, UNITES  # noqa: E402
import test_session_auto as base  # noqa: E402
from test_avis_repetes import Scene  # noqa: E402


def reveils(s):
    return int(Path(f"/proc/{s.p.pid}/status").read_text().split("\nvoluntary_ctxt_switches:")[1].split()[0])


class Vrai(unittest.TestCase):
    def scene(self, **k):
        s = Scene(**k)
        self.addCleanup(s.arreter)
        return s

    def lancer(self, s):
        s.p = subprocess.Popen([SESSION, "--service"], env=s.env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        time.sleep(0.3)

    def test_smokyd_pas_encore_la_aucun_reveil_puis_tout_de_suite(self):
        s = self.scene(SMOKY_NOTIFY_POLL="30")
        self.lancer(s)
        a = reveils(s); time.sleep(1.5)
        self.assertEqual(reveils(s) - a, 0)                     # avant : relu toutes les 3 s
        s.etat("SILENT", on_ac=False)
        s.attendre(lambda: s.appels("balooctl6"), 3); s.calme()
        self.assertTrue(s.appels("balooctl6"))
        (s.d / "run/state.json").unlink(); time.sleep(0.3)      # smokyd relancé
        a = reveils(s); time.sleep(1.5)
        self.assertEqual(reveils(s) - a, 0)
        s.etat("BEAST", egpu_enabled=True)
        s.attendre(lambda: s.avis("Mode BEAST"), 3); s.calme()
        self.assertEqual(len(s.avis("Mode BEAST")), 1)

    def test_fichiers_abimes_partout(self):
        s = self.scene()
        for n in ("cfg/smoky", "planner", "etat/smoky", "session/smoky-notify", "etat/smoky-planner"):
            (s.d / n).mkdir(parents=True, exist_ok=True)
        s.etat(); s.demarrer()
        fichiers = ["run/state.json", "run/update.json", "run/sante.json", "cfg/smoky/auto.json", "cfg/smoky/hz-auto", "planner/planner.json", "planner/semaine.json",
                    "session/smoky-notify/hz", "session/smoky-notify/pause", "etat/smoky/auto-son.json", "etat/smoky/auto-ecrans.json", "cfg/kwinoutputconfig.json",
                    "etat/smoky/sauvegarde.json", "session/smoky-notify.json", "planner/rappels.json"]
        for contenu in (b"", b"{", b"[]", b"null", b"3", b'"x"', b"\xff\xfe\x00", b"[" * 200_000, b'{"game": 3, "helper": [], "staged": 4, "sessions": {"a": 1}}',
                        b'{"time": {}, "mode": 7, "on_ac": "x", "hint": [], "staged": {"digest": []}, "since": 3, "state": "ready", "sorties": 3, "laisses": {}}'):
            for f in fichiers:
                (s.d / f).write_bytes(contenu)
            s.etat(attente=0.05)
            (s.d / "run/state.json").write_bytes(contenu)
            time.sleep(0.05)
            self.assertIsNone(s.p.poll(), contenu[:20])
        s.etat("BEAST", egpu_enabled=True)
        s.attendre(lambda: s.avis("Mode BEAST")); s.calme()
        self.assertEqual(len(s.avis("Mode BEAST")), 1)

    def test_agenda_en_ligne_relu_par_systemd(self):
        s = self.scene()
        (s.d / "proc/net").mkdir(parents=True)
        s.env["SMOKY_PROC"] = str(s.d / "proc")
        s.faux("busctl", "echo 'u 4'; echo 'u 2'")
        (s.d / "planner").mkdir()
        (s.d / "planner/planner.json").write_text(json.dumps({"sources": [{"id": "a", "name": "ADE", "url": "https://ade.exemple.fr/secret", "last_import": ""}]}))
        s.etat(); s.demarrer(); s.calme()
        self.assertEqual(s.appels("systemctl"), [])                                    # hors ligne
        (s.d / "proc/net/route").write_text("Iface Destination Gateway Flags\nwlan0 00000000 0101A8C0 0003\n")
        for _ in range(4):
            s.etat()
        s.calme()
        self.assertEqual(s.appels("systemctl"), ["systemctl --user start smoky-planner-actualiser.service"])      # puis 1 min d'attente
        self.assertNotIn("secret", "\n".join(s.appels()))

    def test_sobre(self):
        """300 séances : un seul fil, peu de mémoire à lui, rien de plus après cent changements de mode."""
        s = self.scene()
        n = datetime.now()
        (s.d / "planner").mkdir()
        (s.d / "planner/planner.json").write_text(json.dumps({"sessions": [
            {"id": str(i), "title": "TD " * 20, "kind": "TD", "notes": "x" * 2000, "start": (n + timedelta(days=i % 150, hours=5)).isoformat(),
             "end": (n + timedelta(days=i % 150, hours=6)).isoformat()} for i in range(300)]}))
        s.etat(); s.demarrer(); s.calme()

        def prive():
            t = Path(f"/proc/{s.p.pid}/smaps_rollup").read_text()
            return sum(int(l.split()[1]) for l in t.splitlines() if l.startswith("Private_Dirty"))
        a = prive()
        self.assertLess(a, 2048, "ko")
        for i in range(100):
            s.etat(("SILENT", "SECTEUR")[i % 2], on_ac=bool(i % 2), attente=0.02)
        s.calme()
        self.assertLess(prive() - a, 512)
        self.assertEqual(len(os.listdir(f"/proc/{s.p.pid}/task")), 1)

    def test_commande_des_cours_pour_helper(self):
        with tempfile.TemporaryDirectory() as d:
            n = datetime.now().replace(second=0, microsecond=0)
            b, e = n - timedelta(minutes=30), n + timedelta(minutes=30)
            Path(d, "planner.json").write_text(json.dumps({"sessions": [
                {"id": "1", "title": "secret", "kind": "TD", "start": b.isoformat(), "end": n.isoformat()},
                {"id": "2", "title": "secret", "kind": "CM", "start": n.isoformat(), "end": e.isoformat()}]}))
            r = subprocess.run([SESSION, "cours"], env={**os.environ, "SMOKY_PLANNER_DIR": d}, capture_output=True, text=True, timeout=20)
            self.assertEqual(json.loads(r.stdout), [[b.isoformat(), e.isoformat()]])
            r = subprocess.run([SESSION, "cours"], env={**os.environ, "SMOKY_PLANNER_DIR": d + "/rien"}, capture_output=True, text=True, timeout=20)
            self.assertEqual(json.loads(r.stdout), [])

    def test_sans_argument_l_aide(self):
        r = subprocess.run([SESSION], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 64)
        self.assertIn("smoky-notify.service", r.stderr)


@unittest.skipUnless(base.BUS and base.PY_GI, "dbus-daemon ou PyGObject absent")
class PendantUnCours(base.VraiBus):
    """Le rappel du cours suivant arrive pendant le cours : le silence doit être levé AVANT que l'avis parte."""
    locals().update({n: None for n in dir(base.VraiBus) if n.startswith("test_")})      # déjà lancés par tests/notify

    def test_rappel_du_cours_suivant_vu(self):
        s = self.scene()
        n = datetime.now()
        suivant = n + timedelta(minutes=15, seconds=4)
        base.poser(s.d / "planner", [base.seance(n - timedelta(hours=1), suivant), base.seance(suivant, suivant + timedelta(hours=1), "TD", 2)], 15)
        s.etat(); s.demarrer(); s.attendre(self.silences)
        s.attendre(lambda: s.avis("Dans 15 min"), 8); s.calme()
        vus = [l for l in s.appels() if l.startswith(("plasma-", "notify-send"))]
        self.assertEqual([v.split()[0] for v in vus], ["plasma-pret", "plasma-silence", "plasma-rendu", "notify-send"], vus)
        self.assertLess(abs((datetime.now() - n).total_seconds() - 4), 3)

    def test_arret_normal_silence_rendu(self):
        s = self.scene()
        s.etat(**self.JEU); s.demarrer(); s.attendre(self.silences)
        s.p.send_signal(signal.SIGTERM)
        s.attendre(lambda: "plasma-rendu" in self.silences(), 5)
        self.assertEqual(self.silences()[-1], "plasma-rendu")


class Unites(unittest.TestCase):
    def test_un_seul_service_reste_en_memoire(self):
        residents = {u.name for u in UNITES.glob("smoky-*.service") if "WantedBy=graphical-session.target" in u.read_text() and "Type=oneshot" not in u.read_text()}
        self.assertEqual(residents, {"smoky-notify.service"})

    def test_programmes_lances_a_la_demande(self):
        for u, module in (("smoky-planner-actualiser", "smoky_planner.reminders"), ("smoky-campus-echeances", "smoky_campus.auto")):
            t = (UNITES / f"{u}.service").read_text()
            self.assertIn("Type=oneshot", t)
            self.assertIn(f"ExecStart=/usr/bin/python3 -P -m {module}\n", t)
            self.assertNotIn("[Install]", t)
            lib = SYSTEME / "usr/lib" / module.split("_planner")[0].split("_campus")[0].replace("smoky", "smoky-" + module.split(".")[0].split("_")[1])
            self.assertTrue((lib / (module.replace(".", "/") + ".py")).is_file(), lib)

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze absent")
    def test_unites_lisibles_par_systemd(self):
        with tempfile.TemporaryDirectory() as d:
            for u in ("smoky-notify", "smoky-planner-actualiser", "smoky-campus-echeances"):
                t = (UNITES / f"{u}.service").read_text().replace("/usr/bin/smoky-session", "/bin/true")
                Path(d, f"{u}.service").write_text(t)
            r = subprocess.run(["systemd-analyze", "verify", "--man=no", *map(str, Path(d).glob("*.service"))], capture_output=True, text=True,
                               env={**os.environ, "SYSTEMD_UNIT_PATH": f"{d}:"})
            self.assertEqual([l for l in r.stderr.splitlines() if "Unknown" in l or "Failed to parse" in l or "Invalid" in l], [])


if __name__ == "__main__":
    unittest.main()
