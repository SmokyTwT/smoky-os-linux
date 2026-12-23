"""Export PDF pendant qu'on écrit : cahier figé, stylet libre, Annuler, disque plein, processus tué, appli fermée.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import contextlib, io, os, resource, shutil, signal, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import etat_a_part  # noqa: E402,F401
from exporter import attendre, exporter, lancer  # noqa: E402
LIB = os.environ.get("SMOKY_NOTES_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-notes"))
sys.path.insert(0, LIB)
from PySide6.QtCore import QPointF, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])
from smoky_notes import main as principal, model as m  # noqa: E402
import fabrique_pdf as fab  # noqa: E402


def trait(y, x=100):
    return m.Stroke("stylo", "#ff0000", 6.0, [(x + 5 * i, y, .8) for i in range(60)])


def processus(tmp):
    """Exports encore en vie pour ce test."""
    vus = []
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        with contextlib.suppress(OSError):
            c = p.read_bytes()
            if b"smoky_notes.export_fond" in c and os.fsencode(tmp) in c:
                vus.append(p.parent.name)
    return vus


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d / "sortie").mkdir()
        (self.d / "tmp").mkdir()
        self.pdf = self.d / "sortie/Été 1.pdf"
        for p in (mock.patch.dict(os.environ, SMOKY_NOTES_DIR=str(self.d / "notes"), XDG_STATE_HOME=str(self.d / "etat"),
                                  TMPDIR=str(self.d / "tmp")),
                  mock.patch.object(tempfile, "tempdir", None),
                  mock.patch.object(QMessageBox, "warning")):
            self.avis = p.start()
            self.addCleanup(p.stop)

    def fenetre(self, pages=3, traits=3):
        nb = m.Notebook.create("Maths")
        for _ in range(pages - 1):
            nb.add_page()
        for p in nb.pages:
            p.strokes = [trait(100 + 15 * k) for k in range(traits)]
            p.dirty = True
        nb.save()
        w = principal.NotesWindow()
        w.resize(1180, 820)
        w.show()
        app.processEvents()
        self.addCleanup(w.deleteLater)
        self.addCleanup(lambda: w._export and w._export.annuler(attendre=True))
        return w

    def propre(self, *restent):
        self.assertEqual(sorted(f.name for f in (self.d / "sortie").iterdir()), sorted(restent))
        self.assertEqual([f.name for f in (self.d / "tmp").iterdir()], [])
        self.assertEqual(processus(self.d), [])

    def rouge(self, page, y):
        """Y a-t-il de l'encre à cette hauteur de la page du PDF exporté ?"""
        doc = principal.charger_pdf(self.pdf)
        img = principal.rendre_pdf(doc, page, 794, 1123)
        return img.pixelColor(200, y).green() < 120 and img.pixelColor(200, y).alpha() > 120


