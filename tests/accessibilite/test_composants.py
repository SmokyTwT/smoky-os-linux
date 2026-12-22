"""Accessibilité des composants partagés smoky-ui (module QML Smoky) : lecteur d'écran (Orca, par AT-SPI) et clavier.
Chaque composant est chargé hors écran dans une vraie fenêtre, avec l'accessibilité de Qt activée, et lu par
QAccessible comme le pont AT-SPI le lit : rôle, nom, description, état (focusable, coché, sélectionné).
Puis le clavier : Tab amène le focus, Entrée et Espace activent, l'anneau de focus n'apparaît qu'au clavier
(jamais au clic ni au toucher), les flèches parcourent la navigation, Échap désarme une action à confirmer.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/accessibilite
"""
import os, re, sys, unittest
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[2]
# dépôt : system/usr/lib/smoky-ui ; dans l'image : /usr/lib/smoky-ui
UI = next((d for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
           if (d / "qml/Smoky/qmldir").is_file()), ROOT / "system/usr/lib/smoky-ui")
QML = UI / "qml"

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QAccessible, QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
QAccessible.setActive(True)            # comme quand Orca écoute : Qt remplit rôles et noms

R = QAccessible.Role
SCENE = """import QtQuick
import QtQuick.Window
import QtQuick.Layouts
import Smoky
Window {
    id: w; width: 640; height: 720; visible: true; color: Theme.bg
    property int clics: 0
    property int confirmations: 0
    property int ouvertures: 0
    TitleBar { objectName: "barre"; width: parent.width; title: "SMOKY Budget"; context: "décembre 2026"
        Chip { objectName: "ajouter"; text: "Ajouter"; onClicked: w.clics++ }
        Chip { objectName: "suivant"; text: "›" }
        Chip { objectName: "nomme"; text: "‹"; Accessible.name: "Mois précédent" }
    }
    Row {
        y: 60
        SideNav { objectName: "nav"; height: 300
            NavItem { objectName: "nav1"; text: "Aperçu"; active: true; Layout.fillWidth: true; onClicked: w.ouvertures++ }
            NavItem { objectName: "nav2"; text: "Échéances"; badge: "3"; Layout.fillWidth: true }
            NavItem { objectName: "nav3"; text: "Épargne"; Layout.fillWidth: true }
        }
        Column {
            spacing: 8; width: 400
            Caption { objectName: "section"; text: "Par catégorie" }
            Field { objectName: "montant"; width: 300; label: "Montant"; placeholderText: "0,00 €" }
            Field { objectName: "nom"; width: 300; placeholderText: "Nom du compte" }
            ConfirmButton { objectName: "supprimer"; width: 300; text: "Supprimer"; onConfirmed: w.confirmations++ }
            Meter { objectName: "jauge"; width: 300; label: "Courses"; value: 0.4 }
            StatTile { objectName: "tuile"; label: "CPU"; value: "46 °C" }
            Chip { objectName: "loin"; text: "Exporter" }
        }
    }
    Toast { objectName: "toast"; text: "" }
}
"""


def acc(item):
    i = QAccessible.queryAccessibleInterface(item)
    assert i is not None, f"{item.objectName()} invisible pour le lecteur d'écran"
    return i


class Base(unittest.TestCase):
    def setUp(self):
        self.avertissements = []
        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(QML))
        self.engine.warnings.connect(lambda ws: self.avertissements.extend(x.toString() for x in ws))
        self.engine.loadData(SCENE.encode(), QUrl.fromLocalFile(str(QML / "essai-accessibilite.qml")))
        self.assertTrue(self.engine.rootObjects(), self.avertissements)
        self.w = self.engine.rootObjects()[0]
        self.w.requestActivate()
        QTest.qWait(80)

    def tearDown(self):
        self.w.close()
        self.engine.deleteLater()

    def it(self, nom):
        x = self.w.findChild(QQuickItem, nom)
        self.assertIsNotNone(x, nom)
        return x

    def anneau(self, nom):
        return self.it(nom).findChild(QQuickItem, "anneauFocus")

    def tab_jusqua(self, nom, maxi=20):
        cible = self.it(nom)
        for _ in range(maxi):
            QTest.keyClick(self.w, Qt.Key_Tab)
            QTest.qWait(10)
            if cible.hasActiveFocus():
                return cible
        self.fail(f"{nom} jamais atteint par Tab")


