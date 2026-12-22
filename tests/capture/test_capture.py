"""Détecteur partagé du mode capture (system/usr/lib/smoky-ui/smoky_ui/capture.py, v0.97) : il doit voir un
texte tronqué, un texte qui sort de sa carte, une cible de 40 px (bouton ou case faite d'un TapHandler), y compris
dans un Repeater, et laisser passer un libellé libre (« libelleLibre ») ou un fil d'Ariane qui défile.
v1.15 : les cartes du module Smoky (Glass, StatTile : « Glass_QMLTYPE_12 » pour Qt) sont aussi des cadres, une tuile
qui sort de sa carte emporte son texte, et un texte rogné en hauteur par un cadre qui ne défile pas est vu.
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
from PySide6.QtGui import QFontDatabase  # noqa: E402
# Inter et Unbounded du dépôt, sinon celles de l'image : avec DejaVu seule (CI), plus large, un montant ne tenait plus
_polices = ROOT / "system/usr/share/fonts/smoky"
for _f in Path(os.environ.get("SMOKY_FONTS_DIR") or (_polices if _polices.is_dir() else "/usr/share/fonts/smoky")).glob("*.ttf"):
    QFontDatabase.addApplicationFont(str(_f))


# le module QML Smoky (Glass, StatTile, ChromeText…) à côté du détecteur, dans le dépôt comme dans l'image
QML = Path(capture.__file__).resolve().parents[1] / "qml"


def releve(qml):
    e = QQmlApplicationEngine()
    e.addImportPath(str(QML))
    e.loadData(("import QtQuick\nimport QtQuick.Layouts\nimport QtQuick.Controls.Basic\nimport Smoky\n" + qml).encode())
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


def fen(contenu, largeur=600, hauteur=300):
    return f"ApplicationWindow {{ visible: true; width: {largeur}; height: {hauteur}\n{contenu} }}"


class Cartes(unittest.TestCase):
    """v1.15 : à 760 px, le grand montant de Budget sortait de sa carte sans être signalé."""
    def un(self, lignes, debut):
        self.assertEqual(len(lignes), 1, lignes)
        self.assertTrue(lignes[0].startswith(debut), lignes)

    def test_texte_qui_sort_d_une_carte_glass(self):
        carte = 'Glass { width: %d; height: 80; Text { x: 18; y: 20; text: "Reste dans le budget du mois" } }'
        self.un(releve(fen(carte % 120)), "hors cadre : Reste dans le budget du mois")
        self.assertEqual(releve(fen(carte % 400)), [])

    def test_grand_montant_chrometext_qui_sort_de_sa_carte(self):
        # le cas de Budget : la boîte de ChromeText suit son texte, elle dépasse donc avec lui
        carte = ('Glass { width: %d; height: 120; ColumnLayout { anchors.fill: parent; anchors.margins: 18\n'
                 '  ChromeText { text: "−12 345,67 €"; pixelSize: 46 } } }')
        self.un(releve(fen(carte % 330)), "hors cadre : −12 345,67 €")
        self.assertEqual(releve(fen(carte % 480)), [])

    def test_chrometext_centre_plus_large_que_sa_place(self):
        # largeur imposée : le texte dépasse sa boîte des deux côtés, sans sortir de la carte
        l = releve(fen('Glass { width: 560; height: 120; ChromeText { x: 180; width: 200; text: "−12 345,67 €"; '
                       'horizontalAlignment: Text.AlignHCenter } }'))
        self.assertEqual(l, ["déborde : −12 345,67 €"])

    def test_texte_pose_dans_une_tuile(self):
        tuile = 'StatTile { width: %d; height: 90; label: "CPU"; value: "46 °C"; Text { x: 8; y: 66; text: "mesuré il y a une minute" } }'
        self.un(releve(fen(tuile % 120)), "hors cadre : mesuré il y a une minute")
        self.assertEqual(releve(fen(tuile % 300)), [])

    def test_tuile_qui_sort_de_sa_carte(self):
        # les tuiles « Dépensé / Budget » sortaient avec le montant : leur texte tient dans la tuile, pas dans la carte
        carte = ('Glass { width: %d; height: 120; Row { x: 18; y: 18; spacing: 10\n'
                 '  StatTile { width: 140; label: "Revenus"; value: "10,00 €" }\n'
                 '  StatTile { width: 140; label: "Dépensé"; value: "1 234,00 €" } } }')
        l = releve(fen(carte % 200))
        self.assertEqual([x.split(" [")[0] for x in l], ["hors cadre : Dépensé", "hors cadre : 1 234,00 €"], l)
        self.assertEqual(releve(fen(carte % 330)), [])

    def test_montant_elide_dans_une_tuile(self):
        # une tuile trop étroite même au plus petit corps : l'ellipse reste signalée
        l = releve(fen('StatTile { width: 70; label: "CPU"; value: "1 234 567,89 €" }'))
        self.assertEqual(l, ["tronqué : 1 234 567,89 €"])

    def test_un_million_tient_dans_une_tuile(self):
        # jamais d'ellipse sur un montant : le chiffre rétrécit pour tenir
        for montant in ("1 234 567,89 €", "−1 234 567,89 €"):
            for grand in ("false", "true"):
                with self.subTest(montant=montant, grand=grand):
                    self.assertEqual(releve(fen('StatTile { width: %d; large: %s; label: "Épargne"; value: "%s" }'
                                                % (200 if grand == "true" else 128, grand, montant))), [])

    def test_carte_dans_une_vue_qui_defile_de_cote(self):
        # la vue défile, la carte non : ce qui sort de la carte recouvre la voisine
        l = releve(fen('ListView { width: 300; height: 80; clip: true; orientation: ListView.Horizontal; spacing: 8\n'
                       '  model: 4; delegate: Glass { width: 100; height: 60; Text { x: 10; text: "Analyse numérique" } } }'))
        self.assertTrue(l)
        self.assertEqual({x.split(" [")[0] for x in l}, {"hors cadre : Analyse numérique"})


class Rognage(unittest.TestCase):
    def test_rogne_sur_le_cote(self):
        cadre = 'Item { x: 50; width: %d; height: 60; clip: true; Text { x: %d; text: "Solde du compte courant" } }'
        for largeur, x in ((80, 0), (300, -30)):
            with self.subTest(largeur=largeur, x=x):
                l = releve(fen(cadre % (largeur, x)))
                self.assertEqual(len(l), 1, l)
                self.assertTrue(l[0].startswith("hors cadre : Solde du compte courant"), l)
        self.assertEqual(releve(fen(cadre % (300, 0))), [])

    def test_rogne_en_hauteur(self):
        # une légende sur deux lignes dans un cadre d'une ligne : la seconde ligne n'existe plus à l'écran
        cadre = ('Item { width: 120; height: %d; clip: true\n'
                 '  Text { width: 120; wrapMode: Text.Wrap; font.pixelSize: 14; text: "Solde du compte courant ce mois" } }')
        l = releve(fen(cadre % 22))
        self.assertEqual(len(l), 1, l)
        self.assertTrue(l[0].startswith("hors cadre : Solde du compte courant ce mois"), l)
        self.assertEqual(releve(fen(cadre % 60)), [])

    def test_sort_d_une_carte_par_le_bas(self):
        l = releve(fen('Glass { width: 160; height: 40; Text { x: 12; y: 10; width: 136; wrapMode: Text.Wrap; font.pixelSize: 14\n'
                       '  text: "Dont 45,00 € de dépenses fixes encore à venir" } }'))
        self.assertEqual(len(l), 1, l)
        self.assertTrue(l[0].startswith("hors cadre : Dont 45,00 €"), l)

    def test_page_qui_defile_ne_rogne_rien(self):
        # le bas de la page s'atteint en faisant défiler, y compris une carte entière à cheval sur le bord
        self.assertEqual(releve(fen('Flickable { width: 300; height: 100; clip: true; contentWidth: width; contentHeight: 400\n'
                                    '  Glass { y: 60; width: 280; height: 80; Text { x: 12; y: 32; text: "Loyer" } } }')), [])

    def test_liste_ecrasee(self):
        # Budget en 560 px de haut : la liste des opérations n'avait plus de hauteur, rien ne le disait
        liste = ('ListView { width: 200; height: %d; clip: true; model: 5\n'
                 '  delegate: Text { height: 44; text: "Loyer " + index } }')
        for h in (0, 20):
            with self.subTest(hauteur=h):
                self.assertEqual(releve(fen(liste % h)), [f"hors cadre : Loyer 0 vue qui défile écrasée à {h} px de haut"])
        self.assertEqual(releve(fen(liste % 90)), [])

    def test_volet_replie(self):
        self.assertEqual(releve(fen('Item { width: 200; height: 0; clip: true; Glass { width: 200; height: 80\n'
                                    '  Text { y: 10; text: "Réglages du volet" } } }')), [])

    def test_ligne_juste_a_la_hauteur_du_texte(self):
        # l'interligne vide peut dépasser d'un cadre : aucune lettre n'est coupée
        self.assertEqual(releve(fen('Rectangle { width: 100; height: 16; clip: true; color: "#111216"\n'
                                    '  Text { anchors.centerIn: parent; font.pixelSize: 14; text: "Égypte" } }')), [])


class Repetable(unittest.TestCase):
    def test_pas_de_metaobject(self):
        # PySide recycle l'objet temporaire de metaObject() : appelé en boucle, il rendait parfois un QMetaObject à la
        # place d'un élément (échecs aléatoires). inherits() et property() ne passent pas par lui.
        self.assertFalse("metaObject" in Path(capture.__file__).read_text())

    def test_meme_releve_vingt_fois(self):
        qml = fen('Column { Repeater { model: 40; Glass { width: 90; height: 26; Text { x: 8; text: "Analyse numérique" } '
                  'TapHandler {} } } }')
        attendu = releve(qml)
        self.assertEqual(len(attendu), 80, attendu[:4])
        for _ in range(20):
            self.assertEqual(releve(qml), attendu)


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
