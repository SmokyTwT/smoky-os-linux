"""SMOKY FICHIERS, boîte « Propriétés » : droits en français, dates, liens, taille d'un dossier (fil à part, annulable,
liens physiques comptés une fois, liens non suivis, autres disques non comptés). Lecture seule.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/fichiers
"""
import gc, os, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock
LIB = os.environ.get("SMOKY_FICHIERS_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-fichiers"))
sys.path.insert(0, LIB)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
qapp = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
from smoky_fichiers import infos as I


class Infos(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()).resolve()

    def tearDown(self):
        gc.collect()                                           # QTimer : détruits dans ce fil, pas dans un autre

    def lignes(self, p):
        return {l["nom"]: l["valeur"] for l in I.proprietes(str(p))}

    def test_droits_en_francais(self):
        self.assertEqual(I.droits(0o640, False), [("Propriétaire", "lire et modifier"), ("Groupe", "lire"), ("Les autres", "aucun accès")])
        self.assertEqual(I.droits(0o755, False)[0][1], "lire, modifier et exécuter")
        self.assertEqual([v for _, v in I.droits(0o751, True)],
                         ["voir le contenu, ajouter et supprimer", "voir le contenu", "traverser sans voir"])
        self.assertEqual([v for _, v in I.droits(0o420, True)], ["voir les noms seulement", "aucun accès", "aucun accès"])

    def test_fichier(self):
        f = self.d / "notes de cours.txt"
        f.write_text("x" * 2345)
        os.utime(f, (1_767_222_000, time.mktime((2026, 12, 1, 9, 5, 0, 0, 0, -1))))
        f.chmod(0o600)
        l = self.lignes(f)
        self.assertEqual(l["Emplacement"], str(f))
        self.assertEqual(l["Taille"], "2,3 Ko (2\u202f345 octets)")
        self.assertEqual(l["Modifié"], "mardi 1er décembre 2026 à 09:05")
        self.assertIn("(text/plain)", l["Type"])
        self.assertEqual(l["Les autres"], "aucun accès")
        self.assertEqual([x["copie"] for x in I.proprietes(str(f)) if x["copie"]], [str(f)])

    def test_lien_et_lien_casse(self):
        (self.d / "a.txt").write_text("x")
        (self.d / "l").symlink_to("a.txt")
        (self.d / "k").symlink_to("/nulle/part")
        self.assertTrue(self.lignes(self.d / "l")["Type"].startswith("Lien vers : "))
        self.assertEqual(self.lignes(self.d / "k")["Type"], "Lien cassé")
        self.assertEqual(self.lignes(self.d / "k")["Cible du lien"], "/nulle/part")
        with self.assertRaises(OSError):
            I.proprietes(str(self.d / "absent"))

    def arbre(self):
        r = self.d / "r"
        (r / "a/b").mkdir(parents=True)
        (r / "monté").mkdir()
        (r / "monté/gros").write_bytes(b"x" * 9999)
        (r / "f1").write_bytes(b"x" * 100)
        (r / "a/f2").write_bytes(b"x" * 1000)
        os.link(r / "f1", r / "a/b/meme")
        (r / "a/boucle").symlink_to(r)
        return r

    def test_compter(self):
        r, c = self.arbre(), I.Compte()
        self.assertTrue(I.compter([str(r)], c, montages={str(r / "monté")}))
        # f1 (100, une seule fois), f2 (1000), le lien lui-même
        self.assertEqual((c.octets - (r / "a/boucle").lstat().st_size, c.fichiers, c.dossiers, c.ailleurs, c.refuses), (1100, 3, 2, 1, 0))
        c = I.Compte()
        self.assertFalse(I.compter([str(r)], c, stop=lambda: True, montages=set()))

    def test_calcul_en_fond_puis_fini(self):
        i = I.Infos()
        self.assertTrue(i.ouvrir([str(self.arbre())]))
        fin = time.time() + 5
        while i.calcul and time.time() < fin:
            QTest.qWait(10)
        self.assertEqual((i.calcul, i.compte), (False, True))
        self.assertIn("octets)", i.taille)
        self.assertEqual(i.contenu, "4 fichiers, 3 sous-dossiers")
        i.ouvrir([str(self.d / "r/f1")])                       # un fichier : rien à compter
        self.assertFalse(i.compte)
        self.assertFalse(i.ouvrir([str(self.d / "absent")]))

    def test_arreter_et_fermer(self):
        stops, libre = [], threading.Event()

        def sans_fin(_c, compte, stop):
            compte.octets, compte.fichiers = 5000, 2
            while not stop():
                time.sleep(0.005)
            stops.append(1)
            libre.set()
            return False
        with mock.patch.object(I, "compter", sans_fin):
            i = I.Infos()
            t = time.monotonic()
            i.ouvrir([str(self.d)])
            self.assertLess(time.monotonic() - t, 0.5, "l'interface n'attend pas le calcul")
            QTest.qWait(200)
            self.assertTrue(i.calcul)
            self.assertEqual(i.taille, "Calcul… 4,9 Ko (5\u202f000 octets)")
            i.arreter()
            self.assertEqual((i.calcul, i.taille), (False, "Au moins 4,9 Ko (5\u202f000 octets)"))
            self.assertTrue(libre.wait(2))
            libre.clear()
            i.ouvrir([str(self.d)])
            i.fermer()
            self.assertTrue(libre.wait(2), "fermer la boîte arrête le fil")
            QTest.qWait(50)
        self.assertEqual((len(stops), i.compte), (2, False))

    def test_selection_de_plusieurs(self):
        r = self.arbre()
        i = I.Infos()
        i.ouvrir([str(r / "f1"), str(r / "a")])
        self.assertEqual(i.titre, "2 éléments")
        self.assertEqual({l["nom"]: l["valeur"] for l in i.lignes}, {"Sélection": "1 dossier, 1 fichier", "Emplacement": str(r)})
        fin = time.time() + 5
        while i.calcul and time.time() < fin:                  # laisser finir le fil avant de lâcher l'objet
            QTest.qWait(10)
        self.assertIn("octets)", i.taille)


if __name__ == "__main__":
    unittest.main()
