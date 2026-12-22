"""SMOKY Helper, carte « Clavier » (v1.15) : rétroéclairage du clavier ASUS, réglé par smokyd.
La carte suit ce que smokyd publie (helper.kbd_backlight) : visible avec le niveau actuel quand le clavier est là,
cachée quand il est détaché ou quand smokyd est plus ancien (clé absente), et un choix envoie « clavier <n> » au
socket de smokyd (jamais d'écriture dans /sys depuis l'appli).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/helper
"""
import json, os, socket, subprocess, sys, tempfile, threading, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = Path(os.environ.get("SMOKY_HELPER_DIR", ROOT / "system/usr/libexec/smoky-helper"))
_FONTS = ROOT / "system/usr/share/fonts/smoky"
FONTS = {"SMOKY_FONTS_DIR": str(_FONTS)} if _FONTS.is_dir() else {}

ETAT = {"mode": "SECTEUR", "on_ac": True, "battery": {"percent": 60, "watts": 0.0, "minutes_left": None},
        "cpu_temp_c": 50, "cpu_mhz": 2000, "egpu_connected": False, "hint": "none",
        "helper": {"profile": "auto", "gpu_current": "eco", "gpu_target": None, "gpu_pending_reboot": False,
                   "gpu_supported": ["eco", "standard"], "charge_limit": 60, "fans": "auto",
                   "fan_curves": True, "attributes": "asus-armoury"}}

# Lancé dans un processus à part (Qt hors écran) : ouvre la vraie fenêtre de Helper, lit la carte, puis clique
# sur le niveau demandé. Sortie : une ligne JSON.
PILOTE = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
import smoky_helper as sh
from PySide6.QtCore import QMetaObject, QTimer, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
app = QGuiApplication(sys.argv[:1])
helper = sh.Helper()
engine = QQmlApplicationEngine()
engine.addImportPath(sys.argv[2])
engine.rootContext().setContextProperty("helper", helper)
engine.rootContext().setContextProperty("logoUrl", "")
engine.load(QUrl.fromLocalFile(str(sh.HERE / "main.qml")))
win = engine.rootObjects()[0]
def tous(it):
    for c in it.childItems():
        yield c
        yield from tous(c)
def fini():
  try:
    carte = win.findChild(QQuickItem, "carteClavier")
    choix = win.findChild(QQuickItem, "choixClavier")
    def donnees(b):                 # une valeur JS (QJSValue) ou déjà un dict, selon la version de PySide
        v = b.property("modelData")
        return (v.toVariant() if hasattr(v, "toVariant") else v) or {}
    boutons = [b for b in tous(choix) if "key" in donnees(b)]
    res = {"visible": bool(carte.property("visible")), "current": choix.property("current"),
           "labels": [donnees(b)["label"] for b in boutons]}
    cible = sys.argv[3]
    if cible:
        b = next(b for b in boutons if donnees(b)["key"] == cible)
        QMetaObject.invokeMethod(b, "clicked")
        res["message"] = helper._message
    print(json.dumps(res, ensure_ascii=False))
  finally:
    app.quit()                      # même en cas d'erreur : le test échoue au lieu d'attendre
QTimer.singleShot(400, fini)
app.exec()
del engine                          # la fenêtre disparaît avant l'objet helper (comme smoky_helper.main)
"""


class Carte(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.recu = []

    def faux_smokyd(self):
        """Socket de contrôle factice : note la commande reçue, répond comme smokyd."""
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(self.d / "control.sock"))
        srv.listen(4)
        srv.settimeout(20)

        def servir():
            try:
                while True:
                    c, _ = srv.accept()
                    with c:
                        ligne = c.makefile().readline().strip()
                        self.recu.append(ligne)
                        c.sendall(("ok " + ligne + "\n").encode())
            except OSError:
                pass
        threading.Thread(target=servir, daemon=True).start()
        self.addCleanup(srv.close)

    def ouvrir(self, clavier, cliquer=""):
        etat = json.loads(json.dumps(ETAT))
        if clavier is not ...:
            etat["helper"]["kbd_backlight"] = clavier
        (self.d / "state.json").write_text(json.dumps(etat))
        qml = ROOT / "system/usr/lib/smoky-ui/qml"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(self.d), XDG_CONFIG_HOME=str(self.d / "cfg"),
                   SMOKY_RUN_DIR=str(self.d), SMOKY_POLICE="classique", **FONTS)
        r = subprocess.run([sys.executable, "-c", PILOTE, str(DIR), str(qml if qml.is_dir() else "/usr/lib/smoky-ui/qml"),
                            cliquer], env=env, capture_output=True, text=True, timeout=90)
        erreurs = [l for l in r.stderr.splitlines() if "main.qml" in l and ("Error" in l or "TypeError" in l)]
        self.assertEqual(erreurs, [], "\n".join(erreurs))
        self.assertTrue(r.stdout.strip(), r.stderr[-1500:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_quatre_niveaux_et_niveau_actuel(self):
        r = self.ouvrir({"level": 2, "max": 3})
        self.assertTrue(r["visible"])
        self.assertEqual(r["labels"], ["Éteint", "Faible", "Moyen", "Fort"])
        self.assertEqual(r["current"], "2")

    def test_led_a_un_seul_niveau(self):
        r = self.ouvrir({"level": 0, "max": 1})
        self.assertTrue(r["visible"])
        self.assertEqual(r["labels"], ["Éteint", "Allumé"])

    def test_cachee_sans_clavier_ou_avec_un_smokyd_plus_ancien(self):
        self.assertFalse(self.ouvrir(None)["visible"])       # pas de LED : smokyd publie null
        self.assertFalse(self.ouvrir(...)["visible"])        # smokyd v1.12 : pas de clé kbd_backlight
        self.assertFalse(self.ouvrir({"level": 0, "max": 255})["visible"])   # LED inconnue : rien

    def test_choix_envoye_a_smokyd(self):
        self.faux_smokyd()
        r = self.ouvrir({"level": 0, "max": 3}, cliquer="3")
        self.assertEqual(self.recu, ["clavier 3"])
        self.assertEqual(r["message"], "clavier 3")


if __name__ == "__main__":
    unittest.main()
