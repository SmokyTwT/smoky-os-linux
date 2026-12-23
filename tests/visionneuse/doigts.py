"""Outils des tests de gestes : la vraie fenêtre de SMOKY VISIONNEUSE dans ce processus, un écran tactile simulé par
QTest (vrais événements tactiles, un ou deux doigts) et des photos fabriquées à la volée."""
import ctypes, os, sys, tempfile, time, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_VISIONNEUSE_LIB", str(ROOT / "system/usr/lib/smoky-visionneuse"))
sys.path.insert(0, LIB)
from PySide6.QtCore import QEvent, QEventLoop, QObject, QPoint, QPointF, QRectF, Qt, QTimer, QUrl, Signal  # noqa: E402
from PySide6.QtGui import QColor, QFontDatabase, QGuiApplication, QImage, QKeySequence, QPainter, QPdfWriter  # noqa: E402
from PySide6.QtQml import QQmlComponent, QQmlEngine, qmlEngine  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

app = QGuiApplication.instance() or QGuiApplication([])
from smoky_visionneuse import app as visio  # noqa: E402

for _d in (ROOT / "system/usr/share/fonts/smoky", Path("/usr/share/fonts/smoky")):
    if _d.is_dir():
        for _f in sorted(_d.glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(_f))
        break
ecran = QTest.createTouchDevice()


# Qt Quick tient un verrou à lui (celui de ses images) pendant que son fil de lecture demande imageType() à notre fournisseur
# Python. Si le fil principal charge alors une autre image SANS avoir rendu le verrou de Python, les deux s'attendent pour
# toujours : c'est ce qui bloquait la suite sous charge (pile relevée par gdb, v1.21, dans qWaitForWindowActive). Dans
# l'appli, exec(), load() et emit() le rendent (mesuré). QTest.qWait, qWaitForWindowActive, keyClick et commit(), setProperty() et
# QQmlExpression.evaluate(), shiboken6.delete() et close() non : remplacés ici ; pour changer une propriété ou lancer du QML, « regler » et « executer ».
def attente(ms=0):
    boucle = QEventLoop()
    QTimer.singleShot(int(ms), boucle.quit)
    boucle.exec()


def attente_active(fenetre, delai=5000):
    fin = time.monotonic() + delai / 1000
    while not fenetre.isActive() and time.monotonic() < fin:
        attente(5)
    return fenetre.isActive()


def _touche_sans_verrou():
    """keyClick par la même entrée de Qt (qt_handleKeyEvent), appelée par ctypes, qui rend le verrou de Python."""
    qtgui = next((l.split()[-1] for l in open("/proc/self/maps") if "libQt6Gui.so" in l), None)
    try:
        f = ctypes.CDLL(qtgui)._Z17qt_handleKeyEventP7QWindowN6QEvent4TypeEi6QFlagsIN2Qt16KeyboardModifierEERK7QStringbt
    except (AttributeError, OSError, TypeError):
        return QTest.keyClick
    f.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_bool, ctypes.c_ushort]
    f.restype = None
    texte = (ctypes.c_void_p * 3)()                   # QString vide

    def clic(fenetre, touche, modificateurs=Qt.NoModifier):
        import shiboken6
        if isinstance(touche, str):
            touche = QKeySequence(touche)[0].key()
        for genre in (QEvent.KeyPress, QEvent.KeyRelease):
            f(shiboken6.getCppPointer(fenetre)[0], genre.value, int(touche), modificateurs.value, texte, False, 1)
        attente()
    return clic


QTest.keyClick, QTest.qWait, QTest.qWaitForWindowActive = _touche_sans_verrou(), attente, attente_active


class _Regleur(QObject):
    demande = Signal(QObject, str, "QVariant")

    def __init__(self):
        super().__init__()
        self.moteur = QQmlEngine()
        self.moteur.rootContext().setContextProperty("regleur", self)
        c = QQmlComponent(self.moteur)
        c.setData(b"import QtQml\nConnections { target: regleur; function onDemande(o, n, v) { o[n] = v } }", QUrl())
        self.objet = c.create()


