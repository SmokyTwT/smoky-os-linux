"""SMOKY CAMPUS au clavier et au lecteur d'écran : liste « Mes cours » dans la vraie fenêtre (main.qml), avec de
vraies touches (QTest). Tab n'y fait qu'un arrêt, flèches / Début / Fin pour se déplacer, Entrée ou Espace pour
ouvrir ; le cours désigné reste le même quand la Moodle est mise à jour ; aucun anneau à la souris ni au toucher.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/campus
"""
import io, os, sys, tempfile, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("SMOKY_MULTI_INSTANCE", "1")   # ne jamais passer la main à la fenêtre d'un autre test
LIB = Path(os.environ.get("SMOKY_CAMPUS_LIB", str(ROOT / "system/usr/lib/smoky-campus")))
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
UI = next((d for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
           if (d / "smoky_ui/capture.py").is_file()), ROOT / "system/usr/lib/smoky-ui")
sys.path[:0] = [str(HERE), str(LIB), str(UI)]

from PySide6.QtCore import QCoreApplication, QObject, Qt, QtMsgType, QUrl, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QAccessible, QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402,F401 (type de activeFocusItem)
from PySide6.QtTest import QTest  # noqa: E402

qapp = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
from smoky_ui import capture  # noqa: E402
from test_ergonomie import copie_hors_ligne  # noqa: E402

R = QAccessible.Role
VARS = ("SMOKY_CAMPUS_DIR", "SMOKY_CAMPUS_FILES", "SMOKY_PLANNER_DIR", "SMOKY_SECRET_TOOL", "SMOKY_CAMPUS_NO_SYNC", "SMOKY_CAMPUS_NO_OPEN")


def tous(item):
    for c in item.childItems():
        yield c
        yield from tous(c)


