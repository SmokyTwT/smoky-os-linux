"""Claude dans les applis (smoky_ui/assistant.py) avec un faux Claude Code : ce qui part, ce qui ne part pas, les erreurs.
    QT_QPA_PLATFORM=offscreen python3 tests/lancer.py discover -s tests/assistant
Aucun appel réel : la vraie commande demande un compte. SMOKY_CAPTURES=<dossier> : captures.
"""
import base64, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ICI = Path(__file__).resolve().parents[2]
LIB = Path(os.environ.get("SMOKY_LIB") or ICI / "system/usr/lib")
UI = LIB / "smoky-ui"
POLICES = os.environ.get("SMOKY_FONTS_DIR") or str(ICI / "system/usr/share/fonts/smoky")

FAUX = r"""#!/usr/bin/python3
import json, os, sys, time
d = os.environ["FAUX_DIR"]
json.dump({"args": sys.argv[1:], "cle": os.environ.get("ANTHROPIC_API_KEY"), "cwd": os.getcwd(), "entree": sys.stdin.read()},
          open(d + "/appel.json", "w"))
cas = open(d + "/cas").read()
def dire(o): print(json.dumps(o), flush=True)
if cas == "login": dire({"type": "result", "is_error": True, "result": "Not logged in · Please run /login"}); sys.exit(1)
if cas == "muet": sys.stderr.write("error: unknown option '--safe-mode'\n"); sys.exit(1)
if cas == "long": time.sleep(60)
dire({"type": "system", "subtype": "init"}); print("pas du json", flush=True)
for t in ("<b>Bon", "jour</b>"): dire({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": t}}})
dire({"type": "result", "is_error": False, "result": "<b>Bonjour</b>"})
"""

PILOTE = r"""
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QUrl, QObject
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from smoky_ui import assistant
app = QGuiApplication([])
for f in sorted(Path(os.environ["POLICES"]).glob("*.ttf")): QFontDatabase.addApplicationFont(str(f))
m = QQmlApplicationEngine(); m.addImportPath(sys.argv[1] + "/qml")
a = assistant.brancher(m, "Essai")
m.loadData(b'''
import QtQuick
import QtQuick.Controls.Basic
import Smoky
ApplicationWindow { width: 600; height: 400; visible: true; color: "#070709"
  header: TitleBar { title: "Essai" }
  Column { Text { text: "Partiel lundi 8 h"; color: "white" } Text { text: "INVISIBLE"; visible: false }
    TextField { text: "motdepasse"; echoMode: TextInput.Password } TextField { text: "salle B12" } } }
''')
w = m.rootObjects()[0]
def attendre(c, d=10):
    fin = time.monotonic() + d
    while not c():
        assert time.monotonic() < fin, "delai"
        QTest.qWait(10)
def poser(q):
    a.demander(q); attendre(lambda: not a.occupe)
def sortie(**k): print("SORTIE" + json.dumps(k))
QTest.qWait(100)
exec(sys.argv[2])
"""


