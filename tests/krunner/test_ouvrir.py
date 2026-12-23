"""Option --ouvrir des applis (smoky_ui.ouvrir) : formes acceptées, message d'un lancement à l'autre, puis les quatre
vraies applis. Chacune est lancée hors écran, reçoit de vrais seconds lancements, et ses données sont comparées avant
et après. La prise locale est dans un TMPDIR privé : une appli ouverte sur la machine n'est jamais contactée.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/krunner
"""
import importlib.util
import json
import os
import socket
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import commun as c  # noqa: E402
from smoky_ui import ouvrir as o  # noqa: E402

QT = importlib.util.find_spec("PySide6") is not None


class Prise:
    """Ce que ouvrir.recevoir() utilise d'une QLocalSocket, sur une vraie prise du système."""

    def __init__(self, contenu):
        self.a, self.b = socket.socketpair()
        self.b.sendall(contenu)
        self.b.close()

    def socketDescriptor(self): return self.a.fileno()
    def waitForReadyRead(self, ms): return True
    def read(self, n): return self.a.recv(n)
    def close(self): self.a.close()


class Formes(unittest.TestCase):
    def test_lire(self):
        for t, r in (("cahier:Maths:3", ("cahier", "Maths", 3)), ("seance:a-b_c.d~=C3", ("seance", "a-b_c.d~=C3", 0)),
                     ("ventilateurs", ("ventilateurs", "", 0))):
            self.assertEqual(o.lire(t), r)
        for t in ("", None, "cahier:", "cahier:a:0", "cahier:a:01", "cahier:a:1:2", "cahier:a b", "cahier:../x", "cahier:é", "cahier:a\n",
                  "Mode", "mode\n", "cahier:a:123456", "cahier:" + "a" * 801, "-h", "--help", "mode ", "cahier:a%h", "cahier:a:٣"):
            self.assertIsNone(o.lire(t), t)

    def test_etiquette(self):
        self.assertEqual(o.etiquette("Été/%$ 1"), "=C3=89t=C3=A9=2F=25=24=201")
        noms = ["a", "A", "=61", "a=", "\u00e9", "e\u0301", "../..", "\udcff", "a\nb", "x" * 255, 7]
        self.assertEqual(len({o.etiquette(n) for n in noms}), len(noms))
        for n in noms:
            self.assertIsNotNone(o.lire("cahier:" + o.etiquette(n)), n)
        self.assertIsNotNone(o.lire("cahier:" + o.etiquette("é" * 127) + ":12"))     # nom le plus long d'un dossier

    def test_demande(self):
        self.assertEqual(o.demande(["x", "--ouvrir", "mode"]), "mode")
        for a in (["x"], ["x", "--ouvrir"], ["x", "--ouvrir", "--taux"], ["x", "mode"], ["x", "--ouvrir", "a b"]):
            self.assertEqual(o.demande(a), "")

    def test_message(self):
        with mock.patch.dict(os.environ, {"XDG_ACTIVATION_TOKEN": "kwin-12"}):
            m = o.message("cahier:a:2")
            self.assertEqual(o.message(), b"show\n\nkwin-12")
        self.assertTrue(m.startswith(b"show"))                      # une ancienne version n'attend que cela
        self.assertEqual(o.comprendre(o.recevoir(Prise(m))), ("cahier:a:2", "kwin-12"))
        for j in ("a\nb", "é", "x" * 257, "a b"):
            with mock.patch.dict(os.environ, {"XDG_ACTIVATION_TOKEN": j}):
                self.assertEqual(o.message("mode"), b"show\nmode\n")
        for t in ("show", "", "show\nmode", "show\nmode\nj\nplus", "autre\nmode\nj", None):
            self.assertEqual(o.comprendre(t), ("", ""), t)
        self.assertEqual(o.comprendre("show\n../x\nj"), ("", "j"))

    def test_message_borne_et_du_meme_utilisateur(self):
        self.assertEqual(o.recevoir(Prise(b"show")), "show")        # ancienne version : la fenêtre est montrée
        self.assertIsNone(o.recevoir(Prise(b"show\nmode\n" + b"x" * o.MAXI)))
        self.assertIsNone(o.recevoir(None))
        with mock.patch.object(o.os, "getuid", return_value=os.getuid() + 1):
            self.assertIsNone(o.recevoir(Prise(b"show\nmode\n")))

    def test_jeton_applique_puis_efface(self):
        """Qt lit XDG_ACTIVATION_TOKEN dans requestActivate() : il doit y être à ce moment-là, et plus après."""
        vus = []

        class Fenetre:
            def isVisible(self): return True
            def show(self): vus.append("show")
            def raise_(self): vus.append("raise")
            def requestActivate(self): vus.append(os.environ.get("XDG_ACTIVATION_TOKEN"))
        with mock.patch.dict(os.environ):
            os.environ.pop("XDG_ACTIVATION_TOKEN", None)
            o.devant(Fenetre(), "jeton-1")
            self.assertEqual(vus, ["raise", "jeton-1"])             # jamais show() : la fenêtre agrandie le resterait plus
            self.assertNotIn("XDG_ACTIVATION_TOKEN", os.environ)