class ListeDesCours(unittest.TestCase):
    def setUp(self):
        QAccessible.setActive(True)
        d = tempfile.mkdtemp()
        self._env = {k: os.environ.get(k) for k in VARS}
        os.environ.update(SMOKY_CAMPUS_DIR=str(copie_hors_ligne(d)), SMOKY_CAMPUS_FILES=d + "/docs",
                          SMOKY_PLANNER_DIR=d + "/pl", SMOKY_SECRET_TOOL="/nonexistent", SMOKY_CAMPUS_NO_SYNC="1",
                          SMOKY_CAMPUS_NO_OPEN="1")
        from smoky_campus import app as A
        self.b = A.Backend()
        self.noms = [c["name"] for c in self.b.courses]
        self.avis = []
        self._ancien = qInstallMessageHandler(
            lambda t, c, m: self.avis.append(m) if t != QtMsgType.QtDebugMsg and "main.qml" in m + str(c.file) else None)
        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(UI / "qml"))
        self.engine.rootContext().setContextProperty("campus", self.b)
        self.engine.rootContext().setContextProperty("logoUrl", "")
        self.engine.load(QUrl.fromLocalFile(str(LIB / "smoky_campus/main.qml")))
        self.w = self.engine.rootObjects()[0]
        self.liste = self.w.findChild(QObject, "listeCours")
        self.w.requestActivate()
        QTest.qWait(80)

    def tearDown(self):
        self.assertEqual(self.avis, [], "avertissements QML")
        qInstallMessageHandler(self._ancien)
        self.w.close()
        self.engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, 52)            # DeferredDelete : la fenêtre part avant « campus »
        for k, v in self._env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def touche(self, *touches):
        for t in touches:
            QTest.keyClick(self.w, t)
        QTest.qWait(15)

    def nom(self):
        it = self.w.activeFocusItem()
        i = QAccessible.queryAccessibleInterface(it) if it is not None else None
        return i.text(QAccessible.Name) if i is not None and i.state().focused else None

    def anneau(self):
        return sum(1 for a in tous(self.w.contentItem()) if a.objectName() == "anneauFocus" and a.isVisible())

    def lignes(self):
        return {i.text(QAccessible.Name): i for i in map(QAccessible.queryAccessibleInterface, tous(self.liste))
                if i is not None and i.role() == R.PageTab}

    def entrer(self, sens=Qt.Key_Tab):
        for _ in range(40):
            self.touche(sens)
            if self.nom() in self.noms:
                return
        self.fail("liste des cours jamais atteinte par Tab")

    def test_fleches_et_ouverture(self):
        self.entrer()
        self.assertEqual((self.nom(), self.anneau()), (self.noms[0], 1))
        self.touche(Qt.Key_Down, Qt.Key_Down)
        self.assertEqual((self.nom(), self.anneau()), (self.noms[2], 1))
        self.assertEqual(self.b.courseName, self.noms[0])      # se déplacer n'ouvre rien
        self.touche(Qt.Key_Return)
        self.assertEqual(self.b.courseName, self.noms[2])
        self.assertEqual((self.nom(), self.anneau()), (self.noms[2], 1))
        self.touche(Qt.Key_End, Qt.Key_Down, Qt.Key_Space)     # au bout : on y reste
        self.assertEqual(self.b.courseName, self.noms[-1])
        self.touche(Qt.Key_Home, Qt.Key_Up)
        self.assertEqual((self.nom(), self.anneau()), (self.noms[0], 1))

    def test_un_seul_arret_et_retour_sur_le_cours_ouvert(self):
        self.entrer()
        self.touche(Qt.Key_Down, Qt.Key_Return, Qt.Key_Down, Qt.Key_Tab)
        self.assertNotIn(self.nom(), self.noms)
        self.assertIsNotNone(self.nom())
        self.b.openCourse(13)
        QTest.qWait(20)
        self.touche(Qt.Key_Backtab)
        self.assertEqual(self.nom(), next(c["name"] for c in self.b.courses if c["id"] == 13))
        self.touche(Qt.Key_Backtab)
        self.assertNotIn(self.nom(), self.noms)

    def test_focus_garde_quand_la_moodle_est_mise_a_jour(self):
        self.entrer()
        self.touche(Qt.Key_Down, Qt.Key_Down)
        voulu, it = self.noms[2], self.w.activeFocusItem()
        self.b.changed.emit()                                  # rien de neuf : la ligne n'est pas refaite
        QTest.qWait(20)
        self.assertEqual(self.w.activeFocusItem(), it)
        self.b.cache.data["courses"].insert(0, {"id": 99, "fullname": "Nouveau cours", "shortname": "NEW"})
        self.b.changed.emit()
        QTest.qWait(20)
        self.assertEqual((self.nom(), self.anneau()), (voulu, 1))
        self.b.cache.data["courses"] = [c for c in self.b.cache.data["courses"] if c["fullname"] != voulu]
        self.b.changed.emit()                                  # cours retiré : le cours ouvert prend le focus
        QTest.qWait(20)
        self.assertEqual((self.nom(), self.anneau()), (self.noms[0], 1))

    def test_souris_et_toucher_sans_anneau(self):
        it = next(x for x in tous(self.liste) if x.property("ouvert") is False)
        nom = QAccessible.queryAccessibleInterface(it).text(QAccessible.Name)
        p = it.mapToScene(it.boundingRect().center()).toPoint()
        QTest.mouseClick(self.w, Qt.LeftButton, Qt.NoModifier, p)
        QTest.qWait(20)
        self.assertEqual((self.b.courseName, self.anneau()), (nom, 0))
        self.b.openCourse(11)
        ecran = QTest.createTouchDevice()
        QTest.touchEvent(self.w, ecran).press(0, p, self.w).commit()
        QTest.qWait(10)
        QTest.touchEvent(self.w, ecran).release(0, p, self.w).commit()
        QTest.qWait(20)
        self.assertEqual((self.b.courseName, self.anneau()), (nom, 0))

    def test_liste_defilee_gardee_a_l_ouverture(self):
        """Ouvrir un cours en bas d'une longue liste ne la ramène plus en haut."""
        self.b.cache.data["courses"] += [{"id": 200 + i, "fullname": f"Cours {i}", "shortname": "C"} for i in range(30)]
        self.b.changed.emit()
        self.liste.setProperty("contentY", 900.0)
        QTest.qWait(20)
        self.b.openCourse(215)
        QTest.qWait(20)
        self.assertEqual(self.liste.property("contentY"), 900.0)
        self.liste.setProperty("contentY", 0.0)
        self.noms.append("Cours 15")
        self.entrer()                                          # Tab : sur le cours ouvert, ramené à l'écran
        self.assertEqual(self.nom(), "Cours 15")
        it = self.w.activeFocusItem()
        self.assertGreaterEqual(self.liste.property("contentY") + self.liste.height(), it.y() + it.height())

    # ---- contenu du cours : « Télécharger » et « → Planner » refont une partie de la liste
    def long_cours(self, n=12):
        self.b.cache.data["contents"][str(self.b._course)] = [
            {"name": f"Semaine {s}", "modules": [{"id": 1000 + s, "name": f"Chapitre {s}", "modname": "resource", "contents": [
                {"type": "file", "filename": f"cours-{s}-{k}.pdf", "filesize": 10, "fileurl": f"https://m.example/{s}/{k}"}
                for k in range(3)]}]} for s in range(n)]
        self.b.changed.emit()
        QTest.qWait(40)

    def puce(self, url):
        return next(x for x in tous(self.w.contentItem()) if x.isVisible() and str(x.property("cle")).endswith(" " + url))

    def telecharger(self, action, fait="Téléchargé"):
        def download(_s, url, dest, *a, **k):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text("x")
            return dest
        self.b.token = "jeton"
        with mock.patch.object(self.b, "_moodle", lambda: SimpleNamespace(gardes=0, download=lambda url, dest, ranger=None: download(None, url, dest))):
            action()
            fin = time.monotonic() + 5
            while fait not in self.b.message and time.monotonic() < fin:
                QTest.qWait(10)
        QTest.qWait(40)

    def test_telecharger_garde_le_focus_et_la_position(self):
        self.long_cours()
        l = self.w.findChild(QObject, "listeContenu")
        l.setProperty("contentY", 700.0)
        QTest.qWait(30)
        url = "https://m.example/3/1"
        self.puce(url).forceActiveFocus(Qt.TabFocusReason)
        QTest.qWait(10)
        y = l.property("contentY")
        self.telecharger(lambda: self.touche(Qt.Key_Space))
        self.assertEqual((self.nom(), self.anneau()), ("Ouvrir : cours-3-1.pdf", 1))
        self.assertEqual(self.w.activeFocusItem(), self.puce(url))
        self.assertEqual(l.property("contentY"), y)

    def test_mettre_a_jour_un_fichier_remplace(self):
        """Le bouton de la nouvelle version n'apparaît que pour le fichier remplacé ; fait, il part et le focus reste sur la même ligne."""
        self.long_cours()
        url = "https://m.example/0/1"
        maj = lambda: [x for x in tous(self.w.contentItem()) if x.isVisible() and " maj " in str(x.property("cle"))]
        self.assertEqual(maj(), [])
        f = next(f for f in self.b._fichiers_du_cours(self.b._course) if f["url"] == url)
        f["dest"].parent.mkdir(parents=True, exist_ok=True)
        f["dest"].write_text("ancien")
        e = self.b.places._d["dossiers"][f["dossier"]][f["id"]]
        e.update(taille=6, modifie=1)
        self.b.changed.emit()
        QTest.qWait(40)
        self.assertEqual([x.property("cle") for x in maj()], ["1000 maj " + url])
        maj()[0].forceActiveFocus(Qt.TabFocusReason)
        self.assertEqual(self.nom(), "Télécharger la nouvelle version : cours-0-1.pdf")
        e.update(taille=10)                                    # noté par ranger(), que le faux téléchargement n'appelle pas
        self.telecharger(lambda: self.touche(Qt.Key_Space), "Mis à jour")
        self.assertEqual(maj(), [])
        self.assertEqual(self.nom(), "Ouvrir : cours-0-1.pdf")

    def test_contenu_change_focus_et_position_rendus(self):
        """La Moodle ajoute un fichier : la liste est vraiment refaite, sans remonter ni lâcher le bouton."""
        self.long_cours()
        l = self.w.findChild(QObject, "listeContenu")
        l.setProperty("contentY", 700.0)
        QTest.qWait(30)
        url = "https://m.example/3/1"
        for raison, anneau in ((Qt.TabFocusReason, 1), (Qt.MouseFocusReason, 0)):
            it = self.puce(url)
            it.forceActiveFocus(raison)
            it.setProperty("focusReason", raison)
            avant = it.mapToScene(it.boundingRect().center()).y()
            self.b.cache.data["contents"][str(self.b._course)][-1]["modules"][0]["name"] += " (revu)"
            self.b.changed.emit()
            QTest.qWait(40)
            self.assertEqual((self.nom(), self.anneau()), ("Télécharger : cours-3-1.pdf", anneau))
            it = self.puce(url)
            self.assertEqual(self.w.activeFocusItem(), it)
            self.assertAlmostEqual(it.mapToScene(it.boundingRect().center()).y(), avant, delta=1)
        self.b.openCourse(12)                                      # autre cours : rien à garder
        self.b.openCourse(11)
        QTest.qWait(40)
        self.assertEqual(l.property("contentY"), 0)

    def test_dans_planner_le_focus_reste_sur_l_echeance(self):
        """« → Planner » se grise une fois l'ajout fait : le focus va au bouton « Ouvrir » du même devoir."""
        it = next(x for x in tous(self.w.contentItem()) if x.isVisible() and x.property("text") == "→ Planner")
        cle = it.property("cle").split(" ")[0]
        it.forceActiveFocus(Qt.TabFocusReason)
        titres = []
        a = next(a for a in self.b.cache.data["assignments"] if cle == f"devoir{a['id']}")
        with mock.patch.object(self.b, "_planner_titles", lambda: titres):
            titres.append(a["name"])
            self.b.changed.emit()
            QTest.qWait(40)
            f = self.w.activeFocusItem()
            self.assertEqual((f.property("cle"), self.nom(), self.anneau()), (cle + " lien", "Ouvrir dans Moodle : " + a["name"], 1))

    def test_roles_et_defauts(self):
        v = QAccessible.queryAccessibleInterface(self.liste)
        self.assertEqual((v.role(), v.text(QAccessible.Name)), (R.PageTabList, "Mes cours"))
        self.entrer()
        self.touche(Qt.Key_Down)
        l = self.lignes()
        self.assertEqual(sorted(l), sorted(self.noms))
        self.assertTrue(all(i.state().focusable for i in l.values()))
        self.assertEqual([n for n, i in l.items() if i.state().selected], [self.noms[0]])      # le cours ouvert
        self.assertEqual(l[self.noms[1]].text(QAccessible.Description), "INFO-POO")
        self.assertEqual(capture.defauts_qml(self.w, io.StringIO()), [])
        if os.environ.get("SMOKY_CAMPUS_CAPTURE_CLAVIER"):
            self.w.grabWindow().save(os.environ["SMOKY_CAMPUS_CAPTURE_CLAVIER"])


if __name__ == "__main__":
    unittest.main()
