"""Les widgets Plasma SMOKY se chargent sans erreur QML (avec de faux modules Plasma) et s'affichent.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/plasma
"""
import json, os, sys, unittest
from datetime import datetime, timedelta
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = Path(__file__).resolve().parent
PLASMOIDS = Path(os.environ.get("SMOKY_PLASMOIDS", HERE.parents[1] / "system/usr/share/plasma/plasmoids"))
from PySide6.QtCore import QUrl, QTimer
from PySide6.QtGui import QGuiApplication, QColor
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
app = QGuiApplication.instance() or QGuiApplication([])
from PySide6.QtGui import QFontDatabase
for _f in Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf"):
    QFontDatabase.addApplicationFont(str(_f))

STATE = {"mode": "BEAST", "on_ac": True, "battery": {"percent": 100, "watts": None, "minutes_left": None},
         "cpu_temp_c": 64, "cpu_mhz": 1000, "egpu_connected": True, "egpu_enabled": True, "hint": "none",
         "helper": {"profile": "auto", "gpu_current": "xg", "charge_limit": 60, "fans": "perf"}}
today = datetime.now().replace(second=0, microsecond=0)
PLANNER = {"sessions": [
    {"title": "TD Allemand", "kind": "TD", "start": (today + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
     "end": (today + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M"), "room": "B204", "weekly_until": "", "exdates": []},
    {"title": "CM Automatique", "kind": "CM", "start": (today - timedelta(days=6)).strftime("%Y-%m-%dT08:00"),
     "end": (today - timedelta(days=6)).strftime("%Y-%m-%dT10:00"), "room": "Amphi B",
     "weekly_until": (today + timedelta(days=60)).strftime("%Y-%m-%d"), "exdates": []}],
    "homework": [{"title": "Rédaction anglais", "course": "Anglais", "due": today.strftime("%Y-%m-%d"), "done": False}]}


def load(pid, form, w, h):
    v = QQuickView()
    v.setResizeMode(QQuickView.SizeRootObjectToView)
    v.setColor(QColor("#101014"))
    v.engine().addImportPath(str(HERE / "stubs"))
    v.rootContext().setContextProperty("stubForm", form)
    v.rootContext().setContextProperty("stubFiles", {"state.json": json.dumps(STATE), "planner.json": json.dumps(PLANNER)})
    errors = []
    v.statusChanged.connect(lambda s: errors.extend(e.toString() for e in v.errors()))
    v.engine().warnings.connect(lambda ws: errors.extend(x.toString() for x in ws))
    v.setSource(QUrl.fromLocalFile(str(PLASMOIDS / pid / "contents/ui/main.qml")))
    errors += [e.toString() for e in v.errors()]
    v.resize(w, h)
    v.show()
    QTest.qWait(250)
    return v, errors


class Widgets(unittest.TestCase):
    def check(self, pid, form, w, h, shot):
        v, errors = load(pid, form, w, h)
        self.assertEqual([e for e in errors if "propagateSizeHints" not in e], [])
        self.assertIsNotNone(v.rootObject(), pid)
        img = v.grabWindow()
        self.assertFalse(img.isNull())
        out = os.environ.get("SMOKY_WIDGETS_CAPTURE")
        if out:
            img.save(f"{out}/{shot}.png")
        return v

    def test_pastille(self):
        v = self.check("org.smoky.mode", "panel", 200, 30, "pastille")
        self.assertEqual(v.rootObject().property("mode"), "BEAST")

    def test_energie(self):
        v = self.check("org.smoky.energie", "desktop", 320, 380, "energie")
        self.assertTrue(v.rootObject().property("beast"))

    def test_aujourdhui(self):
        v = self.check("org.smoky.aujourdhui", "desktop", 320, 260, "aujourdhui")
        rows = v.rootObject().upcoming()
        rows = rows.toVariant() if hasattr(rows, "toVariant") else rows
        titles = [r["x"]["title"] for r in rows]
        if today.hour < 21:                      # le TD commence dans 1 h (le soir, il passe à demain)
            self.assertIn("TD Allemand", titles)
        self.assertTrue(set(titles) <= {"TD Allemand", "CM Automatique"})

    def test_metadonnees(self):
        for pid in ("org.smoky.mode", "org.smoky.energie", "org.smoky.aujourdhui"):
            meta = json.loads((PLASMOIDS / pid / "metadata.json").read_text())
            self.assertEqual(meta["KPlugin"]["Id"], pid)
            self.assertEqual(meta["KPackageStructure"], "Plasma/Applet")


if __name__ == "__main__":
    unittest.main()
