"""SMOKY Helper (v1.17) : démarrage léger et clavier.
Démarrage : la suite de la page (ventilateurs, police, animations, essais, système), sous le bas de la fenêtre, est créée
juste après la première image et plus avant elle (≈ 20 ms de moins avant l'affichage), puis gardée ; sans smokyd, elle est
visible d'emblée et créée tout de suite. Contrôlé sans chronomètre.
Clavier et lecteur d'écran : tous les boutons atteints par Tab (la page défile pour les montrer), nommés, activés par
Entrée ou Espace, anneau de focus au clavier seulement, focus gardé quand smokyd publie un nouvel état.
Vrais événements (QTest) dans la vraie fenêtre.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/helper
"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_fenetre import DIR, FONTS, SILENT   # noqa: E402
UI = next((str(d) for d in (ROOT / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
           if (d / "smoky_ui/capture.py").is_file()), str(ROOT / "system/usr/lib/smoky-ui"))
CAT = next((str(f) for f in (ROOT / "system/usr/share/smoky/essais.json", Path("/usr/share/smoky/essais.json")) if f.is_file()), "")

PILOTE = r"""
import json, os, sys
from pathlib import Path
helper_dir, ui = sys.argv[1:3]
sys.path[:0] = [helper_dir, ui]
from PySide6.QtCore import QPointF, Qt, QUrl
from PySide6.QtGui import QAccessible, QFont, QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
import smoky_helper as h
from smoky_ui import capture
app = QGuiApplication([])
for f in sorted(Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf")):
    QFontDatabase.addApplicationFont(str(f))
app.setFont(QFont("Inter"))
QAccessible.setActive(True)
appels = []
h.Helper.send = h.Slot(str, result=str)(lambda self, c: appels.append(c) or "ok")          # rien n'est envoyé, on note
h.Helper.diagnostic = h.Slot()(lambda self: appels.append("diagnostic"))
h.Helper.reboot = h.Slot()(lambda self: appels.append("reboot"))
helper = h.Helper()
engine = QQmlApplicationEngine()
engine.addImportPath(ui + "/qml")
engine.rootContext().setContextProperty("helper", helper)
engine.rootContext().setContextProperty("logoUrl", "")
engine.load(QUrl.fromLocalFile(helper_dir + "/main.qml"))
w = capture.fenetre(engine.rootObjects()[0])

def tous(nom):
    return [i for i in capture._tous(w.contentItem()) if i.objectName() == nom]

suite = tous("suiteDeLaPage")[0]
s = {"avant_image": [bool(suite.property("active")), len(tous("boutonDiagnostic"))]}
w.requestActivate()
QTest.qWaitForWindowExposed(w)
QTest.qWait(400)
s["apres_image"] = [bool(suite.property("active")), len(tous("boutonDiagnostic"))]
if sys.argv[3] == "clavier":
    def nom(it=None):
        return QAccessible.queryAccessibleInterface(it or w.activeFocusItem()).text(QAccessible.Name)

    def coche():
        return bool(QAccessible.queryAccessibleInterface(w.activeFocusItem()).state().checked)

    def anneaux():
        return [i.parentItem().parentItem() for i in capture._tous(w.contentItem())
                if i.objectName() == "anneauFocus" and i.isVisible()]

    def touche(t):
        QTest.keyClick(w, t); QTest.qWait(15)

    def jusqu_a(debut):
        for _ in range(80):
            touche(Qt.Key_Tab)
            if nom().startswith(debut):
                return True
        return False

    def image(n):
        if os.environ.get("SMOKY_HELPER_CAPTURES"):
            QTest.qWait(250)
            w.grabWindow().save(f"{os.environ['SMOKY_HELPER_CAPTURES']}/helper-clavier-{n}.png")

    # un clic : aucun anneau, le bouton marche comme avant
    b = tous("choixClavier")[0]
    p = b.mapToScene(QPointF(b.width() / 8, b.height() / 4))
    f = b.parentItem()
    while not f.inherits("QQuickFlickable"):
        f = f.parentItem()
    f.setProperty("contentY", max(0.0, p.y() - 400)); QTest.qWait(50)
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, b.mapToScene(QPointF(b.width() / 8, b.height() / 4)).toPoint())
    QTest.qWait(50)
    s["clic"] = [list(appels), len(anneaux())]
    # un tour complet : chaque bouton nommé, encadré, et montré par le défilement
    s["tour"], s["sans_anneau"], s["hors_ecran"] = [], [], []
    for _ in range(80):
        touche(Qt.Key_Tab)
        it, n = w.activeFocusItem(), nom()
        if s["tour"] and n == s["tour"][0]:
            break
        s["tour"].append(n)
        if anneaux() != [it]:
            s["sans_anneau"].append(n)
        y = it.mapToScene(QPointF(0, 0)).y()
        if y < 52 or y + it.height() > w.height():
            s["hors_ecran"].append([n, y])
    s["visibles"] = sum(1 for i in capture._tous(w.contentItem()) if i.isVisible() and i.isEnabled() and i.activeFocusOnTab()
                        and not i.inherits("QQuickScrollBar"))
    # Entrée et Espace, bouton déjà choisi lu « coché »
    appels.clear()
    s["ventilos"] = [jusqu_a("Ventilateurs : Auto"), nom(), coche()]
    touche(Qt.Key_Tab); s["ventilos"] += [nom(), coche()]
    touche(Qt.Key_Return); touche(Qt.Key_Space)
    image("ventilateurs")
    # smokyd publie un nouvel état (toutes les 2 s) : le focus reste où il est
    avant = nom()
    etat = json.loads((h.RUN_DIR / "state.json").read_text())
    etat["cpu_temp_c"] += 3
    etat["helper"]["fans"] = "silencieux"
    (h.RUN_DIR / "state.json").write_text(json.dumps(etat))
    helper.refresh(); QTest.qWait(50)
    s["nouvel_etat"] = [nom() == avant, coche(), len(anneaux())]
    # cocher un essai garde aussi le focus
    s["essai"] = [jusqu_a("OK : ")]
    touche(Qt.Key_Return)
    s["essai"] += [nom(), coche()]
    s["diag"] = [jusqu_a("Créer un rapport de diagnostic")]
    touche(Qt.Key_Return)
    image("diagnostic")
    s["appels"] = appels
    s["defauts"] = capture.defauts_qml(w, open(os.devnull, "w"))