_regleur = _Regleur()


def regler(objet, nom, valeur):
    """objet.nom = valeur, comme le ferait le QML."""
    _regleur.demande.emit(objet, nom, valeur)


class _Lanceur(QObject):
    code = Signal(QObject)


def executer(objet, js):
    """Du JavaScript où « o » est l'objet, dans son propre moteur (une liste d'un autre moteur y serait refusée)."""
    lanceur = _Lanceur()
    moteur = qmlEngine(objet)
    c = QQmlComponent(moteur)
    c.setData(b"import QtQml\nConnections { ignoreUnknownSignals: true; function onCode(o) { %s } }" % js.encode(), QUrl())
    prise = c.create(moteur.rootContext())
    assert prise is not None, c.errorString()
    prise.setProperty("target", lanceur)
    lanceur.code.emit(objet)


class FauxEcran:
    """À la place d'EcranEveille : note ce que la fenêtre demande."""
    def __init__(self):
        self.actif, self.demandes, self.raison = False, 0, ""

    def tenir(self, raison="Diaporama en cours"):
        self.actif, self.raison = True, raison; self.demandes += 1

    def lacher(self):
        self.actif = False


class Fenetre(unittest.TestCase):
    PHOTOS = {"a.jpg": (1200, 900), "b.jpg": (900, 1200), "d.jpg": (1600, 900)}

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.dossier_etat = Path(tempfile.mkdtemp())                      # positions des PDF : jamais le vrai dossier
        avant = os.environ.get("XDG_STATE_HOME")
        self.addCleanup(lambda: os.environ.pop("XDG_STATE_HOME") if avant is None else os.environ.update(XDG_STATE_HOME=avant))
        os.environ["XDG_STATE_HOME"] = str(self.dossier_etat)
        for i, (nom, (w, h)) in enumerate(self.PHOTOS.items()):
            im = QImage(w, h, QImage.Format_RGB32); im.fill(QColor(("#FF6A45", "#9FB8FF", "#6FD3A0")[i % 3]))
            im.save(str(self.d / nom), quality=80)
        w = QPdfWriter(str(self.d / "c.pdf")); p = QPainter(w)          # un cours au milieu des photos
        for i in range(3):
            if i:
                w.newPage()
            p.drawText(QRectF(200, 200, 4000, 400), f"Page {i + 1}")
        p.end()

    def ouvrir(self, nom="a.jpg", taille=(1536, 960)):
        self.v = visio.Viewer(str(self.d / nom))
        self.v._ecran = self.ecran_eveille = FauxEcran()
        moteur = visio.moteur(self.v)
        self.w = fenetre = visio._smoky_ui().fenetre(moteur.rootObjects()[0])
        self.w.resize(*taille)

        def fermer():
            executer(fenetre, "o.close()"); attente()
            moteur.deleteLater(); attente()       # détruit par la boucle : shiboken6.delete() attend le fil d'images avec le verrou
        self.addCleanup(fermer)
        self.vue, self.photo = (self.w.findChild(QObject, n) for n in ("vuePhoto", "photo"))
        self.assertTrue(QTest.qWaitForWindowActive(self.w))
        if self.v.kind == "image":
            self.attendre(self.prete)
        QTest.qWait(30)

    def prete(self):
        from PySide6.QtQml import QQmlEngine, QQmlExpression
        base = self.w.findChild(QObject, "photoBase")
        return QQmlExpression(QQmlEngine.contextForObject(base), base, "status === Image.Ready").evaluate()[0]

    def attendre(self, cond, delai=8000, message=""):
        fin = time.monotonic() + delai / 1000
        while not cond() and time.monotonic() < fin:
            QTest.qWait(10)
        self.assertTrue(cond(), message or "condition jamais atteinte")

    # ---- état
    zoom = property(lambda s: s.vue.property("scaleF"))
    barre = property(lambda s: s.w.property("chrome"))

    def sous(self, x, y):
        """Point de l'image (fractions de sa largeur et de sa hauteur) affiché à cet endroit de la fenêtre."""
        p = self.photo.mapFromScene(QPointF(x, y))
        return p.x() / self.photo.width(), p.y() / self.photo.height()

    def assertMemePoint(self, a, b, tol=0.004):
        self.assertAlmostEqual(a[0], b[0], delta=tol); self.assertAlmostEqual(a[1], b[1], delta=tol)

    # ---- un doigt
    def _ev(self):
        """commit(False) : la file de Qt est vidée par qWait, qui rend le verrou de Python (commit() le garderait).
        Jamais .stationary() : QTest place alors ce doigt en (-2, -2). Un doigt immobile est « bougé » sur place."""
        return QTest.touchEvent(self.w, ecran)

    def poser(self, x, y):
        self._ev().press(1, QPoint(int(x), int(y)), self.w).commit(False); QTest.qWait(12)

    def bouger(self, x, y):
        self._ev().move(1, QPoint(int(x), int(y)), self.w).commit(False); QTest.qWait(8)

    def lever(self, x, y):
        self._ev().release(1, QPoint(int(x), int(y)), self.w).commit(False); QTest.qWait(12)

    def toucher(self, x, y):
        self.poser(x, y); self.lever(x, y)

    def toucher_simple(self, x=768, y=600):
        """Un toucher isolé : on attend que le délai du double toucher soit passé."""
        self.toucher(x, y); QTest.qWait(app.styleHints().mouseDoubleClickInterval() + 60)

    def glisser(self, x0, y0, x1, y1, pas=12, pause=0):
        self.poser(x0, y0)
        for i in range(1, pas + 1):
            self.bouger(x0 + (x1 - x0) * i / pas, y0 + (y1 - y0) * i / pas)
        QTest.qWait(pause)
        self.lever(x1, y1)

    def bouton(self, texte):
        """Le bouton visible de la barre qui porte ce texte. Pas de metaObject() ici : PySide rend parfois un
        QMetaObject à la place d'un élément quand son objet temporaire vient d'être libéré (vu une fois sur deux)."""
        def tous(i):
            for c in i.childItems():
                yield c; yield from tous(c)
        return next((i for i in tous(self.w.contentItem()) if i.property("pressed") is not None
                     and i.isVisible() and i.property("text") == texte), None)

    def toucher_bouton(self, texte):
        b = self.bouton(texte)
        self.assertIsNotNone(b, f"bouton « {texte} » absent")
        p = b.mapToScene(QPointF(b.width() / 2, b.height() / 2))
        self.toucher(p.x(), p.y())

    # ---- deux doigts, écartés de 2 × e autour de (x, y)
    def pincer(self, x, y, e0, e1, dx=0, pas=16, suivi=None):
        def pts(k):
            e, c = e0 + (e1 - e0) * k, x + dx * k
            return QPoint(int(c - e), int(y)), QPoint(int(c + e), int(y)), c
        a, b, _ = pts(0)
        self._ev().press(1, a, self.w).press(2, b, self.w).commit(False); QTest.qWait(12)
        for i in range(1, pas + 1):
            a, b, c = pts(i / pas)
            self._ev().move(1, a, self.w).move(2, b, self.w).commit(False); QTest.qWait(8)
            if suivi:
                suivi(c, y)
        self._ev().release(1, a, self.w).release(2, b, self.w).commit(False); QTest.qWait(12)

    def en_marche(self):
        """Minuteurs et animations QML qui tournent : doit être vide au repos."""
        sortes = ("QQmlTimer", "QQuickNumberAnimation", "QQuickParallelAnimation", "QQuickRotationAnimation")
        return [f"{k}:{o.objectName()}" for o in self.w.findChildren(QObject) for k in sortes
                if o.inherits(k) and o.property("running")]
