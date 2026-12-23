"""SMOKY VISIONNEUSE : présenter un PDF (v1.21). Écran gardé éveillé en plein écran, une page entière à la fois,
télécommande, balayage, page suivante prête d'avance, trois images au plus.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/visionneuse
L'écran externe est dans test_ecran_externe.py (deux écrans, donc un autre processus).
"""
import time, unittest
from doigts import Fenetre, QTest, app, executer, regler, visio  # noqa: E402
from test_pdf import cours
from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QFont


def elements(racine):
    """Tous les éléments visuels : findChildren ne voit pas ce qu'un Loader ou un Repeater a créé."""
    for i in racine.childItems():
        yield i; yield from elements(i)


class Presenter(Fenetre):
    PHOTOS = {"a.jpg": (400, 300)}

    def presenter(self, n=8, touche=Qt.Key_F5):
        cours(self.d / "cours.pdf", n)
        self.ouvrir("cours.pdf")
        self.demandes = []
        vrai = self.v.pdf.render
        self.v.pdf.render = lambda p, l, z=None: (self.demandes.append(p), vrai(p, l, z))[1]
        self.touche(touche)
        self.assertTrue(self.w.property("presentation"))
        self.attendre(lambda: self.pretes() == [0, 1])

    def touche(self, *touches):
        for t in touches:
            QTest.keyClick(self.w, t)
        QTest.qWait(10)

    page = property(lambda s: s.w.property("pagePresentee"))
    noir = property(lambda s: s.w.property("ecranNoir"))

    def cases(self):
        return [i for i in elements(self.w.contentItem()) if i.objectName().startswith("case")]

    def en_marche(self):
        """Sans oubliTimer : un seul coup, une heure après la dernière page tournée."""
        return [m for m in super().en_marche() if "oubliTimer" not in m] + [
            o.objectName() or "minuteur" for i in elements(self.w.contentItem()) for o in i.children()
            if o.inherits("QQmlTimer") and o.property("running") and o.objectName() != "oubliTimer"]

    def bouton(self, texte):
        """Le dernier trouvé : la présentation est devant la barre, qui a aussi un « › »."""
        return next((i for i in reversed(list(elements(self.w.contentItem()))) if i.property("pressed") is not None
                     and i.isVisible() and i.property("text") == texte), None)

    def pretes(self):
        return sorted(c.property("rang") for c in self.cases() if c.property("paintedWidth") > 0 and c.property("progress") == 1)

    def affichee(self):
        """Pages réellement à l'écran : une seule, ou aucune."""
        return [c.property("rang") for c in self.cases() if c.isVisible() and c.property("paintedWidth") > 0]


class Eveil(Presenter):
    def test_pdf_en_plein_ecran(self):
        self.ouvrir("c.pdf")
        self.assertFalse(self.ecran_eveille.actif)
        self.touche(Qt.Key_F11)
        self.assertEqual((self.ecran_eveille.actif, self.ecran_eveille.raison), (True, "PDF en plein écran"))
        self.touche(Qt.Key_Escape); self.assertFalse(self.ecran_eveille.actif)
        self.touche(Qt.Key_F11); self.assertTrue(self.ecran_eveille.actif)
        self.v.load(str(self.d / "a.jpg")); self.assertFalse(self.ecran_eveille.actif)      # une photo seule : comme avant
        self.v.load(str(self.d / "c.pdf")); self.assertTrue(self.ecran_eveille.actif)
        regler(self.w, "enArrierePlan", True); self.assertFalse(self.ecran_eveille.actif)     # autre fenêtre, verrouillage
        regler(self.w, "enArrierePlan", False); self.assertTrue(self.ecran_eveille.actif)
        executer(self.w, "o.close()"); app.processEvents(); self.assertFalse(self.ecran_eveille.actif)

    def test_tablette_oubliee(self):
        self.ouvrir("c.pdf")
        t = self.w.findChild(QObject, "oubliTimer")
        self.assertEqual((t.property("interval"), t.property("running")), (3600000, False))
        self.touche(Qt.Key_F11); self.assertTrue(t.property("running"))
        regler(t, "interval", 50); self.attendre(lambda: not self.ecran_eveille.actif)
        regler(t, "interval", 3600000)
        regler(self.w.findChild(QObject, "positionTimer"), "interval", 20)
        self.touche(Qt.Key_PageDown); self.attendre(lambda: self.ecran_eveille.actif)          # on relit : de nouveau gardé

    def test_presentation_jamais_oubliee(self):
        self.presenter()
        self.assertTrue(self.ecran_eveille.actif)
        regler(self.w, "enArrierePlan", True); regler(self.w, "oublie", True)
        self.assertTrue(self.ecran_eveille.actif)
        self.touche(Qt.Key_Escape); regler(self.w, "enArrierePlan", False)
        self.assertFalse(self.ecran_eveille.actif)


