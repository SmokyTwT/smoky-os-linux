"""Coupures simulées de SMOKY NOTES : ce qui reste sur le disque si le courant tombe, ou si Notes est tué, à tout instant.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes

Modèle du disque, plus dur que btrfs : un fichier n'a son contenu qu'après son fsync ; un nom créé, déplacé ou effacé
n'est sûr qu'après le fsync de son dossier, et avant, n'importe lesquels de ces changements ont pu passer.
"""
import itertools, json, os, random, signal, stat, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import etat_a_part  # noqa: E402,F401
LIB = os.environ.get("SMOKY_NOTES_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-notes"))
sys.path.insert(0, LIB)
from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
from smoky_notes import main as principal, model as m  # noqa: E402


def trait(n):
    return m.Stroke("stylo", "auto", 2.6, [(100 + 5 * i, 50 + n, .5) for i in range(12)])


class Disque:
    """Suit un dossier de cahier : `sur` = noms et contenus garantis ; `attente` = changements de noms pas encore sûrs."""

    def __init__(self, dossier):
        self.d, self.sur, self.attente, self.synchro = Path(dossier), {}, [], {}
        self.etats = []                       # (contenus possibles après une coupure, nombre d'actes au moment)
        self.vrais = os.fsync, os.link, Path.replace, Path.unlink

    def contenu(self, f):
        """Ce que le disque garantit de ce fichier : son contenu s'il a été synchronisé, sinon il est coupé."""
        vrai = Path(f).read_bytes()
        return vrai if self.synchro.get(os.stat(f).st_ino) == vrai else vrai[:len(vrai) // 2]

    def fsync(self, fd):
        self.vrais[0](fd)
        nom = Path(os.readlink(f"/proc/self/fd/{fd}"))
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            if nom == self.d:
                self.coupures()
                self.sur, self.attente = self.applique(self.attente), []
        elif nom.parent == self.d:
            self.synchro[os.fstat(fd).st_ino] = nom.read_bytes()
            if nom.suffix != ".tmp":
                self.attente.append({nom.name: nom.read_bytes()})

    def link(self, a, b):
        self.vrais[1](a, b)
        self.attente.append({Path(b).name: self.contenu(b)})

    def replace(self, a, b):
        r = self.vrais[2](a, b)
        self.attente.append({Path(a).name: None, Path(b).name: self.contenu(b)})
        return r

    def unlink(self, f, missing_ok=False):
        if f.parent == self.d and f.exists():
            self.attente.append({f.name: None})
        return self.vrais[3](f, missing_ok=missing_ok)

    def applique(self, changements):
        noms = dict(self.sur)
        for c in changements:
            noms.update(c)
        return {k: v for k, v in noms.items() if v is not None}

    def coupures(self):
        n, alea = len(self.attente), random.Random(1)
        choix = (itertools.product((0, 1), repeat=n) if n <= 8 else
                 [[i < k for i in range(n)] for k in range(n + 1)] + [[i != k for i in range(n)] for k in range(n)]
                 + [[alea.random() < .5 for _ in range(n)] for _ in range(200)])
        self.etats += [self.applique([c for c, garde in zip(self.attente, g) if garde]) for g in choix]

    def suivi(self):
        return mock.patch.multiple(os, fsync=self.fsync, link=self.link), mock.patch.multiple(
            Path, replace=lambda a, b: self.replace(a, b), unlink=lambda f, missing_ok=False: self.unlink(f, missing_ok))


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        p = mock.patch.dict(os.environ, SMOKY_NOTES_DIR=str(self.tmp / "notes"), XDG_STATE_HOME=str(self.tmp / "etat"))
        p.start()
        self.addCleanup(p.stop)


class Courant(Base):
    def test_rien_de_ce_qui_est_enregistre_ne_se_perd(self):
        """v1.20 : les renommages n'étaient pas synchronisés ; une page « enregistrée » pouvait revenir en arrière, et
        notebook.json lister une page dont le fichier n'existait pas encore."""
        nb = m.Notebook.create("Maths")
        disque = Disque(nb.path)
        disque.sur = {f.name: f.read_bytes() for f in nb.path.iterdir()}
        attendu, essais = {nb.pages[0].id: 0}, 0
        a, b = disque.suivi()
        with a, b:
            for tour in range(7):
                if tour in (1, 4):
                    nb.add_page(infinite=tour == 4)
                if tour == 5:
                    nb.retirer(nb.pages[0])
                for p in nb.pages[-2:]:
                    p.strokes.append(trait(tour))
                    p.dirty = True
                if tour == 2:
                    nb.pages[-1].formulas.append(m.Formula("x^2", 50, 50))
                disque.etats = []
                nb.save()
                if tour == 5:
                    nb.purger()
                pendant, disque.etats = disque.etats, []
                disque.coupures()                    # et juste après, une fois save() revenu
                apres = {p.id: len(p.strokes) for p in nb.pages}
                for garanti, etats in ((attendu, pendant), (apres, disque.etats)):
                    for noms in etats:
                        essais += 1
                        vu = self.ouvre(noms)
                        pages = {p.id: len(p.strokes) for p in vu.pages}
                        self.assertEqual(vu.perdues, 0)
                        for pid, n in garanti.items():
                            if pid in apres or pid in pages:        # une page supprimée peut avoir disparu, pas être vidée
                                self.assertGreaterEqual(pages.get(pid, -1), n, f"tour {tour}, enregistré : {garanti is apres}")
                attendu = apres
        self.assertGreater(essais, 1000)

    def ouvre(self, noms):
        d = self.tmp / "apres"
        d.mkdir(exist_ok=True)
        for f in d.iterdir():
            f.unlink()
        for nom, contenu in noms.items():
            (d / nom).write_bytes(contenu)
        return m.Notebook.open(d)

    def test_partage_sans_synchronisation_de_dossier(self):
        """NAS monté : le fsync d'un dossier peut être refusé (EINVAL) ; l'enregistrement marche comme avant."""
        nb, vrai = m.Notebook.create("NAS"), os.fsync

        def fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(22, "Invalid argument")
            vrai(fd)
        nb.pages[0].strokes.append(trait(1))
        nb.pages[0].dirty = True
        with mock.patch("os.fsync", fsync):
            nb.save()
        self.assertEqual(len(m.Notebook.open(nb.path).pages[0].strokes), 1)


# Écrit un trait toutes les 0,2 s sans jamais s'arrêter, et note l'heure de chacun.
ECRIVAIN = """
import os, sys, time
sys.excepthook = lambda *a: (sys.__excepthook__(*a), os._exit(1))
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QPointF, QTimer
from PySide6.QtWidgets import QApplication
app = QApplication([])
from smoky_notes import main as principal, model as m
win = principal.NotesWindow()
win.show()
def ecrire():
    w = win.pages[0]
    w._press(QPointF(100, 100), .5)
    for i in range(10):
        w._move(QPointF(100 + 5 * i, 100), .5)
    w._release()
    print(len(w.page.strokes), time.monotonic(), flush=True)
t = QTimer(interval=200, timeout=ecrire)
t.start()
app.exec()
"""


class Tue(Base):
    def test_ecrire_sans_pause_puis_etre_tue(self):
        """v1.20 : chaque trait repoussait l'enregistrement ; dix minutes sans pause de 1,2 s = dix minutes perdues."""
        m.Notebook.create("Maths")
        p = subprocess.Popen([sys.executable, "-c", ECRIVAIN, LIB], stdout=subprocess.PIPE, text=True,
                             env={**os.environ, "SMOKY_MULTI_INSTANCE": "1"})
        lignes = []
        try:
            while not lignes or float(lignes[-1][1]) - float(lignes[0][1]) < 6.5:
                ligne = p.stdout.readline()
                if not ligne:
                    break
                lignes.append(ligne.split())
        finally:
            p.send_signal(signal.SIGKILL)
            p.communicate()
        self.assertGreater(len(lignes), 10)
        garde = len(m.Notebook.open(m.list_notebooks()[0][0]).pages[0].strokes)
        fin = float(lignes[-1][1])
        perdus = [fin - float(t) for n, t in lignes if int(n) > garde]
        self.assertLess(max(perdus, default=0), 5.5, f"{garde} traits gardés sur {len(lignes)}")


class Rythme(Base):
    def fenetre(self):
        m.Notebook.create("Maths")
        w = principal.NotesWindow()
        w.show()
        app.processEvents()
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.save_timer.stop)
        return w

    def test_jamais_au_milieu_d_un_trait_avant_la_limite(self):
        w = self.fenetre()
        w.ATTENTE_MAX, page = 0.6, w.pages[0]
        w.save_timer.setInterval(50)
        page._press(QPointF(100, 100), .5)
        page._move(QPointF(150, 100), .5)
        page._release()
        page._press(QPointF(100, 300), .5)
        with mock.patch.object(m.Notebook, "save", autospec=True, side_effect=m.Notebook.save) as ecrit:
            QTest.qWait(250)
            self.assertEqual(ecrit.call_count, 0)           # stylet posé : pas d'à-coup
            QTest.qWait(600)
            self.assertEqual(ecrit.call_count, 1)           # trait très long : les précédents sont écrits quand même
            QTest.qWait(300)
            self.assertEqual(ecrit.call_count, 1)           # et rien ne tourne ensuite
        self.assertEqual(len(m.Notebook.open(w.nb.path).pages[0].strokes), 1)
        self.assertIsNotNone(page._live)

    def test_disque_plein_pas_de_boucle(self):
        w = self.fenetre()
        w.ATTENTE_MAX = 0.1
        w.save_timer.setInterval(30)
        with mock.patch.object(m.Notebook, "save", side_effect=OSError(28, "plein")) as ecrit:
            w.schedule_save()
            QTest.qWait(400)
            self.assertLessEqual(ecrit.call_count, 2)


if __name__ == "__main__":
    unittest.main()