# Lance la vraie main() d'une appli ; app.exec() est remplacé par le scénario. `encore(élément)` est un vrai second
# lancement de l'appli. Sortie : une ligne JSON.
PILOTE = r"""
import json, os, subprocess, sys
module, premier, lib, scenario = sys.argv[1:5]
sys.path[:0] = lib.split(":")
from PySide6.QtCore import QCoreApplication, QObject, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow      # types QML rendus tels quels par property()
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from smoky_ui import ouvrir
s, jetons, devant = {}, [], ouvrir.devant
def note(f, jeton=""):
    jetons.append(jeton)
    devant(f, jeton)
ouvrir.devant = note
LANCEUR = "import runpy, sys; sys.path[:0] = sys.argv.pop(1).split(':'); m = sys.argv.pop(1); sys.argv[0] = m; runpy.run_module(m, run_name='__main__', alter_sys=True)"
def encore(element=None, brut=None):
    n = len(jetons)
    if brut is not None:
        from PySide6.QtNetwork import QLocalSocket
        p = QLocalSocket()
        p.connectToServer(NOM + "-" + str(os.getuid()))
        assert p.waitForConnected(2000)
        p.write(brut); p.waitForBytesWritten(2000); p.disconnectFromServer()
        QTest.qWait(500)
        return len(jetons) - n
    p = subprocess.Popen([sys.executable, "-c", LANCEUR, lib, module, *(["--ouvrir", element] if element else [])],
                         env=dict(os.environ, XDG_ACTIVATION_TOKEN="jeton-%d" % n))
    for _ in range(600):
        QTest.qWait(50)
        if p.poll() is not None and len(jetons) > n:
            break
    else:
        p.kill(); raise RuntimeError("second lancement sans réponse")
    assert p.returncode == 0 and jetons[-1] == "jeton-%d" % n, (p.returncode, jetons)
    QTest.qWait(400)
def tous(it):
    for x in it.childItems():
        yield x
        yield from tous(x)
def jouer(*_):
    global fen, nom, NOM
    NOM = "smoky-helper" if module == "smoky_helper" else module.split(".")[0].replace("_", "-")
    QTest.qWait(600)
    fen = (QApplication.topLevelWidgets() if module.startswith("smoky_notes") else QGuiApplication.topLevelWindows())
    fen = next(f for f in fen if f.isVisible())
    def ctx(n): return QQmlEngine.contextForObject(fen).contextProperty(n)
    exec(scenario, dict(globals(), ctx=ctx))
    print("RESULTAT " + json.dumps(s))
    return 0
QCoreApplication.exec = QGuiApplication.exec = QApplication.exec = jouer
sys.argv = ["x"] + (["--ouvrir", premier] if premier else [])
import importlib
sys.exit(importlib.import_module(module).main())
"""