class Roles(Base):
    """Ce qu'Orca entend pour chaque composant."""
    def verifier(self, nom, role, texte, focusable=None):
        i = acc(self.it(nom))
        self.assertEqual(i.role(), role, nom)
        self.assertEqual(i.text(QAccessible.Name), texte, nom)
        if focusable is not None:
            self.assertEqual(bool(i.state().focusable), focusable, nom)
        return i

    def test_chip(self):
        i = self.verifier("ajouter", R.Button, "Ajouter", focusable=True)
        self.assertFalse(i.state().checked)
        self.it("ajouter").setProperty("active", True)           # puce choisie : lue « cochée »
        self.assertTrue(acc(self.it("ajouter")).state().checked)
        QTest.mouseClick(self.w, Qt.LeftButton, Qt.NoModifier,
                         self.it("ajouter").mapToScene(self.it("ajouter").boundingRect().center()).toPoint())
        QTest.qWait(10)
        self.assertTrue(self.it("ajouter").property("active"))    # un clic ne change pas active (l'appli décide)
        self.assertTrue(acc(self.it("ajouter")).state().checked)

    def test_chip_d_un_seul_signe_lu_en_toutes_lettres(self):
        self.verifier("suivant", R.Button, "Suivant", focusable=True)

    def test_nom_donne_par_l_appli_garde(self):
        self.verifier("nomme", R.Button, "Mois précédent")

    def test_navitem_onglet_selectionne_avec_compteur(self):
        i = self.verifier("nav1", R.PageTab, "Aperçu", focusable=True)
        self.assertTrue(i.state().selected)
        self.assertTrue(i.state().checked)
        i2 = self.verifier("nav2", R.PageTab, "Échéances, 3", focusable=True)
        self.assertFalse(i2.state().selected)

    def test_sidenav_liste_d_onglets(self):
        self.verifier("nav", R.PageTabList, "Navigation")

    def test_titre_de_l_appli_et_section(self):
        barre = self.it("barre")
        titre = barre.findChild(QQuickItem, "nomAppli")
        i = acc(titre)
        self.assertEqual((i.role(), i.text(QAccessible.Name)), (R.Heading, "SMOKY Budget"))
        self.verifier("section", R.Heading, "Par catégorie")

    def test_field_avec_et_sans_etiquette(self):
        i = self.verifier("montant", R.EditableText, "Montant", focusable=True)
        self.assertEqual(i.text(QAccessible.Description), "0,00 €")
        j = self.verifier("nom", R.EditableText, "Nom du compte", focusable=True)
        self.assertEqual(j.text(QAccessible.Description), "")       # pas lu deux fois
        self.it("nom").setProperty("text", "Livret A")
        self.assertEqual(acc(self.it("nom")).text(QAccessible.Name), "Nom du compte")   # rempli : toujours nommé

    def test_confirmbutton_annonce_action_a_confirmer(self):
        i = self.verifier("supprimer", R.Button, "Supprimer", focusable=True)
        self.assertIn("confirmer", i.text(QAccessible.Description))

    def test_meter_barre_de_progression_avec_valeur(self):
        i = self.verifier("jauge", R.ProgressBar, "Courses")
        self.assertEqual(i.text(QAccessible.Description), "40 %")
        v = i.valueInterface()
        self.assertIsNotNone(v)
        self.assertEqual((v.currentValue(), v.minimumValue(), v.maximumValue()), (0.4, 0.0, 1.0))

    def test_stattile_un_seul_texte(self):
        self.verifier("tuile", R.StaticText, "CPU : 46 °C")
        self.assertEqual(acc(self.it("tuile")).childCount(), 0, "les textes de la tuile seraient lus deux fois")

    def test_toast_alerte(self):
        t = self.it("toast")
        t.setProperty("text", "Exporté dans ~/Documents/budget.csv")
        QTest.qWait(50)
        i = acc(t)
        self.assertEqual((i.role(), i.text(QAccessible.Name)), (R.AlertMessage, "Exporté dans ~/Documents/budget.csv"))

    def test_annonces_sans_erreur(self):
        """Toast et ConfirmButton appellent Accessible.announce (Qt 6.8+) : aucune erreur QML."""
        self.it("toast").setProperty("text", "Enregistré")
        self.it("supprimer").setProperty("armed", True)
        QTest.qWait(30)
        self.assertEqual(self.avertissements, [])


