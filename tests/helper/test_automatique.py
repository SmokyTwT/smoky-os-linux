"""Carte « Automatique » de SMOKY Helper : deux interrupteurs, ce qui se passe en ce moment, la vérité sur le matériel.
Dans la vraie fenêtre, avec un faux smokyd (fichiers) et un vrai planner.json.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/helper
SMOKY_CAPTURES=<dossier> : y enregistre les captures.
"""
import json, os, subprocess, sys, tempfile, unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_fenetre import DIR, FONTS, SILENT   # noqa: E402
from test_demarrage import UI                 # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
from pont import SESSION                      # noqa: E402

PILOTE = r"""
import json, os, sys, time
from pathlib import Path
helper_dir, ui, scenario, largeur, hauteur = sys.argv[1:6]
sys.path[:0] = [helper_dir, ui]
from PySide6.QtCore import QPointF, Qt, QUrl
from PySide6.QtGui import QAccessible, QFont, QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
import smoky_helper as h
import smoky_auto
from smoky_ui import capture
app = QGuiApplication([])
for f in sorted(Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf")):
    QFontDatabase.addApplicationFont(str(f))
app.setFont(QFont(os.environ.get("POLICE", "Inter")))
QAccessible.setActive(True)
lectures = []
vraie = smoky_auto.cours
smoky_auto.cours = lambda: lectures.append(1) or vraie()
helper = h.Helper()
auto = helper.automatique
engine = QQmlApplicationEngine()
engine.addImportPath(ui + "/qml")
engine.rootContext().setContextProperty("helper", helper)
engine.rootContext().setContextProperty("logoUrl", "")
engine.load(QUrl.fromLocalFile(helper_dir + "/main.qml"))
w = capture.fenetre(engine.rootObjects()[0])
w.setWidth(int(largeur)); w.setHeight(int(hauteur))
w.requestActivate()
QTest.qWaitForWindowExposed(w)
QTest.qWait(400)
s = {}
def tous(nom): return [i for i in capture._tous(w.contentItem()) if i.objectName() == nom and i.isVisible()]
def texte(nom): return next((i.property("text") for i in tous(nom)), None)
def situation(): return [texte("autoSituation"), texte("autoDetail")]
def attendre(c, delai=20):
    fin = time.monotonic() + delai
    while not c():
        if time.monotonic() > fin: raise SystemExit("délai dépassé : " + repr(situation()))
        QTest.qWait(20)
def montrer():
    helper.montrer.emit("automatique"); QTest.qWait(100)
def clic(nom):
    b = tous(nom)[0]
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, b.mapToScene(QPointF(b.width() / 2, b.height() / 2)).toPoint()); QTest.qWait(30)
def acc(nom):
    i = QAccessible.queryAccessibleInterface(tous(nom)[0]); return [i.text(QAccessible.Name), bool(i.state().checked)]
def etat(**k):
    d = json.loads((h.RUN_DIR / "state.json").read_text()); d.update(k)
    (h.RUN_DIR / "state.json").write_text(json.dumps(d)); helper.refresh(); QTest.qWait(30)
def boost(v): (h.RUN_DIR / "state.env").write_text(f"GAME=1\nGAME_BOOST={v}\n")
def fichier(): return json.loads(Path(os.environ["XDG_CONFIG_HOME"], "smoky/auto.json").read_text())
exec(open(scenario).read())
s["defauts"] = capture.defauts_qml(w, open(os.devnull, "w"))
if os.environ.get("SMOKY_CAPTURES"):
    montrer(); QTest.qWait(300)
    w.grabWindow().save(f"{os.environ['SMOKY_CAPTURES']}/{Path(scenario).stem}-{largeur}x{hauteur}.png")
print("RESULTAT " + json.dumps(s, ensure_ascii=False), flush=True)
os._exit(0)
"""


