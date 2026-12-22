"""SMOKY VISIONNEUSE : diaporama. Pause au toucher, écran gardé éveillé seulement pendant la lecture, rien qui tourne
en pause ni après, aucun défaut d'ergonomie en pause (la barre porte alors deux boutons de plus).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/visionneuse
"""
import shutil, subprocess, sys, unittest
from doigts import LIB, Fenetre, QTest, app
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont


class Diaporama(Fenetre):
    def lancer(self, duree=250, **k):
        self.ouvrir(**k)
        self.w.setProperty("dureePhoto", duree)
        self.toucher_bouton("Diaporama")
        self.assertEqual(self.etat, "lecture")

    etat = property(lambda s: s.w.property("diaporama"))

    def test_un_tour_complet_sans_pdf_ni_image_abimee_puis_tout_s_arrete(self):
        (self.d / "bb-abimee.jpg").write_bytes(b"\xff\xd8\xff\xe0 pas une photo")
        vues = []
        self.lancer()
        self.v.changed.connect(lambda: vues.append(self.v.name))
        self.assertTrue(self.ecran_eveille.actif)
        self.assertEqual((self.w.visibility(), self.barre), (self.w.Visibility.FullScreen, False))
        self.attendre(lambda: self.etat == "")
        self.assertEqual(vues, ["b.jpg", "d.jpg", "a.jpg"][:len(vues)])
        self.assertGreaterEqual(len(vues), 2)
        self.assertFalse(self.ecran_eveille.actif, "écran gardé éveillé après la fin")
        self.assertNotEqual(self.w.visibility(), self.w.Visibility.FullScreen)
        self.assertTrue(self.barre)
        self.assertEqual(self.v.message, "Diaporama terminé")
        nom = self.v.name
        QTest.qWait(600); self.assertEqual(self.v.name, nom)

    def test_pause_au_toucher_puis_reprise(self):
        self.lancer(400)
        self.poser(768, 600)
        self.assertEqual(self.etat, "pause")                              # dès que le doigt se pose
        self.assertFalse(self.ecran_eveille.actif)
        self.lever(768, 600)
        nom = self.v.name
        QTest.qWait(900)
        self.assertEqual((self.v.name, self.etat, self.barre), (nom, "pause", True))
        self.toucher_simple()
        self.assertEqual((self.etat, self.barre), ("lecture", False))
        self.assertTrue(self.ecran_eveille.actif)
        self.toucher_simple(); self.toucher_bouton("Reprendre"); self.assertEqual(self.etat, "lecture")
        self.toucher_simple(); self.toucher_bouton("Arrêter")
        self.assertEqual(self.etat, ""); self.assertFalse(self.ecran_eveille.actif)

    def test_au_repos_plus_rien_ne_tourne(self):
        self.lancer(400)
        self.toucher_simple()
        self.attendre(lambda: self.en_marche() == [], 6000, f"en marche en pause : {self.en_marche()}")
        QTest.keyClick(self.w, Qt.Key_Escape)
        self.attendre(lambda: self.en_marche() == [], 6000, f"en marche à l'arrêt : {self.en_marche()}")

    def test_pincer_met_en_pause(self):
        self.lancer(3000)
        QTest.qWait(50); x, y = self.w.width() / 2, self.w.height() / 2     # plein écran : sa taille dépend de l'écran
        self.pincer(x, y, 60, 200)
        self.assertEqual(self.etat, "pause"); self.assertGreater(self.zoom, 1.5)
        self.assertFalse(self.ecran_eveille.actif)
        QTest.keyClick(self.w, Qt.Key_Space)                              # reprise : image entière de nouveau
        self.assertEqual((self.etat, self.zoom), ("lecture", 1))

    def test_clavier(self):
        self.ouvrir()
        for touche, etat in ((Qt.Key_F5, "lecture"), (Qt.Key_Space, "pause"), (Qt.Key_Space, "lecture"),
                             (Qt.Key_Escape, "")):
            QTest.keyClick(self.w, touche)
            self.assertEqual((self.etat, self.ecran_eveille.actif), (etat, etat == "lecture"))
        self.assertTrue(self.w.isVisible())                               # Échap arrête, sans fermer l'appli

    def test_ecran_rendu_si_on_quitte_passe_au_pdf_ou_change_de_fenetre(self):
        self.lancer(5000)
        self.v.load(str(self.d / "c.pdf"))
        self.assertEqual((self.etat, self.ecran_eveille.actif), ("", False))
        self.v.load(str(self.d / "a.jpg"))
        QTest.keyClick(self.w, Qt.Key_F5); self.assertTrue(self.ecran_eveille.actif)
        self.w.setProperty("enArrierePlan", True)                         # autre fenêtre ou écran verrouillé
        self.attendre(lambda: self.etat == "pause", 2500); self.assertFalse(self.ecran_eveille.actif)
        self.w.setProperty("enArrierePlan", False)
        QTest.keyClick(self.w, Qt.Key_Space); self.assertTrue(self.ecran_eveille.actif)
        self.w.close(); app.processEvents()
        self.assertFalse(self.ecran_eveille.actif)

    def test_une_seule_photo_pas_de_diaporama(self):
        for n in ("b.jpg", "d.jpg"):
            (self.d / n).unlink()
        self.ouvrir()
        self.assertIsNone(self.bouton("Diaporama"))
        QTest.keyClick(self.w, Qt.Key_F5); self.assertEqual(self.etat, "")

    def test_en_pause_sans_defaut_a_toutes_les_largeurs(self):
        from smoky_ui.capture import defauts_qml
        avant = app.font()
        self.addCleanup(lambda: app.setFont(avant))
        for police in ("Inter", "Nunito"):
            app.setFont(QFont(police, 10))
            for taille in ((560, 900), (768, 960), (960, 1536), (1536, 960)):
                with self.subTest(police=police, taille=taille):
                    self.ouvrir(taille=taille)
                    self.w.setProperty("diaporama", "pause"); QTest.qWait(60)
                    self.assertIsNotNone(self.bouton("Arrêter"))
                    self.assertEqual(defauts_qml(self.w), [])


