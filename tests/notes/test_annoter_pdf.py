"""Le parcours d'un cours reçu en PDF : « Annoter dans Notes » (Fichiers ou ligne de commande), cahier retrouvé, écriture
au stylet, enregistrement, export qui garde le fond d'origine ; PDF protégés, abîmés, énormes.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import base64, configparser, hashlib, json, os, shutil, subprocess, sys, tempfile, time, unittest, zlib
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import etat_a_part  # noqa: E402,F401
from exporter import attendre  # noqa: E402
LIB = Path(os.environ.get("SMOKY_NOTES_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-notes")))
sys.path.insert(0, str(LIB))
from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (QImage, QInputDevice, QPageSize, QPainter, QPdfWriter, QPointingDevice,  # noqa: E402
                           QTabletEvent)
from PySide6.QtPdf import QPdfDocument  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])
import fabrique_pdf as fab  # noqa: E402
from smoky_notes import main as principal, model as m, pdf_vecteur as vec  # noqa: E402

VARIEES = [(595, 842, b"", None), (960, 540, b"", None), (612, 792, b"/Rotate 90", None), (612, 792, b"/Rotate 180", None),
           (500, 700, b"/Rotate 270", None),
           (600, 800, b"/CropBox [100 200 500 700]", fab.page_texte("Page 6 du cours", 600, 800, 150, 600)),
           (400, 400, b"/MediaBox [-200 -200 200 200] /Rotate 90", b"1 0 0 rg -150 100 50 50 re f")]


def trait(x0, y0, x1, y1, n=30, couleur="#ff0000", largeur=8.0):
    return m.Stroke("stylo", couleur, largeur, [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n, .6) for i in range(n + 1)])


def ouvrir(f):
    d = QPdfDocument(None)
    d.load(str(f))
    return d


def image(d, n, largeur=600):
    t = d.pagePointSize(n)
    fond = principal.rendre_pdf(d, n, largeur, round(largeur * t.height() / t.width()))
    img = QImage(fond.size(), QImage.Format_RGB32)
    img.fill(Qt.white)
    p = QPainter(img)
    p.drawImage(0, 0, fond)
    p.end()
    return img


def rouge(img, x, y):
    c = img.pixelColor(round(x), round(y))
    return c.red() > 180 and c.green() < 90 and c.blue() < 90


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name).resolve()
        self.notes, self.cours = self.d / "notes", self.d / "Téléchargements"
        self.cours.mkdir()
        p = mock.patch.dict(os.environ, SMOKY_NOTES_DIR=str(self.notes), XDG_STATE_HOME=str(self.d / "etat"))
        p.start()
        self.addCleanup(p.stop)
        self.avis = []
        p = mock.patch.object(QMessageBox, "exec", lambda q: self.avis.append(q.text()))
        p.start()
        self.addCleanup(p.stop)

    def fenetre(self):
        w = principal.NotesWindow()
        w.resize(1180, 820)
        w.show()
        QTest.qWait(60)
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.close)
        return w

    def cahier(self, f):
        d = principal.charger_pdf(f)
        nb = m.Notebook.create("Cours")
        nb.import_pdf_file(f, d.pageCount(), tailles=principal.tailles_pdf(d))
        nb.save()
        return nb


class Cahier(Base):
    def test_ouvrir_ecrire_rouvrir(self):
        """Le PDF devient un cahier à ses proportions ; rouvert (même renommé ou déplacé), c'est le même cahier, avec
        l'écriture ; l'original ne change pas d'un octet."""
        f = fab.fabriquer(self.cours / "Thermo <b>1.pdf", VARIEES)
        avant = hashlib.sha256(f.read_bytes()).hexdigest()
        w = self.fenetre()
        self.assertTrue(w.annoter_pdf(f))
        nb = w.nb
        self.assertEqual((nb.name, len(nb.pages)), ("Thermo <b>1", 7))
        self.assertEqual([round(p.height) for p in nb.pages], [1124, 447, 614, 1028, 567, 992, 794])
        self.assertEqual([int(100 * x.height() / x.width() + .4) / 100 for x in w.pages[:3]], [1.41, .56, .77])
        nb.pages[1].strokes.append(trait(100, 100, 400, 100))
        nb.pages[1].dirty = True
        w.annoter_pdf(f)                                       # déjà ouvert : rien ne bouge
        self.assertIs(w.nb, nb)
        copie = self.cours / "copie.pdf"
        shutil.copy(f, copie)
        w.open_notebook(m.Notebook.create("Autre").path)
        n = len(m.list_notebooks())
        w.annoter_pdf(copie)
        self.assertEqual((w.nb.path, len(w.nb.pages[1].strokes), len(m.list_notebooks())), (nb.path, 1, n))
        self.assertEqual(hashlib.sha256(f.read_bytes()).hexdigest(), avant)
        # nouvelle version du cours, même nom de fichier : un autre cahier, reconnaissable
        fab.fabriquer(f, VARIEES[:2])
        w.annoter_pdf(f)
        self.assertEqual((w.nb.name, len(w.nb.pages)), ("Thermo <b>1 (2)", 2))
        self.assertEqual(self.avis, [])

    def test_source_dont_les_pages_sont_parties(self):
        f = fab.fabriquer(self.cours / "a.pdf", VARIEES[:1])
        nb = self.cahier(f)
        self.assertEqual(m.cahier_du_pdf(f), nb.path)
        nb.add_page("lignes")
        nb.pages.pop(0)
        nb.save()
        self.assertIsNone(m.cahier_du_pdf(f))

    def test_ecriture_au_stylet_enregistree_seule(self):
        w = self.fenetre()
        w.save_timer.setInterval(50)
        w.annoter_pdf(fab.fabriquer(self.cours / "a.pdf", VARIEES[1:2]))
        pen = QPointingDevice("stylet", 7, QInputDevice.DeviceType.Stylus, QPointingDevice.PointerType.Pen,
                              QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)
        page = w.pages[0]
        for i in range(12):
            t = (QTabletEvent.Type.TabletPress if i == 0 else QTabletEvent.Type.TabletRelease if i == 11
                 else QTabletEvent.Type.TabletMove)
            pos = QPointF(80 + 20 * i, 120)
            QApplication.sendEvent(page, QTabletEvent(t, pen, pos, QPointF(page.mapToGlobal(pos.toPoint())), .2 + .06 * i, 0., 0.,
                                                      0., 0., 0., Qt.NoModifier, Qt.LeftButton,
                                                      Qt.LeftButton if i < 11 else Qt.NoButton))
        QTest.qWait(250)
        lu = m.Notebook.open(w.nb.path).pages[0]
        self.assertEqual(len(lu.strokes), 1)
        self.assertLess(lu.strokes[0].points[0][2], lu.strokes[0].points[-1][2])
        self.assertAlmostEqual(lu.height, 446.6, delta=.2)

    def test_retour_arriere_ostree(self):
        """v1.11 ouvre le cahier (traits intacts) et le réécrit ; les proportions, dans un fichier à part, survivent."""
        nb = self.cahier(fab.fabriquer(self.cours / "a.pdf", VARIEES[:3]))
        nb.pages[1].strokes.append(trait(100, 100, 400, 100))
        nb.pages[1].dirty = True
        nb.save()
        vieux = Path(__file__).with_name("anciens") / "model_v1_11.py"
        import importlib.util
        s = importlib.util.spec_from_file_location("ancien_modele", vieux)
        ancien = importlib.util.module_from_spec(s)
        sys.modules["ancien_modele"] = ancien
        s.loader.exec_module(ancien)
        a = ancien.Notebook.open(nb.path)
        self.assertEqual([len(p.strokes) for p in a.pages], [0, 1, 0])
        a.save(only_dirty=False)
        lu = m.Notebook.open(nb.path)
        self.assertEqual([round(p.height) for p in lu.pages], [1124, 447, 614])
        self.assertEqual(lu.sources["source-1.pdf"]["nom"], "a.pdf")

    def test_ancien_cahier_etire(self):
        """Cahier importé avant la v1.20 : page annotée inchangée à l'écran, page vierge remise à ses proportions."""
        nb = self.cahier(fab.fabriquer(self.cours / "a.pdf", VARIEES[:3]))
        nb.pages[1].strokes.append(trait(0, 561.5, 794, 561.5))
        nb.pages[1].dirty = True
        nb.save()
        (nb.path / "pdf.json").unlink()
        w = self.fenetre()
        w.open_notebook(nb.path)
        self.assertEqual([round(p.height) for p in w.nb.pages], [1124, 1123, 614])
        out = self.d / "x.pdf"
        self.assertTrue(principal.export_pdf(w.nb, out, w.pdf_cache))
        img = image(ouvrir(out), 1)                             # exportée en 16:9, le trait toujours à mi-hauteur
        self.assertAlmostEqual(img.height() / img.width(), 540 / 960, places=2)
        self.assertTrue(rouge(img, 300, img.height() / 2))

    def test_pdf_json_abime(self):
        nb = self.cahier(fab.fabriquer(self.cours / "a.pdf", VARIEES[:2]))
        for contenu in ("{", "[]", '{"pages": {"x": 3}}', '{"pages": {"%s": {"l": 1e999, "h": -4}}}' % nb.pages[0].id):
            (nb.path / "pdf.json").write_text(contenu)
            (nb.path / "pdf.json.bak").unlink(missing_ok=True)
            lu = m.Notebook.open(nb.path)
            self.assertEqual([p.height for p in lu.pages], [m.PAGE_H] * 2, contenu)
            lu.save()


