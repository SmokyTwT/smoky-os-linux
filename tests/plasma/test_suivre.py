"""Widgets de la barre et du bureau avec le vrai « smokyctl suivre » : au repos une seule commande lancée, un changement
de mode affiché tout de suite, rien quand la session est verrouillée ; applis gourmandes.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/plasma      (après cargo build ou cargo test)
"""
import json, os, shutil, subprocess, tempfile, unittest
from pathlib import Path
from test_widgets import HERE, PLASMOIDS, QML_UI, QQuickView, QTest, QUrl
from test_centre_actions import Moteur

_construits = [HERE.parents[1] / "smokyd/target" / p / "smokyctl" for p in ("debug", "release")]
SMOKYCTL = os.environ.get("SMOKY_CTL") or max((str(p) for p in _construits if p.is_file()), default=None,
                                              key=os.path.getmtime) or shutil.which("smokyctl")


@unittest.skipUnless(SMOKYCTL, "smokyctl pas construit (cd smokyd && cargo build)")
class Suivre(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.delai, self.lancees, self.erreurs = 1, [], []         # attendus par Moteur
        (self.d / "bin").mkdir()
        os.symlink(SMOKYCTL, self.d / "bin/smokyctl")
        self.etat("SILENT", ac=0, temp=46)
        self.moteur = Moteur(self)

    def tearDown(self):
        for s in list(self.moteur.c):
            self.moteur.oublier(s)
        shutil.rmtree(self.d, ignore_errors=True)

    def etat(self, mode, ac, temp):
        """Comme smokyd : state.json puis state.env, remplacés d'un coup."""
        j = {"mode": mode, "on_ac": bool(ac), "battery": {"percent": 78, "watts": 8.0, "minutes_left": None if ac else 300},
             "cpu_temp_c": temp, "cpu_mhz": 900, "hint": "none", "helper": {"profile": "auto", "gpu_current": "eco"}}
        for nom, texte in (("state.json", json.dumps(j)), ("state.env", f"MODE={mode}\nON_AC={ac}\nCPU_TEMP_C={temp}\n")):
            (self.d / "tmp").write_text(texte)
            os.replace(self.d / "tmp", self.d / nom)

    def widget(self, nom, forme="desktop", stubs=("stubs", "stubs_moteur")):
        v = QQuickView()
        for i in (QML_UI, *(str(HERE / s) for s in stubs)):
            v.engine().addImportPath(i)
        v.rootContext().setContextProperty("stubForm", forme)
        v.rootContext().setContextProperty("moteur", self.moteur)
        v.engine().warnings.connect(lambda ws: self.erreurs.extend(x.toString() for x in ws))
        v.setSource(QUrl.fromLocalFile(str(PLASMOIDS / nom / "contents/ui/main.qml")))
        v.resize(320, 440); v.show()
        self.addCleanup(v.deleteLater)
        return v, v.rootObject()

    def jusqu_a(self, condition, ms=4000):
        for _ in range(ms // 20):
            if condition():
                return True
            QTest.qWait(20)
        return False

    def test_une_commande_au_repos_puis_le_changement_tout_de_suite(self):
        _v, r = self.widget("org.smoky.mode", "panel")
        self.assertTrue(self.jusqu_a(lambda: r.property("mode") == "SILENT"))
        self.assertEqual(r.property("stat"), "CPU 46 °C")
        QTest.qWait(6000)                                       # avant : un « cat » toutes les 5 s
        self.assertEqual(len(self.lancees), 2, self.lancees)    # le premier état, puis l'attente
        self.etat("SECTEUR", ac=1, temp=47)
        self.assertTrue(self.jusqu_a(lambda: r.property("mode") == "SECTEUR", 1000), "changement de mode en retard")
        self.assertEqual(r.property("stat"), "CPU 47 °C")
        self.assertEqual(self.erreurs, [])

    def test_smokyd_arrete_puis_revenu(self):
        for f in ("state.json", "state.env"):
            (self.d / f).unlink()
        _v, r = self.widget("org.smoky.mode", "panel")
        self.assertTrue(self.jusqu_a(lambda: len(self.lancees) >= 2))
        self.assertEqual(r.property("mode"), "SMOKY")
        self.etat("SILENT", ac=0, temp=46)
        self.assertTrue(self.jusqu_a(lambda: r.property("mode") == "SILENT", 7000))

    def test_commande_absente_sans_boucle(self):
        (self.d / "bin/smokyctl").unlink()
        self.d.joinpath("bin/smokyctl").write_text("#!/bin/sh\nexit 1\n")
        (self.d / "bin/smokyctl").chmod(0o755)
        _v, r = self.widget("org.smoky.energie")
        QTest.qWait(2500)
        self.assertEqual(len(self.lancees), 1)                  # nouvel essai toutes les 5 s, pas en boucle
        self.assertFalse(r.property("online"))

    def suivi(self, r):
        return next(c for c in r.childItems() if c.objectName() == "suivi")

    def test_verrouillage(self):
        _v, r = self.widget("org.smoky.energie")
        self.assertTrue(self.jusqu_a(lambda: r.property("mode") == "SILENT"))
        s = self.suivi(r)
        veilleur = [o for c in s.childItems() for i in c.childItems() for o in i.children() if o.property("iface")]
        self.assertEqual([o.property("iface") for o in veilleur], ["org.freedesktop.ScreenSaver"])
        veilleur[0].dbusActiveChanged(True)
        self.assertTrue(self.lancees[-1].endswith("--top --pause"), self.lancees)
        n = len(self.lancees)
        veilleur[0].dbusActiveChanged(False)                    # déverrouillé : relu tout de suite
        self.assertEqual(len(self.lancees), n + 1)
        self.assertIn("suivre - ", self.lancees[-1])
        self.assertNotIn("--pause", self.lancees[-1])

    def test_plasma_sans_module_dbus(self):
        """Seule la pause au verrouillage est perdue : le widget marche quand même."""
        t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, True)
        shutil.copytree(HERE / "stubs", t / "stubs")
        shutil.rmtree(t / "stubs/org/kde/plasma/workspace")
        _v, r = self.widget("org.smoky.mode", "panel", stubs=(str(t / "stubs"), "stubs_moteur"))
        self.assertTrue(self.jusqu_a(lambda: r.property("mode") == "SILENT"))
        self.assertTrue(all("workspace.dbus" in e or "Verrou" in e for e in self.erreurs), self.erreurs)

    def test_aujourd_hui_suit_le_planner(self):
        env = {k: os.environ.get(k) for k in ("XDG_DATA_HOME", "TZ")}
        os.environ["XDG_DATA_HOME"] = str(self.d)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.update({k: v}) for k, v in env.items()])
        p = self.d / "smoky-planner"; p.mkdir()
        _v, r = self.widget("org.smoky.aujourdhui")
        self.assertTrue(self.jusqu_a(lambda: len(self.lancees) == 2), self.lancees)
        (p / "tmp").write_text(json.dumps({"sessions": [], "homework": [{"id": "a", "title": "DM", "due": "2020-01-01"}]}))
        os.replace(p / "tmp", p / "planner.json")
        devoirs = lambda: r.homework().toVariant() if hasattr(r.homework(), "toVariant") else r.homework()
        self.assertTrue(self.jusqu_a(lambda: len(devoirs()) == 1), "devoir ajouté dans Planner pas affiché")
        QTest.qWait(1500)
        self.assertEqual(len(self.lancees), 3, self.lancees)

    def test_applis_gourmandes(self):
        """Noms lisibles, parts de processeur et ordre, sur un faux /proc."""
        proc = self.d / "proc"
        applis = [("101", "firefox", "/usr/lib64/firefox/firefox", 900), ("102", "Isolated Web Co", "/usr/lib64/firefox/firefox -contentproc", 300),
                  ("103", "smoky-planner", "/usr/bin/smoky-planner --ouvrir devoir:a", 700), ("104", "python3", "/usr/bin/python3 /opt/x/outil.py -v", 650),
                  ("105", "python3", "/usr/bin/python3 -m autre", 640), ("106", "a) b (c", "a", 5000), ("107", "kwin_wayland", "kwin_wayland", 20),
                  ("108", 'dit "x"', "x", 4000), ("109", "smokyd", "/usr/bin/smokyd", 0)]

        def ecrire(tour):
            for pid, comm, cmd, tics in applis:
                (proc / pid).mkdir(parents=True, exist_ok=True)
                (proc / pid / "stat").write_text(f"{pid} ({comm}) S 1 1 1 0 -1 0 0 0 0 0 {100 + tics * tour} {7 * tour} 0 0 20 0 1 0\n")
                (proc / pid / "cmdline").write_bytes(cmd.replace(" ", "\0").encode() + b"\0")
        env = dict(os.environ, SMOKY_PROC=str(proc), XDG_RUNTIME_DIR=str(self.d), SMOKY_RUN_DIR=str(self.d))
        lire = lambda: json.loads(subprocess.run([SMOKYCTL, "suivre", "-", "--top"], env=env, capture_output=True, text=True).stdout.split("\n", 1)[1])
        for applis, attendu in ((applis, [("a) b (c", 5007), ('dit "x"', 4007), ("Navigateur", 1214)]),
                                (applis[:3], [("Navigateur", 1214), ("SMOKY Planner", 707)]),
                                (applis[2:5], [("SMOKY Planner", 707), ("outil.py", 657), ("autre", 647)])):
            shutil.rmtree(proc, ignore_errors=True)
            (self.d / "smoky-top").unlink(missing_ok=True)
            ecrire(1)
            self.assertNotIn("top", lire())                     # premier relevé : rien à comparer
            # relevé vieilli de 1000 s : le temps d'exécution du test ne compte plus
            t, reste = (self.d / "smoky-top").read_text().split("\n", 1)
            (self.d / "smoky-top").write_text(f"{float(t) - 1000}\n{reste}")
            ecrire(200)
            top = lire()["top"]
            self.assertEqual([x["name"] for x in top], [n for n, _ in attendu])
            for x, (_, tics) in zip(top, attendu):
                part = tics * 199 / os.sysconf("SC_CLK_TCK") / 1000 / os.cpu_count() * 100
                self.assertAlmostEqual(float(x["val"].replace(",", ".").rstrip(" %")), part, delta=max(0.6, part * 0.02))
            self.assertNotIn("top", lire())                     # trop tôt : le widget garde sa liste


if __name__ == "__main__":
    unittest.main()
