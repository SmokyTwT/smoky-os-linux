"""SMOKY VISIONNEUSE : gestes sur la vraie fenêtre (un et deux doigts simulés par QTest), clavier et rotation.

Audit du 22 déc. 2026, avant correction : le pincement agrandissait depuis le coin (le point pris entre les doigts
partait de 28 % de la largeur), un double toucher faisait clignoter la barre, « → » dans une image agrandie changeait
de photo, « + », « - » et « 0 » ne faisaient rien, Espace sur « Pivoter » passait à la photo suivante, un toucher sur
le fond de la barre la masquait, et un balayage qui tombait sur un PDF était une impasse (ni flèches ni boutons).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/visionneuse
"""
import hashlib, unittest
from doigts import Fenetre, QTest, app, visio  # noqa: E402
from PySide6.QtCore import QObject, QPoint, Qt


class Pincement(Fenetre):
    def test_le_point_pris_reste_entre_les_doigts(self):
        self.ouvrir()
        # le geste est reconnu après quelques pixels : la référence est prise là, puis l'image ne glisse plus
        suivi = []
        self.pincer(900, 420, 70, 260, dx=80, suivi=lambda x, y: self.zoom > 1.5 and suivi.append(self.sous(x, y)))
        self.assertGreater(self.zoom, 2.5)
        self.assertGreater(len(suivi), 4)
        for p in suivi:
            self.assertMemePoint(suivi[0], p)
        self.assertEqual(self.v.name, "a.jpg")

    def test_bornes_et_retour_a_l_image_entiere(self):
        self.ouvrir()
        self.pincer(768, 480, 20, 460); self.pincer(768, 480, 20, 460)
        self.assertEqual(self.zoom, 8)
        for _ in range(3):
            self.pincer(768, 480, 460, 30)
        self.assertEqual(self.zoom, 1)
        self.assertEqual((self.vue.property("contentX"), self.vue.property("contentY")), (0, 0))

    def test_second_doigt_pose_pendant_un_balayage(self):
        """Un doigt a déjà glissé de 150 px quand le second se pose : c'est un pincement, pas un changement de photo."""
        self.ouvrir()
        self.poser(800, 500)
        for i in range(1, 11):
            self.bouger(800 - 15 * i, 500)
        self._ev().move(1, QPoint(650, 500), self.w).press(2, QPoint(760, 500), self.w).commit(False); QTest.qWait(12)
        for i in range(1, 16):
            self._ev().move(1, QPoint(650 - 8 * i, 500), self.w).move(2, QPoint(760 + 8 * i, 500), self.w).commit(False); QTest.qWait(0)
            QTest.qWait(8)
        self._ev().release(1, QPoint(530, 500), self.w).release(2, QPoint(880, 500), self.w).commit(False); QTest.qWait(200)
        self.assertEqual(self.v.name, "a.jpg")
        self.assertGreater(self.zoom, 1.5)
        self.assertEqual(self.vue.property("glisse"), 0)

    def test_pincer_apres_avoir_deplace_l_image_agrandie(self):
        self.ouvrir()
        self.pincer(768, 480, 60, 180)
        avant = self.zoom
        self.poser(800, 500)
        for i in range(1, 7):
            self.bouger(800 - 10 * i, 500)
        self._ev().move(1, QPoint(740, 500), self.w).press(2, QPoint(860, 500), self.w).commit(False); QTest.qWait(12)
        for i in range(1, 16):
            self._ev().move(1, QPoint(740 - 5 * i, 500), self.w).move(2, QPoint(860 + 5 * i, 500), self.w).commit(False); QTest.qWait(0)
            QTest.qWait(8)
        self._ev().release(1, QPoint(665, 500), self.w).release(2, QPoint(935, 500), self.w).commit(False); QTest.qWait(0)
        self.assertGreater(self.zoom, avant * 1.3)


