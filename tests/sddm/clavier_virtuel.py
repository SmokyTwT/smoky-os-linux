"""Lancé par test_clavier.py dans un processus à part : QT_IM_MODULE doit être fixé avant Qt.
Ouvre l'écran de connexion, touche « Clavier virtuel », et dit ce qu'on voit (une ligne JSON)."""
import json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_sddm as t                       # faux objets SDDM et chargement du thème
from PySide6.QtCore import Qt
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

v, sddm, errors = t.load()
root = v.rootObject()
root.toggleKeyboard(True)
QTest.qWait(800)
panel = next((o for o in root.findChildren(QQuickItem) if o.metaObject().className().startswith("QQuickInputPanel")
              or "InputPanel" in o.metaObject().className() or "KeyboardPanel" in o.metaObject().className()), None)
res = {"module": os.environ.get("QT_IM_MODULE", ""),
       "panneau": panel is not None,
       "visible": bool(panel and panel.isVisible()),
       "actif": bool(panel and panel.property("active")),
       "hauteur": int(panel.height()) if panel else 0,
       "erreurs": [e for e in errors if "Keyboard" in e or "VirtualKeyboard" in e]}
# frappe par le moteur du clavier (le même chemin qu'un doigt sur une touche) : 3 fois « a »
if res["visible"]:
    from PySide6.QtCore import QMetaObject
    from PySide6.QtQml import QQmlComponent
    c = QQmlComponent(v.engine())
    c.setData(b'import QtQuick\nimport QtQuick.VirtualKeyboard\n'
              b'QtObject { function taper() { InputContext.inputEngine.virtualKeyClick(Qt.Key_A, "a", 0) } }',
              "file:///frappe.qml")
    o = c.create()
    for _ in range(3):
        QMetaObject.invokeMethod(o, "taper"); QTest.qWait(120)
    champ = next((x for x in root.findChildren(QQuickItem) if x.objectName() == "password"), None)
    res["texte_tape"] = len(champ.property("text") or "") if champ else -1
print("RESULTAT " + json.dumps(res, ensure_ascii=False))
out = os.environ.get("SMOKY_SDDM_CAPTURE_CLAVIER")
if out:
    v.grabWindow().save(out)
