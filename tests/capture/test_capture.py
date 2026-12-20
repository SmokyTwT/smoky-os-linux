"""Détecteur partagé du mode capture (system/usr/lib/smoky-ui/smoky_ui/capture.py, v0.97) : il doit voir un
texte tronqué, un texte qui sort de sa carte, une cible de 40 px (bouton ou case faite d'un TapHandler), y compris
dans un Repeater, et laisser passer un libellé libre (« libelleLibre ») ou un fil d'Ariane qui défile.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/capture
"""
import io, os, sys, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[2]
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))
from smoky_ui import capture  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402

app = QApplication.instance() or QApplication([])


def releve(qml):
    e = QQmlApplicationEngine()
    e.loadData(("import QtQuick\nimport QtQuick.Controls.Basic\n" + qml).encode())
    assert e.rootObjects(), "QML invalide"
    app.processEvents()
    lignes = capture.defauts_qml(e.rootObjects()[0], sortie=io.StringIO())
    del e
    return lignes


class Qml(unittest.TestCase):
    def test_texte_tronque(self):
        l = releve('ApplicationWindow { visible: true; width: 300; height: 200\n'
                   '  Text { width: 60; elide: Text.ElideRight; text: "Polycopié du cours complet" } }')
        self.assertEqual(l, ["tronqué : Polycopié du cours complet"])

    def test_libelle_libre_peut_s_elider(self):
        l = releve('ApplicationWindow { visible: true; width: 300; height: 200\n'
                   '  Text { objectName: "libelleLibre"; width: 60; elide: Text.ElideRight; text: "Polycopié du cours" } }')
        self.assertEqual(l, [])

    def test_cible_de_40_px(self):
        l = releve('ApplicationWindow { visible: true; width: 300; height: 200\n'
                   '  Button { x: 20; y: 20; width: 40; height: 40; text: "+" } }')
        self.assertEqual(len(l), 1)
        self.assertTrue(l[0].startswith("cible < 44 : +"), l)
        self.assertEqual(releve('ApplicationWindow { visible: true; width: 300; height: 200\n'
                                '  Button { x: 20; y: 20; width: 44; height: 44; text: "+" } }'), [])

    def test_case_tap_handler_dans_un_repeater(self):
        # leçon v0.93 : findChildren() ne voit pas les éléments d'un Repeater ; case de 26 px du Planner (v0.97)
        l = releve('ApplicationWindow { visible: true; width: 300; height: 200\n'
                   '  Column { Repeater { model: 2; Rectangle { width: 26; height: 26; TapHandler {} } } } }')
        self.assertEqual([x.split(" 26")[0] for x in l], ["cible < 44 : QQuickRectangle"] * 2)

    def test_texte_qui_sort_de_sa_carte(self):
        # Moniteur v0.97 : « ÉNERGIE · BATTERIE » sortait de sa tuile sans être coupé
        l = releve('ApplicationWindow { visible: true; width: 400; height: 200\n'
                   '  Rectangle { width: 80; height: 60; Text { x: 8; text: "ÉNERGIE · BATTERIE" } } }')
        self.assertEqual(len(l), 1)
        self.assertTrue(l[0].startswith("hors cadre : ÉNERGIE · BATTERIE"), l)

    def test_texte_plus_large_que_sa_boite(self):
        l = releve('ApplicationWindow { visible: true; width: 400; height: 200\n'
                   '  Text { width: 40; text: "PROCESSEUR" } }')
        self.assertEqual(l, ["déborde : PROCESSEUR"])

    def test_cadre_qui_defile(self):
        # un morceau du fil d'Ariane sorti de la vue (on le fait défiler) : pas un défaut ; plus large que le
        # cadre (jamais visible en entier) : un défaut
        base = ('ApplicationWindow { visible: true; width: 400; height: 200\n'
                '  ListView { width: 150; height: 40; clip: true; orientation: ListView.Horizontal\n'
                '    model: ["Accueil", "Documents", "%s"]; delegate: Text { text: modelData } } }')
        self.assertEqual(releve(base % "Cours"), [])
        l = releve(base % "Cours de deuxième année de licence informatique")
        self.assertEqual(len(l), 1)
        self.assertTrue(l[0].startswith("hors cadre : Cours de deuxième année"), l)

    def test_invisible_ignore(self):
        l = releve('ApplicationWindow { visible: true; width: 300; height: 200\n'
                   '  Button { visible: false; width: 20; height: 20; text: "x" }\n'
                   '  Text { opacity: 0; width: 10; elide: Text.ElideRight; text: "caché caché" } }')
        self.assertEqual(l, [])

    def test_prefixes(self):
        self.assertEqual(capture.DEFAUTS, ("tronqué :", "déborde :", "hors cadre :", "cible < 44 :"))


class Widgets(unittest.TestCase):
    def test_bouton_de_30_px_et_libelle_libre(self):
        from PySide6.QtWidgets import QLabel, QToolButton, QVBoxLayout, QWidget
        w = QWidget()
        lay = QVBoxLayout(w)
        petit = QToolButton(text="Bleu")
        petit.setFixedSize(30, 30)
        grand = QToolButton(text="Vert")
        grand.setFixedSize(44, 44)
        libre = QLabel("Analyse numérique et optimisation")
        libre.setProperty("libre", True)
        libre.setFixedWidth(40)
        for x in (petit, grand, libre):
            lay.addWidget(x)
        w.show()
        app.processEvents()
        l = capture.defauts_widgets(w, sortie=io.StringIO())
        self.assertEqual([x for x in l if x.startswith("cible")], ["cible < 44 : Bleu 30×30"])
        self.assertFalse([x for x in l if "Analyse" in x], l)

    def test_liste_coupee_sans_points(self):
        # Notes v0.98 : un nom de cahier trop long dépassait de la liste, coupé net, sans « … »
        from PySide6.QtWidgets import QListWidget, QVBoxLayout, QWidget
        w = QWidget()
        lay = QVBoxLayout(w)
        liste = QListWidget()
        liste.setFixedWidth(230)
        liste.addItem("Analyse numérique et optimisation – cours magistral\n2 pages")
        liste.addItem("Algèbre\n1 page")
        lay.addWidget(liste)
        w.show()
        app.processEvents()
        l = capture.defauts_widgets(w, sortie=io.StringIO())
        self.assertEqual(l, ["déborde : Analyse numérique et optimisation – cours magistral"])

    def test_bouton_a_menu_ecrase(self):
        # Notes v0.98 : « Moyen » (bouton à menu) écrasé à 44 px s'affichait « … » sans être signalé :
        # le texte seul (40 px) tenait, pas le texte + marges + flèche du menu
        from PySide6.QtWidgets import QMenu, QToolButton, QVBoxLayout, QWidget
        w = QWidget()
        lay = QVBoxLayout(w)
        b = QToolButton(text="Moyen")
        b.setPopupMode(QToolButton.InstantPopup)
        b.setMenu(QMenu(w))
        ok = QToolButton(text="Moyen")
        ok.setPopupMode(QToolButton.InstantPopup)
        ok.setMenu(QMenu(w))
        largeur = ok.sizeHint().width()
        self.assertGreater(largeur, 44)
        b.setFixedSize(44, 44)
        ok.setFixedSize(max(44, largeur), 44)
        lay.addWidget(b)
        lay.addWidget(ok)
        w.show()
        app.processEvents()
        l = capture.defauts_widgets(w, sortie=io.StringIO())
        self.assertEqual([x for x in l if "Moyen" in x], ["tronqué : Moyen"], l)


if __name__ == "__main__":
    unittest.main()