class Clavier(Base):
    def test_tab_puis_entree_clique_la_puce(self):
        self.tab_jusqua("ajouter")
        QTest.keyClick(self.w, Qt.Key_Return)
        QTest.qWait(10)
        self.assertEqual(self.w.property("clics"), 1)
        QTest.keyClick(self.w, Qt.Key_Enter)           # Entrée du pavé numérique
        QTest.keyClick(self.w, Qt.Key_Space)
        QTest.qWait(10)
        self.assertEqual(self.w.property("clics"), 3)

    def test_entree_sur_un_onglet_l_ouvre(self):
        self.tab_jusqua("nav1")
        QTest.keyClick(self.w, Qt.Key_Return)
        QTest.qWait(10)
        self.assertEqual(self.w.property("ouvertures"), 1)

    def test_fleches_dans_la_navigation(self):
        nav1 = self.tab_jusqua("nav1")
        QTest.keyClick(self.w, Qt.Key_Down)
        QTest.qWait(10)
        self.assertTrue(self.it("nav2").hasActiveFocus())
        self.assertTrue(self.it("nav2").property("visualFocus"))     # l'anneau suit la flèche
        QTest.keyClick(self.w, Qt.Key_Down)
        QTest.keyClick(self.w, Qt.Key_Down)                          # dernière entrée : on y reste
        QTest.qWait(10)
        self.assertTrue(self.it("nav3").hasActiveFocus())
        for _ in range(3):
            QTest.keyClick(self.w, Qt.Key_Up)
        QTest.qWait(10)
        self.assertTrue(nav1.hasActiveFocus())

    def test_confirmbutton_au_clavier(self):
        b = self.tab_jusqua("supprimer")
        QTest.keyClick(self.w, Qt.Key_Return)
        QTest.qWait(10)
        self.assertTrue(b.property("armed"))
        self.assertEqual(acc(b).text(QAccessible.Name), "Toucher encore pour confirmer")
        QTest.keyClick(self.w, Qt.Key_Escape)                        # Échap désarme
        QTest.qWait(10)
        self.assertFalse(b.property("armed"))
        self.assertEqual(acc(b).text(QAccessible.Name), "Supprimer")
        self.assertEqual(self.w.property("confirmations"), 0)
        QTest.keyClick(self.w, Qt.Key_Return)
        QTest.keyClick(self.w, Qt.Key_Space)
        QTest.qWait(10)
        self.assertEqual(self.w.property("confirmations"), 1)

    def test_confirmbutton_touche_gardee_enfoncee_ne_confirme_pas(self):
        """Une touche tenue se répète (Qt envoie alors relâcher + appuyer) : elle arme, elle ne confirme jamais seule."""
        def envoyer(genre, touche, texte, repetee):
            QCoreApplication.sendEvent(self.w, QKeyEvent(genre, touche, Qt.NoModifier, texte, repetee))
        b = self.tab_jusqua("supprimer")
        for touche, texte in ((Qt.Key_Return, "\r"), (Qt.Key_Enter, "\r"), (Qt.Key_Space, " ")):
            b.setProperty("armed", False)
            envoyer(QEvent.KeyPress, touche, texte, False)
            for _ in range(6):
                envoyer(QEvent.KeyRelease, touche, texte, True)
                envoyer(QEvent.KeyPress, touche, texte, True)
            envoyer(QEvent.KeyRelease, touche, texte, False)
            self.assertEqual((self.w.property("confirmations"), b.property("armed")), (0, True), touche)
        QTest.keyClick(self.w, Qt.Key_Space)                    # un second appui, lui, confirme toujours
        self.assertEqual((self.w.property("confirmations"), b.property("armed")), (1, False))

    def test_ordre_de_tabulation(self):
        """Barre de titre, puis navigation, puis contenu (ordre de lecture)."""
        ordre = []
        attendus = ["ajouter", "suivant", "nomme", "nav1", "nav2", "nav3", "montant", "nom", "supprimer", "loin"]
        items = {n: self.it(n) for n in attendus}
        for _ in range(len(attendus)):
            QTest.keyClick(self.w, Qt.Key_Tab)
            QTest.qWait(5)
            ordre += [n for n, x in items.items() if x.hasActiveFocus()]
        self.assertEqual(ordre, attendus)