class UnDoigt(Fenetre):
    def test_double_toucher_agrandit_sous_le_doigt_puis_ajuste(self):
        self.ouvrir()
        barre = self.barre
        avant = self.sous(900, 400)
        etats = []
        self.w.chromeChanged.connect(lambda: etats.append(self.barre))
        self.toucher(900, 400); self.toucher(900, 400)
        self.attendre(lambda: abs(self.zoom - 2.5) < 1e-6)
        self.assertMemePoint(avant, self.sous(900, 400))
        QTest.qWait(app.styleHints().mouseDoubleClickInterval() + 60)
        self.assertEqual((self.barre, etats), (barre, []), "la barre a clignoté pendant le double toucher")
        self.toucher(900, 400); self.toucher(900, 400)
        self.attendre(lambda: self.zoom == 1)

    def test_un_toucher_masque_puis_montre_la_barre(self):
        self.ouvrir()
        self.toucher_simple(); self.assertFalse(self.barre)
        self.toucher_simple(); self.assertTrue(self.barre)

    def test_toucher_le_fond_de_la_barre_ne_la_masque_pas(self):
        self.ouvrir()
        self.toucher_simple(700, 30)
        self.assertTrue(self.barre)

    def test_balayage_image_entiere(self):
        self.ouvrir()
        self.poser(900, 500)
        for i in range(1, 7):
            self.bouger(900 - 20 * i, 500)
        self.assertLess(self.vue.property("glisse"), -60)                 # la photo suit le doigt
        self.lever(780, 500)
        self.assertEqual(self.v.name, "b.jpg")
        self.assertEqual(self.vue.property("glisse"), 0)
        self.glisser(600, 500, 800, 500); self.assertEqual(self.v.name, "a.jpg")

    def test_balayage_trop_court_revient(self):
        self.ouvrir()
        self.glisser(900, 500, 850, 500, pause=120)
        self.attendre(lambda: self.vue.property("glisse") == 0)
        self.assertEqual(self.v.name, "a.jpg")

    def test_image_agrandie_se_deplace_et_ne_change_pas(self):
        self.ouvrir()
        self.pincer(768, 480, 60, 240)
        x, y = self.vue.property("contentX"), self.vue.property("contentY")
        self.glisser(900, 500, 700, 450, pause=120)                       # doigt arrêté avant d'être levé : pas d'élan
        dx, dy = self.vue.property("contentX") - x, self.vue.property("contentY") - y
        self.assertAlmostEqual(dx, 200, delta=20); self.assertAlmostEqual(dy, 50, delta=10)
        QTest.qWait(80)
        self.assertEqual(self.vue.property("contentX") - x, dx)
        self.assertEqual(self.v.name, "a.jpg")

    def test_elan_puis_repos_dans_les_bords(self):
        self.ouvrir()
        self.pincer(768, 480, 40, 300)
        self.glisser(900, 500, 700, 500, pas=8)
        a_la_levee = self.vue.property("contentX")
        self.attendre(lambda: not self.en_marche() or self.en_marche() == ["QQmlTimer:"], 3000)
        self.assertGreater(self.vue.property("contentX"), a_la_levee + 10)
        for _ in range(6):                                                # jusqu'au bord et au-delà
            self.glisser(1300, 500, 200, 500, pas=6)
        QTest.qWait(700)
        self.assertAlmostEqual(self.vue.property("contentX"), self.vue.property("contentWidth") - self.w.width(), delta=1)
        self.assertEqual(self.v.name, "a.jpg")

    def test_tablette_pivotee_image_agrandie_sans_vide(self):
        self.ouvrir()
        self.pincer(768, 480, 60, 240)
        self.glisser(1300, 700, 200, 300, pause=120)
        self.w.resize(960, 1536); QTest.qWait(80)
        for pos, contenu, vue in (("contentX", "contentWidth", 960), ("contentY", "contentHeight", 1536)):
            self.assertGreaterEqual(self.vue.property(pos), 0)
            self.assertLessEqual(self.vue.property(pos), self.vue.property(contenu) - vue + 1)