print("RESULTAT " + json.dumps(s, ensure_ascii=False), flush=True)
os._exit(0)
"""


def lancer(test, mode, etat):
    d = Path(tempfile.mkdtemp())
    if etat:
        (d / "state.json").write_text(json.dumps(etat))
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(d), XDG_CONFIG_HOME=str(d / "cfg"), SMOKY_RUN_DIR=str(d),
               SMOKY_ESSAIS=CAT, **FONTS)
    r = subprocess.run([sys.executable, "-c", PILOTE, str(DIR), UI, mode], env=env, capture_output=True, text=True, timeout=90)
    test.assertEqual([l for l in r.stderr.splitlines() if "main.qml" in l and ("Error" in l or "loop" in l)], [])
    ligne = next((l for l in r.stdout.splitlines() if l.startswith("RESULTAT ")), None)
    test.assertIsNotNone(ligne, r.stdout + r.stderr[-2000:])
    return json.loads(ligne[len("RESULTAT "):])


class Demarrage(unittest.TestCase):
    def test_sans_smokyd_la_page_entiere_tout_de_suite(self):
        s = lancer(self, "demarrage", None)
        self.assertEqual((s["avant_image"], s["apres_image"]), ([True, 1], [True, 1]))

    def test_ecran_muet_ne_retient_pas_la_fenetre(self):
        """kscreen-doctor, police et animations étaient lancés l'un après l'autre avant la fenêtre. Ceux du test ne répondent
        qu'une fois l'objet Helper prêt ; les valeurs arrivent ensuite, chacune annoncée."""
        code = """
import os, pathlib, sys
sys.path[:0] = [sys.argv[1]]
from PySide6.QtCore import QCoreApplication
q = QCoreApplication([])
import smoky_helper as h
helper = h.Helper()
vus = []
for nom in ("police", "animations", "display"):
    getattr(helper, nom + "Changed").connect(lambda nom=nom: vus.append(nom))
