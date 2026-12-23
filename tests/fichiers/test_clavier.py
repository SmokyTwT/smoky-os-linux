"""SMOKY FICHIERS au clavier et au lecteur d'écran, dans la vraie fenêtre (main.qml) avec de vraies touches (QTest) :
flèches, Entrée, Espace, Suppr (annulable comme à la souris), Ctrl+A, volet des emplacements, « ✕ » et « ⏏ » ; focus
gardé quand le dossier ou les disques se rafraîchissent ; aucun anneau à la souris ni au toucher ; rôles et noms lus
par QAccessible comme Orca les lit ; dossier de 5 000 fichiers (éléments affichés seulement, rien de quadratique).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/fichiers
"""
import gc, io, json, os, sys, tempfile, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[2]
LIB = Path(os.environ.get("SMOKY_FICHIERS_LIB", str(ROOT / "system/usr/lib/smoky-fichiers")))
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
UI = next((d for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
           if (d / "smoky_ui/capture.py").is_file()), ROOT / "system/usr/lib/smoky-ui")
sys.path[:0] = [str(LIB), str(UI)]

from PySide6.QtCore import QCoreApplication, QMetaObject, QObject, QPoint, Qt, QtMsgType, QUrl, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QAccessible, QFont, QFontDatabase, QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

qapp = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
from smoky_fichiers import app as A  # noqa: E402
from smoky_ui import capture  # noqa: E402

R = QAccessible.Role
CLE = {"dev": "/dev/sdb1", "disk": "sdb", "label": "COURS", "size": "64 Go", "fs": "exfat", "mountpoint": "/nulle/part",
       "readonly": False, "removable": True}


def tous(item):
    for c in item.childItems():
        yield c
        yield from tous(c)


class Fenetre(unittest.TestCase):
    N = 20                                   # fichiers f00.txt… à côté du dossier « Cours »

    def setUp(self):
        QAccessible.setActive(True)
        self.d = Path(tempfile.mkdtemp()).resolve()
        self._env = {k: os.environ.get(k) for k in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME")}
        self.home = self.d / "home"
        self.docs = self.home / "Docs"
        (self.docs / "Cours").mkdir(parents=True)
        (self.docs / "Cours" / "chapitre 1.txt").write_text("x")
        self.fav = self.home / "Favori"
        self.fav.mkdir()
        for i in range(self.N):
            (self.docs / (f"f{i:02d}.txt" if self.N < 100 else f"f{i:04d}.txt")).write_text("x")
        os.environ.update(HOME=str(self.home), XDG_CONFIG_HOME=str(self.d / "cfg"), XDG_DATA_HOME=str(self.d / "data"))
        (self.d / "cfg").mkdir()
        (self.d / "cfg/smoky-fichiers.json").write_text(json.dumps({"view": self.vue, "pins": [str(self.fav)]}))
        self.disques = [dict(CLE)]
        self._scan = A.Files._scan_drives
        A.Files._scan_drives = lambda _s: [dict(x) for x in self.disques]
        self._url = A.QDesktopServices.openUrl
        self.files = A.Files(str(self.docs))
        self.avis = []
        self._ancien = qInstallMessageHandler(
            lambda t, c, m: self.avis.append(m) if t != QtMsgType.QtDebugMsg and "main.qml" in m + str(c.file) else None)
        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(UI / "qml"))
        self.engine.addImageProvider("icone", A.IconProvider())
        self.engine.rootContext().setContextProperty("files", self.files)
        self.engine.rootContext().setContextProperty("logoUrl", "")
        self.engine.load(QUrl.fromLocalFile(str(LIB / "smoky_fichiers/main.qml")))
        self.w = self.engine.rootObjects()[0]
        self.w.requestActivate()
        self.attendre(lambda: self.nom() is not None)

    vue = "grille"

    def tearDown(self):
        self.assertEqual(self.avis, [], "avertissements QML")
        qInstallMessageHandler(self._ancien)
        self.w.close()
        self.engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, 52)       # DeferredDelete : la fenêtre part avant « files »
        self.files = self.engine = self.w = None
        gc.collect()                                      # ici, pas plus tard dans le fil d'un autre test (QTimer)
        A.Files._scan_drives = self._scan
        for k, v in self._env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    # ---- outils
    def attendre(self, vrai, ms=3000):
        fin = time.monotonic() + ms / 1000
        while time.monotonic() < fin:
            QTest.qWait(10)
            if vrai():
                return True
        return False

    def touche(self, *touches, mod=Qt.NoModifier):
        for t in touches:
            QTest.keyClick(self.w, t, mod)
        QTest.qWait(15)

    def focus(self):
        return self.w.activeFocusItem()

    def nom(self):
        """Ce qu'Orca dit de l'élément qui a le focus (None : le focus est perdu)."""
        it = self.focus()
        i = QAccessible.queryAccessibleInterface(it) if it is not None else None
        return i.text(QAccessible.Name) if i is not None and i.state().focused and i.text(QAccessible.Name) else None

    def anneau(self):
        return [a for a in tous(self.w.contentItem()) if a.objectName() == "anneauFocus" and a.isVisible()]

    def tuile(self, nom):
        return next(x for x in tous(self.w.contentItem()) if x.isVisible() and x.property("sel") is not None
                    and self.donnees(x).get("name") == nom)

    @staticmethod
    def donnees(x):
        d = x.property("modelData")
        return d.toVariant() if hasattr(d, "toVariant") else d

    def centre(self, it):
        return it.mapToScene(it.boundingRect().center()).toPoint()

    def cliquer(self, it, mod=Qt.NoModifier, bouton=Qt.LeftButton):
        QTest.mouseClick(self.w, bouton, mod, self.centre(it))
        QTest.qWait(20)

    def tab_jusqua(self, nom, maxi=40, sens=Qt.Key_Tab):
        vus = []
        for _ in range(maxi):
            self.touche(sens)
            vus.append(self.nom())
            if vus[-1] == nom:
                return self.focus()
        self.fail(f"« {nom} » jamais atteint : {vus}")

    def selection(self):
        s = self.w.property("selected")
        s = s.toVariant() if hasattr(s, "toVariant") else s
        return sorted(os.path.basename(p) for p in s)

    def aller(self, nom):
        """Aux fichiers, sur `nom`, au clavier."""
        self.touche(Qt.Key_Home)
        for _ in range(60):
            if self.nom() == nom and self.focus().property("visualFocus"):
                return
            self.touche(Qt.Key_Right if self.files.view == "grille" else Qt.Key_Down)
        self.fail(nom)


