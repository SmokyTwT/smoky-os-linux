"""SMOKY FICHIERS, fiabilité (audit v1.18) : disque plein, clé retirée ou appli fermée pendant une copie ; original jamais
perdu, jamais de fichier à moitié copié sous son vrai nom.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/fichiers
"""
import errno, os, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

LIB = os.environ.get("SMOKY_FICHIERS_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-fichiers"))
sys.path.insert(0, LIB)
from smoky_fichiers import core  # noqa: E402

VRAI_COPYFILE = shutil.copyfile


def copie_coupee(nom, code=errno.ENOSPC):
    """copyfile qui s'arrête au milieu du fichier « nom », comme sur un disque plein."""
    def copyfile(s, d, *a, **k):
        if os.path.basename(s) != nom:
            return VRAI_COPYFILE(s, d, *a, **k)
        Path(d).write_bytes(Path(s).read_bytes()[:3])
        raise OSError(code, os.strerror(code), str(d))
    return mock.patch.object(shutil, "copyfile", copyfile)


class Copie(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.src, self.cle = self.d / "Cours", self.d / "cle"
        (self.src / "TD").mkdir(parents=True)
        self.cle.mkdir()
        for nom in ("a.pdf", "b.pdf", "TD/c.pdf"):
            (self.src / nom).write_bytes(b"contenu " + nom.encode())
        p = mock.patch.dict(os.environ, XDG_DATA_HOME=str(self.d / "data"))
        p.start()
        self.addCleanup(p.stop)

    def autre_disque(self):
        """rename entre deux disques : EXDEV, il faut copier puis effacer."""
        vrai = os.rename

        def rename(a, b, **k):
            if str(a).startswith(str(self.src)) and not str(b).startswith(str(self.src)):
                raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))
            return vrai(a, b, **k)
        return mock.patch.object(os, "rename", rename)

    def contenu(self):
        return sorted(str(p.relative_to(self.cle)) for p in self.cle.rglob("*"))

    def test_fichier_coupe_par_un_disque_plein(self):
        with copie_coupee("a.pdf"), self.assertRaises((OSError, core.FileError)):
            core.transfer([str(self.src / "a.pdf")], str(self.cle), move=False)
        self.assertEqual(self.contenu(), [])

    def test_dossier_coupe_par_un_disque_plein(self):
        with copie_coupee("b.pdf"), self.assertRaises((OSError, core.FileError)):
            core.transfer([str(self.src)], str(self.cle), move=False)
        self.assertEqual(self.contenu(), [])

    def test_deplacement_coupe_garde_l_original(self):
        for nom in ("a.pdf", "c.pdf"):
            with self.autre_disque(), copie_coupee(nom), self.assertRaises((OSError, core.FileError)):
                core.transfer([str(self.src)], str(self.cle), move=True)
            self.assertEqual((self.src / "TD/c.pdf").read_bytes(), b"contenu TD/c.pdf")
            self.assertEqual(self.contenu(), [])

    def test_original_impossible_a_effacer_garde_la_copie(self):
        """La copie est entière : la retirer parce que l'effacement de l'original échoue serait une perte."""
        with self.autre_disque(), mock.patch.object(shutil, "rmtree", side_effect=PermissionError(1, "refusé")), \
             self.assertRaises((OSError, core.FileError)):
            core.transfer([str(self.src)], str(self.cle), move=True)
        self.assertEqual((self.cle / "Cours/TD/c.pdf").read_bytes(), b"contenu TD/c.pdf")

    def test_un_fichier_illisible_n_arrete_pas_le_dossier(self):
        with copie_coupee("b.pdf", errno.EACCES), self.assertRaises((OSError, core.FileError)) as e:
            core.transfer([str(self.src)], str(self.cle), move=False)
        self.assertEqual(self.contenu(), ["Cours", "Cours/TD", "Cours/TD/c.pdf", "Cours/a.pdf"])   # pas de b.pdf tronqué
        self.assertIn("b.pdf", str(e.exception))
        self.assertLess(len(str(e.exception)), 160)                 # une phrase, pas la liste brute de Python

    def test_deplacement_incomplet_garde_tout_l_original(self):
        with self.autre_disque(), copie_coupee("b.pdf", errno.EACCES), self.assertRaises((OSError, core.FileError)):
            core.transfer([str(self.src)], str(self.cle), move=True)
        self.assertEqual(sorted(p.name for p in self.src.rglob("*.pdf")), ["a.pdf", "b.pdf", "c.pdf"])

    def test_jamais_sous_le_vrai_nom_avant_la_fin(self):
        """Fenêtre fermée ou clé retirée pendant la copie : un fichier à moitié copié ne doit pas passer pour entier."""
        vus = []

        def copyfile(s, d, *a, **k):
            vus.append((self.cle / "a.pdf").exists() or Path(d).name == "a.pdf")
            return VRAI_COPYFILE(s, d, *a, **k)
        with mock.patch.object(shutil, "copyfile", copyfile):
            core.transfer([str(self.src / "a.pdf")], str(self.cle), move=False)
        self.assertEqual(vus, [False])
        self.assertEqual(self.contenu(), ["a.pdf"])

    def test_deplacement_entre_disques(self):
        os.symlink("a.pdf", self.src / "lien")
        with self.autre_disque():
            self.assertEqual(core.transfer([str(self.src)], str(self.cle), move=True), [str(self.cle / "Cours")])
        self.assertFalse(self.src.exists())
        self.assertEqual(os.readlink(self.cle / "Cours/lien"), "a.pdf")

    def test_corbeille_disque_plein(self):
        def fdopen(fd, *a, **k):
            os.close(fd)
            raise OSError(errno.ENOSPC, "plein")
        with mock.patch.object(core.os, "fdopen", fdopen), self.assertRaises(OSError):
            core.move_to_trash(str(self.src / "a.pdf"))
        self.assertTrue((self.src / "a.pdf").exists())
        self.assertEqual(list((core.trash_dir().parent / "info").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