avant = [helper.police, helper.animations, helper.display["rates"]]
helper.attendre(0.05)                                   # délai dépassé : on n'attend pas plus
avant.append(list(vus))
pathlib.Path(sys.argv[2]).touch()
helper.attendre(20)
q.processEvents()
print("RESULTAT", avant, [helper.police, helper.animations, helper.display["rates"], helper.display["current"]], sorted(vus), flush=True)
os._exit(0)
"""
        d = Path(tempfile.mkdtemp())
        ecran = json.dumps({"outputs": [{"name": "eDP-1", "connected": True, "enabled": True, "currentModeId": "1", "modes": [
            {"id": "1", "refreshRate": 59.9, "size": {"width": 1920}}, {"id": "2", "refreshRate": 120, "size": {"width": 1920}}]}]})
        (d / "bin").mkdir()
        for nom, reponse in (("kscreen-doctor", ecran), ("police", "maquette"), ("animations", "reduites")):
            f = d / "bin" / nom
            f.write_text(f"#!/bin/sh\nwhile [ ! -e {d}/pret ]; do sleep 0.02; done\necho '{reponse}'\n")
            f.chmod(0o755)
        env = dict(os.environ, HOME=str(d), XDG_CONFIG_HOME=str(d / "cfg"), SMOKY_RUN_DIR=str(d), SMOKY_ESSAIS=CAT,
                   PATH=f"{d}/bin:{os.environ['PATH']}", SMOKY_POLICE_CMD=f"{d}/bin/police",
                   SMOKY_ANIMATIONS_CMD=f"{d}/bin/animations")
        r = subprocess.run([sys.executable, "-c", code, str(DIR), str(d / "pret")], env=env, capture_output=True, text=True, timeout=60)
        self.assertIn("RESULTAT ['classique', 'normales', [], []] ['maquette', 'reduites', [60, 120], 60] "
                      "['animations', 'display', 'police']", r.stdout, r.stderr[-1500:])


class Clavier(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = lancer(cls("test_nommes_encadres_et_montres"), "clavier", SILENT)

    def test_suite_creee_apres_la_premiere_image(self):
        self.assertEqual((self.s["avant_image"], self.s["apres_image"]), ([False, 0], [True, 1]))

    def test_clic_sans_anneau(self):
        self.assertEqual(self.s["clic"], [["clavier 0"], 0])

    def test_nommes_encadres_et_montres(self):
        s = self.s
        self.assertEqual((s["sans_anneau"], s["hors_ecran"]), ([], []))
        self.assertEqual(len(s["tour"]), s["visibles"])             # aucun bouton visible oublié par Tab
        self.assertEqual([n for n in s["tour"] if len(n.strip()) < 2], [])
        self.assertEqual(len(set(s["tour"])), len(s["tour"]))       # chaque bouton se distingue des autres à l'oreille
        for attendu in ("Mode : Silent, autonomie", "Carte graphique : Éco, 3050 Ti coupée", "Clavier : Fort",
                        "Limite de charge : 80 %, recommandé", "Police du système : Maquette, Inter + Unbounded",
                        "Animations : Réduites, tout s'affiche d'un coup", "Chercher une mise à jour",
                        "Créer un rapport de diagnostic"):
            self.assertIn(attendu, s["tour"])

    def test_entree_espace_et_etat_coche(self):
        s = self.s
        self.assertEqual(s["ventilos"], [True, "Ventilateurs : Auto, suit le mode", True,
                                         "Ventilateurs : Silencieux, cours, lecture", False])
        self.assertEqual(s["appels"], ["ventilos silencieux", "ventilos silencieux", "diagnostic"])
        self.assertTrue(s["diag"][0])

    def test_focus_garde_quand_l_etat_change(self):
        self.assertEqual(self.s["nouvel_etat"], [True, True, 1])
        self.assertEqual(self.s["essai"][0], True)
        self.assertTrue(self.s["essai"][1].startswith("OK : "))
        self.assertTrue(self.s["essai"][2])

    def test_aucun_defaut_d_ergonomie(self):
        self.assertEqual(self.s["defauts"], [])


if __name__ == "__main__":
    unittest.main()
