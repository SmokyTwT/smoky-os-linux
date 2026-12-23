"""SMOKY VISIONNEUSE, PDF : pincement ancré sous les doigts, pages nettes après le zoom, mémoire bornée, reprise à la
dernière page lue. Vraie fenêtre, un et deux doigts simulés par QTest.

Avant (v1.17) : le zoom d'un PDF partait du haut de la page (le point pris entre les doigts s'en allait), chaque pas
du geste redessinait toutes les pages, et une fois un doigt posé puis glissé le second ne pinçait plus.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/visionneuse
"""
import hashlib, json, os, sys, threading, time, unittest
from pathlib import Path
from unittest import mock
from doigts import Fenetre, QTest, app, executer, regler, visio  # noqa: E402
from PySide6.QtCore import QMarginsF, QObject, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QPageLayout, QPageSize, QPainter, QPdfWriter, QWheelEvent


def cours(chemin, n=12):
    """Un cours de n pages A4, une sur quatre en paysage (diapositives) : les pages n'ont pas toutes la même hauteur."""
    w = QPdfWriter(str(chemin)); w.setResolution(96); w.setPageMargins(QMarginsF(0, 0, 0, 0))
    p = None
    for i in range(n):
        w.setPageSize(QPageSize(QPageSize.A4))
        w.setPageOrientation(QPageLayout.Landscape if i % 4 == 3 else QPageLayout.Portrait)
        if p is None:
            p = QPainter(w)
        else:
            w.newPage()
        for k in range(24):
            p.drawText(QPointF(60, 60 + 30 * k), f"Page {i + 1}, ligne {k + 1} : toute suite croissante majorée converge.")
            for x in range(60, 760, 20):                   # règle : du dessin sur toute la largeur, quelle que soit la police
                p.drawLine(QPointF(x, 66 + 30 * k), QPointF(x + 8, 72 + 30 * k))
    p.end()


class Pdf(Fenetre):
    PHOTOS = {"a.jpg": (400, 300)}

    def ouvrir_pdf(self, n=12, taille=(1536, 960), nom="cours.pdf"):
        if n:
            cours(self.d / nom, n)
        self.ouvrir(nom, taille)
        self.pages = next(o for o in self.w.findChildren(QObject) if o.inherits("QQuickListView"))
        QTest.qWait(60)

    pdf_zoom = property(lambda s: s.w.property("pdfZoom"))

    def feuilles(self):
        """(rang, rectangle blanc de la page) de chaque page en mémoire (une page tout juste créée, pas encore rangée
        dans la liste, est à y = 0 comme la première : elle ne compte pas)."""
        for f in self.pages.property("contentItem").childItems():
            rang = f.property("index")
            if rang is not None and f.childItems() and (rang == 0 or f.y() != 0):
                yield rang, f.childItems()[0]

    def dessous(self, x, y):
        """(page, fraction de sa largeur, fraction de sa hauteur) sous ce point de la fenêtre."""
        for rang, page in self.feuilles():
            p = page.mapFromScene(QPointF(x, y))
            if 0 <= p.y() <= page.height():
                return rang, p.x() / page.width(), p.y() / page.height()
        self.fail(f"pas de page sous ({x}, {y})")

    def assertMeme(self, a, b, px=2.0):
        """Même point de la même page, à `px` pixels près à l'écran."""
        self.assertEqual(a[0], b[0], (a, b))
        page = dict(self.feuilles())[a[0]]
        self.assertAlmostEqual(a[1] * page.width(), b[1] * page.width(), delta=px, msg=f"{a} {b}")
        self.assertAlmostEqual(a[2] * page.height(), b[2] * page.height(), delta=px, msg=f"{a} {b}")

    def aller(self, page, y=0.0):
        """Défile à la page `page` (depuis 0), à la fraction y de sa hauteur."""
        for _ in range(60):
            f = dict(self.feuilles()).get(page)
            if f is not None:
                haut = self.pages.mapToScene(QPointF(0, 0)).y()
                ecart = f.mapToScene(QPointF(0, 0)).y() + y * f.height() - haut
                regler(self.pages, "contentY", self.pages.property("contentY") + ecart); QTest.qWait(20)
                return
            regler(self.pages, "contentY", self.pages.property("contentY") + 1500); QTest.qWait(20)
        self.fail("page jamais atteinte")

    def en_haut(self):
        return self.dessous(768, self.pages.mapToScene(QPointF(0, 1)).y())

    def fermer(self):
        executer(self.w, "o.close()"); QTest.qWait(20)

    fichier = property(lambda s: s.dossier_etat / "smoky/visionneuse-positions.json")