class Refus(Base):
    def test_raisons_claires_et_rien_ne_reste(self):
        w = self.fenetre()
        n, ouvert = len(m.list_notebooks()), w.nb.path
        bon = fab.fabriquer(self.cours / "bon.pdf", VARIEES).read_bytes()
        cas = {"protégé.pdf": (base64.b64decode(fab.CHIFFRE), "mot de passe"), "vide.pdf": (b"", "abîmé"),
               "image.pdf": (b"\x89PNG" * 50, "abîmé"), "coupé.pdf": (bon[:200], "abîmé")}
        for nom, (octets, attendu) in cas.items():
            (self.cours / nom).write_bytes(octets)
            self.assertFalse(w.annoter_pdf(self.cours / nom), nom)
            self.assertIn(attendu, self.avis[-1], nom)
            self.assertIn(nom, self.avis[-1])
        self.assertFalse(w.annoter_pdf(self.cours / "absent.pdf"))
        self.assertIn("n'existe plus", self.avis[-1])
        self.assertFalse(w.annoter_pdf(self.cours))              # un dossier
        with mock.patch.object(principal, "PAGES_MAX", 3):
            self.assertFalse(w.annoter_pdf(fab.fabriquer(self.cours / "long.pdf", VARIEES)))
        self.assertIn("7 pages", self.avis[-1])
        self.assertEqual((len(m.list_notebooks()), w.nb.path), (n, ouvert))

    def test_disque_plein_pendant_la_copie(self):
        w = self.fenetre()
        n = sorted(self.notes.iterdir())
        f = fab.fabriquer(self.cours / "a.pdf", VARIEES)
        with mock.patch.object(m, "copier", side_effect=OSError(28, "plein")), \
             mock.patch.object(QMessageBox, "warning", lambda *a: self.avis.append(a[2])):
            self.assertFalse(w.annoter_pdf(f))
        self.assertIn("plus assez de place", self.avis[-1])
        self.assertEqual(sorted(self.notes.iterdir()), n)

    def test_copie_sans_copy_file_range(self):
        f = fab.fabriquer(self.cours / "a.pdf", VARIEES)
        with mock.patch("os.copy_file_range", side_effect=OSError(18, "autre disque")):
            m.copier(f, self.d / "b.pdf")
        self.assertEqual((self.d / "b.pdf").read_bytes(), f.read_bytes())


