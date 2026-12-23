"""Export PDF dans un autre processus : on continue d'écrire pendant ce temps, et « Annuler » est immédiat.

L'appli fige le cahier (copie de ses fichiers dans un dossier temporaire privé), lance ce module, lit son avancement, et
donne elle-même son nom définitif au PDF une fois entier : annulé, tué ou disque plein, l'ancien PDF reste intact.
Un fil ne suffirait pas : le dessin est fait en Python, il bloquerait le stylet.

Sortie du processus, une ligne à la fois : « P 42 » (pourcentage), « OK 1 » (« OK 0 » : fond en image), « E 28 » (errno).
Son entrée reste ouverte tant que l'appli vit : fermée, le processus efface ce qu'il a commencé et s'arrête."""
from __future__ import annotations

import errno
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Signal

from . import model as m


def figer(nb: m.Notebook, dossier: Path):
    """Copie du cahier tel qu'il est à l'écran, même si son dernier enregistrement a échoué. Les PDF importés, jamais
    modifiés, ne sont que désignés par un lien."""
    for page in nb.pages:
        for f in (nb.path / f"page-{page.id}.json", nb.path / f"formules-{page.id}.json"):
            if f.exists():
                shutil.copyfile(f, dossier / f.name)
    for nom in {p.pdf_source[0] for p in nb.pages if p.pdf_source}:
        if (nb.path / nom).exists():
            (dossier / nom).symlink_to((nb.path / nom).resolve())
    copie = m.Notebook(dossier, nb.name, list(nb.pages), nb.paper)
    copie.sources = nb.sources
    changees = [p.dirty for p in nb.pages]
    try:
        copie.save()                              # les pages pas encore enregistrées, l'ordre et les tailles
    finally:
        for page, change in zip(nb.pages, changees):
            page.dirty = change                   # celles du vrai cahier restent à enregistrer


class Export(QObject):
    avance = Signal(int)                          # pourcentage
    fini = Signal(bool)                           # faux : fond du PDF en image
    echec = Signal(object)                        # OSError
    annule = Signal()

    def __init__(self, nb: m.Notebook, sortie: Path, parent=None):
        """Lève OSError si le cahier ne peut pas être figé (plus de place)."""
        super().__init__(parent)
        self.sortie = Path(sortie)
        self._pret = self.sortie.with_name(f".{self.sortie.name[:60]}.export-pret-{os.getpid()}")
        self._reste, self._reponse, self._annule, self._termine = b"", None, False, False
        self._dossier = tempfile.TemporaryDirectory(prefix="smoky-notes-export-", ignore_cleanup_errors=True)
        try:
            figer(nb, Path(self._dossier.name))
        except BaseException:
            self._dossier.cleanup()
            raise
        self.proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONPATH", os.pathsep.join(p for p in sys.path if p))
        env.insert("QT_QPA_PLATFORM", "offscreen")          # aucune fenêtre
        env.remove("XDG_ACTIVATION_TOKEN")
        self.proc.setProcessEnvironment(env)
        self.proc.setProcessChannelMode(QProcess.ForwardedErrorChannel)
        self.proc.readyReadStandardOutput.connect(self._lire)
        self.proc.finished.connect(self._fin)
        self.proc.errorOccurred.connect(lambda e: e == QProcess.FailedToStart and self._fin())
        self.proc.start(sys.executable, ["-P", "-m", "smoky_notes.export_fond", self._dossier.name, str(self._pret)])

    def annuler(self, attendre=False):
        """Arrête tout de suite ; `attendre` : ne rend la main qu'une fois tout effacé (fermeture de l'appli)."""
        if self._termine:
            return
        self._annule = True
        self.proc.kill()
        if attendre:
            self.proc.waitForFinished(3000)
            self._fin()

    def _lire(self):
        *lignes, self._reste = (self._reste + bytes(self.proc.readAllStandardOutput())).split(b"\n")
        for ligne in lignes:
            quoi, _, n = ligne.partition(b" ")
            if quoi == b"P" and n.isdigit():
                self.avance.emit(min(100, int(n)))
            elif quoi in (b"OK", b"E") and n.isdigit():
                self._reponse = quoi, int(n)

    def _fin(self, *_):
        if self._termine:
            return
        self._termine = True
        self._lire()
        quoi, n = self._reponse or (b"E", errno.EIO)
        erreur = None
        if not self._annule and quoi == b"OK":
            try:
                os.replace(self._pret, self.sortie)
            except OSError as e:
                erreur = e
        elif not self._annule:
            erreur = OSError(n, os.strerror(n) if self._reponse else "l'export s'est arrêté avant la fin")
        _effacer(self._pret)
        self._dossier.cleanup()
        if self._annule:
            self.annule.emit()
        elif erreur is not None:
            self.echec.emit(erreur)
        else:
            self.fini.emit(bool(n))


def _brouillons(pret: Path):
    """`pret` et les brouillons que `export_pdf` écrit à côté (« .<nom>.export-<processus> », et son calque)."""
    debut = f".{pret.name[:60]}.export-"
    try:
        return [pret] + [pret.with_name(n) for n in os.listdir(pret.parent) if n.startswith(debut)]
    except OSError:
        return [pret]


def _effacer(pret: Path):
    for f in _brouillons(pret):
        try:
            f.unlink(missing_ok=True)
        except OSError:
            pass                                  # clé USB retirée : il n'y a plus rien à effacer


def _surveiller(dossier: Path, pret: Path):
    """L'appli a disparu (plantage, session fermée) : personne n'attend plus ce PDF."""
    while os.read(0, 4096):
        pass
    _effacer(pret)
    shutil.rmtree(dossier, ignore_errors=True)
    os._exit(1)


def main(dossier: str, pret: str) -> int:
    os.nice(10)                                   # le stylet d'abord
    threading.Thread(target=_surveiller, args=(Path(dossier), Path(pret)), daemon=True).start()
    from PySide6.QtWidgets import QApplication

    from . import main as notes
    app = QApplication(["smoky-notes"])           # polices des formules
    dernier = [-1]

    def dire(texte):
        print(texte, flush=True)

    def suivi(part):
        n = int(100 * part)
        if n != dernier[0]:
            dernier[0] = n
            dire(f"P {n}")

    try:
        nb = m.Notebook.open(Path(dossier))
        for page in nb.pages:
            if page.pdf_source and (nb.path / page.pdf_source[0]).is_symlink():
                (nb.path / page.pdf_source[0]).stat()       # cahier effacé entre-temps : une erreur, pas un fond blanc
        dire(f"OK {int(notes.export_pdf(nb, Path(pret), notes.PdfCache(), suivi=suivi))}")
        return 0
    except OSError as e:
        try:
            dire(f"E {e.errno or errno.EIO}")
        except OSError:                           # l'appli vient de disparaître
            _effacer(Path(pret))
            shutil.rmtree(dossier, ignore_errors=True)
        return 1
    finally:
        del app


if __name__ == "__main__":
    os._exit(main(sys.argv[1], sys.argv[2]))                                # sans attendre le fil qui surveille l'entrée