class Carte(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "state.json").write_text(json.dumps(SILENT))

    def cours(self, debut, fin, kind="TD"):
        """En minutes à partir de maintenant ; rend la fin telle que la carte l'écrit."""
        n = datetime.now().replace(second=0, microsecond=0)
        b, e = n + timedelta(minutes=debut), n + timedelta(minutes=fin)
        (self.d / "planner").mkdir(exist_ok=True)
        (self.d / "planner/planner.json").write_text(json.dumps({"sessions": [
            {"id": "a", "title": "<b>Maths</b>", "kind": kind, "start": b.isoformat(), "end": e.isoformat()}]}))
        return f"{e.hour} h {e.minute:02}"

    def piloter(self, scenario, largeur=460, hauteur=860, **env):
        (self.d / "scenario.py").write_text(scenario)
        e = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(self.d), XDG_CONFIG_HOME=str(self.d / "cfg"),
                 SMOKY_RUN_DIR=str(self.d), SMOKY_PLANNER_DIR=str(self.d / "planner"), SMOKY_ESSAIS="/dev/null",
                 SMOKY_NOUVEAUTES="/dev/null", SMOKY_SESSION=SESSION, **FONTS)
        e.update(env)
        r = subprocess.run([sys.executable, "-c", PILOTE, str(DIR), UI, str(self.d / "scenario.py"), str(largeur), str(hauteur)],
                           env=e, capture_output=True, text=True, timeout=90)
        self.assertEqual([l for l in r.stderr.splitlines() if ".qml" in l and ("Error" in l or "loop" in l)], [])
        ligne = next((l for l in r.stdout.splitlines() if l.startswith("RESULTAT ")), None)
        self.assertIsNotNone(ligne, r.stdout + r.stderr[-2000:])
        s = json.loads(ligne[len("RESULTAT "):])
        self.assertEqual(s.pop("defauts"), [])
        return s

    def test_interrupteurs(self):
        s = self.piloter(r"""
montrer()
s["depart"] = [acc("autoJeu"), acc("autoCours"), texte("autoJeu"), Path(os.environ["XDG_CONFIG_HOME"], "smoky/auto.json").exists()]
clic("autoCours"); s["cours"] = [fichier(), acc("autoCours"), texte("autoCours")]
b = tous("autoJeu")[0]; b.forceActiveFocus(Qt.TabFocusReason)
QTest.keyClick(w, Qt.Key_Return); s["entree"] = fichier()
QTest.keyClick(w, Qt.Key_Space); s["espace"] = [fichier(), w.activeFocusItem() == b]
smoky_auto.regler(cours=True)                           # par la commande, pendant qu'on était ailleurs
auto.lire(); s["ailleurs"] = acc("autoCours")[1]
s["hauteurs"] = [tous(n)[0].height() >= 44 for n in ("autoJeu", "autoCours")]
""")
        self.assertEqual(s["depart"], [["Automatique en jeu", True], ["Automatique en cours", True], "En jeu : oui", False])
        self.assertEqual(s["cours"], [{"jeu": True, "cours": False}, ["Automatique en cours", False], "En cours : non"])
        self.assertEqual((s["entree"], s["espace"]), ({"jeu": False, "cours": False}, [{"jeu": True, "cours": False}, True]))
        self.assertEqual((s["ailleurs"], s["hauteurs"]), (True, [True, True]))

    def test_son_en_cours(self):
        s = self.piloter(r"""
montrer(); s["depart"] = [acc("autoSon"), texte("autoSon"), tous("autoSon")[0].height() >= 44]
clic("autoSon"); s["coupe"] = [fichier(), acc("autoSon")[1], smoky_auto.son_voulu(), smoky_auto.reglages()]
clic("autoCours"); s["sans_cours"] = [len(tous("autoSon")), fichier()]        # sans objet quand « En cours » est coupé, mais gardé
clic("autoCours"); clic("autoSon"); s["remis"] = [fichier(), acc("autoSon")[1]]
""")
        self.assertEqual(s["depart"], [["Couper le son en cours", True], "Couper le son en cours : oui", True])
        self.assertEqual(s["coupe"], [{"jeu": True, "cours": True, "son": False}, False, False, {"jeu": True, "cours": True}])
        self.assertEqual(s["sans_cours"], [0, {"jeu": True, "cours": False, "son": False}])
        self.assertEqual(s["remis"], [{"jeu": True, "cours": True, "son": True}, True])

    def test_ecran_externe(self):
        s = self.piloter(r"""
montrer(); s["depart"] = [acc("autoEcran")[1], texte("autoEcran"), tous("autoEcran")[0].height() >= 44]
clic("autoEcran"); s["coupe"] = [fichier(), acc("autoEcran")[1], smoky_auto.ecran_voulu()]
retenus = smoky_auto.dossier_etat() / "auto-ecrans.json"; retenus.parent.mkdir(parents=True); retenus.write_text('{"laisses": ["abc"]}')
clic("autoEcran"); s["remis"] = [smoky_auto.ecran_voulu(), retenus.exists()]
""", XDG_STATE_HOME=str(self.d / "etat"))
        self.assertEqual(s["depart"], [True, "Sur un vidéoprojecteur : oui", True])
        self.assertEqual(s["coupe"], [{"jeu": True, "cours": True, "ecran": False}, False, False])
        self.assertEqual(s["remis"], [True, False])            # coupé puis remis : les écrans retenus sont oubliés

    def test_ce_qui_se_passe_et_le_materiel(self):
        s = self.piloter(r"""
montrer()
s["rien"] = situation()
boost(0); etat(game={"active": True, "name": "<b>Hades II</b>"}); s["batterie"] = situation()
from PySide6.QtQml import QQmlExpression
s["brut"] = QQmlExpression(engine.rootContext(), tous("autoSituation")[0], "textFormat").evaluate()[0]
boost(1); etat(on_ac=True, mode="SECTEUR"); s["pousse"] = situation()
boost(0); etat(mode="BEAST"); s["beast"] = situation()
clic("autoJeu"); s["coupe"] = situation()
boost(0); etat(game={"active": True, "name": None}); s["sans_nom"] = situation()[0]
etat(game={"active": False, "name": None}); s["fini"] = situation()
""")
        jeu = "Jeu en cours : <b>Hades II</b>"
        self.assertEqual(s["rien"], ["Rien en ce moment", None])
        self.assertEqual(s["brut"], 0)                              # Text.PlainText
        self.assertEqual(s["batterie"], [jeu, "Sur batterie : la puissance n'est pas augmentée."])
        self.assertEqual(s["pousse"], [jeu, "Processeur en profil performances, ventilateurs renforcés."])
        self.assertEqual(s["beast"], [jeu, "Le matériel reste en BEAST."])
        self.assertEqual(s["coupe"], [jeu, "Le matériel reste en BEAST.\nInterrupteur coupé : SMOKY ne touche pas aux notifications."])
        self.assertEqual((s["sans_nom"], s["fini"]), ("Jeu en cours", ["Rien en ce moment", None]))

    def test_cours_jusqu_a(self):
        fin = self.cours(-30, 45)
        s = self.piloter(r"""
montrer(); attendre(lambda: situation()[0].startswith("Cours"))
s["cours"] = situation()
n = len(lectures); QTest.qWait(4500); s["relectures"] = len(lectures) - n      # la carte à l'écran ne relit pas l'emploi du temps
clic("autoCours"); s["coupe"] = situation()
boost(0); etat(game={"active": True, "name": "Hades II"}); s["jeu_en_cours"] = situation()      # le jeu garde le silence
""")
        self.assertEqual(s["cours"], [f"Cours jusqu'à {fin}", None])
        self.assertEqual(s["relectures"], 0)
        self.assertEqual(s["jeu_en_cours"], [f"Jeu en cours : Hades II\nCours jusqu'à {fin}",
                                             "Sur batterie : la puissance n'est pas augmentée."])
        self.assertEqual(s["coupe"][1], "Interrupteur coupé : SMOKY ne touche pas aux notifications.")

    def test_autre_seance_ou_planner_absent(self):
        self.cours(-30, 45, "Autre")
        self.assertEqual(self.piloter('montrer(); attendre(lambda: lectures); QTest.qWait(600); s["t"] = situation()')["t"][0], "Rien en ce moment")

    def test_rien_n_est_lu_hors_de_l_ecran(self):
        s = self.piloter(r"""
QTest.qWait(500); s["avant"] = len(lectures)
montrer(); attendre(lambda: lectures); s["apres"] = len(lectures)
""", hauteur=600)
        self.assertEqual((s["avant"], s["apres"]), (0, 1))

    def test_reglage_impossible_a_ecrire(self):
        (self.d / "cfg").write_text("un fichier à la place du dossier")
        s = self.piloter('montrer(); clic("autoJeu"); s["e"] = [texte("autoErreur"), acc("autoJeu")[1]]')
        self.assertEqual(s["e"], ["Le réglage n'a pas pu être enregistré.", True])

    def test_rien_de_coupe(self):
        """Nom de jeu très long, jeu et cours en même temps, interrupteurs coupés : fenêtre basse, étroite, 125 %."""
        self.cours(-30, 45)
        scenario = r"""
smoky_auto.regler(jeu=False, cours=os.environ["COURS"] == "oui")
boost(1); etat(on_ac=True, mode="SECTEUR", game={"active": True, "name": "The Legend of Heroes Trails through Daybreak " + "W" * 60})
montrer(); attendre(lambda: "\n" in situation()[0]); montrer()
s["detail"] = [situation()[1].count("\n"), len(tous("autoSon"))]
"""
        for largeur, hauteur, police, echelle, cours in (
                (400, 600, "Inter", "1", "non"), (460, 860, "Nunito", "1", "non"), (400, 600, "Inter", "1.25", "non"),
                (770, 2400, "Inter", "1.25", "non"), (400, 600, "Inter", "1.25", "oui"), (770, 2400, "Inter", "1.25", "oui")):
            with self.subTest(largeur=largeur, police=police, echelle=echelle, cours=cours):
                self.assertEqual(self.piloter(scenario, largeur, hauteur, POLICE=police, QT_SCALE_FACTOR=echelle, COURS=cours)["detail"],
                                 [0, 1] if cours == "oui" else [1, 0])


if __name__ == "__main__":
    unittest.main()