SERVICE = """
import sys; sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QTimer, Slot
from PySide6.QtDBus import QDBusConnection
app = QCoreApplication([])
class Verrou(QObject):
    recus = []
    @Slot(str, str, result="uint")
    def Inhibit(self, appli, raison):
        self.recus.append((appli, raison)); return 7
v = Verrou(); bus = QDBusConnection.sessionBus()
assert bus.registerObject("/org/freedesktop/ScreenSaver", "org.freedesktop.ScreenSaver", v, QDBusConnection.ExportAllSlots)
assert bus.registerService("org.freedesktop.ScreenSaver")
def clients():
    b = QEventLoop(); QTimer.singleShot(250, b.quit); b.exec()
    return {n for n in bus.interface().call("ListNames").arguments()[0] if n.startswith(":")}
from smoky_visionneuse.app import EcranEveille
e, avant = EcranEveille(), clients()
for tour in (1, 2):
    e.tenir(); e.tenir()
    assert len(clients() - avant) == 1, "une connexion, le temps de la lecture"
    assert v.recus == [("SMOKY VISIONNEUSE", "Diaporama en cours")] * tour, v.recus
    e.lacher(); e.lacher()
    assert clients() == avant, "connexion encore ouverte : écran gardé éveillé"
print("BUS-OK")
"""


class Ecran(unittest.TestCase):
    @unittest.skipUnless(shutil.which("dbus-run-session"), "dbus-run-session absent")
    def test_sur_un_vrai_bus_la_connexion_ne_vit_que_pendant_la_lecture(self):
        """KDE (kscreenlocker) et PowerDevil oublient la demande dès que la connexion qui l'a faite disparaît."""
        r = subprocess.run(["dbus-run-session", "--", sys.executable, "-c", SERVICE, LIB], capture_output=True,
                           text=True, timeout=60)
        self.assertIn("BUS-OK", r.stdout, r.stderr[-1500:])

    def test_qtdbus_charge_seulement_au_premier_diaporama(self):
        code = "import sys; sys.path.insert(0, sys.argv[1]); from smoky_visionneuse import app; print('PySide6.QtDBus' in sys.modules)"
        r = subprocess.run([sys.executable, "-c", code, LIB], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "False", r.stderr[-800:])

    def test_sans_bus_le_diaporama_continue(self):
        code = ("import sys, os; sys.path.insert(0, sys.argv[1]); os.environ['DBUS_SESSION_BUS_ADDRESS'] = 'unix:path=/nulle/part'\n"
                "from PySide6.QtCore import QCoreApplication; a = QCoreApplication([])\n"
                "from smoky_visionneuse.app import EcranEveille; e = EcranEveille(); e.tenir(); e.lacher(); print(e.actif)")
        r = subprocess.run([sys.executable, "-c", code, LIB], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "False", r.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
