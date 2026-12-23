"""Vue des pages de SMOKY NOTES : déplacer, supprimer, annuler sans jamais rien perdre (formules, page infinie, retour
arrière vers une ancienne version, coupure pendant l'enregistrement), vignettes à la demande sur 200 pages.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import importlib.util, io, json, math, os, shutil, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import etat_a_part  # noqa: E402,F401
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.environ.get("SMOKY_NOTES_LIB", str(ROOT / "system/usr/lib/smoky-notes")))
sys.path.insert(0, next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                         if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui")))

from PySide6.QtCore import QEvent, QMarginsF, QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QKeyEvent, QPageSize, QPainter, QPdfWriter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

app = QApplication.instance() or QApplication([])
from smoky_notes import model as m
from smoky_notes.main import NotesWindow, PdfCache, build_style, theme_tokens
from smoky_notes.vignettes import Vignettes
from smoky_notes.vue_pages import decrire


def ancien_modele():
    spec = importlib.util.spec_from_file_location("model_v1_11", Path(__file__).parent / "anciens/model_v1_11.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["model_v1_11"] = mod
    spec.loader.exec_module(mod)
    return mod


def trait(y, n=40):
    return m.Stroke("stylo", "auto", 2.6, [(100 + 6 * i, y + 5 * math.sin(i / 3), .5) for i in range(n)])


def cahier(root, n=5, traits=1, nom="Cours"):
    """n pages reconnaissables ; la 2e a une formule, la 3e est infinie et agrandie (écrite à y = 2600)."""
    nb = m.Notebook.create(nom, root)
    for _ in range(n - 1):
        nb.add_page()
    for i, p in enumerate(nb.pages):
        p.strokes = [trait(120 + 10 * i + 32 * k) for k in range(traits)]
        p.dirty = True
    if n > 2:
        nb.pages[1].formulas.append(m.Formula(r"\frac{a}{b}", 120, 300))
        nb.pages[2].infinite = True
        nb.pages[2].strokes.append(trait(2600))
        nb.pages[2].grow_to(300, 2610)
    nb.save()
    return nb


def contenu(nb):
    """Tout ce qui fait une page, dans l'ordre : de quoi comparer sans rien oublier."""
    return [(p.id, p.background, [s.to_json() for s in p.strokes], [f.to_json() for f in p.formulas], p.infinite,
             p.width, p.height) for p in nb.pages]


