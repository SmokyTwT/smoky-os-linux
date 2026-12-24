"""L'ancienne fenêtre de Helper (v1.27, PySide6) derrière le même pont que « smoky-helper --essais » : tests/helper/pont.py."""
import json, os, sys, time
from pathlib import Path

ICI = Path(__file__).resolve().parent
UI = os.environ["SMOKY_UI_DIR"]
sys.path[:0] = [str(ICI), os.environ["SMOKY_HELPER_COMMUN"], UI]
from PySide6.QtCore import QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QAccessible, QFont, QFontDatabase, QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
import smoky_helper as h  # noqa: E402
from smoky_ui import capture  # noqa: E402

app = QGuiApplication([])
for f in sorted(Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf")):
    QFontDatabase.addApplicationFont(str(f))
app.setFont(QFont("Inter"))
QAccessible.setActive(True)
helper = h.Helper()
moteur = QQmlApplicationEngine()
moteur.addImportPath(UI + "/qml")
moteur.rootContext().setContextProperty("helper", helper)
moteur.rootContext().setContextProperty("logoUrl", "")
moteur.load(QUrl.fromLocalFile(str(ICI / "main.qml")))
w = capture.fenetre(moteur.rootObjects()[0])
w.setWidth(460); w.setHeight(9000)
QTest.qWaitForWindowExposed(w)


def attendre(ms):
    fin = time.monotonic() + ms / 1000
    while time.monotonic() < fin or helper.sauvegarde.occupe or helper.sauvegarde._lecture:
        QTest.qWait(10)


def gestes():
    r = []
    for i in capture._tous(w.contentItem()):
        if not i.isVisible() or i.inherits("QQuickScrollBar"):
            continue
        a = QAccessible.queryAccessibleInterface(i)
        if a is None or a.role() not in (QAccessible.Button, QAccessible.CheckBox, QAccessible.RadioButton, QAccessible.Switch):
            continue
        s, p = a.state(), i.mapToScene(QPointF(0, 0))
        r.append({"nom": a.text(QAccessible.Name), "actif": i.isEnabled(), "coche": bool(s.checked),
                  "place": [p.x(), p.y(), i.width(), i.height()]})
    return r


def ordre(o):
    f, a, ms = o["f"], o.get("a", ""), o.get("ms", 0)
    if f == "passer":
        attendre(ms)
    elif f == "relire":
        helper.refresh(); attendre(20)
    elif f == "toucher":
        g = next((g for g in gestes() if g["nom"] == a), None)
        if not g:
            return "absent"
        x, y, l, ht = g["place"]
        QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, QPointF(x + l / 2, y + ht / 2).toPoint())
        attendre(ms)
        return "touché" if g["actif"] else "inactif"
    elif f == "ecrire":
        for i in capture._tous(w.contentItem()):
            if i.inherits("QQuickTextInput") and i.isVisible():
                i.setProperty("text", a)
    elif f == "gestes":
        return gestes()
    elif f == "textes":
        return [str(i.property("text")) for i in capture._tous(w.contentItem()) if i.isVisible() and i.inherits("QQuickText") and i.property("text")]
    elif f == "taille":
        w.setWidth(o["l"]); w.setHeight(o["h"]); attendre(50)
    elif f == "ouvrir":
        helper.montrerElement(a); attendre(100)
    elif f == "capture":
        return w.grabWindow().save(a)


attendre(300)
for ligne in sys.stdin:
    print("=" + json.dumps(ordre(json.loads(ligne)), ensure_ascii=False), flush=True)
os._exit(0)
