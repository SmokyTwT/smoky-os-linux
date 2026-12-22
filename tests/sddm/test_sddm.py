"""Écran de connexion SMOKY (SDDM) avec de faux objets SDDM : chargement sans erreur, connexion, échec, capture.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/sddm
"""
import os, unittest
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
THEME = Path(os.environ.get("SMOKY_SDDM_THEME", Path(__file__).resolve().parents[2] / "system/usr/share/sddm/themes/smoky"))
WALL = os.environ.get("SMOKY_WALLPAPER", str(Path(__file__).resolve().parents[2] / "system/usr/share/wallpapers/SmokyLiquide/contents/images/2560x1600.jpg"))
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt, QUrl, QByteArray
from PySide6.QtGui import QGuiApplication, QStandardItemModel, QStandardItem
from PySide6.QtQml import QQmlPropertyMap
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
app = QGuiApplication.instance() or QGuiApplication([])
from PySide6.QtGui import QFontDatabase
for _f in Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf"):
    QFontDatabase.addApplicationFont(str(_f))


class FakeSddm(QObject):
    loginFailed = Signal()
    loginSucceeded = Signal()

    def __init__(self):
        super().__init__()
        self.calls = []

    @Slot(str, str, int)
    def login(self, user, password, session):
        self.calls.append((user, password, session))

    @Slot()
    def powerOff(self): self.calls.append("poweroff")
    @Slot()
    def reboot(self): self.calls.append("reboot")
    @Slot()
    def suspend(self): self.calls.append("suspend")

    canPowerOff = Property(bool, lambda s: True, constant=True)
    canReboot = Property(bool, lambda s: True, constant=True)
    canSuspend = Property(bool, lambda s: True, constant=True)
    hostName = Property(str, lambda s: "smoky-z13", constant=True)


class FakeKeyboard(QObject):
    capsLock = Property(bool, lambda s: False, constant=True)


class Model(QStandardItemModel):
    def __init__(self, roles, rows):
        super().__init__()
        self._roles = {Qt.UserRole + 1 + i: QByteArray(r.encode()) for i, r in enumerate(roles)}
        for row in rows:
            it = QStandardItem()
            for i, r in enumerate(roles):
                it.setData(row.get(r, ""), Qt.UserRole + 1 + i)
            self.appendRow(it)

    def roleNames(self):
        return self._roles


def load(taille=(1280, 800), theme=THEME, comptes=("smoky",), preparer=None):
    """preparer(moteur) : appelé avant le chargement (test_doigt.py y retire le clavier virtuel)."""
    v = QQuickView()
    v.setResizeMode(QQuickView.SizeRootObjectToView)
    ctx = v.rootContext()
    sddm = FakeSddm()
    users = Model(["name", "realName", "homeDir", "icon", "needsPassword"], [{"name": n, "realName": n.capitalize(), "icon": ""} for n in comptes])
    sessions = Model(["name", "file", "comment"], [{"name": "Plasma (Wayland)"}, {"name": "Plasma (X11)"}])
    cfg = QQmlPropertyMap()
    cfg.insert("background", WALL)
    cfg.insert("accent", "#C8D2E8")
    kb = FakeKeyboard()
    for k, o in {"sddm": sddm, "userModel": users, "sessionModel": sessions, "config": cfg, "keyboard": kb}.items():
        ctx.setContextProperty(k, o)
    v._keep = (sddm, users, sessions, cfg, kb)
    errors = []
    v.engine().warnings.connect(lambda ws: errors.extend(w.toString() for w in ws))
    if preparer:
        preparer(v.engine())
    v.setSource(QUrl.fromLocalFile(str(Path(theme) / "Main.qml")))
    errors += [e.toString() for e in v.errors()]
    v.resize(*taille)
    v.show()
    QTest.qWait(400)
    return v, sddm, errors


def find(root, name):
    from PySide6.QtQuick import QQuickItem
    return root.findChild(QQuickItem, name)


class Connexion(unittest.TestCase):
    def test_affichage_et_connexion(self):
        v, sddm, errors = load()
        bad = [e for e in errors if "KeyboardPanel" not in e and "VirtualKeyboard" not in e]
        self.assertEqual(bad, [])
        root = v.rootObject()
        self.assertIsNotNone(root)
        img = v.grabWindow()
        out = os.environ.get("SMOKY_SDDM_CAPTURE")
        if out:
            img.save(out)
        # taper un mot de passe puis Entrée → sddm.login(utilisateur, mot de passe, session)
        for ch in "secret":
            QTest.keyClick(v, getattr(Qt, "Key_" + ch.upper()), Qt.NoModifier)
        QTest.keyClick(v, Qt.Key_Return, Qt.NoModifier)
        QTest.qWait(100)
        self.assertEqual(sddm.calls[-1], ("smoky", "secret", 0))
        self.assertTrue(root.property("busy"))
        sddm.loginFailed.emit()
        QTest.qWait(100)
        self.assertEqual(root.property("error"), "Mot de passe incorrect")
        self.assertFalse(root.property("busy"))
        self.assertEqual(find(root, "password").property("text"), "", "mot de passe refusé : le champ est vidé")
        # second essai aussitôt, sans rien toucher
        for ch in "bon":
            QTest.keyClick(v, getattr(Qt, "Key_" + ch.upper()), Qt.NoModifier)
        self.assertEqual(root.property("error"), "")
        QTest.keyClick(v, Qt.Key_Return, Qt.NoModifier)
        self.assertEqual(sddm.calls[-1], ("smoky", "bon", 0))

    def test_fichiers(self):
        meta = (THEME / "metadata.desktop").read_text()
        for k in ("MainScript=Main.qml", "QtVersion=6", "ConfigFile=theme.conf"):
            self.assertIn(k, meta)
        for ic in ("veille", "redemarrer", "eteindre", "clavier", "fleche", "utilisateur"):
            self.assertTrue((THEME / "icones" / f"{ic}.svg").is_file(), ic)





class ChromeTextCopie(unittest.TestCase):
    def test_meme_composant_que_les_applis(self):
        depot = Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-ui/qml/Smoky/ChromeText.qml"
        a = (depot if depot.exists() else Path("/usr/lib/smoky-ui/qml/Smoky/ChromeText.qml")).read_text()
        b = (THEME / "ChromeText.qml").read_text()
        self.assertEqual(a, b, "le thème SDDM doit embarquer la même copie de ChromeText.qml")


if __name__ == "__main__":
    unittest.main()