class Panneau(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory(); self.addCleanup(self._t.cleanup)
        self.d = Path(self._t.name)
        self.faux = self.d / "claude"; self.faux.write_text(FAUX); self.faux.chmod(0o755)

    def jouer(self, code, cas="", **env):
        (self.d / "cas").write_text(cas)
        run = self.d / "run"; run.mkdir(exist_ok=True)
        e = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "SMOKY_CLAUDE_BIN": str(self.faux), "FAUX_DIR": str(self.d), "POLICES": POLICES,
             "XDG_RUNTIME_DIR": str(run), "ANTHROPIC_API_KEY": "cle-payante", "HOME": str(self.d), "QT_FORCE_STDERR_LOGGING": "1", **env}
        r = subprocess.run([sys.executable, "-c", PILOTE, str(UI), code], env=e, capture_output=True, text=True, timeout=60)
        ligne = next((l for l in r.stdout.splitlines() if l.startswith("SORTIE")), None)
        self.assertIsNotNone(ligne, r.stdout + r.stderr[-3000:])
        for mal in ("TypeError", "ReferenceError", "Binding loop", "is not a type", "Unable to assign"):
            self.assertNotIn(mal, r.stderr)
        self.assertEqual(list(run.iterdir()), [], "fichier laissé sur le disque")
        return json.loads(ligne[6:])

    def appel(self):
        a = json.loads((self.d / "appel.json").read_text())
        a["contenu"] = json.loads(a["entree"])["message"]["content"]
        return a

    def test_question_avec_la_fenetre(self):
        s = self.jouer("poser('Quand ?'); sortie(e=a.echanges, err=a.erreur)")
        self.assertEqual([x["texte"] for x in s["e"]], ["Quand ?", "<b>Bonjour</b>"])
        self.assertEqual(s["err"], "")
        c = self.appel()
        texte = c["contenu"][-1]["text"]
        self.assertIn("Partiel lundi 8 h", texte); self.assertIn("salle B12", texte); self.assertIn("Question : Quand ?", texte)
        self.assertNotIn("motdepasse", texte); self.assertNotIn("INVISIBLE", texte)
        self.assertTrue(base64.b64decode(c["contenu"][0]["source"]["data"]).startswith(b"\x89PNG"))
        # aucun outil, aucune clé payante
        self.assertEqual(c["args"][c["args"].index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", c["args"]); self.assertIn("--no-session-persistence", c["args"])
        self.assertIsNone(c["cle"])

    def test_sans_joindre_rien_de_la_fenetre(self):
        self.jouer("a.joindre = False; poser('Bonjour'); poser('Et encore ?'); sortie(ok=1)")
        c = self.appel()["contenu"]
        self.assertEqual([x["type"] for x in c], ["text"])
        self.assertNotIn("Partiel", c[0]["text"])
        self.assertIn("Smoky : Bonjour", c[0]["text"])          # la conversation suit

    def test_erreurs_dites_clairement(self):
        s = self.jouer("poser('x'); sortie(e=a.echanges, err=a.erreur)", cas="login")
        self.assertEqual(s["e"], []); self.assertIn("Connecter Claude", s["err"])
        s = self.jouer("poser('x'); sortie(err=a.erreur)", cas="muet")
        self.assertIn("trop ancien", s["err"])
        s = self.jouer("a.demander('x'); sortie(err=a.erreur, occ=a.occupe)", SMOKY_CLAUDE_BIN="/nulle-part")
        self.assertIn("pas encore installé", s["err"]); self.assertFalse(s["occ"])

    def test_arreter(self):
        s = self.jouer("a.demander('x'); QTest.qWait(600); a.arreter(); sortie(e=a.echanges, occ=a.occupe)", cas="long")
        self.assertEqual((s["e"], s["occ"]), ([], False))

    def test_fenetre_ouverte_par_le_nom_et_fermee_avec_l_appli(self):
        dossier = os.environ.get("SMOKY_CAPTURES", "")
        s = self.jouer(r"""
from PySide6.QtCore import Qt, QPoint
from PySide6.QtQuick import QQuickItem
avant = a._moteur is None
QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, QPoint(30, 24)); QTest.qWait(200)
p = a._moteur.rootObjects()[0]; morts = []; p.destroyed.connect(lambda *_: morts.append(1)); vue = p.property("visible")
def capture(n):
    if DOSSIER:
        from PySide6.QtQuick import QQuickWindow
        QTest.qWait(300); p.grabWindow().save(DOSSIER + "/claude-" + n + ".png")
capture("vide"); poser("Quand est mon partiel ?"); capture("reponse")
w.close(); attendre(lambda: morts)
sortie(avant=avant, vue=vue, apres=a._moteur is not None)
""".replace("DOSSIER", repr(dossier)))
        self.assertEqual(s, {"avant": True, "vue": True, "apres": False})


if __name__ == "__main__":
    unittest.main()