class Donnees(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.nb = cahier(self.root)
        self.avant = contenu(self.nb)

    def relu(self):
        return contenu(m.Notebook.open(self.nb.path))

    def test_deplacer_garde_formules_et_taille_infinie(self):
        a = self.avant
        self.nb.deplacer(self.nb.pages[1], 4)                  # la formule à la fin
        self.nb.deplacer(self.nb.pages[1], 0)                  # la page infinie au début
        self.nb.save()
        self.assertEqual(self.relu(), [a[2], a[0], a[3], a[4], a[1]])
        etrangere = m.Page("x")
        self.nb.deplacer(etrangere, 0)                         # page d'un autre cahier : rien
        self.nb.deplacer(self.nb.pages[0], 99)                 # rang trop grand : à la fin
        self.assertEqual([p.id for p in self.nb.pages], [a[i][0] for i in (0, 3, 4, 1, 2)])

    def test_supprimer_annuler_retablir(self):
        h = m.History()
        for rang in (1, 2):
            page = self.nb.pages[rang]
            action = ("page_suppr", page, self.nb, rang)
            m.History._apply(action, False)
            h.push(action)
            self.nb.save()
            self.assertEqual(self.relu(), self.avant[:rang] + self.avant[rang + 1:])
            h.undo()
            self.nb.save()
            self.assertEqual(self.relu(), self.avant)          # traits, formule, taille infinie, rang : tout revient
            h.redo()
            h.undo()
            self.assertEqual(contenu(self.nb), self.avant)

    def test_fichiers_gardes_jusqu_a_la_fermeture(self):
        page = self.nb.pages[1]
        f, ff = self.nb.path / f"page-{page.id}.json", self.nb.path / f"formules-{page.id}.json"
        self.nb.retirer(page)
        self.nb.save()
        self.assertTrue(f.exists() and ff.exists())            # tant qu'on peut annuler, rien n'est effacé
        self.nb.purger()
        self.assertFalse(f.exists() or ff.exists())
        # une page remise n'est jamais effacée par la purge
        page = self.nb.pages[1]
        self.nb.retirer(page)
        self.nb.remettre(page, 1)
        self.nb.save()
        self.nb.purger()
        self.assertEqual(self.relu(), [self.avant[0]] + self.avant[2:])

    def test_derniere_page_gardee(self):
        for p in list(self.nb.pages):
            self.nb.retirer(p)
        self.assertEqual(len(self.nb.pages), 1)
        self.assertFalse(self.nb.retirer(self.nb.pages[0]))

    def test_ancienne_version_relit_reecrit_la_nouvelle_relit(self):
        self.nb.deplacer(self.nb.pages[2], 0)
        self.nb.deplacer(self.nb.pages[2], 4)                  # la page à la formule, en dernier
        self.nb.save()
        attendu = contenu(self.nb)
        ancien = ancien_modele()
        vieux = ancien.Notebook.open(self.nb.path)
        self.assertEqual([p.id for p in vieux.pages], [a[0] for a in attendu])     # même ordre dans l'ancienne
        self.assertEqual([len(p.strokes) for p in vieux.pages], [len(a[2]) for a in attendu])
        vieux.save(only_dirty=False)                           # l'ancienne réécrit tout, sans rien connaître de neuf
        self.assertEqual(self.relu(), attendu)
        vieux.pages.append(vieux.pages.pop(0))                 # elle change aussi l'ordre
        vieux.save()
        self.assertEqual(self.relu(), attendu[1:] + attendu[:1])

    def test_coupure_pendant_l_enregistrement(self):
        # coupure à chaque renommage possible : le cahier reste dans la liste et s'ouvre, avant ou après, jamais vide
        self.nb.pages[0].strokes.append(trait(500))
        for coupure in range(1, 9):
            for f in self.nb.path.glob("*.tmp"):
                f.unlink()
            self.nb.pages[0].dirty = True
            vrai, reste = Path.replace, [coupure]

            def replace(chemin, cible):
                reste[0] -= 1
                if reste[0] == 0:
                    raise OSError("coupure")
                return vrai(chemin, cible)

            with mock.patch.object(Path, "replace", replace):
                try:
                    self.nb.save()
                except OSError:
                    pass
            self.assertEqual([b[1] for b in m.list_notebooks(self.root)], ["Cours"], coupure)
            relu = self.relu()
            self.assertEqual(relu[1:], self.avant[1:], coupure)
            self.assertIn(len(relu[0][2]), (1, 2), coupure)

    def test_cahier_sans_notebook_json_retrouve_par_sa_copie(self):
        # ce qu'une coupure pouvait laisser avec une version d'avant : notebook.json absent ou vide, copie intacte
        self.nb.save()
        f = self.nb.path / "notebook.json"
        for abimer in (f.unlink, lambda: f.write_text("")):
            abimer()
            self.assertEqual([(b[1], b[2]) for b in m.list_notebooks(self.root)], [("Cours", 5)])
            self.assertEqual(self.relu(), self.avant)
            m.Notebook.open(self.nb.path).save()
            self.assertEqual(json.loads(f.read_text())["name"], "Cours")
        p = self.nb.path / f"page-{self.avant[0][0]}.json"
        self.nb.save(only_dirty=False)
        p.unlink()                                             # page absente : sa copie, pas une page vide
        self.assertEqual(self.relu(), self.avant)

    def test_disque_sans_liens(self):
        with mock.patch("os.link", side_effect=OSError("pas de liens")):
            self.nb.name = "Renommé"
            self.nb.save(only_dirty=False)
        self.assertEqual(json.loads((self.nb.path / "notebook.json.bak").read_text())["name"], "Cours")
        self.assertEqual(self.relu(), self.avant)

    def test_descriptions(self):
        p = self.nb.pages
        self.assertEqual(decrire(p[1], 1, True), "Page 2, lignée, 1 formule, page courante")
        self.assertEqual(decrire(p[2], 2, False), "Page 3, lignée, infinie")
        self.assertEqual(decrire(m.Page("v", "points"), 0, False), "Page 1, à points, vide")


class Fenetre(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        avant = os.environ.get("SMOKY_NOTES_DIR")
        self.addCleanup(lambda: os.environ.pop("SMOKY_NOTES_DIR") if avant is None
                        else os.environ.update(SMOKY_NOTES_DIR=avant))
        os.environ["SMOKY_NOTES_DIR"] = self.tmp.name
        app.setStyleSheet(build_style(theme_tokens()))

    def ouvrir(self, n=5, traits=1, largeur=1536):
        cahier(Path(self.tmp.name), n, traits)
        self.win = NotesWindow()
        self.addCleanup(self.win.close)
        self.win.resize(largeur, 960)
        self.win.show()
        QTest.qWait(60)
        self.grille = self.win.vue.grille
        return self.win

    def attendre_vignettes(self):
        v, fin = self.win.vignettes, time.monotonic() + 20
        while (self.grille._visibles.isActive() or v.file or v._page) and time.monotonic() < fin:
            app.processEvents()

    def centre(self, rang):
        return self.grille.itemDelegate().cadre(self.grille.visualRect(self.grille.model().index(rang, 0))).center()

    def ids(self):
        return [p.id for p in self.win.nb.pages]

    def verifier(self, attendu):
        """Même ordre dans le cahier, à l'écran, dans la colonne et sur le disque."""
        self.assertEqual(self.ids(), attendu)
        self.assertEqual([w.page.id for w in self.win.pages], attendu)
        col = self.win.col_layout
        self.assertEqual([col.itemAt(i).widget().page.id for i in range(col.count())], attendu)
        self.win.save()
        self.assertEqual([p.id for p in m.Notebook.open(self.win.nb.path).pages], attendu)

    def test_aller_deplacer_supprimer_annuler(self):
        win = self.ouvrir()
        ids = self.ids()
        win.aller_page(3)
        self.assertIs(win.position()[0], win.nb.pages[3])
        place = win.scroll.verticalScrollBar().value()
        win.pages_btn.click()
        self.attendre_vignettes()
        self.assertTrue(win.vue.isVisible() and not win.scroll.isVisible())
        self.assertEqual(win.vue.compte.text(), "Page 4 sur 5")
        self.assertIs(self.grille.model().courante, win.nb.pages[3])
        self.assertFalse(win.tb_outils.isEnabled())
        win.pages_btn.click()                                  # revenir : exactement au même endroit
        self.assertTrue(win.scroll.isVisible() and win.tb_outils.isEnabled())
        self.assertEqual(win.scroll.verticalScrollBar().value(), place)
        # toucher une page : y aller
        win.ouvrir_vue()
        QTest.mouseClick(self.grille.viewport(), Qt.LeftButton, Qt.NoModifier, self.centre(1))
        self.assertFalse(win.vue.isVisible())
        self.assertAlmostEqual(win.scroll.verticalScrollBar().value(), win.pages[1].y() - 12, delta=1)
        # glisser la page 2 après la page 4 (souris)
        win.ouvrir_vue()
        vp = self.grille.viewport()
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, self.centre(1))
        for pos in (self.centre(2), self.centre(3) + QPoint(40, 0)):
            QTest.mouseMove(vp, pos)
        self.assertEqual(self.grille._cible, 3)
        shot = os.environ.get("SMOKY_NOTES_CAPTURE_GLISSER")
        if shot:
            self.attendre_vignettes()
            win.grab().save(shot)
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, self.centre(3) + QPoint(40, 0))
        ordre = [ids[0], ids[2], ids[3], ids[1], ids[4]]
        self.verifier(ordre)
        # supprimer au clavier la page infinie (2e), puis « Annuler » du message
        self.grille.setCurrentIndex(self.grille.model().index(1, 0))
        self.grille.setFocus()
        QTest.keyClick(self.grille, Qt.Key_Delete)
        self.assertEqual(win.vue.message_texte.text(), "Page 2 supprimée")
        self.assertTrue(win.vue.message.isVisible())
        self.verifier([ids[0], ids[3], ids[1], ids[4]])
        win.vue.message_annuler.click()
        self.assertFalse(win.vue.message.isVisible())
        self.verifier(ordre)
        p = win.nb.pages[1]
        self.assertTrue(p.infinite and p.height > 2600)
        self.assertEqual(win.pages[1].height(), round(p.height * win.zoom))
        # Ctrl+Z encore : le déplacement ; puis rétablir, depuis l'écriture
        win.undo()
        self.verifier(ids)
        win.fermer_vue()
        win.redo()
        self.verifier(ordre)
        self.assertIs(win.position()[0], win.nb.pages[3])      # on voit la page qui vient de bouger

    def test_clavier_et_menu(self):
        win = self.ouvrir()
        ids = self.ids()
        win.ouvrir_vue()
        QTest.keyClick(self.grille, Qt.Key_Right)
        self.assertEqual(self.grille.currentIndex().row(), 1)
        QTest.keyClick(self.grille, Qt.Key_Right, Qt.AltModifier)      # la page avance, et reste choisie
        self.verifier([ids[0], ids[2], ids[1], ids[3], ids[4]])
        self.assertEqual(self.grille.currentIndex().row(), 2)
        QTest.keyClick(self.grille, Qt.Key_Left, Qt.AltModifier)
        self.verifier(ids)
        menu = win.vue.construire_menu(0)
        actions = {a.text(): a for a in menu.actions()}
        self.assertFalse(actions["Déplacer avant"].isEnabled() or actions["Mettre au début"].isEnabled())
        actions["Mettre à la fin"].trigger()
        self.verifier(ids[1:] + ids[:1])
        win.undo()
        with mock.patch("smoky_notes.vue_pages.QInputDialog.getInt", return_value=(3, True)):
            win.vue._demander_numero(0)
        self.verifier([ids[1], ids[2], ids[0], ids[3], ids[4]])
        win.undo()
        QTest.keyClick(self.grille, Qt.Key_Return)
        self.assertFalse(win.vue.isVisible())
        win.ouvrir_vue()
        QTest.keyClick(self.grille, Qt.Key_Escape)
        self.assertFalse(win.vue.isVisible())

    def test_doigt_toucher_defiler_appui_long(self):
        win = self.ouvrir(40)
        ids = self.ids()
        win.ouvrir_vue()
        ecran, h, vp = QTest.createTouchDevice(), win.windowHandle(), self.grille.viewport()

        def doigt(genre, p):
            s = QTest.touchEvent(h, ecran)
            getattr(s, genre)(0, vp.mapTo(win, p), h)
            s.commit()

        barre = self.grille.verticalScrollBar()
        a = self.centre(9)
        doigt("press", a)
        for i in range(1, 12):
            doigt("move", a - QPoint(0, 14 * i))
            QTest.qWait(8)
        doigt("release", a - QPoint(0, 154))
        QTest.qWait(100)
        self.assertGreater(barre.value(), 50)                  # glisser le doigt fait défiler…
        self.assertTrue(win.vue.isVisible())                   # … sans ouvrir de page
        self.assertEqual(self.ids(), ids)
        from PySide6.QtWidgets import QScroller
        QScroller.scroller(vp).stop()
        barre.setValue(0)
        # appui long, puis glisser : la page suit le doigt, la liste ne bouge plus
        self.grille._long.setInterval(60)
        a, b = self.centre(1), self.centre(4) + QPoint(40, 0)
        doigt("press", a)
        QTest.qWait(120)
        self.assertEqual(self.grille.saisie, 1)
        for i in range(1, 9):
            doigt("move", a + (b - a) * (i / 8))
            QTest.qWait(8)
        doigt("release", b)
        QTest.qWait(30)
        self.assertEqual(self.ids(), [ids[0], *ids[2:5], ids[1], *ids[5:]])
        self.assertEqual(barre.value(), 0)
        # appui long sans bouger : le menu
        demandes = []
        self.grille.menu_demande.disconnect()
        self.grille.menu_demande.connect(lambda r, _p: demandes.append(r))
        doigt("press", self.centre(2))
        QTest.qWait(120)
        doigt("release", self.centre(2))
        self.assertEqual(demandes, [2])
        # « ⋮ » : 44 × 44, un simple toucher
        zone = self.grille.itemDelegate().zone_menu(self.grille.visualRect(self.grille.model().index(3, 0)))
        self.assertEqual((zone.width(), zone.height()), (44, 44))
        doigt("press", zone.center())
        doigt("release", zone.center())
        self.assertEqual(demandes, [2, 3])
        doigt("press", self.centre(5))                         # toucher bref : la page
        doigt("release", self.centre(5))
        self.assertFalse(win.vue.isVisible())
        self.assertIs(win.position()[0], win.nb.pages[5])

    def test_une_seule_page_et_page_ajoutee(self):
        win = self.ouvrir(1)
        win.ouvrir_vue()
        win.supprimer_page(0)
        self.assertEqual(len(win.nb.pages), 1)
        self.assertFalse(win.vue.message_annuler.isVisible())
        win.add_page("points")
        self.assertEqual(win.vue.compte.text(), "Page 1 sur 2")
        self.assertEqual(self.grille.currentIndex().row(), 1)
        win.remove_last_empty_page()
        self.assertEqual(len(win.nb.pages), 1)
        win.undo()                                             # elle aussi se remet, maintenant
        self.assertEqual(len(win.nb.pages), 2)

    def test_changer_de_cahier_efface_les_pages_supprimees(self):
        win = self.ouvrir()
        autre = m.Notebook.create("Autre")
        page, chemin = win.nb.pages[1], win.nb.path
        win.supprimer_page(1)
        f = chemin / f"page-{page.id}.json"
        with mock.patch.object(m.Notebook, "save", side_effect=OSError("disque plein")):
            self.assertFalse(win.save())
        self.assertTrue(f.exists())
        win.ouvrir_vue()
        win.open_notebook(autre.path)
        self.assertFalse(f.exists())
        self.assertEqual(win.vue.compte.text(), "Page 1 sur 1")   # la vue suit le nouveau cahier
        self.assertEqual(len(m.Notebook.open(chemin).pages), 4)

    def test_suppr_gardee_enfoncee_ne_supprime_qu_une_page(self):
        win = self.ouvrir(9)
        win.activateWindow()
        win.ouvrir_vue()
        for cible, reste in ((win.windowHandle(), 8), (self.grille, 7)):      # par le raccourci de la fenêtre, puis sans
            self.grille.setCurrentIndex(self.grille.model().index(1, 0))
            self.grille.setFocus()
            for repetee in (False, True, True, True):
                app.sendEvent(cible, QKeyEvent(QEvent.KeyPress, Qt.Key_Delete, Qt.NoModifier, "", repetee))
            self.assertEqual(len(win.nb.pages), reste)

    def repondre(self, choix):
        """À la prochaine question : une touche, ou le bouton de ce nom."""
        self.questions = []

        def agir():
            q = app.activeModalWidget()
            if not isinstance(q, QMessageBox):
                return
            minuterie.stop()
            self.questions.append(sorted(b.text() for b in q.buttons()))
            if isinstance(choix, str):
                next(b for b in q.buttons() if b.text() == choix).click()
            else:
                QTest.keyClick(q, choix)
        minuterie = QTimer(self.win, interval=20, timeout=agir)
        minuterie.start()

    def test_disque_plein_changer_de_cahier_puis_fermer_ne_perd_rien(self):
        win = self.ouvrir()
        autre, chemin = m.Notebook.create("Autre"), win.nb.path
        win.nb.pages[0].strokes.append(trait(700))
        win.nb.pages[0].dirty = True
        attendu = contenu(win.nb)
        self.repondre(Qt.Key_Return)                               # Entrée : le choix sans perte
        with mock.patch.object(m.Notebook, "_write", side_effect=OSError("disque plein")):
            win.open_notebook(autre.path)
            self.assertEqual(win.nb.path, chemin)                  # les traits non écrits sont encore à l'écran
            win.close()
            self.assertTrue(win.isVisible())
            self.assertEqual(self.questions, [["Fermer sans enregistrer", "Rester"]])
        self.assertEqual(contenu(win.nb), attendu)
        win.open_notebook(autre.path)                              # de la place revenue : tout est écrit
        self.assertEqual(win.nb.path, autre.path)
        self.assertEqual(contenu(m.Notebook.open(chemin)), attendu)

    def test_disque_plein_fermer_quand_meme(self):
        win = self.ouvrir()
        win.nb.pages[0].dirty = True
        self.repondre("Fermer sans enregistrer")
        with mock.patch.object(m.Notebook, "_write", side_effect=OSError("disque plein")):
            win.close()
        self.assertFalse(win.isVisible())

    def test_import_pdf_disque_plein_dit_et_sans_cahier_vide(self):
        win = self.ouvrir()
        chemin, pdf = win.nb.path, Path(self.tmp.name) / "Poly.pdf"
        w = QPdfWriter(str(pdf))
        QPainter(w).end()
        racine = m.notes_root()
        avant = sorted(p.name for p in racine.iterdir())
        for nom in ("source-1.pdf", ""):                      # à la copie du PDF, puis dès la création
            def fsync(fd, nom=nom):
                if os.readlink(f"/proc/self/fd/{fd}").endswith(nom):
                    raise OSError(28, "No space left on device")
            with self.subTest(nom), mock.patch.object(m.os, "fsync", fsync), \
                    mock.patch.object(QFileDialog, "getOpenFileName", return_value=(str(pdf), "")), \
                    mock.patch.object(QMessageBox, "warning") as dit:
                win.import_pdf()
                self.assertIn("plus assez de place", dit.call_args[0][2])
                self.assertEqual(sorted(p.name for p in racine.iterdir()), avant)
                self.assertEqual(win.nb.path, chemin)

    def test_cahier_efface_ailleurs_n_empeche_pas_d_en_ouvrir_un_autre(self):
        win = self.ouvrir()
        autre = m.Notebook.create("Autre")
        shutil.rmtree(win.nb.path)
        win.open_notebook(autre.path)
        self.assertEqual(win.nb.path, autre.path)

    def test_meme_ligne_apres_rotation(self):
        # fenêtre en demi-écran ou tablette tournée : le zoom change, on reste au même endroit du cours
        win = self.ouvrir(12)
        win.aller_page(7)
        for taille in ((768, 960), (960, 1536), (1536, 960)):
            win.resize(*taille)
            QTest.qWait(60)
            self.assertIs(win.position()[0], win.nb.pages[7], taille)
        win.resize(960, 960)
        QTest.qWait(60)
        for _ in range(2):                                     # volet ouvert puis replié : la page tient en largeur
            win.toggle_side()
            QTest.qWait(60)
            self.assertLessEqual(win.pages[7].width(), win.scroll.viewport().width())
            self.assertIs(win.position()[0], win.nb.pages[7])

    def test_vignettes_a_jour(self):
        win = self.ouvrir()
        win.ouvrir_vue()
        self.attendre_vignettes()
        v = win.vignettes
        page = win.nb.pages[0]
        a = v.image(page).copy()
        self.assertEqual(a.size(), QSize(148, 209))
        win.fermer_vue()
        win.pages[0].page.strokes.append(trait(700))
        win.pages[0].changed.emit(page)
        self.assertIn(page.id, v.perimees)
        win.ouvrir_vue()
        self.attendre_vignettes()
        self.assertNotEqual(v.image(page), a)
        self.assertEqual(v.perimees, set())

    def test_200_pages_sans_figer(self):
        win = self.ouvrir(200, traits=26)
        t0 = time.perf_counter()
        win.ouvrir_vue()
        app.processEvents()
        ouverture = time.perf_counter() - t0
        trous, v, dernier = [], win.vignettes, time.perf_counter()
        barre = self.grille.verticalScrollBar()
        for valeur in range(0, barre.maximum(), max(1, barre.maximum() // 60)):
            barre.setValue(valeur)
            app.processEvents()
            trous.append(time.perf_counter() - dernier)
            dernier = time.perf_counter()
        self.assertLess(len(v.file), 90)                       # ce qui n'est plus visible n'attend pas
        self.attendre_vignettes()
        self.assertIsNotNone(v.image(win.nb.pages[199]))
        self.assertLessEqual(len(v.images), v.LIMITE)
        trous.sort()
        print(f"\n  200 pages : vue ouverte en {ouverture * 1000:.0f} ms, défilement médian {trous[30] * 1000:.1f} ms, "
              f"pire {trous[-1] * 1000:.1f} ms, {len(v.images)} vignettes gardées", file=sys.stderr)
        self.assertLess(ouverture, 0.5)
        self.assertLess(trous[len(trous) * 9 // 10], 0.05)
        v.LIMITE = 10
        for p in win.nb.pages[:15]:
            v.images.pop(p.id, None)
        v.demander(win.nb.pages[:15])
        self.attendre_vignettes()
        self.assertEqual(len(v.images), 10)                    # borné, les plus anciennes oubliées

    def test_page_de_pdf(self):
        pdf = Path(self.tmp.name) / "cours.pdf"
        ecr = QPdfWriter(str(pdf))
        ecr.setPageSize(QPageSize(QPageSize.A4))
        ecr.setPageMargins(QMarginsF(0, 0, 0, 0))
        ecr.setResolution(96)
        p = QPainter(ecr)
        p.fillRect(0, 0, 794, 560, Qt.black)
        p.end()
        nb = m.Notebook.create("PDF", Path(self.tmp.name))
        nb.import_pdf_file(pdf, 1)
        nb.pages[0].strokes.append(m.Stroke("stylo", "#ff6a45", 20.0, [(100, 900, 1), (700, 900, 1)]))
        nb.save()
        absente = nb.add_page("pdf:absent.pdf#0")
        v = Vignettes(PdfCache())
        v.ouvrir(nb)
        v.demander(nb.pages)
        fin = time.monotonic() + 10
        while (v.file or v._page) and time.monotonic() < fin:
            app.processEvents()
        img = v.image(nb.pages[0])
        self.assertLess(img.pixelColor(74, 50).lightness(), 30)     # fond du PDF (rendu dans son propre fil)
        self.assertGreater(img.pixelColor(74, 130).lightness(), 230)
        self.assertGreater(img.pixelColor(74, 168).red(), 200)      # annotation par-dessus
        self.assertLess(img.pixelColor(74, 168).blue(), 130)
        self.assertIsNotNone(v.image(absente))                      # PDF absent : une page blanche, pas un blocage
        # Qt ne répond jamais pour une page illisible : la file continue quand même
        v.oublier(nb.pages[0])
        v._page, v._attendu = nb.pages[0], ("x", 0)
        v._sans_fond()
        while (v.file or v._page) and time.monotonic() < fin:
            app.processEvents()
        self.assertEqual(v.perimees, set())
        v.ouvrir(None)

    def test_sans_defaut_aux_largeurs_du_z13(self):
        from smoky_ui.capture import defauts_widgets
        win = self.ouvrir(9)
        win.aller_page(1)
        win.ouvrir_vue()
        dossier = os.environ.get("SMOKY_NOTES_CAPTURE_VUE")
        for police in ("Nunito", "Inter"):
            ancienne = app.font()
            from PySide6.QtGui import QFont
            app.setFont(QFont(police))
            for l, h in ((1536, 960), (768, 960), (960, 1536)):
                win.resize(l, h)
                win.supprimer_page(8)
                QTest.qWait(40)
                self.assertLessEqual(win.width(), l)
                self.assertEqual(defauts_widgets(win, sortie=io.StringIO()), [], (police, l))
                # les colonnes remplissent la largeur, aucune case coupée à droite
                r = self.grille.visualRect(self.grille.model().index(0, 0))
                n = self.grille.viewport().width() // r.width()
                self.assertLessEqual(self.grille.viewport().width() - n * r.width(), 12)
                self.assertGreaterEqual(n, 4)
                if dossier and police == "Inter":
                    self.attendre_vignettes()
                    win.grab().save(f"{dossier}/vue-{l}.png")
                win.undo()
            app.setFont(ancienne)


if __name__ == "__main__":
    unittest.main()
