"""Notes : un cahier rouvert revient à la page, à la hauteur et au zoom où il était ; le dernier cahier ouvert se rouvre au
lancement. Vraie fenêtre, défilement et pincement par de vrais contacts (QTest.touchEvent).

Avant (v1.17) : un cahier s'ouvrait toujours en haut de sa première page, et l'appli sur le dernier cahier MODIFIÉ.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import json, os, shutil, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import etat_a_part  # noqa: E402,F401
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.environ.get("SMOKY_NOTES_LIB", str(ROOT / "system/usr/lib/smoky-notes")))

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog

app = QApplication.instance() or QApplication([])
from smoky_notes import model as m
from smoky_notes.main import NotesWindow, build_style, theme_tokens

ECRAN = QTest.createTouchDevice()


def trait(y):
    return m.Stroke("stylo", "auto", 2.6, [(100 + 9 * i, y, .5) for i in range(40)])


class Reprise(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root, self.etat = Path(t.name) / "notes", Path(t.name) / "etat"
        p = mock.patch.dict(os.environ, SMOKY_NOTES_DIR=str(self.root), XDG_STATE_HOME=str(self.etat))
        p.start()
        self.addCleanup(p.stop)
        app.setStyleSheet(build_style(theme_tokens()))
        self.maths, self.physique = self.cahier("Maths", 6), self.cahier("Physique", 4)
        os.utime(self.physique / "notebook.json", (2e9, 2e9))              # le dernier modifié
        self.fichier = self.etat / "smoky/notes-positions.json"

    def cahier(self, nom, n):
        nb = m.Notebook.create(nom)
        for _ in range(n - 1):
            nb.add_page()
        for p in nb.pages:
            p.strokes = [trait(120 + 32 * k) for k in range(20)]
            p.dirty = True
        nb.save()
        return nb.path

    # ---- fenêtre
    def lancer(self, taille=(1536, 960), attendre=True):
        self.win = win = NotesWindow()
        self.addCleanup(win.close)
        win.resize(*taille)
        win.show()
        if attendre:
            QTest.qWait(80)
        return win

    def fermer(self):
        self.win.close()
        QTest.qWait(10)

    def relancer(self, **k):
        self.fermer()
        return self.lancer(**k)

    def ou(self):
        """(cahier, rang de la page du haut de l'écran, hauteur dans cette page et colonne en unités page, zoom)."""
        QTest.qWait(30)                                                    # mise en page finie
        win = self.win
        v, h = win.scroll.verticalScrollBar().value(), win.scroll.horizontalScrollBar().value()
        rang = max(i for i, w in enumerate(win.pages) if i == 0 or w.y() <= v)
        w = win.pages[rang]
        return win.nb.name, rang, (v - w.y()) / win.zoom, (h - w.x()) / win.zoom, win.zoom

    def assertPlace(self, a, b, px=2.0):
        self.assertEqual(a[:2], b[:2], (a, b))
        self.assertAlmostEqual(a[4], b[4], delta=1e-3, msg=f"zoom : {a} {b}")
        self.assertAlmostEqual(a[2] * a[4], b[2] * b[4], delta=px, msg=f"hauteur : {a} {b}")
        self.assertAlmostEqual(a[3] * a[4], b[3] * b[4], delta=px, msg=f"colonne : {a} {b}")

    # ---- doigts
    def doigts(self, genre, *points):
        h = self.win.windowHandle()
        s = QTest.touchEvent(h, ECRAN)
        for n, (x, y) in enumerate(points):
            getattr(s, genre)(n, QPoint(int(x), int(y)), h)
        s.commit()
        QTest.qWait(10)

    def glisser(self, dy, x=900, y=700):
        self.doigts("press", (x, y))
        for i in range(1, 13):
            self.doigts("move", (x, y + dy * i / 12))
        QTest.qWait(120)
        self.doigts("release", (x, y + dy))
        QTest.qWait(400)

    def pincer(self, e0, e1, x=900, y=500, n=16):
        self.doigts("press", (x - e0, y), (x + e0, y))
        for i in range(1, n + 1):
            e = e0 + (e1 - e0) * i / n
            self.doigts("move", (x - e, y), (x + e, y))
        self.doigts("release", (x - e1, y), (x + e1, y))
        QTest.qWait(60)

    # ---- essais
    def test_rouvert_a_la_page_au_zoom_et_a_la_hauteur(self):
        self.lancer().open_notebook(self.maths)
        self.win.aller_page(3)
        self.pincer(80, 170)
        self.assertGreater(self.win.zoom, 1.7)
        self.win.scroll.horizontalScrollBar().setValue(210)
        self.glisser(-260)
        avant = self.ou()
        self.assertEqual(avant[:2], ("Maths", 3))
        self.assertGreater(avant[2], 60)
        self.relancer()
        self.assertPlace(avant, self.ou())
        QTest.qWait(300)
        self.assertPlace(avant, self.ou())                                 # et rien ne bouge ensuite
        # tablette pivotée depuis : même ligne en haut, même zoom
        self.relancer(taille=(960, 1536))
        self.assertEqual(self.ou()[:2], ("Maths", 3))
        self.assertAlmostEqual(self.ou()[2], avant[2], delta=2)
        self.assertAlmostEqual(self.ou()[4], avant[4], delta=1e-3)

    def test_a_la_largeur_le_zoom_suit_la_fenetre(self):
        self.lancer().open_notebook(self.maths)
        self.win.aller_page(2)
        self.glisser(-200)
        avant = self.ou()
        self.relancer()
        self.assertPlace(avant, self.ou())
        self.relancer(taille=(1000, 1400))
        self.assertTrue(self.win.fit_width)
        self.assertLess(self.win.zoom, avant[4])
        self.assertEqual(self.ou()[1], 2)
        self.assertAlmostEqual(self.ou()[2], avant[2], delta=2)

    def test_dernier_ouvert_meme_sans_rien_ecrire(self):
        self.assertEqual(self.lancer().nb.name, "Physique")                # jamais noté : le dernier modifié
        self.win.open_notebook(self.maths)
        self.assertEqual(self.relancer().nb.name, "Maths")
        # effacé depuis (avec Fichiers) : celui ouvert avant lui
        self.fermer()
        shutil.rmtree(self.maths)
        self.cahier("Zoologie", 1)
        self.assertEqual(self.lancer().nb.name, "Physique")

    def test_un_coup_d_oeil_suffit_sans_fermer(self):
        """Batterie vide, plantage : le cahier regardé est retenu sans que la fenêtre ait été fermée."""
        self.lancer().open_notebook(self.maths)
        self.win.position_timer.setInterval(100)
        self.win.aller_page(4)
        QTest.qWait(300)
        self.assertEqual(json.loads(self.fichier.read_text())["positions"][str(self.maths)]["rang"], 4)

    def test_d_un_cahier_a_l_autre_et_le_meme_touche_encore(self):
        self.lancer().open_notebook(self.maths)
        self.win.aller_page(4)
        self.pincer(80, 130)
        self.glisser(-150)
        maths = self.ou()
        self.win.open_notebook(self.physique)
        self.win.set_zoom(0.8, False)
        self.win.aller_page(2)
        physique = self.ou()
        self.win.open_notebook(self.maths)
        self.assertPlace(maths, self.ou())
        self.win.open_notebook(self.physique)
        self.assertPlace(physique, self.ou())
        self.win.open_notebook(self.physique)                              # son nom touché dans la liste : pas de saut
        self.assertPlace(physique, self.ou())

    def test_la_vue_des_pages_suit(self):
        self.lancer().open_notebook(self.maths)
        self.win.aller_page(4)
        self.glisser(-150)
        maths = self.ou()
        self.relancer()
        self.win.ouvrir_vue()
        courante = lambda: self.win.nb.pages.index(self.win.vue.grille.model().courante)
        self.assertEqual(courante(), 4)
        self.win.open_notebook(self.physique)                              # la vue reste ouverte
        self.assertEqual(courante(), 0)
        self.win.open_notebook(self.maths)
        self.assertEqual((courante(), self.win.vue.isHidden()), (4, False))
        self.win.fermer_vue()
        self.assertPlace(maths, self.ou())
        self.win.ouvrir_vue()                                              # fermée depuis la vue : pareil
        self.relancer()
        self.assertPlace(maths, self.ou())

    def test_page_deplacee_supprimee_cahier_renomme(self):
        self.lancer().open_notebook(self.maths)
        self.win.aller_page(4)
        page = self.win.nb.pages[4].id
        with mock.patch.object(QInputDialog, "getText", return_value=("Analyse", True)):
            self.win.rename_notebook(self.maths)
        self.fermer()
        nb = m.Notebook.open(self.maths)
        nb.deplacer(nb.pages[4], 1); nb.save()
        self.assertEqual(self.lancer().nb.name, "Analyse")
        self.assertEqual((self.ou()[1], self.win.position()[0].id), (0, page))    # 12 px au-dessus de la page 2
        self.win.aller_page(5)
        self.fermer()
        nb = m.Notebook.open(self.maths)
        for p in nb.pages[3:]:
            nb.retirer(p)
        nb.save()
        self.lancer()
        self.assertEqual(self.win.nb.pages.index(self.win.position()[0]), 2)      # la dernière qui reste
        barre = self.win.scroll.verticalScrollBar()
        self.assertLessEqual(barre.value(), barre.maximum())

    def test_nouveau_cahier_du_meme_nom_commence_au_debut(self):
        self.lancer().open_notebook(self.maths)
        self.win.aller_page(5)
        self.win.open_notebook(self.physique)
        shutil.rmtree(self.maths)
        with mock.patch.object(QInputDialog, "getText", return_value=("Maths", True)):
            self.win.new_notebook()
        self.assertEqual(self.win.nb.path, self.maths)
        for _ in range(5):
            self.win.nb.add_page()
        self.assertEqual(self.win.scroll.verticalScrollBar().value(), 0)

    def test_page_infinie_agrandie_depuis(self):
        nb = m.Notebook.create("Infini", infinite=True)
        nb.pages[0].strokes.append(trait(3000)); nb.pages[0].grow_to(400, 3000); nb.pages[0].dirty = True; nb.save()
        self.lancer().open_notebook(nb.path)
        self.win.scroll.verticalScrollBar().setValue(1500)
        avant = self.ou()
        self.win.position_timer.stop(); self.win._retenir_position()
        with mock.patch.object(self.win.positions, "enregistrer"), mock.patch.object(self.win, "_noter_position"):
            self.win.pages[0].grow((0, 0, 400, 9000))                      # plantage juste après : hauteur déjà notée
            self.fermer()
        self.lancer()
        self.assertPlace(avant, self.ou())

    def test_ouvrir_passe_avant(self):
        self.lancer().open_notebook(self.maths)
        self.win.aller_page(5)
        self.relancer(attendre=False).montrer_element("cahier:Maths:2")    # avant même le premier affichage
        QTest.qWait(80)
        self.assertEqual((self.win.nb.name, self.win.nb.pages.index(self.win.position()[0])), ("Maths", 1))
        self.win.aller_page(5)
        self.relancer(attendre=False).montrer_element("cahier:Physique:3")
        QTest.qWait(80)
        self.assertEqual((self.win.nb.name, self.win.nb.pages.index(self.win.position()[0])), ("Physique", 2))
        self.win.montrer_element("cahier:Maths")                           # sans page : là où il en était
        self.assertEqual(self.win.nb.pages.index(self.win.position()[0]), 5)

    def test_fichier_abime(self):
        page = m.Notebook.open(self.maths).pages[2].id
        cle = str(self.maths)
        self.fichier.parent.mkdir(parents=True)
        for contenu, rang in ((b"\x00{", None), (b"[]", None), (b" " * 600_000, None),
                              ({cle: 4}, None), ({cle: {}}, 0), ({cle: {"page": [], "rang": "2"}}, 0),
                              ({cle: {"page": page, "y": 1e300, "zoom": -4, "x": "a"}}, 2),
                              ({cle: {"page": page, "y": float("nan"), "zoom": float("inf"), "x": 10 ** 400}}, 2),
                              ({cle: {"page": "effacée", "rang": 10 ** 40}}, 5), ({cle: {"page": None, "rang": -3}}, 0)):
            with self.subTest(contenu=repr(contenu)[:80]):
                self.fichier.write_bytes(contenu if isinstance(contenu, bytes) else json.dumps({"positions": contenu}).encode())
                win = self.lancer()
                self.assertEqual(win.nb.name, "Physique" if rang is None else "Maths")
                self.assertEqual(win.nb.pages.index(win.position()[0]), rang or 0)
                self.assertTrue(0.4 <= win.zoom <= 3 and win.fit_width)
                self.fermer()

    def test_peu_d_ecritures_droits_et_repos(self):
        contenu = lambda: {p.name: p.read_bytes() for p in self.maths.iterdir() if p.suffix != ".bak"}
        avant = contenu()
        self.lancer().open_notebook(self.maths)
        ecrits = []
        enregistrer = self.win.positions.enregistrer
        self.win.positions.enregistrer = lambda: ecrits.append(len(self.win.positions._notees)) or enregistrer()
        for _ in range(3):
            self.glisser(-200)
        self.assertEqual(ecrits, [])                                       # tant que la page bouge, rien
        self.assertGreaterEqual(self.win.position_timer.interval(), 2000)
        fin = time.monotonic() + 6
        while not ecrits and time.monotonic() < fin:
            QTest.qWait(50)
        self.assertEqual(ecrits, [2])                                      # Physique (au lancement) et Maths, d'un coup
        self.assertEqual([t.interval() for t in self.win.findChildren(QTimer) if t.isActive()], [], "un minuteur tourne au repos")
        self.assertEqual(oct(self.fichier.stat().st_mode & 0o777), "0o600")
        self.assertEqual([p.name for p in self.fichier.parent.iterdir()], ["notes-positions.json"])
        date = self.fichier.stat().st_mtime_ns
        self.fermer()
        self.assertEqual(self.fichier.stat().st_mtime_ns, date, "réécrit sans changement")
        self.assertEqual(contenu(), avant)                                 # rien dans le cahier

    def test_jamais_au_milieu_d_un_trait(self):
        self.lancer()
        self.win.tools.stylet_pose, self.win.tools.stylet_jusqua = True, time.monotonic() + 5
        self.win._retenir_position()
        self.assertFalse(self.fichier.exists())
        self.assertTrue(self.win.position_timer.isActive())
        self.win.tools.stylet_pose, self.win.tools.stylet_jusqua = False, 0.0
        self.win._retenir_position()
        self.assertTrue(self.fichier.exists())


if __name__ == "__main__":
    unittest.main()