class PendantLExport(Base):
    def test_on_ecrit_pendant_l_export(self):
        """v1.20 : l'interface était bloquée du début à la fin de l'export."""
        w, battements = self.fenetre(60, 60), []
        horloge = QTimer(interval=5, timeout=lambda: battements.append(time.monotonic()))
        horloge.start()
        debut = time.monotonic()
        lancer(w, self.pdf)
        self.assertTrue(w.export_bandeau.isVisible())
        # un trait de plus au stylet, une page vidée, une page ajoutée : rien de tout ça n'est dans le PDF
        page = w.pages[0]
        page._press(QPointF(150, 800), .8)
        for i in range(40):
            page._move(QPointF(150 + 5 * i, 800), .8)
        page._release()
        w.nb.pages[1].strokes.clear()
        w.nb.pages[1].dirty = True
        w.nb.add_page()
        self.assertTrue(w.save())
        avancements = []
        w._export.avance.connect(avancements.append)
        attendre(w)
        duree = time.monotonic() - debut
        horloge.stop()
        trous = [b - a for a, b in zip([debut] + battements, battements + [time.monotonic()])]
        self.assertLess(max(trous), max(.25, duree / 3), f"interface bloquée {max(trous):.2f} s sur {duree:.2f} s")
        self.assertGreater(len(set(avancements)), 5)
        self.assertEqual(principal.charger_pdf(self.pdf).pageCount(), 60)
        self.assertFalse(self.rouge(0, round(800 / page.zoom)))
        self.assertTrue(self.rouge(1, 100))
        relu = m.Notebook.open(w.nb.path)
        self.assertEqual((len(relu.pages), len(relu.pages[0].strokes), len(relu.pages[1].strokes)), (61, 61, 0))
        self.assertIn("Exporté", w.statusBar().currentMessage())
        self.assertFalse(w.export_bandeau.isVisible())
        self.propre(self.pdf.name)

    def test_pdf_importe_infini_et_formule(self):
        """Le cahier figé rend le même PDF que le cahier ouvert : fond recopié tel quel, page infinie, formule."""
        w = self.fenetre(2)
        f = fab.fabriquer(self.d / "cours.pdf", [(595, 842, b"", None), (400, 300, b"/Rotate 90", None)])
        self.assertTrue(w.annoter_pdf(f))
        w.nb.pages[1].strokes = [trait(200)]
        w.nb.pages[1].dirty = True
        w.nb.pages[0].formulas = [m.Formula(r"\frac{a}{b}", 200, 500, 60)]
        infinie = w.nb.add_page(infinite=True)
        infinie.height = 3000
        infinie.strokes = [trait(100), trait(2500)]
        direct = self.d / "direct.pdf"
        self.assertTrue(principal.export_pdf(w.nb, direct, w.pdf_cache))
        exporter(w, self.pdf)
        self.assertNotIn("image", w.statusBar().currentMessage())
        a, b = principal.charger_pdf(direct), principal.charger_pdf(self.pdf)
        self.assertEqual((a.pageCount(), principal.tailles_pdf(a)), (b.pageCount(), principal.tailles_pdf(b)))
        for n in range(a.pageCount()):
            self.assertEqual(principal.rendre_pdf(a, n, 700, 900), principal.rendre_pdf(b, n, 700, 900), n)
        self.propre(self.pdf.name)

    def test_disque_du_cahier_plein_la_cle_usb_sauve_tout(self):
        """L'enregistrement échoue : l'export contient quand même ce qui est à l'écran, et reste à enregistrer."""
        w = self.fenetre()
        w.nb.pages[0].strokes.append(trait(900))
        w.nb.pages[0].dirty = True
        vrai = m.Notebook.save

        def plein(nb, *a, **k):
            if nb is w.nb:
                raise OSError(28, "plein")
            return vrai(nb, *a, **k)
        with mock.patch.object(m.Notebook, "save", plein):
            exporter(w, self.pdf)
        self.assertTrue(self.rouge(0, 900))
        self.assertTrue(w.nb.pages[0].dirty)

    def test_bandeau_lisible_en_demi_ecran(self):
        w = self.fenetre(40, 40)
        w.setStyleSheet(principal.build_style(principal.theme_tokens()))
        w.resize(768, 900)
        self.pdf = self.pdf.with_name("Un très long nom de cours de thermodynamique appliquée, chapitre 4.pdf")
        lancer(w, self.pdf)
        QTest.qWait(80)
        sortie = io.StringIO()
        with contextlib.redirect_stderr(sortie):
            principal._smoky_ui().defauts_widgets(w)
        if os.environ.get("SMOKY_NOTES_CAPTURE_EXPORT"):
            w.grab().save(os.environ["SMOKY_NOTES_CAPTURE_EXPORT"])
        self.assertEqual([x for x in sortie.getvalue().splitlines() if "Annuler" in x or "Export" in x], [])
        self.assertGreaterEqual(min(w.export_annuler.width(), w.export_annuler.height()), 44)
        lancer(w, self.d / "sortie/autre.pdf")
        self.assertIn("déjà", w.statusBar().currentMessage())
        attendre(w)
        self.propre(self.pdf.name)