class Fil(Pdf):
    def test_pdf_change_pendant_un_dessin_detruit_dans_le_fil_principal(self):
        """v1.21 : le fil d'images était parfois le dernier à tenir le QPdfDocument, et le détruisait lui-même."""
        morts, principal, init, dessin = [], threading.get_ident(), visio.PdfFile.__init__, visio.PdfFile.render

        def suivi(f, chemin):
            init(f, chemin)
            f.doc.destroyed.connect(lambda *_: morts.append(threading.get_ident() == principal), Qt.DirectConnection)

        def lent(f, *k):
            time.sleep(.03); i = dessin(f, *k); time.sleep(.03)
            return i
        cours(self.d / "autre.pdf", 6)
        with mock.patch.object(visio.PdfFile, "__init__", suivi), mock.patch.object(visio.PdfFile, "render", lent):
            self.ouvrir_pdf(6)
            for i in range(12):
                QTest.qWait(45); self.v.load(str(self.d / ("cours.pdf" if i % 2 else "autre.pdf")))
            self.attendre(lambda: len(morts) == 12)
        self.assertEqual(morts, [True] * 12, "document détruit hors du fil principal")


class Pincement(Pdf):
    def test_le_point_pris_reste_entre_les_doigts_et_ne_saute_pas(self):
        self.ouvrir_pdf()
        self.aller(5, 0.3)
        # (en largeur, une page plus étroite que la fenêtre reste centrée : elle ne suit les doigts qu'une fois plus large)
        suivi = []
        self.pincer(700, 520, 70, 190, dx=60, suivi=lambda x, y: self.pdf_zoom > 1.6 and suivi.append(self.dessous(x, y)))
        self.assertGreater(self.pdf_zoom, 2.0)
        self.assertGreater(len(suivi), 4)
        self.assertEqual(suivi[0][0], 5)
        for p in suivi:
            self.assertMeme(suivi[0], p)
        QTest.qWait(700)                                      # doigts levés, pages redessinées : rien n'a bougé
        self.assertMeme(suivi[-1], self.dessous(760, 520))
        # et dans l'autre sens, jusqu'à la largeur de la fenêtre
        suivi.clear()
        self.pincer(760, 520, 200, 100, suivi=lambda x, y: 1.6 < self.pdf_zoom < 2.2 and suivi.append(self.dessous(x, y)))
        self.assertGreater(len(suivi), 3)
        for p in suivi:
            self.assertMeme(suivi[0], p)

    def test_un_doigt_glisse_puis_le_second_pince(self):
        self.ouvrir_pdf()
        self.aller(2)
        self.poser(700, 700)
        for i in range(1, 9):
            self.bouger(700, 700 - 15 * i)
        self._ev().move(1, QPoint(700, 580), self.w).press(2, QPoint(840, 580), self.w).commit(False); QTest.qWait(12)
        for i in range(1, 16):
            self._ev().move(1, QPoint(700 - 6 * i, 580), self.w).move(2, QPoint(840 + 6 * i, 580), self.w).commit(False); QTest.qWait(8)
        avant = self.dessous(770, 580)
        # un doigt se lève, l'autre traîne encore : la page ne saute pas et ne part pas
        self._ev().move(1, QPoint(610, 580), self.w).release(2, QPoint(930, 580), self.w).commit(False); QTest.qWait(12)
        self.assertMeme(avant, self.dessous(770, 580))
        for i in range(1, 11):
            self._ev().move(1, QPoint(610, 580 - 8 * i), self.w).commit(False); QTest.qWait(8)
        self._ev().release(1, QPoint(610, 500), self.w).commit(False); QTest.qWait(0)
        self.assertGreater(self.pdf_zoom, 1.5)
        QTest.qWait(300)
        self.assertMeme(avant, self.dessous(770, 580))

    def test_bornes_sans_vide(self):
        self.ouvrir_pdf()
        for _ in range(3):
            self.pincer(500, 500, 40, 400)
        self.assertEqual(self.pdf_zoom, 4)
        for _ in range(4):
            self.pincer(900, 500, 440, 40)
        self.assertEqual(self.pdf_zoom, 0.5)
        QTest.qWait(300)
        self.assertEqual(self.pages.property("contentX"), 0)
        self.assertGreaterEqual(self.pages.property("contentY"), self.pages.property("originY"))

    def test_double_toucher_boutons_molette_ancres(self):
        self.ouvrir_pdf()
        self.aller(4, 0.4)
        avant = self.dessous(900, 400)
        self.toucher(900, 400); self.toucher(900, 400)
        self.attendre(lambda: abs(self.pdf_zoom - 1.8) < 1e-6)
        self.assertMeme(avant, self.dessous(900, 400))
        p = self.pages.mapToScene(QPointF(self.pages.width() / 2, self.pages.height() / 2))
        milieu = self.dessous(p.x(), p.y())
        self.toucher_bouton("+"); self.toucher_bouton("+"); self.toucher_bouton("−")
        self.assertAlmostEqual(self.pdf_zoom, 1.8 * 1.2)
        self.assertMeme(milieu, self.dessous(p.x(), p.y()))
        avant, z = self.dessous(500, 600), self.pdf_zoom
        ev = QWheelEvent(QPointF(500, 600), QPointF(500, 600), QPoint(), QPoint(0, 120), Qt.NoButton, Qt.ControlModifier,
                         Qt.NoScrollPhase, False)
        app.sendEvent(self.w, ev); QTest.qWait(30)
        self.assertAlmostEqual(self.pdf_zoom, z * 1.15, delta=0.01)
        self.assertMeme(avant, self.dessous(500, 600))
        QTest.keyClick(self.w, "0"); self.attendre(lambda: self.pdf_zoom == 1)


