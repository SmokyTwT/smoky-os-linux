"""Composant partagé Toast (module QML Smoky, v1.02) : message passager qui flotte sans pousser le contenu.
    python3 -m unittest discover -s tests/capture
"""
import os, sys, time, unittest
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[2]
QML = next((d for d in (ROOT / "system/usr/lib/smoky-ui/qml", Path("/usr/lib/smoky-ui/qml"))
            if (d / "Smoky/Toast.qml").is_file()), ROOT / "system/usr/lib/smoky-ui/qml")

from PySide6.QtCore import QCoreApplication, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlEngine, QQmlComponent  # noqa: E402

app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])


def attendre(ms):
    fin = time.monotonic() + ms / 1000
    while time.monotonic() < fin:
        QCoreApplication.processEvents()
        time.sleep(0.01)


class Toast(unittest.TestCase):
    def setUp(self):
        self.engine = QQmlEngine()
        self.engine.addImportPath(str(QML))
        self.c = c = QQmlComponent(self.engine)
        c.setData(b"import QtQuick\nimport Smoky\nItem { width: 960; height: 600\n"
                  b"  Toast { objectName: 'toast'; duree: 120 } }", QUrl.fromLocalFile(str(QML / "essai.qml")))
        self.racine = c.create()
        self.assertIsNotNone(self.racine, [e.toString() for e in c.errors()])
        QQmlEngine.setObjectOwnership(self.racine, QQmlEngine.CppOwnership)   # sinon le ramasse-miettes JS le détruit
        from PySide6.QtQuick import QQuickItem
        self.t = self.racine.findChild(QQuickItem, "toast")

    def test_cache_sans_message(self):
        attendre(50)
        self.assertFalse(self.t.isVisible())

    def test_apparait_puis_disparait_en_bas_au_centre(self):
        self.t.setProperty("duree", 800)
        self.t.setProperty("text", "Exporté dans ~/Documents/budget-2026-12.csv")
        attendre(400)
        self.assertTrue(self.t.isVisible())
        self.assertAlmostEqual(self.t.opacity(), 1, delta=0.01)
        self.assertAlmostEqual(self.t.x() + self.t.width() / 2, 480, delta=1)
        self.assertAlmostEqual(self.t.y() + self.t.height(), 600 - 24, delta=1)
        attendre(1000)                                      # 800 ms affiché + 250 ms de fondu
        self.assertFalse(self.t.isVisible())

    def test_garder_pendant_une_copie(self):
        self.t.setProperty("garder", True)
        self.t.setProperty("text", "Copie en cours…")
        attendre(600)
        self.assertTrue(self.t.isVisible())
        self.t.setProperty("garder", False)
        attendre(700)
        self.assertFalse(self.t.isVisible())

    def test_long_message_reste_dans_la_fenetre(self):
        self.t.setProperty("text", "Impossible de copier « " + "Rapport de stage final " * 8 + "» : disque plein")
        attendre(400)
        self.assertGreaterEqual(self.t.x(), 24 - 1)
        self.assertLessEqual(self.t.x() + self.t.width(), 960 - 24 + 1)
        self.assertGreaterEqual(self.t.height(), 40)

    def test_meme_message_remontre(self):
        self.t.setProperty("text", "Enregistré")
        attendre(700)
        self.assertFalse(self.t.isVisible())
        from PySide6.QtCore import QMetaObject       # montrer(), comme le fait Connections { onMessageChanged }
        QMetaObject.invokeMethod(self.t, "montrer")
        attendre(100)
        self.assertTrue(self.t.isVisible())

    def test_message_efface_disparait_sans_pilule_vide(self):
        self.t.setProperty("duree", 5000)
        self.t.setProperty("text", "« photo.jpg » mis à la corbeille")
        attendre(300)
        self.assertTrue(self.t.isVisible())
        self.t.setProperty("text", "")                 # la Visionneuse remettait son message à "" (v1.03)
        attendre(400)
        self.assertFalse(self.t.isVisible())


class Applis(unittest.TestCase):
    """v1.03 : toutes les applis QML passent par le Toast partagé ; plus de pilule maison sans largeur bornée
    (Planner et Visionneuse laissaient un long message sortir de la fenêtre)."""
    def test_un_seul_composant_de_message(self):
        racine = ROOT / "system/usr/lib"
        if not racine.is_dir():
            self.skipTest("sources des applis absentes (image)")
        for appli in ("budget", "fichiers", "planner", "campus", "visionneuse"):
            with self.subTest(appli=appli):
                qml = (racine / f"smoky-{appli}/smoky_{appli}/main.qml").read_text()
                self.assertRegex(qml, r"\bToast\s*\{")
                self.assertNotIn("toastText", qml)
                self.assertNotIn("toastTimer", qml)


if __name__ == "__main__":
    unittest.main()