class Export(Base):
    def exporter(self, nb, net=True):
        out = self.d / "export.pdf"
        self.assertIs(principal.export_pdf(nb, out, principal.PdfCache()), net)
        self.assertEqual([f.name for f in self.d.iterdir() if ".export-" in f.name], [])
        return out

    def test_fond_recopie_et_ecriture_a_sa_place(self):
        """Pages tournées, recadrées, en paysage : texte d'origine toujours là, trait rouge là où il a été écrit."""
        for moderne in (False, True):
            f = fab.fabriquer(self.cours / f"{moderne}.pdf", VARIEES, moderne=moderne)
            nb = self.cahier(f)
            for p in nb.pages:
                p.strokes = [trait(200, 300, 600, 300)]
            d, origine = ouvrir(self.exporter(nb)), ouvrir(f)
            self.assertEqual(d.pageCount(), 7)
            for i in range(7):
                with self.subTest(moderne=moderne, page=i + 1):
                    self.assertEqual(d.pagePointSize(i), origine.pagePointSize(i))
                    self.assertEqual(d.getAllText(i).text(), origine.getAllText(i).text())
                    img, k = image(d, i), 600 / m.PAGE_W
                    self.assertTrue(rouge(img, 210 * k, 300 * k) and rouge(img, 590 * k, 300 * k))
                    self.assertFalse(rouge(img, 180 * k, 300 * k) or rouge(img, 400 * k, 320 * k))
            self.assertLess((self.d / "export.pdf").stat().st_size, 60_000)     # 7 fonds en image : plus de 200 Ko
            self.assertNotIn(b"/Subtype /Image", (self.d / "export.pdf").read_bytes())

    def test_pages_melangees_et_supprimees(self):
        """Ordre du cahier, page lignée et page infinie au milieu ; une page supprimée ne laisse rien dans le fichier."""
        pages = [(595, 842, b"", None) for _ in range(4)]
        pages[2] = (595, 842, b"", fab.page_texte("SECRET", 595, 842))
        nb = self.cahier(fab.fabriquer(self.cours / "a.pdf", pages, moderne=True))
        nb.pages.pop(2)
        nb.pages.insert(1, nb.pages.pop())
        nb.pages[0].strokes = [trait(200, 300, 600, 300)]
        nb.add_page("lignes", 1)
        inf = nb.add_page("quadrillage", 2, infinite=True)
        inf.strokes = [trait(100, y, 300, y) for y in range(100, 2400, 60)]
        inf.grow_to(300, 2400)
        d = ouvrir(self.exporter(nb))
        textes = [d.getAllText(i).text().strip() for i in range(d.pageCount())]
        self.assertEqual(textes, ["Page 1 du cours", "", "", "", "", "Page 4 du cours", "Page 2 du cours"])
        relu = vec.Lecteur(self.d / "export.pdf")
        self.addCleanup(relu.fermer)
        for n in relu.places:
            o = relu.objet(n) if relu.places[n] else None
            if type(o) is vec.Flux and o.dico.get(b"Filter") == b"FlateDecode" and b"Length1" not in o.dico:
                self.assertNotIn(b"SECRET", vec.decompresser(relu.octets(o)))

    def test_pression_et_surligneur(self):
        """Épaisseur selon la pression, et texte lisible sous le surligneur."""
        nb = self.cahier(fab.fabriquer(self.cours / "a.pdf", VARIEES[:1]))
        nb.pages[0].strokes = [m.Stroke("stylo", "#ff0000", 12.0, [(100 + 6 * i, 600, i / 100) for i in range(101)]),
                               m.Stroke("surligneur", "#ffe14d", 30.0, [(40, 109, .5), (250, 109, .5)])]
        img = image(ouvrir(self.exporter(nb)), 0, 794)
        epais = lambda x: sum(rouge(img, x, y) for y in range(580, 620))
        self.assertGreater(epais(680), 2 * epais(130))
        zone = [img.pixelColor(x, y) for x in range(50, 200) for y in range(100, 118)]
        self.assertTrue(any(c.lightness() < 90 for c in zone), "texte caché par le surligneur")
        self.assertTrue(any(c.blue() < 215 < c.red() for c in zone), "surligneur absent")

    def test_liens_sommaire_et_champs(self):
        plus = (b"/Annots [<</Type/Annot/Subtype/Link/Rect[10 10 90 40]/Border[0 0 0]/Dest[8 0 R /Fit]>>"
                b"<</Type/Annot/Subtype/Link/Rect[10 50 90 80]/A<</S/URI/URI(https://example.org)>>>>]")
        f = fab.fabriquer(self.cours / "a.pdf", [(595, 842, plus, None), *VARIEES[:2]], moderne=True,
                          extra_racine=b"/PageMode/UseOutlines /Outlines <</Type/Outlines/Count 0>> /Names<</JavaScript 3 0 R>>")
        nb = self.cahier(f)
        nb.pages.insert(0, nb.pages.pop())
        nb.pages[1].strokes = [trait(200, 300, 600, 300)]
        lu = vec.Lecteur(self.exporter(nb))
        self.addCleanup(lu.fermer)
        self.assertIn(b"Outlines", lu.racine)
        self.assertNotIn(b"Names", lu.racine)
        liens = [lu.voir(a) for a in lu.voir(lu.pages[1][b"Annots"])]
        self.assertEqual(lu.voir(liens[1][b"A"])[b"URI"], b"(https://example.org)")
        self.assertEqual(liens[0][b"Dest"][0][0], lu.numeros[0])        # la 3e page du cours est devenue la 1re

    def test_restreint_et_abime_en_image(self):
        """PDF chiffré sans mot de passe d'ouverture, ou structure réparée par le lecteur : fond en image, jamais d'échec."""
        bon = fab.fabriquer(self.cours / "bon.pdf", VARIEES[:2]).read_bytes()
        for nom, octets in (("restreint", base64.b64decode(fab.RESTREINT)),
                            ("repare", bon.replace(b"startxref\n", b"startxref\n9"))):
            f = self.cours / f"{nom}.pdf"
            f.write_bytes(octets)
            nb = self.cahier(f)
            nb.pages[0].strokes = [trait(200, 300, 600, 300)]
            with self.subTest(nom):
                img = image(ouvrir(self.exporter(nb, net=False)), 0)
                self.assertTrue(rouge(img, 300, 300 * 600 / 794))
                h = nb.pages[0].height * 600 / 794
                c = img.pixelColor(round(600 * 50 / (300 if nom == "restreint" else 595)),
                                   round(32 * 600 / (300 if nom == "restreint" else 595)))
                self.assertGreater(c.blue(), c.red() + 60)              # le pavé bleu du fond
                self.assertAlmostEqual(img.height(), h, delta=2)

    def test_recopie_fausse_detectee(self):
        """Si la recopie perdait le fond, la relecture le verrait et l'export serait refait en image."""
        nb = self.cahier(fab.fabriquer(self.cours / "a.pdf", VARIEES))
        nb.pages[0].strokes = [trait(200, 300, 600, 300)]
        for faux in ("fond", "ecriture"):
            def poser(e, src, page, qt, dessin, k, vrai=vec._poser):
                if faux == "ecriture":
                    return b""
                page[b"Contents"] = vec.NUL
                return vrai(e, src, page, qt, dessin, k)
            with self.subTest(faux), mock.patch.object(vec, "_poser", poser):
                self.exporter(nb, net=False)

    def test_structures_hostiles(self):
        """Boucles, profondeur, longueurs fausses, octets changés au hasard : refus propre, vite, jamais d'autre erreur."""
        import random
        bases = [fab.fabriquer(self.cours / f"{k}.pdf", VARIEES, moderne=bool(k)).read_bytes() for k in (0, 1)]
        f = self.cours / "x.pdf"
        cas = [bases[0].replace(b"/Kids [4 0 R", b"/Kids [2 0 R"), b"%PDF-1.4\n" + b"[" * 100_000 + b"\nstartxref\n9\n%%EOF",
               bases[0].replace(b"trailer\n<<", b"trailer\n<</Prev %d" % bases[0].rindex(b"xref\n0"))]
        alea = random.Random(20)
        for _ in range(300):
            b = bytearray(alea.choice(bases))
            for _ in range(alea.choice((1, 3, 12))):
                b[alea.randrange(len(b))] = alea.randrange(256)
            cas.append(bytes(b))
        t, refus = time.monotonic(), 0
        for octets in cas:
            f.write_bytes(octets)
            try:
                lu = vec.Lecteur(f)
                try:
                    vec.assembler(self.cours / "0.pdf", [(lu, i % len(lu.pages), True) for i in range(7)], self.d / "y.pdf", "t", "t")
                finally:
                    lu.fermer()
            except vec.NonPris:
                refus += 1
        self.assertGreater(refus, 30)
        self.assertLess(time.monotonic() - t, 60)

    def test_bombes(self):
        """Petits fichiers qui demandaient des Go de mémoire ou de disque, ou figeaient la fenêtre : refus rapide et sobre."""
        def numeroter(objets, racine=b"/Root 1 0 R"):
            b, ou = bytearray(b"%PDF-1.7\n"), {}
            for n, o in objets:
                ou[n] = len(b)
                b += b"%d 0 obj\n" % n + o + b"\nendobj\n"
            k = len(b)
            b += b"xref\n" + b"".join(b"%d 1\n%010d 00000 n \n" % x for x in ou.items())
            return bytes(b + b"trailer\n<</Size %d%s>>\nstartxref\n%d\n%%%%EOF\n" % (len(ou), racine, k))

        def flux(dico, clair):
            z = zlib.compress(clair, 9)
            return b"<<%s/Filter/FlateDecode/Length %d>>\nstream\n" % (dico, len(z)) + z + b"\nendstream"

        tete = b"%PDF-1.7\n"
        annonces = (tete + b"1 0 obj\n" + flux(b"/Type/XRef/Size 16777216/W[0 1 0]/Root 2 0 R", bytes(16 << 20))
                    + b"\nendobj\nstartxref\n%d\n%%%%EOF" % len(tete))
        # 40 flux d'objets de 15 Mo : un par page, tous gardés en mémoire
        n, bourre = 40, b" " * (15 << 20)
        page = b"<</Type/Page/MediaBox[0 0 9 9]>>"
        table = b"\0" * 7 + b"".join(b"\2" + (1000 + i).to_bytes(4, "big") + b"\0\0" for i in range(n))
        b, ou = bytearray(tete), {}
        for num, o in ([(500, b"<</Type/Catalog/Pages 501 0 R>>"),
                        (501, b"<</Type/Pages/Kids[" + b" ".join(b"%d 0 R" % (i + 1) for i in range(n)) + b"]>>")]
                       + [(1000 + i, flux(b"/Type/ObjStm/N 1/First 8", (b"%d 0" % (i + 1)).ljust(8) + page + bourre)) for i in range(n)]):
            ou[num] = len(b)
            b += b"%d 0 obj\n" % num + o + b"\nendobj\n"
        ou[2000] = k = len(b)
        ligne = lambda num: b"\1" + ou[num].to_bytes(4, "big") + b"\0\0"
        table += ligne(500) + ligne(501) + b"".join(ligne(1000 + i) for i in range(n))
        b += b"2000 0 obj\n" + flux(b"/Type/XRef/Size 2001/W[1 4 2]/Index[0 %d 500 2 1000 %d]/Root 500 0 R" % (n + 1, n), table)
        paquets = bytes(b + b"\nendobj\nstartxref\n%d\n%%%%EOF" % k)
        # ressources écrites une fois dans l'arbre, héritées par 2 000 pages : 200 Ko → 400 Mo recopiés
        n = 2000
        heritage = numeroter([(1, b"<</Type/Catalog/Pages 2 0 R>>"),
                              (2, b"<</Type/Pages/MediaBox[0 0 9 9]/Resources<</X[" + b"0 " * 100_000 + b"]>>/Kids["
                               + b" ".join(b"%d 0 R" % (3 + i) for i in range(n)) + b"]>>")]
                             + [(3 + i, b"<</Type/Page>>") for i in range(n)])
        # chaque flux contient tous les suivants : 0,5 Mo → des centaines de Mo
        n, corps, fin = 2000, [], b"\nendstream\nendobj\n"
        reste = b"x" * 300_000 + fin
        for i in range(n):
            d = b"%d 0 obj\n<</Length %010d>>\nstream\n" % (n + 3 - i, sum(map(len, corps)) + len(reste) - len(fin))
            corps.insert(0, d)
        debut = tete + b"".join(corps) + reste
        objets = [(1, b"<</Type/Catalog/Pages 2 0 R>>"), (2, b"<</Type/Pages/Kids[3 0 R]>>"),
                  (3, b"<</Type/Page/MediaBox[0 0 9 9]/X[" + b" ".join(b"%d 0 R" % (4 + i) for i in range(n)) + b"]>>")]
        b, ou = bytearray(debut), {}
        p = len(tete)
        for i, d in enumerate(corps):
            ou[4 + i], p = p, p + len(d)
        for num, o in objets:
            ou[num] = len(b)
            b += b"%d 0 obj\n" % num + o + b"\nendobj\n"
        k = len(b)
        b += b"xref\n" + b"".join(b"%d 1\n%010d 00000 n \n" % x for x in ou.items())
        recouvre = bytes(b + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (n + 4, k))
        commentaires = tete + b"%\n" * 5_000_000 + b"startxref\n9\n%%EOF"
        code = """if 1:
            import resource, sys
            sys.path.insert(0, sys.argv[1])
            from smoky_notes import pdf_vecteur as vec
            r = "recopié"
            try:
                lu = vec.Lecteur(sys.argv[2])
                e = vec.Ecrivain(sys.argv[3])
                for p in lu.pages:
                    e.objet(e.reserver(), e.texte(lu, p))
                    e.recopier()
            except vec.NonPris as x:
                r = str(x)
            print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, r)"""
        for nom, octets in (("annonces", annonces), ("paquets", paquets), ("héritage", heritage), ("recouvrement", recouvre),
                            ("commentaires", commentaires)):
            with self.subTest(nom):
                f, sortie = self.cours / "bombe.pdf", self.d / "z.pdf"
                f.write_bytes(octets)
                self.assertLess(len(octets), 12_000_000)
                sortie.unlink(missing_ok=True)
                r = subprocess.run([sys.executable, "-c", code, str(LIB), str(f), str(sortie)],
                                   capture_output=True, text=True, timeout=60)
                mo, _, raison = r.stdout.strip().partition(" ")
                self.assertNotEqual(raison, "recopié", r.stderr[-500:])
                self.assertIn(raison, ("trop d'objets", "document démesuré", "flux qui se recouvrent", "objet introuvable à sa place"))
                self.assertLess(int(mo), 500, raison)
                self.assertLess(sortie.stat().st_size if sortie.exists() else 0, 100_000_000)

    def test_l_original_jamais_ecrase(self):
        w = self.fenetre()
        f = fab.fabriquer(self.cours / "cours.pdf", VARIEES)
        w.annoter_pdf(f)
        w.nb.pages[0].strokes = [trait(200, 300, 600, 300)]
        w.nb.pages[0].dirty = True
        avant, propose = f.read_bytes(), []
        lien = self.d / "lien.pdf"
        lien.symlink_to(f)
        for choix in (f, lien, w.nb.path / "source-1.pdf"):
            with mock.patch.object(QFileDialog, "getSaveFileName", lambda *a: (propose.append(a[2]), (str(choix), ""))[1]):
                w.export()
            self.assertIn("jamais", self.avis.pop())
        self.assertEqual(propose[0], str(self.cours / "cours (annoté).pdf"))
        with mock.patch.object(QFileDialog, "getSaveFileName", lambda *a: (a[2], "")):
            w.export()
        attendre(w)
        self.assertEqual((f.read_bytes(), (w.nb.path / "source-1.pdf").read_bytes()), (avant, avant))
        self.assertEqual(ouvrir(self.cours / "cours (annoté).pdf").pageCount(), 7)