class Pages(Presenter):
    def test_telecommande_et_clavier(self):
        self.presenter()
        for touche, page in ((Qt.Key_PageDown, 1), (Qt.Key_Right, 2), (Qt.Key_Space, 3), (Qt.Key_Down, 4), (Qt.Key_PageUp, 3),
                             (Qt.Key_Left, 2), (Qt.Key_Up, 1), (Qt.Key_Backspace, 0), (Qt.Key_Left, 0), (Qt.Key_End, 7),
                             (Qt.Key_PageDown, 7), (Qt.Key_Home, 0)):
            self.touche(touche); self.assertEqual(self.page, page, touche)
        self.assertEqual(self.v.name, "cours.pdf")
        for touche in (Qt.Key_B, Qt.Key_Period, Qt.Key_Colon):
            self.touche(touche); self.assertEqual((self.noir, self.affichee()), (True, []))
            self.touche(touche); self.assertFalse(self.noir)
        self.touche(Qt.Key_B, Qt.Key_PageDown); self.assertEqual((self.noir, self.page), (False, 1))
        self.touche(Qt.Key_F5); self.assertFalse(self.w.property("presentation"))
        self.assertTrue(self.w.isVisible())

    def test_page_entiere_et_seule(self):
        self.presenter()
        for _ in range(5):                                        # la 4e est en paysage
            c = next(c for c in self.cases() if c.isVisible())
            l, h = c.property("paintedWidth"), c.property("paintedHeight")
            self.assertLessEqual(l, self.w.width() + .5); self.assertLessEqual(h, self.w.height() + .5)
            self.assertTrue(abs(l - self.w.width()) < 2 or abs(h - self.w.height()) < 2, (l, h))
            self.touche(Qt.Key_PageDown)
            self.attendre(lambda: self.affichee() == [self.page])

    def test_suivante_deja_prete_et_jamais_plus_de_trois_images(self):
        self.presenter(); self.demandes.clear()                   # au départ, la fenêtre s'agrandit : redessinées
        for p in range(1, 7):
            self.touche(Qt.Key_PageDown)
            self.assertEqual(self.affichee(), [p])                # tout de suite, sans attendre
            self.attendre(lambda: self.pretes() == [p - 1, p, p + 1])
        self.assertEqual(self.demandes, list(range(2, 8)), "une page dessinée deux fois")
        self.assertEqual([c.property("source").toString() for c in self.cases()].count(""), 0)
        images = [i for i in elements(self.w.contentItem()) if i.inherits("QQuickImage") and i.property("progress") == 1
                  and "image://pdf" in i.property("source").toString()]
        self.assertEqual(len(images), 3)                          # celles de la liste défilante sont rendues

    def test_pages_lentes_jamais_une_autre_a_la_place(self):
        self.presenter()
        rapide = self.v.pdf.render
        self.v.pdf.render = lambda *k: (time.sleep(.08), rapide(*k))[1]
        self.touche(*[Qt.Key_PageDown] * 5)
        fin, vues = time.monotonic() + 1.5, []
        while time.monotonic() < fin:
            vues += [p for p in self.affichee() if p not in vues[-1:]]
            QTest.qWait(5)
        self.assertEqual(vues, sorted(vues))                      # une ancienne en attendant, jamais la 6
        self.assertEqual((self.affichee(), self.pretes()), ([5], [4, 5, 6]))

    def test_doigt(self):
        self.presenter()
        x, y = self.w.width() / 2, self.w.height() / 2
        self.glisser(x + 200, y, x - 200, y + 20); self.assertEqual(self.page, 1)
        self.glisser(x - 200, y, x + 200, y); self.assertEqual(self.page, 0)
        self.glisser(x, y - 100, x + 30, y + 150); self.assertEqual(self.page, 0)          # vertical : rien
        self.assertIsNone(self.bouton("Terminer"))
        self.toucher(x, y); self.attendre(lambda: self.bouton("Terminer"))
        self.toucher_bouton("›"); self.assertEqual(self.page, 1)
        self.toucher_bouton("Écran noir"); self.assertTrue(self.noir)
        self.assertIsNone(self.bouton("Terminer"))
        self.toucher(x, y); self.assertFalse(self.noir)
        self.toucher(x, y); self.toucher_bouton("Terminer"); QTest.qWait(30)
        self.assertFalse(self.w.property("presentation"))

    def test_commandes_sans_defaut_puis_effacees(self):
        from smoky_ui.capture import defauts_qml
        avant = app.font(); self.addCleanup(lambda: app.setFont(avant))
        for police in ("Inter", "Nunito"):
            app.setFont(QFont(police, 10))
            self.presenter()
            self.toucher(self.w.width() / 2, 200)
            for taille in ((560, 900), (1536, 960)):
                self.w.resize(*taille); QTest.qWait(40)
                self.assertIsNotNone(self.bouton("Terminer"))
                self.assertEqual(defauts_qml(self.w), [])
            self.attendre(lambda: self.bouton("Terminer") is None)
            self.attendre(lambda: self.en_marche() == [], 6000, f"en marche au repos : {self.en_marche()}")
            executer(self.w, "o.close()")

    def test_retour_a_la_page_presentee(self):
        self.presenter()
        self.touche(*[Qt.Key_PageDown] * 4); self.touche(Qt.Key_Escape); QTest.qWait(80)
        self.assertNotEqual(self.w.visibility(), self.w.Visibility.FullScreen)
        self.assertEqual(self.w.findChild(QObject, "pagesPdf").property("current"), 5)
        self.touche(Qt.Key_F5, Qt.Key_PageDown); self.assertEqual(self.page, 5)              # repart d'ici
        executer(self.w, "o.close()"); QTest.qWait(20)
        self.assertEqual(visio.Viewer(str(self.d / "cours.pdf")).positionPdf()[0], 5)        # fermée en présentant : retenu

    def test_un_seul_ecran_rien_de_plus(self):
        self.presenter(); self.touche(Qt.Key_Escape)
        self.assertIsNotNone(self.bouton("Présenter")); self.assertIsNone(self.bouton("Présenter ici"))
        self.assertIsNone(self.w.property("ecranExterne"))
        self.v.load(str(self.d / "a.jpg")); self.assertIsNone(self.bouton("Présenter"))


if __name__ == "__main__":
    unittest.main()
