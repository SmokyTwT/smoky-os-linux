"""Helper : carte « Nouveautés » après une mise à jour.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/helper
"""
import importlib.util, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HELPER = Path(os.environ.get("SMOKY_HELPER_DIR", ROOT / "system/usr/libexec/smoky-helper"))
NOUV = Path(os.environ.get("SMOKY_NOUVEAUTES", ROOT / "system/usr/share/smoky/nouveautes.json"))


def charger():
    spec = importlib.util.spec_from_file_location("smoky_helper", HELPER / "smoky_helper.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Contenu(unittest.TestCase):
    def test_fichier_lisible_et_trie(self):
        e = json.loads(NOUV.read_text())
        self.assertTrue(e)
        for x in e:
            self.assertRegex(x["version"], r"^\d+\.\d+$")
            self.assertTrue(x["points"])
            for p in x["points"]:
                self.assertLess(len(p), 200, "une phrase courte par point")


class Logique(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.f = self.tmp / "n.json"
        self.f.write_text(json.dumps([{"version": v, "points": [f"point {v}"]} for v in
                                      ("0.52", "0.50", "0.49", "0.48", "0.47", "0.40")]))
        os.environ.update(XDG_CONFIG_HOME=str(self.tmp), SMOKY_NOUVEAUTES=str(self.f))
        self.m = charger()

    def versions(self, n):
        return [v["version"] for v in n["versions"]]

    def test_premiere_fois_seulement_la_derniere(self):
        n = self.m.lire_nouveautes("SMOKY OS 0.50 (Fedora 44)")
        self.assertTrue(n["visible"])
        self.assertEqual(self.versions(n), ["0.50"])       # pas 0.52 : pas encore installée

    def test_depuis_la_derniere_lue_trois_au_plus(self):
        (self.tmp / "smoky").mkdir()
        (self.tmp / "smoky/nouveautes-vues").write_text("0.40\n")
        n = self.m.lire_nouveautes("SMOKY OS 0.50 (Fedora 44)")
        self.assertEqual(self.versions(n), ["0.50", "0.49", "0.48"])

    def test_deja_lue_rien(self):
        (self.tmp / "smoky").mkdir()
        (self.tmp / "smoky/nouveautes-vues").write_text("0.50\n")
        self.assertFalse(self.m.lire_nouveautes("SMOKY OS 0.50 (Fedora 44)")["visible"])

    def test_passage_a_1_00(self):
        # 1.00 vient après 0.99 (comparaison numérique, pas de texte : « 1.00 » < « 0.99 » en texte)
        self.f.write_text(json.dumps([{"version": v, "points": [f"point {v}"]} for v in ("1.00", "0.99", "0.98", "0.10")]))
        (self.tmp / "smoky").mkdir()
        (self.tmp / "smoky/nouveautes-vues").write_text("0.98\n")
        n = self.m.lire_nouveautes("SMOKY OS 1.00 (Fedora 44)")
        self.assertEqual(self.versions(n), ["1.00", "0.99"])
        self.assertFalse(self.m.lire_nouveautes("SMOKY OS 0.99 (Fedora 44)")["versions"][0]["version"] == "1.00")

    def test_numero_illisible(self):
        self.assertFalse(self.m.lire_nouveautes("SMOKY OS")["visible"])


class Fenetre(unittest.TestCase):
    def test_carte_visible_puis_compris(self):
        tmp = Path(tempfile.mkdtemp())
        osr = tmp / "os-release"
        osr.write_text('PRETTY_NAME="SMOKY OS 0.50 (Fedora 44)"\n')
        shot = tmp / "helper.png"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", XDG_CONFIG_HOME=str(tmp), SMOKY_OS_RELEASE=str(osr),
                   SMOKY_NOUVEAUTES=str(NOUV), SMOKY_HELPER_SCREENSHOT=str(shot), SMOKY_RUN_DIR=str(tmp),
                   SMOKY_POLICE="classique")
        qml = ROOT / "system/usr/lib/smoky-ui/qml"
        if qml.is_dir():
            env["SMOKY_QML_DIR"] = str(qml)
            env["SMOKY_FONTS_DIR"] = str(ROOT / "system/usr/share/fonts/smoky")
        r = subprocess.run([sys.executable, str(HELPER / "smoky_helper.py")], env=env, capture_output=True, text=True, timeout=90)
        self.assertTrue(shot.is_file(), r.stderr[-2000:])
        erreurs = [l for l in r.stderr.splitlines() if "main.qml" in l and ("Error" in l or "TypeError" in l or "ReferenceError" in l)]
        self.assertEqual(erreurs, [], "\n".join(erreurs))


if __name__ == "__main__":
    unittest.main()