@unittest.skipUnless(QT, "PySide6 absent")
class Applis(unittest.TestCase):
    maxDiff = None
    def setUp(self):
        self.d = c.Donnees().remplir()
        self.addCleanup(self.d.supprimer)
        self.tmp = self.d.base / "tmp"
        self.tmp.mkdir()

    def jouer(self, module, scenario, premier="", **env):
        libs = ":".join(str(c.LIB / x) for x in ("smoky-ui", "smoky-notes", "smoky-planner", "smoky-campus"))
        libs += f":{c.RACINE / 'libexec/smoky-helper'}"
        e = {k: v for k, v in os.environ.items() if k not in ("SMOKY_MULTI_INSTANCE", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME",
                                                            "XDG_ACTIVATION_TOKEN")}
        e.update(self.d.env, TMPDIR=str(self.tmp), QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1", LANG="C.UTF-8",
                 SMOKY_PLANNER_NOW=c.MAINTENANT, SMOKY_PLANNER_NO_SYNC="1", SMOKY_CAMPUS_NO_SYNC="1", **env)
        r = subprocess.run([sys.executable, "-c", PILOTE, module, premier, libs, scenario], env=e, capture_output=True, text=True, timeout=150)
        ligne = next((x for x in r.stdout.splitlines() if x.startswith("RESULTAT ")), None)
        self.assertIsNotNone(ligne, r.stdout[-500:] + r.stderr[-3000:])
        self.assertNotIn("Traceback", r.stderr)
        self.assertNotIn("Error:", r.stderr)
        return json.loads(ligne[9:])

    def photo(self, dossier):
        return {k: v for k, v in self.d.photo().items() if k.startswith(str(dossier))}

    # ------------------------------------------------------------ Notes
    def cahiers(self):
        """Étiquettes de deux vrais cahiers : « Électromagnétisme » (4 pages) et « Algèbre » (1 page)."""
        # vrais cahiers : ceux de commun.Donnees sont trop simples pour être ouverts
        faire = ("import sys; from smoky_notes import model as m\n"
                 "for n, p in (('Électromagnétisme', 4), ('Algèbre', 1)):\n"
                 "    c = m.Notebook.create(n)\n"
                 "    for _ in range(p - 1): c.add_page('lignes')\n"
                 "    c.save(); print(c.path.name)\n")
        import shutil
        shutil.rmtree(self.d.notes)
        self.d.notes.mkdir()
        env = {**os.environ, **self.d.env, "PYTHONPATH": str(c.LIB / "smoky-notes"), "PYTHONDONTWRITEBYTECODE": "1"}
        r = subprocess.run([sys.executable, "-c", faire], env=env, capture_output=True, text=True)
        return [o.etiquette(x) for x in r.stdout.splitlines()]

    def test_notes_reprise_puis_element_demande(self):
        """Sans --ouvrir : le dernier cahier, là où il était. Avec --ouvrir : l'élément demandé passe avant."""
        electro, algebre = self.cahiers()
        voir = 's["ou"] = [fen.nb.name, fen.nb.pages.index(fen.position()[0]) + 1]\n'
        lancer = lambda premier="", suite="": self.jouer("smoky_notes.main", voir + suite + "\nfen.close()", premier=premier)["ou"]
        nom = "Électromagnétisme"
        self.assertEqual(lancer(f"cahier:{electro}", "fen.aller_page(3)"), [nom, 1])
        self.assertEqual(lancer(), [nom, 4])
        self.assertEqual(lancer(f"cahier:{electro}:2"), [nom, 2])
        self.assertEqual(lancer(f"cahier:{algebre}"), ["Algèbre", 1])
        self.assertEqual(lancer(f"cahier:{electro}"), [nom, 2])
        self.assertTrue((self.d.home / ".local/state/smoky/notes-positions.json").is_file())

    def test_notes(self):
        electro, algebre = self.cahiers()
        lus = lambda: {k: v[1] for k, v in self.photo(self.d.notes).items() if v[1] is not None and not k.endswith(".bak")}
        avant = lus()
        s = self.jouer("smoky_notes.main", f"""
def ou():
    haut = fen.scroll.verticalScrollBar().value()
    page = next((i for i, w in enumerate(fen.pages) if w.y() + w.height() > haut + 20), -1)
    return [fen.nb.name, page + 1, fen.statusBar().currentMessage()]
s["premier"] = ou()
encore("cahier:{algebre}"); s["autre"] = ou()
encore("cahier:{electro}:2"); s["page"] = ou()
encore("cahier:{electro}"); s["deja"] = ou()
encore("cahier:{electro}:40"); s["trop"] = ou()
encore("cahier:=2E=2E"); s["piege"] = ou()
fen.statusBar().clearMessage()
fen.pages[1]._live_tool = "stylo"; fen.pages[1]._live = [(5, 5, 1.0)]
encore("cahier:{algebre}"); s["trait"] = ou() + [len(fen.pages[1]._live or ())]
fen.pages[1]._live_tool = fen.pages[1]._live = None
fen.statusBar().clearMessage()
from PySide6.QtWidgets import QDialog
d = QDialog(fen); d.setModal(True); d.show()
encore("cahier:{algebre}"); s["dialogue"] = ou()[:2] + [d.isVisible()]
d.close()
encore(); s["show"] = ou()[:2]
s["ancien"] = encore(brut=b"show")
s["trop_long"] = encore(brut=b"show" + bytes(5000))
fen.close()
""", premier=f"cahier:{electro}:3")
        nom, occupe = "Électromagnétisme", "Saisie en cours : le cahier demandé n'a pas été ouvert"
        self.assertEqual(s, {"premier": [nom, 3, ""], "autre": ["Algèbre", 1, ""], "page": [nom, 2, ""], "deja": [nom, 2, ""],
                             "trop": [nom, 2, "Ce cahier n'a plus de page 40"], "piege": [nom, 2, "Ce cahier n'existe plus"],
                             "trait": [nom, 2, occupe, 1], "dialogue": [nom, 2, True], "show": [nom, 2], "ancien": 1, "trop_long": 0})
        self.assertEqual({k: v for k, v in lus().items() if k in avant}, avant)     # aucun cahier, aucune page modifiés

    # ------------------------------------------------------------ Planner
    def test_planner(self):
        avant = self.photo(self.d.planner)
        s = self.jouer("smoky_planner.app", r"""
p = ctx("planner")
def fiches():
    r = {}
    for x in fen.findChildren(QObject):
        if x.inherits("QQuickPopup") and x.property("visible"):
            if x.property("ev") is not None:
                e = x.property("ev"); e = e.toVariant() if hasattr(e, "toVariant") else e
                r["cours"] = [e["title"], e["date"]]
            elif x.property("hid") is not None:
                r["devoir"] = x.property("hid")
            else:
                r["autre"] = True
    return r
def ou(): return [fiches(), p.message]
s["premier"] = ou()
encore("devoir:h1"); s["devoir"] = ou()
encore("seance:s4"); s["saisie"] = ou()
next(x for x in fen.findChildren(QObject) if x.objectName() == "editeurDevoir").close(); QTest.qWait(300)
p.say("")
encore("seance:s1"); s["cours"] = ou()
encore("seance:s2"); s["cours_apres_cours"] = ou()
encore("seance:s3"); s["termine"] = ou()
for x in fen.findChildren(QObject):
    if x.property("ev") is not None and hasattr(x, "close"): x.close()
QTest.qWait(300)
encore("seance:zzz"); s["inconnu"] = ou()
encore("devoir:zzz"); s["inconnu2"] = ou()
encore("cahier:s1"); s["autre_genre"] = ou()
fen.setProperty("panelOpen", True)
champ = next(x for x in tous(fen.contentItem()) if x.property("placeholderText") == "Nouveau devoir…")
champ.setProperty("text", "Lire le chap")
encore("seance:s4"); s["champ"] = ou() + [champ.property("text")]
champ.setProperty("text", ""); p.say("")
b = next(x for x in tous(fen.contentItem()) if x.objectName() == "supprimerDevoir")
b.setProperty("armed", True)
encore("devoir:h1"); s["arme"] = ou()
""", premier="seance:s4")
        occupe = "Saisie en cours : rien d'autre n'a été ouvert"
        self.assertEqual(s, {
            "premier": [{"cours": ["Mécanique", "2026-12-22"]}, ""], "devoir": [{"devoir": "h1"}, ""],
            "saisie": [{"devoir": "h1"}, occupe],
            "cours": [{"cours": ["Thermodynamique", "2026-12-29"]}, ""],           # le 22 est exclu (exdates)
            "cours_apres_cours": [{"cours": ["Thermodynamique", "2026-12-23"]}, ""],
            "termine": [{"cours": ["Histoire des sciences", "2026-11-02"]}, ""],
            "inconnu": [{}, "Ce cours n'existe plus"], "inconnu2": [{}, "Ce devoir n'existe plus"],
            "autre_genre": [{}, "Ce devoir n'existe plus"], "champ": [{}, occupe, "Lire le chap"], "arme": [{}, occupe]})
        self.assertEqual({k: v for k, v in self.photo(self.d.planner).items() if k in avant and v[1] is not None},
                         {k: v for k, v in avant.items() if v[1] is not None})

    # ------------------------------------------------------------ Campus
    def test_campus(self):
        f = self.d.campus / "cache.json"
        d = json.loads(f.read_text())
        d["courses"] += [{"id": 100 + i, "fullname": f"Cours {i}", "shortname": f"C{i}"} for i in range(30)]
        d["assignments"] += [{"id": 200 + i, "name": f"TP {i}", "course": "Cours", "due": 0} for i in range(30)]
        c.ecrire(f, d)
        avant = self.photo(self.d.campus)
        s = self.jouer("smoky_campus.app", r"""
p = ctx("campus")
liste = next(x for x in tous(fen.contentItem()) if x.objectName() == "listeEcheances")
cours = next(x for x in tous(fen.contentItem()) if x.objectName() == "listeCours")
def ou(): return [p.course, liste.property("visee"), fen.property("asgOpen"), p.message]
s["premier"] = ou() + [cours.property("contentY") > 0]
encore("echeance:215"); s["echeance"] = ou() + [liste.property("contentY") > 0]
encore("activite:5"); s["activite"] = ou()
encore("cours:7"); s["cours"] = [p.course, fen.property("asgOpen"), p.message]
encore("cours:999"); s["cours_parti"] = [p.course, p.message]
encore("echeance:999"); s["echeance_partie"] = [p.course, p.message]
QTest.qWait(2600); s["eteint"] = liste.property("visee")
s["ancien"] = encore(brut=b"show")
s["retour"] = encore(brut=b"smokycampus://token=abc"); s["message"] = p.message
""", premier="cours:125")
        self.assertEqual(s, {"premier": [125, "", False, "", True], "echeance": [125, "devoir 215", True, "", True],
                             "activite": [125, "activite 5", True, ""], "cours": [7, False, ""],
                             "cours_parti": [7, "Ce cours n'est plus dans ta liste"],
                             "echeance_partie": [7, "Cette échéance n'est plus dans la liste"], "eteint": "",
                             "ancien": 1, "retour": 1, "message": "Aucune connexion en attente"})
        self.assertEqual({k: v for k, v in self.photo(self.d.campus).items() if v[1] is not None},
                         {k: v for k, v in avant.items() if v[1] is not None})

    def test_campus_connexion_en_cours(self):
        (self.d.campus / "cache.json").unlink()
        s = self.jouer("smoky_campus.app", r"""
p = ctx("campus")
champ = next(x for x in tous(fen.contentItem()) if (x.property("placeholderText") or "") == "Mot de passe")
champ.setProperty("text", "abc")
encore("cours:7"); s["ou"] = [p.page, champ.property("text"), p.message]
""")
        self.assertEqual(s, {"ou": ["login", "abc", ""]})

    # ------------------------------------------------------------ Helper
    def test_helper(self):
        """Chaque carte que la recherche propose est à l'écran, entourée, et rien n'est envoyé à smokyd."""
        from smoky_recherche.reglages import REGLAGES
        run = self.d.base / "run"
        etat = {"mode": "SECTEUR", "on_ac": True, "battery": {"percent": 60, "watts": 0.0, "minutes_left": None},
                "cpu_temp_c": 50, "cpu_mhz": 2000, "egpu_connected": False, "hint": "none",
                "helper": {"profile": "auto", "gpu_current": "eco", "gpu_target": None, "gpu_pending_reboot": False,
                           "gpu_supported": ["eco", "standard"], "charge_limit": 60, "fans": "auto", "fan_curves": True,
                           "attributes": "asus-armoury", "kbd_backlight": {"level": 1, "max": 3}}}
        c.ecrire(run / "state.json", etat)
        cles = [cle for cle, _t, _m in REGLAGES if cle not in ("ecran", "nouveautes", "essais", "ventilateurs")]
        s = self.jouer("smoky_helper", r"""
import smoky_helper as h
envois = []
h.Helper.send = lambda self, m: envois.append(m) or "ok"
def ou():
    v = fen.property("visee")
    if v is None: return None
    if v.property("cle") is None: v = v.parentItem()
    y = v.mapToItem(fen.contentItem(), 0, 0).y()
    return [v.property("cle"), 0 <= y < fen.height() - 60]
s["premier"] = ou()
for cle in %r:
    encore(cle); s[cle] = ou()
QTest.qWait(2600); s["eteint"] = ou()
encore("zzz"); s["inconnue"] = [ou(), [t.property("text") for t in fen.findChildren(QObject) if t.property("duree") == 3500 and t.property("text")]]
encore("ecran"); s["cachee"] = ou()
encore("mode"); QTest.qWait(2600)
page = next(x for x in tous(fen.contentItem()) if x.inherits("QQuickFlickable"))
y = page.property("contentY")
b = next(x for x in tous(fen.contentItem()) if x.property("confirmText"))
b.setProperty("armed", True)
encore("systeme"); s["arme"] = [ou(), page.property("contentY") == y, b.property("armed")]
s["envois"] = envois
""" % cles, premier="ventilateurs", SMOKY_RUN_DIR=str(run))
        attendu = {cle: [cle, True] for cle in cles}
        self.assertEqual(s, {**attendu, "premier": ["ventilateurs", True], "eteint": None, "cachee": None,
                             "inconnue": [None, ["Cette carte n'est pas affichée en ce moment"]],
                             "arme": [None, True, True], "envois": []})


if __name__ == "__main__":
    unittest.main()