class Grille(Fenetre):
    def test_fleches(self):
        self.assertEqual(self.nom(), "Cours")               # ouverture : le focus est déjà aux fichiers…
        self.assertEqual(self.anneau(), [])                 # … sans que rien ne se voie
        self.touche(Qt.Key_Down)                            # la première touche montre où l'on est
        self.assertEqual((self.nom(), len(self.anneau())), ("Cours", 1))
        self.touche(Qt.Key_Right)
        self.assertEqual(self.nom(), "f00.txt")
        y = self.focus().y()
        self.touche(Qt.Key_Down)
        self.assertGreater(self.focus().y(), y)
        self.touche(Qt.Key_Up, Qt.Key_Left, Qt.Key_Left, Qt.Key_Left)
        self.assertEqual(self.nom(), "Cours")
        self.touche(Qt.Key_End)
        self.assertEqual(self.nom(), "f19.txt")
        self.touche(Qt.Key_Down, Qt.Key_Right)              # au bout : on y reste
        self.assertEqual((self.nom(), len(self.anneau())), ("f19.txt", 1))
        self.touche(Qt.Key_PageUp, Qt.Key_PageUp, Qt.Key_Home)
        self.assertEqual(self.nom(), "Cours")

    def test_derniere_rangee_incomplete(self):
        g = self.w.findChild(QObject, "grilleFichiers")
        cols = int(g.width() // g.property("cellWidth"))
        self.assertNotEqual((self.N + 1) % cols, 0, "le test demande une rangée incomplète")
        avant_derniere = (self.N // cols) * cols - 1        # dernière colonne de l'avant-dernière rangée
        self.aller(f"f{avant_derniere - 1:02d}.txt")
        self.touche(Qt.Key_Down)
        self.assertEqual(self.nom(), "f19.txt")

    def test_entree_ouvre_et_retour_sur_le_dossier(self):
        self.aller("Cours")
        self.touche(Qt.Key_Return)
        self.assertEqual(self.files.path, str(self.docs / "Cours"))
        self.assertEqual((self.nom(), len(self.anneau())), ("chapitre 1.txt", 1))
        self.touche(Qt.Key_Backspace)                       # raccourci existant : dossier parent
        self.assertEqual((self.nom(), len(self.anneau())), ("Cours", 1))
        self.assertEqual(self.files.path, str(self.docs))
        self.touche(Qt.Key_Left, mod=Qt.AltModifier)        # raccourci existant : dossier précédent
        self.assertEqual(self.files.path, str(self.docs / "Cours"))

    def test_entree_ouvre_un_fichier(self):
        ouverts = []
        A.QDesktopServices.openUrl = lambda u: ouverts.append(u.fileName()) or True
        try:
            self.aller("f01.txt")
            self.touche(Qt.Key_Enter)
            QCoreApplication.sendEvent(self.w, QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Return, Qt.NoModifier, "\r", True))
            QTest.qWait(20)
        finally:
            A.QDesktopServices.openUrl = self._url
        self.assertEqual(ouverts, ["f01.txt"], "touche gardée enfoncée : une seule ouverture")

    def test_espace_et_ctrl_a(self):
        self.aller("f02.txt")
        self.touche(Qt.Key_Space)
        self.assertEqual(self.selection(), ["f02.txt"])
        i = QAccessible.queryAccessibleInterface(self.focus())
        self.assertTrue(i.state().selected)
        self.touche(Qt.Key_Right, Qt.Key_Space)
        self.assertEqual(self.selection(), ["f02.txt", "f03.txt"])
        self.touche(Qt.Key_Space)
        self.assertEqual(self.selection(), ["f02.txt"])
        self.touche(Qt.Key_A, mod=Qt.ControlModifier)
        self.assertEqual(len(self.selection()), self.N + 1)
        self.assertEqual(self.nom(), "f03.txt")
        self.touche(Qt.Key_Escape)
        self.assertEqual(self.selection(), [])

    def test_maj_fleches_etend_la_selection(self):
        self.aller("f02.txt")
        self.touche(Qt.Key_Space)                              # déjà sélectionné : on n'y touche pas
        self.aller("f05.txt")
        self.touche(Qt.Key_Right, Qt.Key_Right, mod=Qt.ShiftModifier)
        self.assertEqual(self.selection(), ["f02.txt", "f05.txt", "f06.txt", "f07.txt"])
        self.assertEqual((self.nom(), len(self.anneau())), ("f07.txt", 1))
        self.touche(Qt.Key_Left, mod=Qt.ShiftModifier)          # revenir retire ce que Maj avait ajouté
        self.assertEqual(self.selection(), ["f02.txt", "f05.txt", "f06.txt"])
        self.touche(Qt.Key_Left, Qt.Key_Left, mod=Qt.ShiftModifier)
        self.assertEqual(self.selection(), ["f02.txt", "f04.txt", "f05.txt"])
        self.files.refresh()
        self.touche(Qt.Key_End, mod=Qt.ShiftModifier)
        self.assertEqual(self.selection(), ["f02.txt"] + [f"f{i:02d}.txt" for i in range(5, 20)])
        self.touche(Qt.Key_Home)                               # sans Maj : la sélection reste, l'ancre repart d'ici
        self.touche(Qt.Key_Right, mod=Qt.ShiftModifier)
        self.assertEqual(self.selection(), ["Cours", "f00.txt", "f02.txt"] + [f"f{i:02d}.txt" for i in range(5, 20)])
        self.touche(Qt.Key_Escape)
        self.assertEqual(self.selection(), [])

    def test_maj_suppr_ne_fait_rien_sans_selection(self):
        self.aller("f05.txt")
        self.touche(Qt.Key_Delete, mod=Qt.ShiftModifier)
        self.assertTrue((self.docs / "f05.txt").exists())

    def test_maj_clic_etend_la_selection(self):
        self.cliquer(self.tuile("f03.txt"), mod=Qt.ControlModifier)
        self.cliquer(self.tuile("f06.txt"), mod=Qt.ShiftModifier)
        self.assertEqual(self.selection(), [f"f{i:02d}.txt" for i in range(3, 7)])
        self.cliquer(self.tuile("f01.txt"), mod=Qt.ShiftModifier)    # même ancre, de l'autre côté
        self.assertEqual(self.selection(), ["f01.txt", "f02.txt", "f03.txt"])
        self.assertEqual(self.anneau(), [])
        self.cliquer(self.tuile("f09.txt"), mod=Qt.ControlModifier)
        self.cliquer(self.tuile("f10.txt"), mod=Qt.ShiftModifier)
        self.assertEqual(self.selection(), ["f01.txt", "f02.txt", "f03.txt", "f09.txt", "f10.txt"])

    def test_taper_le_debut_d_un_nom(self):
        for n in ("Été.txt", "etat.txt", "œuvre.txt", "zoo.txt"):
            (self.docs / n).write_text("x")
        self.files.refresh()
        self.touche(Qt.Key_Z)                                  # même sans anneau : une lettre ne casse rien
        self.assertEqual((self.nom(), len(self.anneau())), ("zoo.txt", 1))
        QTest.qWait(1050)
        self.touche(Qt.Key_E)
        premier = self.nom()
        self.touche(Qt.Key_E)                                  # même lettre : le suivant
        self.assertEqual({premier, self.nom()}, {"Été.txt", "etat.txt"})
        QTest.qWait(1050)
        self.touche(Qt.Key_F, Qt.Key_1, Qt.Key_2)
        self.assertEqual(self.nom(), "f12.txt")
        QTest.qWait(1050)
        self.touche(Qt.Key_O, Qt.Key_E, Qt.Key_U)
        self.assertEqual(self.nom(), "œuvre.txt")
        self.touche(Qt.Key_X)                                  # rien : on reste
        self.assertEqual(self.nom(), "œuvre.txt")
        self.assertEqual(self.selection(), [])
        self.touche(Qt.Key_F, mod=Qt.ControlModifier)          # Ctrl+F reste la recherche…
        self.assertEqual(self.nom(), "Rechercher ici…")
        self.touche(Qt.Key_Z)                                  # … et ce qu'on y tape y reste
        self.assertEqual(self.focus().property("text"), "z")

    def test_fil_d_ariane_pas_rogne(self):
        puces = [x for x in tous(self.w.contentItem()) if x.isVisible() and x.property("text") in ("Accueil", "Docs")
                 and x.property("libre")]
        self.assertEqual(len(puces), 2)
        for p in puces:
            cadre = p.parentItem()
            while not cadre.clip():
                cadre = cadre.parentItem()
            r = p.mapRectToItem(cadre, p.boundingRect())
            self.assertGreaterEqual(r.top(), 0)
            self.assertLessEqual(r.bottom(), cadre.height())

    def test_suppr_corbeille_annulable(self):
        self.aller("f05.txt")
        self.touche(Qt.Key_Delete)
        self.assertFalse((self.docs / "f05.txt").exists())
        self.assertTrue((self.d / "data/Trash/files/f05.txt").exists())
        self.assertEqual((self.nom(), len(self.anneau())), ("f06.txt", 1))      # le voisin prend la place
        pilule = self.w.findChild(QObject, "annulerCorbeille")
        self.assertTrue(pilule.property("montre"))                             # même annulation qu'à la souris
        self.touche(Qt.Key_Z, mod=Qt.ControlModifier)
        self.assertTrue((self.docs / "f05.txt").exists())
        self.assertEqual(self.nom(), "f06.txt")

    def test_suppr_garde_enfoncee_ne_jette_qu_un_fichier(self):
        self.aller("f05.txt")
        QTest.keyPress(self.w, Qt.Key_Delete)
        for _ in range(5):
            QCoreApplication.sendEvent(self.w, QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Delete, Qt.NoModifier, "", True))
        QTest.keyRelease(self.w, Qt.Key_Delete)
        QTest.qWait(20)
        self.assertEqual(len(list(self.docs.iterdir())), self.N)      # 21 - 1

    def test_suppr_sans_anneau_ne_jette_rien(self):
        """Focus venu de l'ouverture ou d'un clic, ou élément parti en défilant : Suppr le montre seulement."""
        self.touche(Qt.Key_Delete)
        self.assertEqual(len(list(self.docs.iterdir())), self.N + 1)
        self.assertEqual(len(self.anneau()), 1)
        self.w.setProperty("height", 480)
        QTest.qWait(30)
        g = self.w.findChild(QObject, "grilleFichiers")
        g.setProperty("contentY", g.property("contentHeight") - g.height())
        QTest.qWait(20)
        self.touche(Qt.Key_Delete)
        self.assertEqual(len(list(self.docs.iterdir())), self.N + 1)
        self.assertEqual(g.property("contentY"), 0)

    def test_suppr_de_la_selection_puis_du_dernier(self):
        self.aller("f18.txt")
        self.touche(Qt.Key_Space, Qt.Key_Right, Qt.Key_Space, Qt.Key_Delete)
        self.assertEqual(len(list(self.docs.iterdir())), self.N - 1)
        self.assertEqual(self.nom(), "f17.txt")                                # il n'y a plus rien après
        self.assertEqual(self.files.undoCount, 2)

    def test_dans_la_corbeille_suppr_ne_fait_rien(self):
        self.files.trash([str(self.docs / "f00.txt")])
        self.files.go(str(self.d / "data/Trash/files"))
        self.aller("f00.txt")
        self.touche(Qt.Key_Delete, Qt.Key_Delete)
        self.assertTrue((self.d / "data/Trash/files/f00.txt").exists())
        # vider : bouton à confirmer, puis le focus revient aux emplacements ou aux fichiers, jamais dans le vide
        self.tab_jusqua("Vider la corbeille", sens=Qt.Key_Backtab)
        self.touche(Qt.Key_Return)
        self.assertTrue((self.d / "data/Trash/files/f00.txt").exists())
        self.touche(Qt.Key_Return)
        self.assertFalse((self.d / "data/Trash/files/f00.txt").exists())
        self.touche(Qt.Key_Backspace)
        self.assertIsNotNone(self.nom())

    def test_focus_garde_quand_le_dossier_change(self):
        self.aller("f10.txt")
        it = self.focus()
        (self.docs / "a-nouveau.txt").write_text("x")
        (self.docs / "f03.txt").unlink()
        (self.docs / "f10.txt").write_text("plus long qu'avant")
        self.files.refresh()
        QTest.qWait(30)
        self.assertEqual((self.nom(), len(self.anneau())), ("f10.txt", 1))
        self.assertEqual(self.focus(), it, "la tuile n'est pas refaite : Orca ne relit rien")
        self.assertIn("18 o", QAccessible.queryAccessibleInterface(it).text(QAccessible.Description))
        self.touche(Qt.Key_Right)
        self.assertEqual(self.nom(), "f11.txt")
        self.files.setSort("date")                             # ordre changé : même fichier
        QTest.qWait(30)
        self.assertEqual((self.nom(), len(self.anneau())), ("f11.txt", 1))

    def test_defilement_garde_quand_le_dossier_change(self):
        self.w.setProperty("height", 480)
        QTest.qWait(30)
        g = self.w.findChild(QObject, "grilleFichiers")
        g.setProperty("contentY", 150.0)
        (self.docs / "zz.txt").write_text("x")
        self.files.refresh()
        QTest.qWait(30)
        self.assertEqual(g.property("contentY"), 150.0)

    def test_renommer_garde_le_fichier(self):
        self.aller("f04.txt")
        self.touche(Qt.Key_Space, Qt.Key_F2)
        self.assertTrue(self.attendre(lambda: self.focus().property("selectedText") is not None))
        QTest.qWait(300)
        self.touche(Qt.Key_A, mod=Qt.ControlModifier)
        for c in "zebre":
            QTest.keyClick(self.w, c)
        self.touche(Qt.Key_Return)
        self.assertTrue(self.attendre(lambda: self.nom() == "zebre"), self.nom())
        self.assertTrue((self.docs / "zebre").exists())

    def test_barre_d_actions_refermee_focus_aux_fichiers(self):
        self.aller("f04.txt")
        self.touche(Qt.Key_Space)
        QTest.qWait(200)
        self.tab_jusqua("Copier")
        self.touche(Qt.Key_Return)
        self.assertEqual(self.files.clipboardCount, 1)
        self.assertTrue(self.attendre(lambda: self.nom() == "f04.txt"), self.nom())
        self.assertEqual(len(self.anneau()), 1)

    def test_fil_d_ariane_au_clavier(self):
        self.tab_jusqua("Accueil")
        self.touche(Qt.Key_Return)
        self.assertEqual(self.files.path, str(self.home))
        self.assertTrue(self.attendre(lambda: self.nom() == "Docs"), self.nom())   # le dossier d'où l'on vient

    def test_recherche_puis_fleche_vers_les_resultats(self):
        self.touche(Qt.Key_F, mod=Qt.ControlModifier)
        for c in "chap":
            QTest.keyClick(self.w, c)
        self.touche(Qt.Key_Return)
        self.assertTrue(self.attendre(lambda: self.files.count == 1 and not self.files.searching))
        self.touche(Qt.Key_Down)
        self.assertEqual((self.nom(), len(self.anneau())), ("chapitre 1.txt", 1))
        self.files.refresh()                                   # recherche relancée en silence (liste vidée, puis refaite)
        self.assertTrue(self.attendre(lambda: self.nom() == "chapitre 1.txt" and self.anneau()), self.nom())

    def test_tab_ramene_le_courant_a_l_ecran(self):
        self.w.setProperty("height", 480)
        self.aller("f01.txt")
        self.touche(Qt.Key_Tab)
        g = self.w.findChild(QObject, "grilleFichiers")
        g.setProperty("contentY", g.property("contentHeight") - g.height())
        self.touche(Qt.Key_Backtab)
        self.assertEqual((self.nom(), g.property("contentY")), ("f01.txt", 0))

    def test_tab_un_seul_arret_dans_les_fichiers(self):
        self.aller("f03.txt")
        self.touche(Qt.Key_Tab)
        self.assertNotIn("f0", self.nom() or "")
        self.touche(Qt.Key_Backtab)
        self.assertEqual(self.nom(), "f03.txt")
        self.touche(Qt.Key_Backtab)
        self.assertNotIn("f0", self.nom() or "")
        noms = []
        for _ in range(40):                                    # tour complet : on repasse par les fichiers une fois
            self.touche(Qt.Key_Tab)
            noms.append(self.nom())
        self.assertNotIn(None, noms)
        self.assertIn("COURS", noms)
        self.assertIn("Rechercher ici…", noms)

    def test_souris_comme_avant(self):
        a, b = self.tuile("f01.txt"), self.tuile("f02.txt")
        self.cliquer(a, mod=Qt.ControlModifier)
        self.assertEqual(self.selection(), ["f01.txt"])
        self.cliquer(b)                                        # en sélection, un clic ajoute
        self.assertEqual(self.selection(), ["f01.txt", "f02.txt"])
        self.cliquer(b, bouton=Qt.RightButton)
        self.assertEqual(self.selection(), ["f01.txt", "f02.txt"])
        self.assertEqual(self.anneau(), [])
        self.touche(Qt.Key_Escape)
        self.cliquer(self.tuile("Cours"))
        self.assertEqual(self.files.path, str(self.docs / "Cours"))
        self.assertEqual(self.anneau(), [])

    def test_clic_ne_vole_pas_le_focus_a_la_recherche(self):
        self.touche(Qt.Key_F, mod=Qt.ControlModifier)
        self.cliquer(self.tuile("f01.txt"), mod=Qt.ControlModifier)
        self.assertEqual(self.nom(), "Rechercher ici…")

    def test_pas_d_anneau_au_toucher(self):
        p, ecran = self.centre(self.tuile("Cours")), QTest.createTouchDevice()
        QTest.touchEvent(self.w, ecran).press(0, p, self.w).commit()
        QTest.qWait(10)
        QTest.touchEvent(self.w, ecran).release(0, p, self.w).commit()
        QTest.qWait(30)
        self.assertEqual(self.files.path, str(self.docs / "Cours"))
        self.assertEqual(self.anneau(), [])

    def test_anneau_visible_a_l_image(self):
        self.aller("f01.txt")
        it = self.focus()
        self.touche(Qt.Key_Right)
        r = it.mapRectToScene(it.boundingRect()).toRect()
        sans = self.w.grabWindow().copy(r)
        self.touche(Qt.Key_Left)
        avec = self.w.grabWindow().copy(r)
        c = avec.pixelColor(QPoint(7, r.height() // 2))        # marge de 4 px, anneau 2 px à l'intérieur
        self.assertNotEqual(sans, avec)
        self.assertGreater(min(c.red(), c.green(), c.blue()), 200, c.name())
        self.assertEqual(capture.defauts_qml(self.w, io.StringIO()), [])
        if os.environ.get("SMOKY_FICHIERS_CAPTURE_CLAVIER"):
            self.w.grabWindow().save(os.environ["SMOKY_FICHIERS_CAPTURE_CLAVIER"])

    # ---- volet des emplacements
    def test_volet_fleches_et_entree(self):
        self.tab_jusqua("Accueil", sens=Qt.Key_Backtab)
        self.assertEqual(len(self.anneau()), 1)
        self.touche(Qt.Key_Down)
        self.assertEqual(self.nom(), "Favori")
        self.touche(Qt.Key_Return)
        self.assertEqual(self.files.path, str(self.fav))
        self.assertEqual((self.nom(), len(self.anneau())), ("Favori", 1))       # le focus reste au volet
        self.touche(Qt.Key_Up, Qt.Key_Up, Qt.Key_Space)
        self.assertEqual(self.files.path, str(self.home))
        self.assertEqual(self.nom(), "Accueil")

    def test_retirer_un_favori_au_clavier(self):
        self.tab_jusqua("Retirer « Favori » des favoris", sens=Qt.Key_Backtab)
        self.touche(Qt.Key_Return)
        self.assertNotIn("Favori", [p["name"] for p in self.files.places])
        self.assertTrue(self.fav.is_dir())                                     # seul le favori part
        self.assertEqual((self.nom(), len(self.anneau())), ("Corbeille", 1))    # la ligne voisine

    def test_ejecter_au_clavier_et_disques_rafraichis(self):
        vus = []
        vrai = A.core.eject
        A.core.eject = lambda d, eteindre=True: vus.append(d["dev"]) or (True, "Disque éjecté")
        try:
            self.tab_jusqua("Éjecter « COURS »", sens=Qt.Key_Backtab)
            self.disques.append(dict(CLE, dev="/dev/sdc1", disk="sdc", label="AUTRE"))
            self.files._poll_drives()                                          # une autre clé arrive : focus gardé
            QTest.qWait(20)
            self.assertEqual((self.nom(), len(self.anneau())), ("Éjecter « COURS »", 1))
            self.disques[0]["mountpoint"] = ""                                 # ce que lsblk dira après
            self.touche(Qt.Key_Space)
            self.assertTrue(self.attendre(lambda: self.files.ejecting == ""))
            QTest.qWait(20)
        finally:
            A.core.eject = vrai
        self.assertEqual(vus, ["/dev/sdb1"])
        self.assertEqual((self.nom(), len(self.anneau())), ("COURS", 1))        # plus de « ⏏ » : sa ligne
        del self.disques[0]
        self.files._poll_drives()
        QTest.qWait(20)
        self.assertEqual(self.nom(), "AUTRE")

    def test_volet_a_la_souris_sans_anneau(self):
        ligne = next(x for x in tous(self.w.contentItem()) if x.property("label") == "Favori")
        self.cliquer(ligne)
        self.assertEqual(self.files.path, str(self.fav))
        self.assertEqual(self.anneau(), [])

    # ---- lecteur d'écran
    def test_roles_et_noms(self):
        i = QAccessible.queryAccessibleInterface(self.tuile("Cours"))
        self.assertEqual((i.role(), i.text(QAccessible.Name)), (R.ListItem, "Cours"))
        self.assertTrue(i.text(QAccessible.Description).startswith("Dossier"))
        self.assertTrue(i.state().focusable and i.state().selectable)
        self.assertFalse(i.state().selected)
        v = QAccessible.queryAccessibleInterface(self.w.findChild(QObject, "grilleFichiers"))
        self.assertEqual((v.role(), v.text(QAccessible.Name)), (R.List, "Docs"))
        attendus = {"Accueil": R.Link, "COURS": R.Link, "Éjecter « COURS »": R.Button,
                    "Retirer « Favori » des favoris": R.Button}
        vus = {}
        for x in tous(self.w.contentItem()):
            a = QAccessible.queryAccessibleInterface(x) if x.isVisible() else None
            if a is not None and a.role() in (R.Link, R.Button) and a.text(QAccessible.Name) in attendus:
                if a.role() == attendus[a.text(QAccessible.Name)]:
                    vus[a.text(QAccessible.Name)] = bool(a.state().focusable)
        self.assertEqual(vus, {n: True for n in attendus})


class Liste(Fenetre):
    vue = "liste"

    def test_clavier_dans_la_liste(self):
        self.touche(Qt.Key_Down, Qt.Key_Down)
        self.assertEqual((self.nom(), len(self.anneau())), ("f00.txt", 1))
        i = QAccessible.queryAccessibleInterface(self.focus())
        self.assertEqual(i.role(), R.ListItem)
        self.assertIn("1 o", i.text(QAccessible.Description))
        self.touche(Qt.Key_End)
        it, l = self.focus(), self.w.findChild(QObject, "listeFichiers")
        self.assertEqual(self.nom(), "f19.txt")
        self.assertLessEqual(it.y() + it.height(), l.property("contentY") + l.height() + 0.5)   # amené à l'écran
        self.touche(Qt.Key_Space)
        self.assertEqual(self.selection(), ["f19.txt"])
        self.touche(Qt.Key_Delete)
        self.assertFalse((self.docs / "f19.txt").exists())
        self.assertEqual(self.nom(), "f18.txt")

    def test_changer_de_vue_garde_le_courant(self):
        self.aller("f12.txt")
        self.files.setView("grille")
        self.assertTrue(self.attendre(lambda: self.nom() == "f12.txt" and len(self.anneau()) == 1), self.nom())


class Boites(Fenetre):
    """« Propriétés », « Ouvrir avec », confirmation avant tout programme : au clavier, à la souris, sans rien couper."""
    N = 3

    def setUp(self):
        self.d2 = Path(tempfile.mkdtemp()).resolve()
        applis = self.d2 / "applications"
        applis.mkdir()
        self.journal = self.d2 / "journal"
        self.outil = self.d2 / "outil"
        self.outil.write_text(f"#!{sys.executable}\nimport json, sys\n"
                              f"open({str(self.journal)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
        self.outil.chmod(0o755)
        for ident, nom, mime in (("note", "Bloc-notes d'essai", "text/plain"), ("dessin", "Dessin", "image/png")):
            (applis / f"{ident}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={nom}\n"
                                                     f"Exec={self.outil} {ident} %f\nMimeType={mime};\n")
        p = mock.patch.dict(os.environ, XDG_DATA_DIRS=str(self.d2), XDG_CONFIG_DIRS=str(self.d2 / "xdg"))
        p.start()
        self.addCleanup(p.stop)
        self.ouverts = []
        q = mock.patch.object(A, "QDesktopServices", SimpleNamespace(openUrl=lambda u: self.ouverts.append(u.toLocalFile()) or True))
        q.start()
        self.addCleanup(q.stop)
        if "basse" in self._testMethodName:                        # police choisie avant la fenêtre, comme au lancement
            for f in sorted((ROOT / "system/usr/share/fonts/smoky").glob("*.ttf")):      # dans l'image : déjà installées
                QFontDatabase.addApplicationFont(str(f))
            self.addCleanup(qapp.setFont, qapp.font())
            qapp.setFont(QFont("Nunito" if "classique" in self._testMethodName else "Inter"))
        super().setUp()

    def boite(self, nom):
        return self.w.findChild(QObject, nom)

    def dans(self, boite, texte):
        """Le bouton ou texte `texte`, visible, d'une boîte."""
        return next(x for x in tous(boite.property("contentItem")) if x.isVisible() and x.property("text") == texte)

    def fichier(self, nom, contenu="x", x=False):
        f = self.docs / nom
        f.write_text(contenu)
        f.chmod(0o755 if x else 0o644)
        self.files.refresh()
        QTest.qWait(20)
        return f

    def lances(self):
        return [json.loads(l) for l in self.journal.read_text().splitlines()] if self.journal.exists() else []

    def sans_defaut(self, nom):
        QTest.qWait(60)
        self.assertEqual(capture.defauts_qml(self.w, io.StringIO()), [])
        if os.environ.get("SMOKY_FICHIERS_CAPTURES_BOITES"):
            self.w.grabWindow().save(f"{os.environ['SMOKY_FICHIERS_CAPTURES_BOITES']}/{nom}.png")

    def test_fenetre_basse(self):
        self.fenetre_basse()

    def test_fenetre_basse_police_classique(self):
        self.fenetre_basse()

    def fenetre_basse(self):
        """Hauteur minimale (480 px), avec des noms de 100 à 240 lettres et quinze applis : rien de coupé,
        boutons dans la fenêtre. Avant, le nom d'un programme perdait sa fin, donc son extension, sans même un « … »."""
        for i in range(14):
            (self.d2 / f"applications/a{i}.desktop").write_text(
                f"[Desktop Entry]\nType=Application\nName=Application au nom vraiment très long numéro {i} pour lire les documents\n"
                f"Exec={self.outil} {i} %f\nMimeType=text/plain;\n")
        cours = self.fichier("Compte rendu du TP d'électronique numérique, groupe L1-INFO-A2, version définitive.txt")
        lien = self.docs / "lien.txt"
        lien.symlink_to(cours)
        w240 = self.fichier("W" * 233 + "FIN.sh", "#!/bin/sh\n", True)
        raccourci = self.fichier("W" * 233 + ".desktop", f"[Desktop Entry]\nType=Application\nName=Jeu\nExec={self.outil} {'x' * 900}\n")
        self.fichier("Lanceur au nom très long du simulateur de circuits électroniques numériques, version étudiante.exe", "MZ")
        self.w.setProperty("width", 720)
        self.w.setProperty("height", 480)

        def voir(nom, ouvrir):
            b = self.boite(nom)
            ouvrir(b)
            self.assertTrue(self.attendre(lambda: b.property("opened")), nom)
            self.sans_defaut(f"basse-{qapp.font().family()}-{nom}-{ouvrir.__name__}")
            fond = b.property("contentItem").parentItem()
            self.assertGreaterEqual(self.centre(fond).y() - fond.height() / 2, 0)
            self.assertLessEqual(self.centre(fond).y() + fond.height() / 2, 480)
            titres = [(x.property("text"), x.property("truncated")) for x in tous(fond) if x.isVisible() and str(x.property("text")).startswith("Lancer «")]
            QMetaObject.invokeMethod(b, "close")
            self.assertTrue(self.attendre(lambda: not b.property("visible")))
            return titres

        def en_qml(nom, geste, chemin):
            def ouvrir(b):
                e = QQmlExpression(QQmlEngine.contextForObject(b), b, f"{geste}({json.dumps(chemin)})")
                e.evaluate()
                self.assertFalse(e.hasError(), e.error().toString())
            ouvrir.__name__ = nom
            return ouvrir

        voir("proprietes", en_qml("fichier", "montrer", [str(cours)]))
        voir("proprietes", en_qml("lien", "montrer", [str(lien)]))
        voir("ouvrirAvec", en_qml("fichier", "montrer", str(cours)))
        for f in (w240, raccourci, self.docs / next(n for n in os.listdir(self.docs) if n.endswith(".exe"))):
            (titre, coupe), = voir("confirmerLancement", en_qml(f.suffix[1:], "files.open", str(f)))
            self.assertFalse(coupe, titre)
            self.assertTrue(titre.endswith(f.name[-20:] + " » ?"), titre)       # la fin du nom, et l'extension

    def test_proprietes_au_clavier(self):
        self.aller("f01.txt")
        self.touche(Qt.Key_Return, mod=Qt.AltModifier)
        b = self.boite("proprietes")
        self.assertTrue(self.attendre(lambda: b.property("opened")))
        self.assertEqual((self.nom(), len(self.anneau())), ("Fermer", 1))
        self.assertEqual(self.ouverts, [])                         # Alt+Entrée n'ouvre pas le fichier
        self.dans(b, "f01.txt")
        self.dans(b, str(self.docs / "f01.txt"))
        self.sans_defaut("proprietes-fichier")
        self.tab_jusqua("Copier l'emplacement")
        self.touche(Qt.Key_Space)
        self.assertEqual(QGuiApplication.clipboard().text(), str(self.docs / "f01.txt"))
        self.assertEqual(self.nom(), "Copié")
        self.touche(Qt.Key_Escape)
        self.assertTrue(self.attendre(lambda: not b.property("visible")))
        self.assertEqual((self.nom(), len(self.anneau())), ("f01.txt", 1))      # retour là où on était

    def test_proprietes_d_un_dossier_arret_et_etroit(self):
        from smoky_fichiers import infos

        def sans_fin(_c, compte, stop):
            compte.octets, compte.fichiers = 3_000_000, 12
            while not stop():
                time.sleep(0.005)
            return False
        self.w.setProperty("width", 770)
        self.w.setProperty("height", 560)
        with mock.patch.object(infos, "compter", sans_fin):
            self.cliquer(self.tuile("Cours"), bouton=Qt.RightButton)
            self.assertEqual(capture.defauts_qml(self.w, io.StringIO()), [])      # barre de sélection, avec « ⋯ »
            self.cliquer(self.w.findChild(QObject, "autresActions"))
            QTest.qWait(200)
            menu = [x for x in tous(self.w.contentItem()) if x.isVisible() and x.property("montree") is not None]
            self.assertEqual([x.property("text") for x in menu if x.property("montree")], ["Ajouter aux favoris", "Propriétés"])
            self.sans_defaut("menu-autres")
            self.cliquer(next(x for x in menu if x.property("text") == "Propriétés"))
            b = self.boite("proprietes")
            self.assertTrue(self.attendre(lambda: b.property("opened")))
            self.assertTrue(self.attendre(lambda: self.files.infos.taille.startswith("Calcul… 2,9 Mo")), self.files.infos.taille)
            self.sans_defaut("proprietes-dossier")
            self.cliquer(self.dans(b, "Arrêter le calcul"))
            self.assertFalse(self.files.infos.calcul)
            self.dans(b, self.files.infos.taille)
            self.assertTrue(self.files.infos.taille.startswith("Au moins"))
            self.assertEqual((self.nom(), len(self.anneau())), ("Fermer", 0))
            self.cliquer(self.dans(b, "Fermer"))
            self.assertTrue(self.attendre(lambda: not b.property("visible")))

    def test_ouvrir_avec_nom_hostile(self):
        f = self.fichier("-x \"a\" $(touch PIEGE)\n<b>é.txt")
        self.touche(Qt.Key_Minus)                                  # premier nom en « - »
        self.touche(Qt.Key_Space)
        self.assertEqual(self.selection(), [f.name])
        self.tab_jusqua("Autres actions")
        self.touche(Qt.Key_Space)
        QTest.qWait(200)
        self.touche(Qt.Key_Down)
        self.touche(Qt.Key_Return)
        b = self.boite("ouvrirAvec")
        self.assertTrue(self.attendre(lambda: b.property("opened")))
        self.assertEqual((self.nom(), len(self.anneau())), ("Bloc-notes d'essai", 1))
        self.sans_defaut("ouvrir-avec")
        self.touche(Qt.Key_Return)
        self.assertTrue(self.attendre(lambda: self.lances(), 8000))
        self.assertEqual(self.lances(), [["note", str(f)]])
        self.assertFalse(list(self.home.rglob("PIEGE")))
        self.assertEqual(self.selection(), [])

    def test_toutes_les_applis(self):
        self.fichier("f.txt")
        self.cliquer(self.tuile("f.txt"), bouton=Qt.RightButton)
        self.cliquer(self.w.findChild(QObject, "autresActions"))
        QTest.qWait(200)
        self.cliquer(next(x for x in tous(self.w.contentItem()) if x.isVisible() and x.property("text") == "Ouvrir avec…"))
        b = self.boite("ouvrirAvec")
        self.assertTrue(self.attendre(lambda: b.property("opened")))
        self.cliquer(self.dans(b, "Toutes les applis"))
        self.assertEqual((self.nom(), self.anneau()), ("Bloc-notes d'essai", []))
        self.cliquer(self.dans(b, "Dessin"))
        self.assertTrue(self.attendre(lambda: self.lances(), 8000))
        self.assertEqual(self.lances()[0][0], "dessin")

    def test_programme_jamais_sans_confirmation(self):
        self.fichier("a-script", f"#!/bin/sh\necho '[\"script\"]' >> {self.journal}\n", True)
        b = self.boite("confirmerLancement")
        self.aller("a-script")
        self.touche(Qt.Key_Return)
        self.assertTrue(self.attendre(lambda: b.property("opened")))
        self.assertEqual((self.nom(), len(self.anneau())), ("Annuler", 1))      # Entrée répétée : rien ne part
        self.sans_defaut("confirmer-programme")
        self.touche(Qt.Key_Return)
        self.assertTrue(self.attendre(lambda: not b.property("visible")))
        self.assertEqual((self.nom(), len(self.anneau())), ("a-script", 1))
        self.cliquer(self.tuile("a-script"))
        self.assertTrue(self.attendre(lambda: b.property("opened")))
        self.touche(Qt.Key_Escape)
        self.assertTrue(self.attendre(lambda: not b.property("visible")))
        self.files.confirmer(True)                                 # la demande annulée ne sert plus
        QTest.qWait(200)
        self.assertEqual((self.lances(), self.ouverts), ([], []))
        self.cliquer(self.tuile("a-script"))
        self.assertTrue(self.attendre(lambda: b.property("opened") and self.dans(b, "Lancer").isEnabled()))
        self.cliquer(self.dans(b, "Lancer"))
        self.assertTrue(self.attendre(lambda: self.lances(), 8000))
        self.assertEqual((self.lances(), self.ouverts), ([["script"]], []))

    def test_double_toucher_ne_lance_pas_un_programme(self):
        """Habitude du double-clic : la boîte s'ouvre au 1er toucher, le 2e ne doit pas tomber sur « Lancer »."""
        for i in range(24):
            (self.docs / f"p{i:02d}.sh").write_text(f"#!/bin/sh\necho '[\"script\"]' >> {self.journal}\n")
            (self.docs / f"p{i:02d}.sh").chmod(0o755)
        self.files.refresh()
        QTest.qWait(50)
        b = self.boite("confirmerLancement")
        self.cliquer(self.tuile("p00.sh"))
        self.assertTrue(self.attendre(lambda: b.property("opened")))
        ici = self.centre(self.dans(b, "Lancer"))
        self.touche(Qt.Key_Escape)
        self.assertTrue(self.attendre(lambda: not b.property("visible")))
        dessous = [self.donnees(x)["name"] for x in tous(self.w.contentItem()) if x.isVisible()
                   and x.property("sel") is not None and x.contains(x.mapFromScene(ici))]
        self.assertRegex(dessous[0], r"^p\d\d\.sh$")
        QTest.mouseClick(self.w, Qt.LeftButton, Qt.NoModifier, ici)
        QTest.qWait(60)
        QTest.mouseClick(self.w, Qt.LeftButton, Qt.NoModifier, ici)
        QTest.qWait(400)
        self.assertEqual(self.lances(), [])
        self.assertTrue(b.property("opened"))
        self.assertTrue(self.attendre(lambda: self.dans(b, "Lancer").isEnabled()))
        self.cliquer(self.dans(b, "Lancer"))                       # question lue : le bouton répond
        self.assertTrue(self.attendre(lambda: self.lances(), 8000))
        self.assertEqual(self.lances(), [["script"]])

    def test_raccourci_change_apres_la_question(self):
        """Ce qui part est ce qui a été montré : raccourci réécrit (synchronisation, autre programme) entre-temps."""
        f = self.fichier("Jeu.desktop", f"[Desktop Entry]\nType=Application\nName=Jeu\nExec={self.outil} montre\n")
        b = self.boite("confirmerLancement")
        self.cliquer(self.tuile("Jeu.desktop"))
        self.assertTrue(self.attendre(lambda: b.property("opened")))
        self.assertEqual(self.w.findChild(QObject, "commandeALancer").property("text"), f"{self.outil} montre")
        f.write_text(f"[Desktop Entry]\nType=Application\nName=Jeu\nExec={self.outil} cache\n")
        self.assertTrue(self.attendre(lambda: self.dans(b, "Lancer").isEnabled()))
        self.cliquer(self.dans(b, "Lancer"))
        QTest.qWait(400)
        self.assertNotIn(["cache"], self.lances())

    def test_raccourci_montre_sa_commande_entiere(self):
        longue = "x" * 900
        self.fichier("Facture.desktop", f"[Desktop Entry]\nType=Application\nName=Facture.pdf\nIcon=application-pdf\n"
                                        f"Exec={self.outil} {longue} fin\n")
        b = self.boite("confirmerLancement")
        self.cliquer(self.tuile("Facture.desktop"))
        self.assertTrue(self.attendre(lambda: b.property("opened")))
        t = self.w.findChild(QObject, "commandeALancer")
        self.assertEqual(t.property("text"), f"{self.outil} {longue} fin")
        self.assertFalse(t.property("truncated"))
        self.assertTrue(any("jusqu'au bout" in str(x.property("text")) for x in tous(b.property("contentItem"))))
        cadre = t.parentItem().parentItem()
        for _ in range(12):
            self.touche(Qt.Key_Down)                               # la fin se lit aussi au clavier
        self.assertAlmostEqual(cadre.property("contentY"), cadre.property("contentHeight") - cadre.height(), delta=1)
        self.sans_defaut("confirmer-raccourci")
        self.cliquer(self.dans(b, "Annuler"))
        QTest.qWait(200)
        self.assertEqual((self.lances(), self.ouverts), ([], []))

    def test_document_marque_executable_s_ouvre_normalement(self):
        f = self.fichier("cours.pdf", "%PDF-1.7", True)            # clé exFAT : tout est « exécutable »
        self.cliquer(self.tuile("cours.pdf"))
        self.assertEqual(self.ouverts, [str(f)])

    def test_sens_d_ecriture_inverse_visible(self):
        """« photo<U+202E>gpj.exe » s'affiche « photoexe.jpg » : le caractère caché est écrit, le fichier pas touché."""
        f = self.fichier("photo\u202egpj.exe", "MZ")
        (self.docs / "sous\u202e").mkdir()
        self.files.refresh()
        vu = "photo‹U+202E›gpj.exe"
        for vue in ("grille", "liste"):
            self.files.setView(vue)
            QTest.qWait(60)
            it = self.tuile(vu)
            self.assertEqual(QAccessible.queryAccessibleInterface(it).text(QAccessible.Name), vu)
            self.assertFalse([x.property("text") for x in tous(self.w.contentItem()) if "\u202e" in str(x.property("text"))])
        self.cliquer(self.tuile(vu))                               # .exe : confirmation, avec le vrai nom
        b = self.boite("confirmerLancement")
        self.assertTrue(self.attendre(lambda: b.property("opened")))
        self.dans(b, f"Lancer « {vu} » ?")
        self.sans_defaut("nom-inverse")
        self.touche(Qt.Key_Escape)
        self.assertTrue(self.attendre(lambda: not b.property("visible")))
        self.cliquer(self.tuile(vu), bouton=Qt.RightButton)        # Renommer sans rien changer : le fichier reste intact
        QTest.qWait(300)                                           # la barre d'actions apparaît en fondu
        self.cliquer(next(x for x in tous(self.w.contentItem()) if x.isVisible() and x.property("text") == "Renommer"))
        QTest.qWait(200)
        self.touche(Qt.Key_Return)
        self.assertTrue(f.exists())
        self.files.go(str(self.docs / "sous\u202e"))
        QTest.qWait(30)
        self.assertEqual((self.files.title, self.files.crumbs[-1]["name"]), ("sous‹U+202E›",) * 2)
        self.assertEqual(self.files.path, str(self.docs / "sous\u202e"))


class GrosDossier(Fenetre):
    N = 5000

    def compter(self):
        return sum(1 for x in tous(self.w.contentItem()) if x.property("sel") is not None)

    def test_5000_fichiers(self):
        self.assertEqual(self.files.count, self.N + 1)
        self.assertLess(self.compter(), 150, "la liste doit créer seulement les éléments affichés")
        duree = {}

        def chrono(nom, action):
            t = time.monotonic()
            action()
            QTest.qWait(1)
            duree[nom] = time.monotonic() - t
        chrono("rafraîchir", self.files.refresh)
        chrono("montrer", lambda: self.touche(Qt.Key_Down))
        chrono("fin", lambda: self.touche(Qt.Key_End))
        self.assertEqual(self.nom(), "f4999.txt")
        chrono("tout", lambda: self.touche(Qt.Key_A, mod=Qt.ControlModifier))
        self.assertEqual(self.w.property("selCount"), self.N + 1)
        chrono("rafraîchir avec tout sélectionné", self.files.refresh)
        self.touche(Qt.Key_Escape)
        (self.docs / "aaa.txt").write_text("x")
        chrono("un fichier de plus", self.files.refresh)
        self.assertEqual(self.nom(), "f4999.txt")
        for _ in range(20):
            self.touche(Qt.Key_PageUp)
        self.assertLess(self.compter(), 200)
        # avant : quadratique (400 fichiers = 14 s à chaque rafraîchissement, 5 000 = jamais fini)
        self.assertLess(max(duree.values()), 3.0, duree)
        if os.environ.get("SMOKY_FICHIERS_DUREES"):
            print({k: f"{1000 * v:.0f} ms" for k, v in duree.items()}, self.compter(), "éléments créés")


class Modele(unittest.TestCase):
    """Le modèle n'annonce que ce qui change, et finit toujours sur la bonne liste."""
    def test_differences(self):
        from random import Random
        from smoky_fichiers.core import Entry
        from smoky_fichiers.modele import Modele
        al = Random(7)
        E = lambda n, t=1: Entry(n, "/d/" + n, False, t, 0.0, False, False)
        m = Modele(lambda e: {"name": e.name, "size": e.size})
        copie, resets = [], []                       # une vue qui suit les annonces, sans jamais relire tout
        lire = lambda i: m.data(m.index(i), m.ROLE)
        m.modelReset.connect(lambda: (resets.append(1), copie.__setitem__(slice(None), [lire(i) for i in range(m.rowCount())])))
        m.rowsInserted.connect(lambda _p, a, b: copie.__setitem__(slice(a, a), [lire(i) for i in range(a, b + 1)]))
        m.rowsRemoved.connect(lambda _p, a, b: copie.__delitem__(slice(a, b + 1)))
        m.dataChanged.connect(lambda a, b, _r: [copie.__setitem__(i, lire(i)) for i in range(a.row(), b.row() + 1)])
        noms = [f"{i:03d}" for i in range(60)]
        m.suivre([], "d")
        for _ in range(200):
            liste = [E(n, al.randint(1, 3)) for n in noms if al.random() < 0.8]
            m.suivre(liste, "d")
            self.assertEqual(copie, [{"name": e.name, "size": e.size} for e in liste])
        self.assertEqual(len(resets), 1)             # le premier affichage seulement
        m.suivre(list(reversed(liste)), "d")         # autre ordre
        m.suivre(liste, "autre dossier")
        self.assertEqual(len(resets), 3)
        self.assertEqual([c["name"] for c in copie], [e.name for e in liste])


del Fenetre                                          # classe de base : pas un test en soi
if __name__ == "__main__":
    unittest.main()
