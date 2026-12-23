"""SMOKY VISIONNEUSE : présenter sur un écran externe (v1.21). La page seule là-bas ; ici la page en cours, la suivante et
le temps écoulé. Le nombre d'écrans se décide au démarrage de Qt : ces essais tournent dans leur propre processus.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/visionneuse
SMOKY_CAPTURES=<dossier> : y enregistre la vue du PC.
"""
import json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
DEUX = "SMOKY_DEUX_ECRANS"
if DEUX not in os.environ:
    class DeuxEcrans(unittest.TestCase):
        def test_dans_leur_processus(self):
            f = Path(tempfile.mkdtemp(), "ecrans.json")
            ecran = lambda nom, x, l, h, dpr: {"name": nom, "x": x, "y": 0, "width": l, "height": h, "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": dpr}
            f.write_text(json.dumps({"screens": [ecran("eDP-1", 0, 1536, 960, 1), ecran("HDMI-A-1", 1536, 1280, 720, 1)]}))
            env = dict(os.environ, **{DEUX: "1", "QT_QPA_PLATFORM": f"offscreen:configfile={f}"})
            r = subprocess.run([sys.executable, str(ICI.parent / "lancer.py"), "-v", Path(__file__).stem], cwd=ICI, env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr[-6000:])
            self.assertIn("Ran 7 tests", r.stderr)
