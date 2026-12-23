"""Lancé par test_ergonomie.py (pas un test en soi) : SMOKY FICHIERS ouvert puis mis dans un état passager, capturé
pendant qu'il dure. SMOKY_SCENARIO choisit l'état :
  « ejection »  : on éjecte la clé USB ouverte (le faux udisksctl du test met quelques secondes) ;
  « corbeille » : on met trois fichiers à la corbeille (pilule « … mis à la corbeille · Annuler ») ;
  « recherche » : une recherche longue (arbre « sans fin » simulé) a déjà livré ses premiers résultats.
  « annoter »   : un PDF sélectionné ; après la capture, on touche « Annoter » (ou l'entrée du menu « ⋯ »).
Écrit « ÉTAT … » sur stderr au moment de la capture : ce que l'interface affiche alors."""
import os
import sys
import time

from PySide6.QtCore import QMetaObject, QTimer

from smoky_fichiers import app, core

SCENARIO = os.environ.get("SMOKY_SCENARIO", "ejection")
vus = {}
_vraie_recherche = core.search_iter


def recherche_sans_fin(root, text, show_hidden=False, stop=None, montages=None):
    """Les vrais résultats du dossier, puis un parcours qui ne finit pas (gros disque) tant qu'on ne l'arrête pas."""
    yield from _vraie_recherche(root, text, show_hidden, stop=stop, montages=montages)
    while not (stop and stop()):
        time.sleep(0.05)


class Fichiers(app.Files):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        vus["files"] = self
        if SCENARIO == "ejection":
            cle = next(d for d in self.drives if d["mountpoint"])
            QTimer.singleShot(150, lambda: self.eject(cle))
        elif SCENARIO == "corbeille":
            jetes = [e.path for e in self._entries if not e.is_dir][:3]
            QTimer.singleShot(150, lambda: self.trash(jetes))
        elif SCENARIO == "annoter":
            self.demandes = []
            QTimer.singleShot(150, lambda: self._racine().setProperty(
                "selected", {next(e.path for e in self._entries if e.name.endswith(".pdf")): True}))
        elif SCENARIO == "recherche":
            core.search_iter = recherche_sans_fin
            QTimer.singleShot(150, lambda: self.search("cours"))


    def _racine(self):
        return next(w for w in app.QGuiApplication.topLevelWindows() if w.isVisible())

    @app.Slot(str, str)
    def ouvrirAvec(self, path, ident):
        self.demandes.append((os.path.basename(path), ident))


def ui(module="capture"):
    if module != "capture":
        return _ui(module)
    capture = _ui()

    class Capture:
        tailles = staticmethod(capture.tailles)

        @staticmethod
        def capturer(root, chemin):
            f = vus["files"]
            w = capture.fenetre(root)
            if SCENARIO == "annoter":
                noms = {it.objectName(): it for it in capture._tous(w.contentItem()) if it.objectName()}
                puce, menu = noms["annoter"], root.findChild(app.QObject, "annoterMenu")
                print("ÉTAT", f"puce={puce.isVisible()}", f"menu={menu.property('montree')}", end=" ", file=sys.stderr)
                capture.capturer(root, chemin)
                QMetaObject.invokeMethod(puce, "clicked") if puce.isVisible() else QMetaObject.invokeMethod(menu, "triggered")
                print("demandes", f.demandes, f"sélection={root.property('selCount')}", file=sys.stderr)
                return None
            visibles = {it.objectName(): it for it in capture._tous(w.contentItem())
                        if it.objectName() in ("ejecter", "annulerCorbeille") and it.isVisible() and capture._opaque(it)}
            bouton = visibles.get("ejecter")
            print("ÉTAT", f"occupé={f.busy}", f"éjection={f.ejecting}", f"dossier={f.path}",
                  f"bouton={'oui' if bouton is not None else 'non'}",
                  f"en_cours={bouton.property('enCours') if bouton is not None else None}",
                  f"recherche={f.searching}", f"résultats={f.count}",
                  f"annuler={'oui' if 'annulerCorbeille' in visibles else 'non'}", f"annulables={f.undoCount}",
                  f"pilule={root.findChild(app.QObject, 'toast').property('text')}", file=sys.stderr)
            return capture.capturer(root, chemin)
    return Capture


_ui = app._smoky_ui
app._smoky_ui = ui
app.Files = Fichiers
sys.exit(app.main())
