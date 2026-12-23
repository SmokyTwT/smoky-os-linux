"""Widgets de la barre et du bureau avec le vrai « smokyctl suivre » : au repos une seule commande lancée, un changement
de mode affiché tout de suite, rien quand la session est verrouillée ; mêmes applis gourmandes que le script « stats ».
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/plasma      (après cargo build ou cargo test)
"""
import json, os, shutil, subprocess, tempfile, unittest
from pathlib import Path
from test_widgets import HERE, PLASMOIDS, QML_UI, QQuickView, QTest, QUrl
from test_centre_actions import Moteur

_construits = [HERE.parents[1] / "smokyd/target" / p / "smokyctl" for p in ("debug", "release")]
SMOKYCTL = os.environ.get("SMOKY_CTL") or max((str(p) for p in _construits if p.is_file()), default=None,
                                              key=os.path.getmtime) or shutil.which("smokyctl")
_stats = HERE.parents[1] / "system/usr/libexec/smoky/stats"
STATS = str(_stats) if _stats.exists() else "/usr/libexec/smoky/stats"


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

    def test_memes_applis_que_stats(self):
        """Noms, parts et ordre identiques au script Python (encore utilisé par ailleurs), sur un faux /proc."""
        proc = self.d / "proc"
        applis = [("101", "firefox", "/usr/lib64/firefox/firefox", 900), ("102", "Isolated Web Co", "/usr/lib64/firefox/firefox -contentproc", 300),
                  ("103", "python3", "/usr/bin/python3 -m smoky_planner", 700), ("104", "python3", "/usr/bin/python3 /opt/x/outil.py -v", 650),
                  ("105", "python3", "/usr/bin/python3 -m autre", 640), ("106", "a) b (c", "a", 5000), ("107", "kwin_wayland", "kwin_wayland", 20),
                  ("108", 'dit "x"', "x", 4000), ("109", "smokyd", "/usr/bin/smokyd", 0)]

        def ecrire(tour):
            for pid, comm, cmd, tics in applis:
                (proc / pid).mkdir(parents=True, exist_ok=True)
                (proc / pid / "stat").write_text(f"{pid} ({comm}) S 1 1 1 0 -1 0 0 0 0 0 {100 + tics * tour} {7 * tour} 0 0 20 0 1 0\n")
                (proc / pid / "cmdline").write_bytes(cmd.replace(" ", "\0").encode() + b"\0")
        for sous in (applis, applis[:3], applis[2:5]):
            applis = sous
            shutil.rmtree(proc, ignore_errors=True)
            env = dict(os.environ, SMOKY_PROC=str(proc), XDG_RUNTIME_DIR=str(self.d), SMOKY_RUN_DIR=str(self.d))
            lire = lambda: json.loads(subprocess.run([SMOKYCTL, "suivre", "-", "--top"], env=env, capture_output=True, text=True).stdout.split("\n", 1)[1])
            py = lambda: json.loads(subprocess.run(["python3", STATS], env=env, capture_output=True, text=True).stdout)["top"]
            for f in ("smoky-top", "smoky-stats.json"):
                (self.d / f).unlink(missing_ok=True)
            ecrire(1)
            self.assertNotIn("top", lire())                     # premier relevé : rien à comparer
            self.assertEqual(py(), [])
            # même intervalle pour les deux : relevés vieillis de 1000 s, le temps d'exécution ne compte plus
            t, reste = (self.d / "smoky-top").read_text().split("\n", 1)
            (self.d / "smoky-top").write_text(f"{float(t) - 1000}\n{reste}")
            j = json.loads((self.d / "smoky-stats.json").read_text()); j["t"] -= 1000
            (self.d / "smoky-stats.json").write_text(json.dumps(j))
            ecrire(200)
            rust, attendu = lire()["top"], py()
            self.assertEqual([x["name"] for x in rust], [x["name"] for x in attendu])
            for a, b in zip(rust, attendu):
                va, vb = (float(x["val"].replace(",", ".").rstrip(" %")) for x in (a, b))
                self.assertAlmostEqual(va, vb, delta=max(0.11, vb * 0.02))
            self.assertNotIn("top", lire())                     # trop tôt : le widget garde sa liste

    def test_memes_noms_que_stats(self):
        import re
        texte = Path(STATS).read_text()
        rust = HERE.parents[1] / "smokyd/src/top.rs"
        if not rust.exists():
            self.skipTest("sources Rust absentes (image)")
        ns = {}
        exec(texte[texte.index("NAMES = {"):texte.index("def friendly")], ns)
        paires = dict(re.findall(r'\("([^"]+)", "([^"]+)"\)', rust.read_text().split("#[repr(C)]")[0]))
        self.assertEqual(paires, {**ns["NAMES"], **ns["SMOKY"]})


if __name__ == "__main__":
    unittest.main()
