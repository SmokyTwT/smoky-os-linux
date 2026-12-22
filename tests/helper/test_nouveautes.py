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


# Ouvre la vraie fenêtre, touche « Tout voir », « Réduire » puis « Compris », et note à chaque fois ce qui est affiché
# (JSON sur stdout) avec les défauts du détecteur partagé.
PILOTE = r"""
import json, os, sys
from pathlib import Path
helper_dir, ui, largeur, captures = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
sys.path[:0] = [helper_dir, ui]
from PySide6.QtCore import QPointF, Qt, QUrl
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
import smoky_helper as h
from smoky_ui import capture
app = QGuiApplication([])
for f in sorted(Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf")):
    QFontDatabase.addApplicationFont(str(f))
app.setFont(QFont({"classique": "Nunito"}.get(os.environ["SMOKY_POLICE"], "Inter")))
helper = h.Helper()
engine = QQmlApplicationEngine()
engine.addImportPath(ui + "/qml")
engine.rootContext().setContextProperty("helper", helper)
engine.rootContext().setContextProperty("logoUrl", "")
engine.load(QUrl.fromLocalFile(helper_dir + "/main.qml"))
root = engine.rootObjects()[0]
root.setProperty("width", largeur)
root.setProperty("height", 900)
fen = capture.fenetre(root)
sortie = []

def cherche(nom):
    return next((i for i in capture._tous(fen.contentItem()) if i.objectName() == nom and i.isVisible()), None)

def noter(etape):
    QTest.qWait(250)
    carte = cherche("carteNouveautes")
    e = {"etape": etape, "carte": carte is not None}
    if carte is not None:
        textes = [i.property("text") for i in capture._tous(carte)
                  if i.isVisible() and i.metaObject().indexOfProperty("truncated") >= 0]
        e["points"] = [t[3:] for t in textes if t.startswith("•  ")]
        e["versions"] = [t for t in textes if t.startswith("Version ")]
        e["hauteur"] = carte.height()
        for cle, nom in (("compris", "boutonNouveautesLues"), ("tout", "boutonToutVoir")):
            b = cherche(nom)
            if b is not None:
                p = b.mapToScene(QPointF(0, 0))
                e[cle] = [p.x(), p.y(), b.width(), b.height()]
                e[cle + "_texte"] = b.property("text") or b.property("contentItem").property("text")
    e["defauts"] = capture.defauts_qml(fen)
    if captures:
        fen.grabWindow().save(f"{captures}/helper-nouveautes-{largeur}-{os.environ['SMOKY_POLICE']}-{etape}.png")
    sortie.append(e)

def toucher(nom):
    b = cherche(nom)
    QTest.mouseClick(fen, Qt.LeftButton, Qt.NoModifier, b.mapToScene(QPointF(b.width() / 2, b.height() / 2)).toPoint())

noter("ouverte")
if cherche("boutonToutVoir") is not None:
    toucher("boutonToutVoir"); noter("depliee")
    # « Réduire » est en bas des points : on y va comme avec le doigt (défilement) avant de le toucher
    b = cherche("boutonToutVoir")
    p = b.parentItem()
    while p is not None and p.metaObject().indexOfProperty("flickableDirection") < 0:
        p = p.parentItem()
    bas = b.mapToScene(QPointF(0, b.height())).y()
    p.setProperty("contentY", p.property("contentY") + max(0, bas - fen.height() + 20)); QTest.qWait(100)
    toucher("boutonToutVoir"); p.setProperty("contentY", p.property("originY")); noter("repliee")
toucher("boutonNouveautesLues"); noter("comprise")
print(json.dumps(sortie))
del engine
"""


