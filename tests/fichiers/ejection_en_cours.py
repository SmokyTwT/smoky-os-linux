"""Lancé par test_ergonomie.py (pas un test en soi) : SMOKY FICHIERS ouvert sur une clé USB, qu'on éjecte juste après
l'ouverture ; le faux udisksctl (voir le test) met quelques secondes, et la capture tombe pendant l'éjection.
Écrit « ÉTAT … » sur stderr au moment de la capture : ce que l'interface affiche alors."""
import sys

from PySide6.QtCore import QTimer

from smoky_fichiers import app

vus = {}


class Fichiers(app.Files):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        vus["files"] = self
        cle = next(d for d in self.drives if d["mountpoint"])
        QTimer.singleShot(150, lambda: self.eject(cle))


def ui():
    capture = _ui()

    class Capture:
        tailles = staticmethod(capture.tailles)

        @staticmethod
        def capturer(root, chemin):
            f = vus["files"]
            bouton = next((it for it in capture._tous(capture.fenetre(root).contentItem())
                           if it.objectName() == "ejecter" and it.isVisible()), None)
            print("ÉTAT", f"occupé={f.busy}", f"éjection={f.ejecting}", f"dossier={f.path}",
                  f"bouton={'oui' if bouton is not None else 'non'}",
                  f"en_cours={bouton.property('enCours') if bouton is not None else None}",
                  f"pilule={root.findChild(app.QObject, 'toast').property('text')}", file=sys.stderr)
            return capture.capturer(root, chemin)
    return Capture


_ui = app._smoky_ui
app._smoky_ui = ui
app.Files = Fichiers
sys.exit(app.main())
