"""SMOKY CAMPUS de bout en bout (sans écran) : connexion, synchro, téléchargement, envoi vers Planner,
retour SSO, déconnexion — contre le faux Moodle, avec un faux trousseau."""
import base64, hashlib, json, os, stat, subprocess, sys, tempfile, time, unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent
LIB = os.environ.get("SMOKY_CAMPUS_LIB", str(HERE.parents[1] / "system/usr/lib/smoky-campus"))
PLANNER = os.environ.get("SMOKY_PLANNER_LIB", str(HERE.parents[1] / "system/usr/lib/smoky-planner"))
sys.path[:0] = [str(HERE), LIB, PLANNER]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("SMOKY_MULTI_INSTANCE", "1")   # ne jamais passer la main à la fenêtre d'un autre test
import fake_moodle
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
app = QGuiApplication.instance() or QGuiApplication([])


def wait(b, timeout=15):
    t = time.time()
    QTest.qWait(50)
    while b.busy and time.time() - t < timeout:
        QTest.qWait(50)


class Bout_en_bout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.url = fake_moodle.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.vault = d / "vault"
        fake = d / "secret-tool"
        fake.write_text(f'#!/bin/sh\ncase "$1" in store) cat > {self.vault};; lookup) [ -f {self.vault} ] && cat {self.vault};; clear) rm -f {self.vault};; esac\n')
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        os.environ.update(SMOKY_CAMPUS_DIR=str(d / "data"), SMOKY_CAMPUS_FILES=str(d / "docs"),
                          SMOKY_PLANNER_DIR=str(d / "planner"), SMOKY_SECRET_TOOL=str(fake),
                          SMOKY_CAMPUS_NO_OPEN="1", SMOKY_CAMPUS_NO_SYNC="1", SMOKY_PLANNER_LIB=PLANNER)
        from smoky_campus import app as a
        self.a = a

    def tearDown(self):
        self.tmp.cleanup()

    def test_parcours_complet(self):
        b = self.a.Backend()
        self.assertEqual(b.page, "login")
        b.checkSite(self.url); wait(b)
        self.assertEqual(b.loginMode, "password")
        b.login(self.url, "etudiant", "faux"); wait(b)
        self.assertEqual(b.page, "login")
        self.assertIn("incorrect", b.message)
        b.login(self.url, "etudiant", "secret"); wait(b); wait(b)
        self.assertEqual(b.page, "main")
        self.assertEqual(self.vault.read_text(), fake_moodle.TOKEN)      # jeton dans le trousseau
        self.assertEqual([c["name"] for c in b.courses], ["Automatique L1", "Allemand"])
        self.assertEqual(b.grades[0]["grade"] + " / " + b.grades[0]["max"], "14,50 / 20")
        f = b.sections[0]["items"][0]["files"][0]
        self.assertNotIn(f["path"], b.locaux)
        b.openFile(f["url"], f["name"]); wait(b)
        self.assertIn(b.sections[0]["items"][0]["files"][0]["path"], b.locaux)
        # v1.12 : échéances avec l'état de chaque devoir, et le test du calendrier
        self.assertEqual([(x["name"], x["etatTexte"]) for x in b.echeances],
                         [("TD 1 à rendre", "Brouillon non envoyé"), ("Quiz 1", "Test à faire"),
                          ("Leçon piégée", "Leçon à faire"), ("Rédaction", "Rendu")])
        self.assertEqual(b.aFaire, 3)
        ech = Path(os.environ["SMOKY_CAMPUS_DIR"]) / "echeances.json"
        self.assertTrue(ech.exists())
        aid = b.assignments[0]["id"]
        b.addToPlanner(aid)
        self.assertTrue(b.assignments[0]["planned"])
        self.assertTrue(b.echeances[0]["planned"])
        from smoky_planner import model as pm
        self.assertEqual(pm.Planner().homework[0].title, "TD 1 à rendre")
        # Relance de l'appli : tout est là, même hors ligne
        b2 = self.a.Backend()
        self.assertEqual((b2.page, b2.online, b2.user), ("main", True, "Smoky Test"))
        self.assertEqual(b2.echeances[0]["etat"], "brouillon")
        b2.logout()
        self.assertFalse(self.vault.exists())
        self.assertFalse(ech.exists())                # déconnexion : états et notes effacés aussi
        self.assertEqual(self.a.Backend().page, "login")
        self.assertTrue(Path(f["path"]).exists())     # les fichiers téléchargés restent

    def test_hors_ligne_garde_les_echeances(self):
        b = self.a.Backend()
        b.login(self.url, "etudiant", "secret"); wait(b); wait(b)
        self.assertEqual(b.aFaire, 3)
        # la Moodle devient injoignable (réseau coupé) : la copie hors ligne reste, message clair
        from smoky_campus import store
        c = store.data_dir() / "cache.json"
        d = json.loads(c.read_text())
        mort = "http://127.0.0.1:9"
        d["site"] = mort
        c.write_text(json.dumps(d))
        e = store.data_dir() / "echeances.json"
        de = json.loads(e.read_text())
        de["site"] = mort
        e.write_text(json.dumps(de))
        self.vault.write_text(fake_moodle.TOKEN)
        b2 = self.a.Backend()
        b2.refresh(); wait(b2)
        self.assertTrue(b2.message.startswith("Hors ligne"), b2.message)
        self.assertEqual(b2.aFaire, 3)
        self.assertEqual(b2.echeances[0]["etatTexte"], "Brouillon non envoyé")
        self.assertNotIn(fake_moodle.TOKEN, b2.message)

    def test_retour_sso(self):
        b = self.a.Backend()
        from smoky_campus import store
        passport = "p4ss"
        f = store.data_dir() / "sso.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"site": self.url, "passport": passport, "time": time.time()}))
        sig = hashlib.md5((self.url + passport).encode()).hexdigest()
        tok = base64.b64encode(f"{sig}:::{fake_moodle.TOKEN}".encode()).decode()
        b.handleUrl(f"smokycampus://token={tok}"); wait(b); wait(b)
        self.assertEqual(b.page, "main")
        self.assertFalse(f.exists())                  # passeport à usage unique
        b.handleUrl(f"smokycampus://token={tok}")     # rejoué : refusé
        self.assertIn("Aucune connexion en attente", b.message)

    def test_fenetre_sans_erreur(self):
        d = self.tmp.name
        shot = os.environ.get("SMOKY_CAMPUS_CAPTURE") or str(Path(d) / "campus.png")
        env = dict(os.environ, SMOKY_CAMPUS_SCREENSHOT=shot, PYTHONPATH=LIB, HOME=d)
        r = subprocess.run([sys.executable, "-m", "smoky_campus.app"], env=env, capture_output=True, text=True, timeout=90)
        errors = [l for l in r.stderr.splitlines() if any(k in l for k in ("Error", "error:", "is not defined", "Cannot"))]
        self.assertEqual(errors, [], r.stderr[-2000:])
        self.assertTrue(Path(shot).stat().st_size > 5000)


if __name__ == "__main__":
    unittest.main()