class Pliee(unittest.TestCase):
    """v1.15 : trois points au plus, « Tout voir (N) » déplie, « Compris » reste au même endroit."""
    def ouvrir(self, versions, largeur=460, police="maquette", vue=""):
        d = Path(tempfile.mkdtemp())
        (d / "os-release").write_text(f'PRETTY_NAME="SMOKY OS {versions[0]["version"]} (Fedora 44)"\n')
        (d / "n.json").write_text(json.dumps(versions))
        (d / "state.json").write_text(json.dumps({"mode": "SILENT", "on_ac": False, "hint": "none", "cpu_temp_c": 45,
                                                  "battery": {"percent": 70, "watts": 8.0, "minutes_left": 300},
                                                  "helper": {"profile": "auto", "charge_limit": 80}}))
        if vue:
            (d / "smoky").mkdir()
            (d / "smoky/nouveautes-vues").write_text(vue + "\n")
        ui = ROOT / "system/usr/lib/smoky-ui"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(d), XDG_CONFIG_HOME=str(d), SMOKY_RUN_DIR=str(d),
                   SMOKY_OS_RELEASE=str(d / "os-release"), SMOKY_NOUVEAUTES=str(d / "n.json"), SMOKY_POLICE=police)
        if (ROOT / "system/usr/share/fonts/smoky").is_dir():
            env["SMOKY_FONTS_DIR"] = str(ROOT / "system/usr/share/fonts/smoky")
        r = subprocess.run([sys.executable, "-c", PILOTE, str(HELPER), str(ui if ui.is_dir() else "/usr/lib/smoky-ui"),
                            str(largeur), os.environ.get("SMOKY_HELPER_CAPTURES", "")],
                           env=env, capture_output=True, text=True, timeout=90)
        erreurs = [l for l in r.stderr.splitlines() if "main.qml" in l and "Error" in l]
        self.assertEqual(erreurs, [], "\n".join(erreurs))
        self.assertTrue(r.stdout.strip(), r.stderr[-1500:])
        self.vues = (d / "smoky/nouveautes-vues")
        return {e["etape"]: e for e in json.loads(r.stdout.strip().splitlines()[-1])}

    def test_dix_points_largeurs_et_polices(self):
        """Une version de 10 points longs (< 200 caractères), comme la v1.14."""
        points = [f"SMOKY Appli {i} : " + "une nouveauté décrite en une phrase assez longue, comme dans la v1.14 ; " * 2
                  for i in range(1, 11)]
        for largeur in (400, 460, 770):
            for police in ("maquette", "classique"):
                with self.subTest(largeur=largeur, police=police):
                    r = self.ouvrir([{"version": "1.14", "points": points}], largeur, police)
                    for e in r.values():
                        self.assertEqual(e["defauts"], [], e["etape"])
                    self.assertEqual(r["ouverte"]["points"], points[:3])
                    self.assertEqual(r["ouverte"]["tout_texte"], "Tout voir (10)")
                    self.assertGreaterEqual(r["ouverte"]["tout"][3], 44)
                    self.assertLess(r["ouverte"]["hauteur"], 450)          # la batterie et les modes suivent
                    self.assertEqual(r["depliee"]["points"], points)
                    self.assertEqual(r["depliee"]["tout_texte"], "Réduire")
                    self.assertEqual(r["repliee"]["points"], points[:3])
                    self.assertEqual(r["repliee"]["hauteur"], r["ouverte"]["hauteur"])
                    # « Compris » ne bouge pas et tient dans la fenêtre, même dépliée
                    for etape in ("ouverte", "depliee", "repliee"):
                        self.assertEqual(r[etape]["compris_texte"], "Compris")
                        self.assertEqual(r[etape]["compris"], r["ouverte"]["compris"])
                        self.assertGreaterEqual(r[etape]["compris"][3], 44)
                    self.assertLess(sum(r["ouverte"]["compris"][1::2]), 600)
                    self.assertFalse(r["comprise"]["carte"])
                    self.assertEqual(self.vues.read_text().strip(), "1.14")

    def test_trois_points_ou_moins_sans_bouton(self):
        r = self.ouvrir([{"version": "1.13", "points": ["un", "deux", "trois"]}])
        self.assertEqual(r["ouverte"]["points"], ["un", "deux", "trois"])
        self.assertNotIn("tout", r["ouverte"])
        self.assertNotIn("depliee", r)
        self.assertFalse(r["comprise"]["carte"])

    def test_plusieurs_versions_trois_points_en_tout(self):
        r = self.ouvrir([{"version": "1.15", "points": ["a", "b"]}, {"version": "1.14", "points": ["c", "d"]},
                         {"version": "1.13", "points": ["e"]}], vue="1.12")
        self.assertEqual((r["ouverte"]["versions"], r["ouverte"]["points"]),
                         (["Version 1.15", "Version 1.14"], ["a", "b", "c"]))      # pas de version sans point
        self.assertEqual(r["ouverte"]["tout_texte"], "Tout voir (5)")
        self.assertEqual((r["depliee"]["versions"], r["depliee"]["points"]),
                         (["Version 1.15", "Version 1.14", "Version 1.13"], list("abcde")))


if __name__ == "__main__":
    unittest.main()