else:
    from doigts import QTest, app, executer, regler
    from test_presenter import Presenter, elements
    from PySide6.QtCore import QObject, QPoint, Qt
    from PySide6.QtGui import QFont

    class Externe(Presenter):
        def projection(self):
            return next((f for f in app.topLevelWindows() if f.objectName() == "projection" and f.isVisible()), None)

        def cases(self):
            """Celles de la fenêtre projetée."""
            p = self.projection()
            return [i for i in elements(p.contentItem()) if i.objectName().startswith("case")] if p else []

        def element(self, nom):
            return next((i for i in elements(self.w.contentItem()) if i.objectName() == nom and i.isVisible()), None)

        def ecrans(self, js):
            """Comme si Qt annonçait cette liste d'écrans."""
            executer(self.w, f"o.ecrans = {js}"); QTest.qWait(60)

        def debrancher(self):
            self.ecrans("Array.from(Qt.application.screens).filter(e => e.name === 'eDP-1')")

        def rebrancher(self):
            self.ecrans("Qt.application.screens")

        def test_la_page_la_bas_le_reste_ici(self):
            self.presenter()
            p = self.projection()
            self.assertEqual((p.screen().name(), p.visibility()), ("HDMI-A-1", p.Visibility.FullScreen))
            self.assertEqual((self.w.screen().name(), self.w.visibility()), ("eDP-1", self.w.Visibility.FullScreen))
            self.assertEqual({i.objectName() for i in elements(p.contentItem())} & {"suivante", "ecoule"}, set())
            self.demandes.clear()
            for page in range(1, 6):
                self.touche(Qt.Key_PageDown)
                self.assertEqual(self.affichee(), [page])
                s = self.element("suivante").property("source").toString()
                self.assertIn(f"image://pdf/{page + 1}/", s)
                self.assertIn(s, [c.property("source").toString() for c in self.cases()] + [s] * (page + 1 not in self.pretes()))
                self.attendre(lambda: self.pretes() == [page - 1, page, page + 1])
            self.assertEqual(self.demandes, list(range(2, 7)), "une page dessinée une fois par fenêtre")
            self.assertTrue(self.ecran_eveille.actif)

        def test_telecommande_quand_la_fenetre_projetee_a_la_main(self):
            self.presenter()
            p = self.projection(); p.requestActivate(); self.assertTrue(QTest.qWaitForWindowActive(p))
            for t in (Qt.Key_PageDown, Qt.Key_Right, Qt.Key_B):
                QTest.keyClick(p, t)
            self.assertEqual((self.page, self.noir, self.affichee()), (2, True, []))
            self.assertIn("Écran noir", self.element("etatProjection").property("text"))
            QTest.keyClick(p, Qt.Key_Escape); QTest.qWait(60)
            self.assertIsNone(self.projection()); self.assertFalse(self.w.property("presentation"))

        def test_boutons_du_pc_et_balayage(self):
            self.presenter()
            self.toucher_bouton("›"); self.assertEqual(self.page, 1)
            self.glisser(700, 400, 300, 410); self.assertEqual(self.page, 2)
            self.toucher_bouton("Écran noir"); self.assertTrue(self.noir)
            self.toucher_bouton("Terminer"); QTest.qWait(60)
            self.assertIsNone(self.projection()); self.assertFalse(self.ecran_eveille.actif)
            self.assertNotEqual(self.w.visibility(), self.w.Visibility.FullScreen)
            self.assertEqual(self.w.findChild(QObject, "pagesPdf").property("current"), 3)

        def test_cable_qui_bouge(self):
            self.presenter(); self.touche(Qt.Key_PageDown, Qt.Key_PageDown)
            self.debrancher()
            self.assertIsNone(self.projection())
            self.assertIn("débranché", self.element("etatProjection").property("text"))
            self.touche(Qt.Key_PageDown); self.assertEqual(self.page, 3)
            self.rebrancher()
            self.attendre(lambda: self.projection() and self.affichee() == [3])
            self.assertIsNone(self.element("etatProjection"))
            self.debrancher(); self.touche(Qt.Key_Escape); QTest.qWait(40)
            self.assertFalse(self.w.property("presentation"))
            self.assertIsNotNone(self.bouton("Présenter")); self.assertIsNone(self.bouton("Présenter ici"))

        def test_presenter_ici_et_copie_d_ecran(self):
            self.presenter(); self.touche(Qt.Key_Escape)
            self.assertIsNotNone(self.bouton("Présenter sur l'écran externe"))
            self.toucher_bouton("Présenter ici"); QTest.qWait(60)
            self.assertTrue(self.w.property("presentation")); self.assertIsNone(self.projection()); self.assertIsNone(self.element("vuePresentateur"))
            self.touche(Qt.Key_Escape)
            for liste in ("[{name: 'eDP-1', virtualX: 0, virtualY: 0}, {name: 'HDMI-A-1', virtualX: 0, virtualY: 0}]",      # copie
                          "[{name: 'HDMI-A-1', virtualX: 0, virtualY: 0}]", "[]"):                                            # PC éteint
                self.ecrans(liste); self.assertIsNone(self.w.property("ecranExterne")); self.assertIsNotNone(self.bouton("Présenter"))

        def test_fermer_la_fenetre_projetee_ou_l_appli(self):
            self.presenter(); self.projection().close(); QTest.qWait(60)
            self.assertFalse(self.w.property("presentation")); self.assertTrue(self.w.isVisible())
            self.touche(Qt.Key_F5); self.assertIsNotNone(self.projection())
            executer(self.w, "o.close()"); QTest.qWait(60)
            self.assertIsNone(self.projection()); self.assertFalse(self.ecran_eveille.actif)

        def test_vue_du_pc_sans_defaut_et_un_reveil_par_minute(self):
            from smoky_ui.capture import defauts_qml
            avant = app.font(); self.addCleanup(lambda: app.setFont(avant))
            for police in ("Inter", "Nunito"):
                app.setFont(QFont(police, 10))
                self.presenter(); self.touche(Qt.Key_PageDown)
                self.w.showNormal()
                for taille in ((1536, 960), (960, 1536), (768, 960)):
                    self.w.resize(*taille); QTest.qWait(120)
                    self.assertEqual(defauts_qml(self.w), [], (police, taille))
                    if os.environ.get("SMOKY_CAPTURES"):
                        QTest.qWait(300); self.w.grabWindow().save(f"{os.environ['SMOKY_CAPTURES']}/pc-{police}-{taille[0]}.png")
                self.assertEqual(self.element("ecoule").property("value"), "0 min")
                self.attendre(lambda: {m.split(":")[-1] for m in self.en_marche()} == {"minute"}, 6000, f"{self.en_marche()}")
                pc = self.element("vuePresentateur")
                minute = next(o for o in pc.children() if o.objectName() == "minute")
                self.assertTrue(0 < minute.property("interval") <= 60050)
                regler(pc, "debut", (time.time() - 65 * 60) * 1000); regler(minute, "interval", 20)
                self.attendre(lambda: self.element("ecoule").property("value") == "1 h 05")
                self.assertGreater(minute.property("interval"), 20)    # de nouveau à la minute suivante
                self.touche(Qt.Key_Home); executer(self.w, "o.close()")              # rouvert à la page 1


if __name__ == "__main__":
    unittest.main()