class Clavier(Fenetre):
    def touche(self, *touches):
        for t in touches:
            QTest.keyClick(self.w, t); QTest.qWait(10)

    def test_zoom_ajuste_et_fleches(self):
        self.ouvrir()
        self.touche(Qt.Key_Right); self.assertEqual(self.v.name, "b.jpg")
        self.touche(Qt.Key_Left); self.assertEqual(self.v.name, "a.jpg")
        self.touche("+"); self.assertAlmostEqual(self.zoom, 1.4)
        self.touche("+", "+"); QTest.keyClick(self.w, Qt.Key_Plus, Qt.KeypadModifier)
        x = self.vue.property("contentX"); y = self.vue.property("contentY")
        self.touche(Qt.Key_Right); self.assertGreater(self.vue.property("contentX"), x)
        self.touche(Qt.Key_Down); self.assertGreater(self.vue.property("contentY"), y)
        self.assertEqual(self.v.name, "a.jpg", "une flèche change de photo alors que l'image est agrandie")
        z = self.zoom
        self.touche("-"); self.assertAlmostEqual(self.zoom, z / 1.4)
        self.touche("0"); self.attendre(lambda: self.zoom == 1)
        self.touche("+", Qt.Key_PageDown); self.assertEqual((self.v.name, self.zoom), ("b.jpg", 1))

    def test_f11_puis_echap(self):
        self.ouvrir()
        self.touche(Qt.Key_F11); self.assertEqual(self.w.visibility(), self.w.Visibility.FullScreen)
        self.touche(Qt.Key_Escape); self.assertNotEqual(self.w.visibility(), self.w.Visibility.FullScreen)
        self.assertTrue(self.w.isVisible())
        self.w.showMaximized(); self.touche(Qt.Key_F11, Qt.Key_F11)
        self.assertEqual(self.w.visibility(), self.w.Visibility.Maximized)          # telle qu'elle était

    def test_tab_ramene_la_barre_et_espace_active_le_bouton(self):
        self.ouvrir()
        self.toucher_simple(); self.assertFalse(self.barre)
        self.touche(Qt.Key_Tab)
        self.assertTrue(self.barre, "le focus est sur un bouton hors de l'écran")
        for _ in range(8):
            if self.w.activeFocusItem().property("text") == "Pivoter":
                break
            self.touche(Qt.Key_Tab)
        self.touche(Qt.Key_Space)
        self.assertEqual((self.v.name, self.v.rotation), ("a.jpg", 90))
        for _ in range(8):
            if self.w.activeFocusItem().property("text") == "Corbeille":
                break
            self.touche(Qt.Key_Tab)
        self.touche(Qt.Key_Space); corbeille = self.w.activeFocusItem()
        self.assertTrue(corbeille.property("armed"))
        self.touche(Qt.Key_Escape)                                        # Échap désarme, sans fermer l'appli
        self.assertFalse(corbeille.property("armed")); self.assertTrue(self.w.isVisible())
        self.assertTrue((self.d / "a.jpg").exists())

    def test_pdf_ni_impasse_ni_muet(self):
        self.ouvrir("c.pdf")
        pages = next(o for o in self.w.findChildren(QObject) if o.inherits("QQuickListView"))
        y = pages.property("contentY")
        self.touche(Qt.Key_Down); self.assertAlmostEqual(pages.property("contentY"), y + 80, delta=1)
        self.touche(Qt.Key_PageDown); self.assertGreater(pages.property("contentY"), y + 600)
        self.touche(Qt.Key_Home); self.assertLessEqual(pages.property("contentY"), y)
        self.touche(Qt.Key_Right); self.assertEqual(self.v.name, "d.jpg")
        self.touche(Qt.Key_Left); self.assertEqual(self.v.name, "c.pdf")
        self.toucher_bouton("‹"); self.assertEqual(self.v.name, "b.jpg")


class Rotation(Fenetre):
    def test_affichage_seulement_retenu_par_photo(self):
        self.ouvrir()
        empreinte = lambda: {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)  # noqa: E731
                             for p in self.d.iterdir()}
        avant = empreinte()
        self.toucher_bouton("Pivoter")
        self.attendre(lambda: self.photo.rotation() == 90)
        r = self.photo.mapRectToScene(self.photo.boundingRect())
        self.assertGreater(r.height(), r.width())                         # paysage affiché en portrait…
        self.assertLessEqual(r.height(), self.w.height() + 1)             # … et entièrement visible
        QTest.keyClick(self.w, "r"); self.assertEqual(self.v.rotation, 180)
        QTest.keyClick(self.w, Qt.Key_R, Qt.ShiftModifier); self.assertEqual(self.v.rotation, 90)
        QTest.keyClick(self.w, Qt.Key_Right)
        self.assertEqual((self.v.rotation, self.photo.rotation()), (0, 0), "la photo suivante arrive en tournant")
        QTest.keyClick(self.w, Qt.Key_Left)
        self.assertEqual((self.v.rotation, self.photo.rotation()), (90, 90))
        self.assertEqual(empreinte(), avant, "un fichier a été touché")

    def test_pincer_une_photo_pivotee(self):
        self.ouvrir()
        self.v.rotate(); QTest.qWait(300)
        suivi = []
        self.pincer(800, 420, 70, 260, suivi=lambda x, y: self.zoom > 2.2 and suivi.append(self.sous(x, y)))
        self.assertGreater(len(suivi), 3)
        for p in suivi:
            self.assertMemePoint(suivi[0], p)


class Voisines(Fenetre):
    def test_fichier_supprime_entre_temps(self):
        self.ouvrir()
        (self.d / "b.jpg").unlink()
        self.v.next()
        self.assertEqual(self.v.name, "c.pdf")
        for n in ("a.jpg", "d.jpg"):
            (self.d / n).unlink()
        self.v.next()
        self.assertEqual(self.v.name, "c.pdf")
        self.assertEqual(visio.Viewer(str(self.d / "c.pdf")).photoCount, 0)


if __name__ == "__main__":
    unittest.main()