class Defilement(Pdf):
    y = property(lambda s: s.pages.property("contentY"))

    def test_un_doigt_defile_avec_elan_et_s_arrete(self):
        self.ouvrir_pdf()
        y = self.y
        self.glisser(700, 800, 700, 500, pause=120)             # doigt arrêté avant d'être levé : pas d'élan
        self.assertAlmostEqual(self.y - y, 300, delta=25)
        y = self.y; QTest.qWait(100); self.assertEqual(self.y, y)
        self.glisser(700, 800, 700, 400, pas=8)
        fin = self.y
        self.attendre(lambda: self.y > fin + 100, 2000, "pas d'élan au lâcher")
        self.poser(700, 600); y = self.y                        # un doigt posé arrête l'élan
        QTest.qWait(80); self.assertAlmostEqual(self.y, y, delta=1); self.lever(700, 600)
        self.assertEqual(self.pages.property("contentX"), 0)
        for _ in range(4):                                      # au-delà du début : on y reste
            self.glisser(700, 300, 700, 900, pas=6)
        self.attendre(lambda: not self.pages.property("moving"), 4000)
        self.assertAlmostEqual(self.y, self.pages.property("originY"), delta=1)

    def test_souris_et_molette_defilent_toujours(self):
        self.ouvrir_pdf()
        y = self.y
        ev = QWheelEvent(QPointF(700, 500), QPointF(700, 500), QPoint(), QPoint(0, -240), Qt.NoButton, Qt.NoModifier,
                         Qt.NoScrollPhase, False)
        app.sendEvent(self.w, ev)
        self.attendre(lambda: self.y > y + 40, 2000, "la molette ne défile plus")
        self.attendre(lambda: not self.pages.property("moving"), 3000)
        y = self.y
        QTest.mousePress(self.w, Qt.LeftButton, Qt.NoModifier, QPoint(700, 800))
        for i in range(1, 11):
            QTest.mouseMove(self.w, QPoint(700, 800 - 20 * i)); QTest.qWait(10)
        QTest.mouseRelease(self.w, Qt.LeftButton, Qt.NoModifier, QPoint(700, 600))
        self.assertGreater(self.y, y + 100)

    def test_tablette_pivotee_la_meme_ligne_reste_en_haut(self):
        self.ouvrir_pdf()
        self.aller(6, 0.5)
        avant = self.en_haut()
        for taille in ((960, 1536), (1536, 960)):
            self.w.resize(*taille); QTest.qWait(400)
            self.assertEqual(self.en_haut()[0], 6)
            self.assertAlmostEqual(self.en_haut()[2], avant[2], delta=0.005)