class Interrompu(Base):
    def en_cours(self, pages=60, traits=60):
        w = self.fenetre(pages, traits)
        self.pdf.write_text("ancien")
        lancer(w, self.pdf)
        fin = time.monotonic() + 30
        while w._export is not None and w.export_avance.value() < 5 and time.monotonic() < fin:
            QTest.qWait(5)
        self.assertIsNotNone(w._export, "fini trop tôt pour ce test")
        self.assertGreater(len(list((self.d / "sortie").iterdir())), 1)         # le brouillon est là
        return w

    def test_annuler(self):
        w = self.en_cours()
        t = time.monotonic()
        w.export_annuler.click()
        attendre(w, 5)
        self.assertLess(time.monotonic() - t, 1.5)
        self.assertEqual(self.pdf.read_text(), "ancien")
        self.assertIn("annulé", w.statusBar().currentMessage())
        self.assertFalse(self.avis.called)
        self.propre(self.pdf.name)
        exporter(w, self.pdf)                                   # et on peut recommencer
        self.assertTrue(self.pdf.read_bytes().startswith(b"%PDF"))

    def test_processus_tue(self):
        w = self.en_cours()
        os.kill(w._export.proc.processId(), signal.SIGKILL)
        attendre(w, 5)
        self.assertTrue(self.avis.called)
        self.assertEqual(self.pdf.read_text(), "ancien")
        self.propre(self.pdf.name)

    def test_disque_plein(self):
        """Limite de taille de fichier, héritée par le processus : ses écritures échouent vraiment."""
        w = self.fenetre(30, 60)
        self.pdf.write_text("ancien")
        avant = resource.getrlimit(resource.RLIMIT_FSIZE)
        resource.setrlimit(resource.RLIMIT_FSIZE, (60_000, avant[1]))
        try:
            lancer(w, self.pdf)
        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE, avant)
        attendre(w)
        self.assertIn("exporté", self.avis.call_args[0][2])
        self.assertEqual(self.pdf.read_text(), "ancien")
        self.propre(self.pdf.name)

    def test_cahier_disparu(self):
        """Jamais un PDF au fond blanc annoncé réussi."""
        w = self.fenetre(1)
        self.assertTrue(w.annoter_pdf(fab.fabriquer(self.d / "cours.pdf", [(595, 842, b"", None)])))
        lancer(w, self.pdf)
        shutil.rmtree(w.nb.path)
        attendre(w)
        self.assertTrue(self.avis.called)
        self.propre()

    def test_fermer_pendant_l_export(self):
        w = self.en_cours()

        def repondre(texte):
            def choisir(q):
                q._choix = next(b for b in q.buttons() if texte in b.text())
            return (mock.patch.object(QMessageBox, "exec", choisir),
                    mock.patch.object(QMessageBox, "clickedButton", lambda q: q._choix))
        a, b = repondre("Continuer")
        with a, b:
            self.assertFalse(w.close())
        self.assertIsNotNone(w._export)
        a, b = repondre("Fermer")
        with a, b:
            self.assertTrue(w.close())
        self.assertIsNone(w._export)
        self.assertEqual(self.pdf.read_text(), "ancien")
        self.propre(self.pdf.name)

    def test_appli_tuee(self):
        """Notes tué net : l'export s'arrête de lui-même et efface son brouillon."""
        w = self.fenetre(60, 60)
        w.close()
        code = f"""
import os, sys
sys.path[:0] = {[LIB, str(Path(__file__).resolve().parent)]!r}
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
app = QApplication([])
from exporter import lancer
from smoky_notes import main as principal
w = principal.NotesWindow()
lancer(w, {str(self.pdf)!r})
w._export.avance.connect(lambda n: n >= 5 and os.kill(os.getpid(), 9))
QTimer.singleShot(30000, lambda: os._exit(3))
app.exec()
"""
        r = subprocess.run([sys.executable, "-c", code], env={**os.environ, "SMOKY_MULTI_INSTANCE": "1"}, timeout=60)
        self.assertEqual(r.returncode, -9)
        fin = time.monotonic() + 10
        while (processus(self.d) or any((self.d / "tmp").iterdir())) and time.monotonic() < fin:
            time.sleep(.05)
        self.propre()


if __name__ == "__main__":
    unittest.main()