class AnneauDeFocus(Base):
    def test_anneau_au_clavier_seulement(self):
        for nom in ("ajouter", "nav1", "supprimer"):
            with self.subTest(nom=nom):
                self.assertFalse(self.anneau(nom).isVisible())
                self.tab_jusqua(nom)
                self.assertTrue(self.anneau(nom).isVisible())

    def test_pas_d_anneau_au_clic(self):
        x = self.it("loin")
        QTest.mouseClick(self.w, Qt.LeftButton, Qt.NoModifier,
                         x.mapToScene(x.boundingRect().center()).toPoint())
        QTest.qWait(20)
        self.assertTrue(x.hasActiveFocus())               # le clic donne bien le focus…
        self.assertFalse(self.anneau("loin").isVisible())  # … mais sans anneau

    def test_pas_d_anneau_au_toucher(self):
        x = self.it("loin")
        p = x.mapToScene(x.boundingRect().center()).toPoint()
        ecran = QTest.createTouchDevice()
        QTest.touchEvent(self.w, ecran).press(0, p, self.w).commit()
        QTest.qWait(10)
        QTest.touchEvent(self.w, ecran).release(0, p, self.w).commit()
        QTest.qWait(20)
        self.assertFalse(self.anneau("loin").isVisible())

    def test_anneau_visible_a_l_image(self):
        """L'anneau change bien les pixels (il n'est pas caché sous le fond) et seulement au clavier."""
        x = self.it("ajouter")
        r = x.mapRectToScene(x.boundingRect()).toRect()
        avant = self.w.grabWindow().copy(r)
        self.tab_jusqua("ajouter")
        QTest.qWait(30)
        apres = self.w.grabWindow().copy(r)
        self.assertNotEqual(avant, apres)
        # milieu du bord gauche, 3 px à l'intérieur : le trait de 2 px de l'anneau (Theme.ink)
        c = apres.pixelColor(QPoint(3, r.height() // 2))
        self.assertGreater(min(c.red(), c.green(), c.blue()), 200, c.name())


class Charte(unittest.TestCase):
    THEME = UI / "qml/Smoky/Theme.qml"

    @staticmethod
    def lum(h):
        h = h.lstrip("#")[-6:]
        f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        r, g, b = (f(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4))
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    def contraste(self, a, b):
        x, y = sorted((self.lum(a), self.lum(b)), reverse=True)
        return (x + 0.05) / (y + 0.05)

    def test_anneau_contraste_3_pour_1_sur_tous_les_fonds(self):
        c = dict(re.findall(r'readonly property color (\w+): "(#[0-9A-Fa-f]{6})"', self.THEME.read_text()))
        anneau = (UI / "qml/Smoky/FocusRing.qml").read_text()
        jeton = re.search(r"border\.color:\s*Theme\.(\w+)", anneau).group(1)
        for fond in ("bg", "bar", "surface", "raised", "hover", "strokeStrong", "dangerFill"):
            with self.subTest(fond=fond):
                self.assertGreaterEqual(self.contraste(c[jeton], c[fond]), 3.0)

    def test_boutons_partages_au_clavier(self):
        """Chaque bouton partagé : Tab, Entrée, anneau de focus ; pas de couleur en dur pour l'anneau."""
        for nom in ("Chip", "NavItem", "ConfirmButton"):
            with self.subTest(composant=nom):
                src = (UI / f"qml/Smoky/{nom}.qml").read_text()
                self.assertIn("focusPolicy: Qt.StrongFocus", src)
                self.assertIn("Keys.onReturnPressed", src)
                self.assertIn("FocusRing {", src)
                self.assertNotIn("visualFocus ?", src)        # plus de liseré de focus maison
        self.assertNotRegex((UI / "qml/Smoky/FocusRing.qml").read_text(), r'color:\s*"#')
        self.assertIn("FocusRing 1.0 FocusRing.qml", (UI / "qml/Smoky/qmldir").read_text())


if __name__ == "__main__":
    unittest.main()