class Nettete(Pdf):
    def images(self):
        """Images de pages en mémoire (page entière et carreaux) : (adresse, pixels)."""
        def tous(i):
            for c in i.childItems():
                yield c; yield from tous(c)
        return [(o.property("source").toString(), int(o.implicitWidth() * o.implicitHeight()))
                for _, page in self.feuilles() for o in tous(page) if o.inherits("QQuickImage") and o.implicitWidth() > 0]

    def en_cours(self):
        def tous(i):
            for c in i.childItems():
                yield c; yield from tous(c)
        return [o for _, page in self.feuilles() for o in tous(page)
                if o.inherits("QQuickImage") and o.property("source").toString() and o.implicitWidth() == 0]

    def test_net_a_400_et_memoire_bornee(self):
        self.ouvrir_pdf(6)
        self.aller(1, 0.1)
        for _ in range(3):
            self.pincer(500, 500, 40, 400)
        self.assertEqual(self.pdf_zoom, 4)
        QTest.qWait(400)
        self.attendre(lambda: not self.en_cours())
        # l'écran est, au pixel près, ce que le PDF donne dessiné directement à cette taille
        rang, page = next((r, p) for r, p in self.feuilles()
                          if p.mapToScene(QPointF(0, 0)).y() < 300 and p.mapToScene(QPointF(0, p.height())).y() > 900)
        x, y = round(page.mapFromScene(QPointF(300, 300)).x()), round(page.mapFromScene(QPointF(300, 300)).y())
        ecran = self.w.grabWindow().copy(300, 300, 900, 500)
        modele = self.v.pdf.render(rang, round(page.width())).copy(x, y, 900, 500)
        self.assertEqual(ecran.size(), modele.size())

        def bords(im):       # gradient : effondré si l'image est agrandie d'une plus petite
            return max(abs(im.pixelColor(i, j).lightness() - im.pixelColor(i + 1, j).lightness())
                       for j in range(0, 500, 5) for i in range(0, 899))
        self.assertGreater(bords(modele), 150, "ce coin de page est vide")
        self.assertGreater(bords(ecran), bords(modele) * 0.75, "page floue")
        total = sum(n for _, n in self.images())
        self.assertLess(total, 30e6, f"{total * 4 / 1e6:.0f} Mo d'images de pages gardées")
        # tout le long du document : toujours borné
        for _ in range(12):
            regler(self.pages, "contentY", self.pages.property("contentY") + 700); QTest.qWait(60)
            self.assertLess(sum(n for _, n in self.images()), 30e6)

    def test_rien_n_est_redessine_pendant_le_geste(self):
        self.ouvrir_pdf(4)
        QTest.qWait(300)
        demandes = []
        original = self.v.pdf.render
        self.v.pdf.render = lambda *a: demandes.append(a) or original(*a)
        pendant = []
        self.pincer(700, 500, 60, 120, suivi=lambda *_: pendant.append(len(demandes)))
        self.assertGreater(self.pdf_zoom, 1.5)
        self.assertEqual(set(pendant), {0})
        self.attendre(lambda: demandes, 2000, "les pages ne sont pas redessinées après le geste")

    def test_carreau_identique_a_la_page_entiere(self):
        from PySide6.QtCore import QRect
        cours(self.d / "x.pdf", 1)
        for poppler in (False, True):
            pdf = visio.PdfFile(str(self.d / "x.pdf"))
            if poppler:
                import shutil, tempfile
                if not shutil.which("pdftoppm"):
                    self.skipTest("pdftoppm absent")
                pdf.doc, pdf._tmp = None, tempfile.mkdtemp()
            with self.subTest(poppler=poppler):
                page = pdf.render(0, 4000)
                for zone in (QRect(1024, 1024, 1024, 1024), QRect(2048, 1024, 200, 700), QRect(0, 300, 1024, 90)):
                    carreau = pdf.render(0, 4000, zone)
                    self.assertEqual(carreau.size(), zone.size())
                    modele = page.copy(zone)
                    ecarts = [abs((carreau.pixel(x, y) & 255) - (modele.pixel(x, y) & 255))
                              for y in range(0, zone.height(), 3) for x in range(0, zone.width(), 3)]
                    self.assertGreater(len({modele.pixel(x, zone.height() // 2) for x in range(zone.width())} |
                                           {modele.pixel(zone.width() // 2, y) for y in range(zone.height())}), 2, zone)
                    self.assertLess(sum(ecarts) / len(ecarts), 0.5, zone)          # décalé d'un pixel : 4 et plus
                if poppler:
                    self.assertEqual(os.listdir(pdf._tmp), [])
                self.assertTrue(pdf.render(0, 1000, QRect(5000, 0, 10, 10)).isNull())


class Reprise(Pdf):
    def test_rouvert_a_la_page_lue(self):
        self.ouvrir_pdf()
        empreinte = hashlib.sha256((self.d / "cours.pdf").read_bytes()).hexdigest()
        self.aller(7, 0.35)
        avant = self.en_haut()
        self.fermer()
        self.assertEqual(oct(self.fichier.stat().st_mode & 0o777), "0o600")
        self.ouvrir_pdf(0)
        self.assertEqual(avant[0], 7)
        self.assertMeme(avant, self.en_haut())
        self.assertIn("page 8", self.v.message)
        self.assertEqual(hashlib.sha256((self.d / "cours.pdf").read_bytes()).hexdigest(), empreinte)
        # dans une fenêtre d'une autre taille aussi
        self.fermer(); self.ouvrir_pdf(0, taille=(760, 900))
        self.assertEqual(self.en_haut()[0], 7)
        self.assertAlmostEqual(self.en_haut()[2], avant[2], delta=0.005)

    def test_revenir_par_la_photo_voisine_et_pdf_de_meme_longueur(self):
        cours(self.d / "d.pdf")
        self.ouvrir_pdf()
        self.aller(3, 0.2)
        avant = self.en_haut()
        self.v.next(); QTest.qWait(60)                          # d.pdf : autant de pages, mais il commence à la première
        self.assertEqual((self.v.name, self.dessous(768, 120)[0]), ("d.pdf", 0))
        self.v.prev(); QTest.qWait(60)
        self.assertMeme(avant, self.en_haut())
        self.v.load(str(self.d / "a.jpg")); QTest.qWait(60); self.assertEqual(self.v.kind, "image")
        self.v.load(str(self.d / "cours.pdf")); QTest.qWait(60)
        self.assertMeme(avant, self.en_haut())

    def test_pdf_remplace_par_un_plus_court(self):
        self.ouvrir_pdf(); self.aller(9, 0.4); self.fermer()
        self.ouvrir_pdf(4)
        QTest.qWait(50)
        self.assertEqual(self.v.positionPdf(), [3, 0.0])
        self.assertIn(3, dict(self.feuilles()))
        fin = self.pages.property("originY") + self.pages.property("contentHeight") - self.pages.height()
        self.assertLessEqual(self.pages.property("contentY"), fin + 1)

    def test_fichier_abime_ou_position_absurde(self):
        self.fichier.parent.mkdir(parents=True)
        chemin = str(self.d / "cours.pdf")
        for contenu in (b"\x00\xff{", b"[]", b'{"positions": 3}', b"[" * 100_000, b" " * 600_000,
                        *(json.dumps({"positions": {chemin: p}}).encode() for p in (
                            {"page": -4, "y": 0}, {"page": "7", "y": 0}, {"page": 2}, {"page": 2, "y": float("nan")},
                            {"page": 2, "y": 1e300}, {"page": True, "y": 0}, 12))):
            with self.subTest(contenu=contenu[:60]):
                self.fichier.write_bytes(contenu)
                cours(chemin, 3)
                self.assertEqual(visio.Viewer(chemin).positionPdf(), [])
        self.ouvrir_pdf(); self.aller(2); self.fermer()           # et il est refait
        self.assertEqual(json.loads(self.fichier.read_text())["positions"][chemin]["page"], 2)

    def test_peu_d_ecritures_et_repos(self):
        self.ouvrir_pdf()
        ecritures = []
        enregistrer = self.v._positions.enregistrer
        self.v._positions.enregistrer = lambda: ecritures.append(bool(self.v._positions._notees)) or enregistrer()
        for _ in range(3):
            self.glisser(700, 800, 700, 500, pause=60)
        self.assertEqual(ecritures, [])
        self.attendre(lambda: ecritures, 6000)
        self.assertEqual(self.en_marche(), [], "quelque chose tourne au repos")
        QTest.qWait(300); self.assertEqual(ecritures, [True])
        date = self.fichier.stat().st_mtime_ns
        self.fermer()
        self.assertEqual(self.fichier.stat().st_mtime_ns, date, "réécrit sans changement")

    def test_pdf_seulement_ouvert_ou_photo_rien_n_est_ecrit(self):
        self.ouvrir_pdf(); self.fermer()
        self.ouvrir("a.jpg"); self.fermer()
        self.assertFalse(self.fichier.exists())


class Fichier(unittest.TestCase):
    """smoky_ui.positions : partagé avec Notes."""

    def setUp(self):
        import tempfile
        self.p = visio._smoky_ui("positions")
        self.f = Path(tempfile.mkdtemp()) / "smoky/x.json"

    def test_deux_fenetres_et_borne(self):
        a, b = self.p.Positions(self.f), self.p.Positions(self.f)
        a.lire("rien"); b.lire("rien")
        a.noter("a", {"page": 1}); b.noter("b", {"page": 2})
        self.assertTrue(a.enregistrer() and b.enregistrer())
        c = self.p.Positions(self.f)
        self.assertEqual((c.lire("a"), c.lire("b"), c.derniere()), ({"page": 1}, {"page": 2}, "b"))
        for i in range(self.p.MAX_CLES + 50):
            c.noter(f"c{i}", {"page": i})
        c.enregistrer()
        d = self.p.Positions(self.f)
        self.assertEqual((d.lire("a"), d.lire("c10"), d.lire("c249")), (None, None, {"page": 249}))
        self.assertEqual(len(json.loads(self.f.read_text())["positions"]), self.p.MAX_CLES)
        for i in range(self.p.MAX_CLES):
            d.noter("/é" * 2000 + str(i), {"page": i})
        d.enregistrer()
        self.assertLessEqual(self.f.stat().st_size, self.p.MAX_OCTETS)
        self.assertEqual(self.p.Positions(self.f).derniere(), "/é" * 2000 + str(self.p.MAX_CLES - 1))
        self.assertEqual([p.name for p in self.f.parent.iterdir()], ["x.json"])

    def test_disque_refuse(self):
        self.f.parent.write_text("un fichier à la place du dossier")
        a = self.p.Positions(self.f)
        a.noter("a", {"page": 1})
        self.assertFalse(a.enregistrer())
        self.assertEqual(a.lire("a"), {"page": 1})


if __name__ == "__main__":
    unittest.main()
