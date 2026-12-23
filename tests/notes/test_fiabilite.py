"""SMOKY NOTES, fiabilité (audit v1.18) : coupure pendant un enregistrement, page abîmée, disque plein, export raté.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import etat_a_part  # noqa: E402,F401
sys.path.insert(0, os.environ.get("SMOKY_NOTES_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-notes")))
from PySide6.QtWidgets import QApplication, QInputDialog, QFileDialog, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])
from smoky_notes import main as principal, model as m  # noqa: E402

PLEIN = OSError(28, "Aucun espace disponible")


def trait(y):
    return m.Stroke("stylo", "auto", 2.6, [(100 + 9 * i, y, .5) for i in range(40)])


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name) / "notes"
        p = mock.patch.dict(os.environ, SMOKY_NOTES_DIR=str(self.root), XDG_STATE_HOME=str(Path(t.name) / "etat"))
        p.start()
        self.addCleanup(p.stop)

    def cahier(self, nom="Maths", enregistrements=2):
        nb = m.Notebook.create(nom)
        nb.pages[0].strokes = [trait(120)]
        for _ in range(enregistrements):
            nb.pages[0].dirty = True
            nb.save()
        return nb, nb.path / f"page-{nb.pages[0].id}.json"


class Fichier(Base):
    def test_donnees_sur_le_disque_avant_le_renommage(self):
        nb, page = self.cahier()
        ordre, vrai_fsync, vrai_replace = [], os.fsync, Path.replace
        with mock.patch("os.fsync", lambda fd: (ordre.append("fsync"), vrai_fsync(fd))[1]), \
             mock.patch.object(Path, "replace", lambda s, c: (ordre.append(s.name), vrai_replace(s, c))[1]):
            nb.pages[0].dirty = True
            nb.save()
        self.assertIn("fsync", ordre)
        self.assertLess(ordre.index("fsync"), ordre.index(page.name + ".tmp"))

    def test_page_abimee_jamais_ecrasee(self):
        """Page et copie illisibles : ouverte blanche, puis écrasée au premier trait. Les restes doivent survivre."""
        nb, page = self.cahier()
        reste = page.read_text()[:200]
        page.write_text(reste)
        page.with_suffix(".json.bak").write_text("")
        nb = m.Notebook.open(nb.path)
        self.assertEqual(nb.pages[0].strokes, [])
        nb.pages[0].strokes.append(trait(300))
        nb.pages[0].dirty = True
        nb.save()
        self.assertIn(reste, [f.read_text() for f in nb.path.iterdir() if ".abime" in f.name])
        self.assertEqual(len(m.Notebook.open(nb.path).pages[0].strokes), 1)

    def test_la_bonne_copie_n_est_pas_remplacee_par_la_page_abimee(self):
        nb, page = self.cahier()
        page.write_text("{")
        nb = m.Notebook.open(nb.path)
        self.assertEqual(len(nb.pages[0].strokes), 1)
        nb.pages[0].dirty = True
        nb.save()
        self.assertEqual(len(json.loads(page.with_suffix(".json.bak").read_text())["strokes"]) if
                         page.with_suffix(".json.bak").exists() else 1, 1)
        self.assertEqual(len(m.Notebook.open(nb.path).pages[0].strokes), 1)

    def test_page_lisible_mais_inattendue(self):
        nb, page = self.cahier()
        for contenu in ("[]", "null", '{"strokes": 3}', '{"strokes": ["x"]}', '{"strokes": [{"w": "large"}]}'):
            page.write_text(contenu)
            self.assertEqual(len(m.Notebook.open(nb.path).pages[0].strokes), 1, contenu)       # repris de la copie

    def test_page_sur_un_secteur_defectueux(self):
        nb, page = self.cahier()
        vrai = Path.read_text

        def lire(f, *a, **k):
            if f == page:
                raise OSError(5, "Erreur d'entrée/sortie")
            return vrai(f, *a, **k)
        with mock.patch.object(Path, "read_text", lire):
            self.assertEqual(len(m.Notebook.open(nb.path).pages[0].strokes), 1)

    def test_liste_de_pages_inattendue(self):
        nb, _ = self.cahier()
        for contenu in ('{"pages": 3}', '{"pages": ["x"]}', '{"pages": [{"bg": "lignes"}]}'):
            (nb.path / "notebook.json").write_text(contenu)
            self.assertEqual(len(m.Notebook.open(nb.path).pages), 1, contenu)


class Fenetre(Base):
    def fenetre(self):
        win = principal.NotesWindow()
        self.addCleanup(win.close)
        return win

    def test_nouveau_cahier_disque_plein(self):
        self.cahier()
        win = self.fenetre()
        with mock.patch.object(QInputDialog, "getText", return_value=("Physique", True)), \
             mock.patch.object(QMessageBox, "warning") as avis, \
             mock.patch.object(m.Notebook, "create", side_effect=PLEIN):
            win.new_notebook()
        self.assertTrue(avis.called)
        self.assertEqual(win.nb.name, "Maths")

    def test_nom_trop_long(self):
        """ext4 et btrfs : 255 octets par nom ; un titre collé plus long faisait échouer la création."""
        self.assertTrue(m.Notebook.create("é" * 200).path.is_dir())

    def test_renommer_disque_plein(self):
        self.cahier()
        win = self.fenetre()
        with mock.patch.object(QInputDialog, "getText", return_value=("Physique", True)), \
             mock.patch.object(QMessageBox, "warning") as avis, \
             mock.patch.object(m.Notebook, "save", side_effect=PLEIN):
            win.rename_notebook(win.nb.path)
        self.assertTrue(avis.called)
        self.assertEqual(win.nb.name, "Maths")

    def test_export_rate_jamais_annonce_reussi(self):
        self.cahier()
        win = self.fenetre()
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.root / "absent/cours.pdf"), "")), \
             mock.patch.object(QMessageBox, "warning") as avis:
            win.export()
        self.assertTrue(avis.called)
        self.assertNotIn("Exporté", win.statusBar().currentMessage())

    def test_export_coupe_garde_l_ancien_pdf(self):
        self.cahier()
        win, pdf = self.fenetre(), self.root / "cours.pdf"
        pdf.write_text("ancien")
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(pdf), "")), \
             mock.patch.object(QMessageBox, "warning") as avis, \
             mock.patch.object(principal, "_dessiner_contenu", side_effect=PLEIN):
            try:
                win.export()
            except OSError:
                pass
        self.assertEqual(pdf.read_text(), "ancien")
        self.assertTrue(avis.called)
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(pdf), "")):
            win.export()
        self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))
        self.assertEqual([f.name for f in self.root.iterdir() if ".export" in f.name], [])


if __name__ == "__main__":
    unittest.main()
