"""SMOKY PLANNER, Échap : ferme la fenêtre surgissante du dessus, et elle seule.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/planner
"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

LIB = os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner"))
UI = next((str(d) for d in (Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-ui/qml", Path("/usr/lib/smoky-ui/qml"))
           if (d / "Smoky/qmldir").is_file()), "")

PILOTE = r"""
import json, os, sys
from PySide6.QtCore import QObject, QPointF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, QQmlExpression
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from smoky_planner import app as a, model as m
app = QGuiApplication([])
b = a.Backend(m.Planner())
b.p.add_session(title="TD Maths", kind="TD", start="2026-12-09T08:00", end="2026-12-09T10:00")
b.p.homework.append(m.Homework(id="h", title="DM", course="TD Maths", due="2026-12-10"))
b.p.save(); b.refresh() if hasattr(b, "refresh") else None
e = QQmlApplicationEngine(); e.addImportPath(sys.argv[1])
e.rootContext().setContextProperty("planner", b); e.rootContext().setContextProperty("logoUrl", "")
e.load(os.path.join(os.path.dirname(a.__file__), "main.qml"))
w = e.rootObjects()[0]; w.show(); w.requestActivate(); QTest.qWait(100)
js = lambda code: QQmlExpression(e.contextForObject(w), w, code).evaluate()[0]
ouvertes = lambda: [n for n in NOMS if js(f"ouverte({n})")]
NOMS = ("detailsL", "editorL", "importerL", "choixCoursL", "editeurDevoirL", "choixRappelL")
s = {}
def echap():
    QTest.keyClick(w, Qt.Key_Escape); QTest.qWait(300)
    return ouvertes()
for nom, ouvrir in (("detailsL", "surgir(detailsL).show(planner.events[0])"), ("editorL", "surgir(editorL).openNew(1, 480)"),
                    ("importerL", "surgir(importerL).open()"), ("choixCoursL", "choisirCours()"),
                    ("editeurDevoirL", "modifierDevoir()"), ("choixRappelL", "choisirRappel()")):
    js(ouvrir); QTest.qWait(300)
    s[nom] = [ouvertes(), echap()]
    js(nom + ".item.close()"); QTest.qWait(300)
# la liste des cours, ouverte depuis « Modifier le devoir » dont un champ avait le focus
js("modifierDevoir()"); QTest.qWait(300)
champ = w.findChild(QObject, "devoirTitre"); champ.forceActiveFocus()
puce = w.findChild(QQuickItem, "devoirCours")
QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, puce.mapToScene(QPointF(puce.width() / 2, puce.height() / 2)).toPoint())
QTest.qWait(300)
s["dessus"] = [ouvertes(), echap(), echap()]
print("RESULTAT " + json.dumps(s), flush=True)
os._exit(0)
"""


class Echap(unittest.TestCase):
    def test_ferme_celle_du_dessus(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SMOKY_PLANNER_DIR=d, HOME=d, PYTHONPATH=LIB, SMOKY_PLANNER_NOW="2026-12-08T10:40")
            r = subprocess.run([sys.executable, "-c", PILOTE, UI], env=env, capture_output=True, text=True, timeout=90)
        lignes = [l for l in r.stdout.splitlines() if l.startswith("RESULTAT ")]
        self.assertTrue(lignes, r.stderr[-2000:])
        s = json.loads(lignes[0][9:])
        self.assertEqual(s.pop("dessus"), [["choixCoursL", "editeurDevoirL"], ["editeurDevoirL"], []])
        self.assertEqual(s, {n: [[n], []] for n in s})


if __name__ == "__main__":
    unittest.main()