class Enorme(Base):
    def test_200_pages(self):
        """Ouverture sans rendre les 200 pages, mémoire bornée en faisant défiler, export petit et rapide."""
        f = self.cours / "gros.pdf"
        w = QPdfWriter(str(f))
        w.setResolution(96)
        w.setPageSize(QPageSize(QPageSize.A4))
        p = QPainter(w)
        for i in range(200):
            if i:
                w.newPage()
            for k in range(30):
                p.drawText(40, 60 + 30 * k, f"Page {i + 1}, ligne {k} du cours")
        p.end()
        fen = self.fenetre()
        rendues = []
        vrai = principal.rendre_pdf
        with mock.patch.object(principal, "rendre_pdf", lambda d, n, l, h: (rendues.append(n), vrai(d, n, l, h))[1]):
            fen.annoter_pdf(f)
            QTest.qWait(100)
            self.assertEqual(len(fen.pages), 200)
            self.assertLessEqual(len(set(rendues)), 3)
            self.assertLess(len(list(fen.nb.path.iterdir())), 6)          # pas de fichier par page jamais annotée
            barre = fen.scroll.verticalScrollBar()
            for y in range(0, barre.maximum(), barre.maximum() // 50):
                barre.setValue(y)
                QApplication.processEvents()
                fen.grab()
            self.assertGreater(len(set(rendues)), 40)
            cache = fen.pdf_cache
            self.assertLessEqual(cache.octets, cache.OCTETS)
            self.assertEqual(cache.octets, sum(i.sizeInBytes() for i in cache.images.values()))
        fen.nb.pages[150].strokes = [trait(200, 300, 600, 300)]
        out = self.d / "x.pdf"
        self.assertTrue(principal.export_pdf(fen.nb, out, fen.pdf_cache))
        self.assertLess(out.stat().st_size, f.stat().st_size + 300_000)
        fen.open_notebook(m.Notebook.create("Autre").path)
        self.assertEqual(cache.octets, 0)

    def test_image_d_une_tres_longue_page_bornee(self):
        d = ouvrir(fab.fabriquer(self.cours / "long.pdf", [(200, 14000, b"", None)]))
        img = principal.rendre_pdf(d, 0, 2400, 168_000)
        self.assertLessEqual(img.width() * img.height(), principal.PIXELS_MAX)


class LigneDeCommande(Base):
    def test_argument(self):
        os.chdir(self.d)
        self.addCleanup(os.chdir, "/")
        cas = [(["x"], ""), (["x", "a b.pdf"], str(self.d / "a b.pdf")), (["x", "file:///tmp/%C3%A9t%C3%A9.pdf"], "/tmp/été.pdf"),
               (["x", "--ouvrir", "cahier:Maths"], ""), (["x", "--ouvrir", "cahier:Maths", "/a.pdf"], "/a.pdf"),
               (["x", "--", "-rf.pdf"], str(self.d / "-rf.pdf")), (["x", "-style", "--"], "")]
        for argv, attendu in cas[:6] + cas[6:]:
            self.assertEqual(principal.pdf_demande(argv), attendu, argv)

    def test_message(self):
        ouvrir_ = principal._smoky_ui("ouvrir")
        for chemin in ("/a b/été\n2.pdf", os.fsdecode(b"/latin\xe9.pdf"), "/100%25.pdf"):
            texte = principal.avec_pdf(ouvrir_.message("cahier:Maths"), chemin).decode("ascii")
            reste, lu = principal.separer_pdf(texte)
            self.assertEqual((lu, ouvrir_.comprendre(reste)[0]), (chemin, "cahier:Maths"))
            self.assertEqual(ouvrir_.comprendre(texte), ("", ""))          # version plus ancienne : elle se montre, rien d'autre
        for texte in ("show\n\n", "show\n\n\nrelatif.pdf", "show\n\n\n/a%00b", "", None):
            self.assertEqual(principal.separer_pdf(texte)[1], "")

    def test_bureau(self):
        """Notes reçoit le fichier, sans devenir le lecteur de PDF par défaut."""
        f = LIB.parents[1] / "share/applications/smoky-notes.desktop"
        c = configparser.RawConfigParser(strict=False)
        c.optionxform = str
        c.read(f)
        self.assertEqual(c["Desktop Entry"]["Exec"], "smoky-notes %f")
        self.assertIn("application/pdf", c["Desktop Entry"]["MimeType"])
        assoc = LIB.parents[2] / "etc/xdg/mimeapps.list"
        c = configparser.RawConfigParser(strict=False)
        c.optionxform = str
        c.read(assoc)
        self.assertTrue(c["Default Applications"]["application/pdf"].startswith("smoky-visionneuse"))

    def test_saisie_en_cours(self):
        """PDF demandé pendant un trait : le cahier ne change pas sous la pointe, il s'ouvre ensuite."""
        w = self.fenetre()
        avant = w.nb.path
        f = fab.fabriquer(self.cours / "a.pdf", VARIEES[:1])
        w.pages[0]._live_tool = "stylo"
        w.recevoir_pdf(str(f))
        self.assertEqual(w.nb.path, avant)
        w.pages[0]._live_tool = None
        for _ in range(40):
            QTest.qWait(50)
            if w.nb.path != avant:
                break
        self.assertEqual(w.nb.name, "a")


LANCEUR = """import os, sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from smoky_notes import main as p
vraie = p.NotesWindow
class Fenetre(vraie):
    def annoter_pdf(self, f):
        r = super().annoter_pdf(f)
        open(os.environ["JOURNAL"], "a").write(f"{os.getpid()} {r} {self.nb.path.name} {len(self.nb.pages)}\\n")
        return r
p.NotesWindow = Fenetre
def veiller():
    if os.path.exists(os.environ["JOURNAL"] + ".fin"):
        QApplication.closeAllWindows()
vrai_exec = QApplication.exec
def executer(*_):
    global t
    t = QTimer(interval=100, timeout=veiller); t.start()
    open(os.environ["JOURNAL"] + ".pret", "w").close()
    return vrai_exec()
QApplication.exec = executer
sys.exit(p.main())
"""


class DeFichiersANotes(Base):
    """Vrais processus : l'action de Fichiers, le vrai .desktop, deux lancements de Notes et leur prise locale."""

    def test_bout_en_bout(self):
        fichiers = Path(os.environ.get("SMOKY_FICHIERS_LIB", str(LIB.parent / "smoky-fichiers")))
        sys.path.insert(0, str(fichiers))
        self.addCleanup(sys.path.remove, str(fichiers))
        from smoky_fichiers import app as F
        bac = self.d / "bin"
        bac.mkdir()
        (self.d / "lanceur.py").write_text(LANCEUR)
        ui = next((str(d) for d in (os.environ.get("SMOKY_UI_DIR"), LIB.parent / "smoky-ui") if d and Path(d).is_dir()), "")
        (bac / "smoky-notes").write_text(f'#!/bin/sh\nPYTHONPATH="{LIB}:{ui}" exec "{sys.executable}" "{self.d}/lanceur.py" "$@"\n')
        (bac / "smoky-notes").chmod(0o755)
        donnees = self.d / "donnees/applications"
        donnees.mkdir(parents=True)
        shutil.copy(LIB.parents[1] / "share/applications/smoky-notes.desktop", donnees)
        journal = self.d / "journal"
        tmp = self.d / "t"
        tmp.mkdir()
        env = dict(PATH=f"{bac}:{os.environ['PATH']}", JOURNAL=str(journal), TMPDIR=str(tmp), XDG_DATA_DIRS=str(self.d / "donnees"),
                   XDG_DATA_HOME=str(self.d / "maison"), PYTHONDONTWRITEBYTECODE="1", QT_QPA_PLATFORM="offscreen")
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("SMOKY_MULTI_INSTANCE", None)
        self.addCleanup(lambda: (Path(str(journal) + ".fin").touch(), time.sleep(1.0)))
        a = fab.fabriquer(self.cours / "L'été \"cité\" $(x) 100%.pdf", VARIEES)
        b = fab.fabriquer(self.cours / "autre.pdf", VARIEES[:2], moderne=True)
        texte = self.cours / "notes.txt"
        texte.write_text("rien")
        files = F.Files(str(self.cours))
        self.assertEqual([files.annotable(str(x)) for x in (a, b, texte, self.cours)], [True, True, False, False])

        def lignes(n):
            fin = time.monotonic() + 40
            while time.monotonic() < fin:
                l = journal.read_text().splitlines() if journal.exists() else []
                if len(l) >= n and Path(str(journal) + ".pret").exists():
                    return [x.split(" ") for x in l]
                QTest.qWait(50)
            self.fail(f"Notes n'a pas répondu : {l}")
        for n, f in enumerate((a, b, a), 1):                  # Notes fermé, puis déjà ouvert, puis PDF déjà annoté
            files.ouvrirAvec(str(f), "smoky-notes.desktop")
            vu = lignes(n)
        self.assertEqual(len({x[0] for x in vu}), 1, "une seule fenêtre")
        self.assertEqual({x[1] for x in vu}, {"True"})
        self.assertEqual(vu[0][2:], vu[2][2:])
        self.assertEqual([x[-1] for x in vu], ["7", "2", "7"])
        self.assertEqual(sum(bool(list(c.glob("source-*.pdf"))) for c in self.notes.iterdir()), 2)


if __name__ == "__main__":
    unittest.main()
