"""Lancé par test_doigt.py, un processus par cas : QT_IM_MODULE doit être fixé avant Qt.
    doigt.py <largeur> <hauteur> <avec|sans-module|sans-panneau> [comptes]
Se connecte uniquement au doigt (vrais événements tactiles), comme sur le Z13 sans son clavier, et dit ce qui
s'est passé (une ligne JSON). « sans-module » : QtQuick.VirtualKeyboard introuvable ; « sans-panneau » :
KeyboardPanel.qml en erreur, le clavier de secours prend le relais."""
import json, os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_sddm as t                       # faux objets SDDM et chargement du thème
from PySide6.QtCore import QLibraryInfo, QPoint, QPointF, Qt
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

W, H, CAS = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
COMPTES = tuple(sys.argv[4].split(",")) if len(sys.argv) > 4 else ("smoky",)
CAPTURES = os.environ.get("SMOKY_SDDM_CAPTURES")
ecran = QTest.createTouchDevice()


def modules_sans_clavier(tmp):
    """Dossier de modules QML identique à celui de Qt (liens), sans QtQuick.VirtualKeyboard."""
    qt = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.QmlImportsPath))
    (tmp / "qml/QtQuick").mkdir(parents=True)
    for src, dst, retire in ((qt, tmp / "qml", "QtQuick"), (qt / "QtQuick", tmp / "qml/QtQuick", "VirtualKeyboard")):
        for f in src.iterdir():
            if f.name != retire:
                (dst / f.name).symlink_to(f)
    return str(tmp / "qml")


def charger():
    if CAS == "avec":
        return t.load((W, H), comptes=COMPTES)
    tmp = Path(tempfile.mkdtemp(dir=os.environ.get("SMOKY_SDDM_TMP")))
    if CAS == "sans-module":                                   # le vrai thème, sans le module
        chemins = [modules_sans_clavier(tmp)]
        return t.load((W, H), comptes=COMPTES, preparer=lambda moteur: moteur.setImportPathList(chemins))
    shutil.copytree(t.THEME, tmp / "smoky")                    # le vrai Main.qml, à côté d'un panneau en erreur
    (tmp / "smoky/KeyboardPanel.qml").write_text("import QtQuick\nItem { proprieteInconnue: 1 }\n")
    return t.load((W, H), theme=tmp / "smoky", comptes=COMPTES)


v, sddm, errors = charger()
root = v.rootObject()
champ, bouton, message = (t.find(root, n) for n in ("password", "connecter", "message"))


def rect(i):
    p = i.mapToScene(QPointF(0, 0))
    return [round(p.x(), 1), round(p.y(), 1), round(i.width(), 1), round(i.height(), 1)]


def toucher(x, y, attente=450):
    p = QPoint(int(x), int(y))
    QTest.touchEvent(v, ecran).press(1, p, v).commit()
    QTest.qWait(40)
    QTest.touchEvent(v, ecran).release(1, p, v).commit()
    QTest.qWait(attente)


def toucher_item(i):
    x, y, w, h = rect(i)
    toucher(x + w / 2, y + min(h / 2, 24))


def panneau():
    return next((o for o in root.findChildren(QQuickItem) if o.objectName() == "clavierVirtuel"), None)


def fleches(item=None):
    """Flèches de changement de compte : créées par un Repeater, donc cherchées dans l'arbre visuel."""
    for enfant in (item or root).childItems():
        if enfant.objectName() in ("comptePrecedent", "compteSuivant"):
            yield enfant
        yield from fleches(enfant)


def bas():
    return [o for o in root.findChildren(QQuickItem) if o.property("label") is not None and o.property("icon") is not None]


def etat(nom):
    p = panneau()
    if CAPTURES and CAS != "sans-module":
        Path(CAPTURES).mkdir(parents=True, exist_ok=True)
        v.grabWindow().save(f"{CAPTURES}/connexion-{W}x{H}-{CAS}-{len(COMPTES)}-{nom}.png")
    return {"clavier": rect(p) if p and p.isVisible() else None, "champ": rect(champ), "connecter": rect(bouton),
            "message": [message.property("text"), *rect(message)], "texte": champ.property("text"),
            "focus": champ.hasActiveFocus(), "horloge": t.find(root, "horloge").parentItem().opacity(),
            "comptes": [rect(f) for f in fleches() if f.isVisible()],
            "bas": {b.property("label"): rect(b) for b in bas() if b.isVisible()}}


def pixel(fond, x, y):
    c = fond.pixelColor(int(x * fond.width() / W), int(y * fond.height() / H))
    return [c.red(), c.green(), c.blue()]


res = {"depart": etat("depart")}
x, y, w, h = rect(champ)
res["fond_champ"] = pixel(v.grabWindow(), x + w - 20, y + h / 2)
res["encre_indication"] = [champ.property("placeholderTextColor").red(), champ.property("placeholderTextColor").green(),
                           champ.property("placeholderTextColor").blue()]
toucher_item(champ)
res["champ_touche"] = etat("clavier")
if CAS != "sans-module":
    k = rect(panneau())
    for colonne in (0, 1):                                     # touches « a » puis « z » de la première rangée
        toucher(k[0] + k[2] * (colonne + 0.5) / 10, k[1] + k[3] / 8, 200)
else:
    for touche in (Qt.Key_A, Qt.Key_Z):                        # pas de clavier à l'écran : clavier du Z13 ou USB
        QTest.keyClick(v, touche)
toucher_item(bouton)
res["envoi"] = list(sddm.calls)
res["pendant"] = etat("verification")
toucher_item(bouton)                                           # double appui : un seul envoi
res["envois_apres_double_appui"] = len(sddm.calls)
sddm.loginFailed.emit()
QTest.qWait(450)
res["refus"] = etat("refus")
QTest.keyClick(v, Qt.Key_B)                                    # clavier physique, clavier de l'écran ouvert ou non
QTest.keyClick(v, Qt.Key_Return)
res["second_envoi"] = sddm.calls[-1]
sddm.loginFailed.emit()
QTest.qWait(200)
t.app.inputMethod().hide()                                     # ce que fait la touche « masquer » du clavier
QTest.qWait(450)
res["masque"] = etat("masque")
if CAS != "sans-module":
    toucher_item(next(b for b in bas() if "lavier" in b.property("label")))
    res["bouton_clavier"] = etat("rouvert")
    t.app.inputMethod().hide()
    QTest.qWait(450)
sddm.calls.clear()
for b in bas():
    if b.property("label") in ("Veille", "Redémarrer", "Éteindre"):
        toucher_item(b)
res["alimentation"] = list(sddm.calls)
session = root.property("sessionIndex")
toucher_item(next(b for b in bas() if b.property("label").startswith("Plasma")))
res["session_change"] = [session, root.property("sessionIndex")]
res["compte_change"] = [root.property("userIndex")]
for f in [f for f in fleches() if f.isVisible()][1:]:
    toucher_item(f)
    res["compte_change"].append(root.property("userIndex"))
res["erreurs"] = errors
print("RESULTAT " + json.dumps(res, ensure_ascii=False))
