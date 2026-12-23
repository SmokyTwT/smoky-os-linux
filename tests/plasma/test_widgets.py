"""Les widgets Plasma SMOKY se chargent sans erreur QML (avec de faux modules Plasma) et s'affichent.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/plasma
"""
import json, os, sys, unittest
from datetime import datetime, timedelta
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = Path(__file__).resolve().parent
PLASMOIDS = Path(os.environ.get("SMOKY_PLASMOIDS", HERE.parents[1] / "system/usr/share/plasma/plasmoids"))
from PySide6.QtCore import QUrl, QTimer, Qt
from PySide6.QtGui import QGuiApplication, QColor
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
app = QGuiApplication.instance() or QGuiApplication([])
from PySide6.QtGui import QFontDatabase
# Inter et Unbounded du dépôt, sinon celles de l'image : sans elles (CI, 22 déc.), DejaVu, plus large, coupait les titres
_polices = HERE.parents[1] / "system/usr/share/fonts/smoky"
for _f in Path(os.environ.get("SMOKY_FONTS_DIR") or (_polices if _polices.is_dir() else "/usr/share/fonts/smoky")).glob("*.ttf"):
    QFontDatabase.addApplicationFont(str(_f))

STATE = {"mode": "BEAST", "on_ac": True, "battery": {"percent": 100, "watts": None, "minutes_left": None},
         "cpu_temp_c": 64, "cpu_mhz": 1000, "egpu_connected": True, "egpu_enabled": True, "hint": "none",
         "helper": {"profile": "auto", "gpu_current": "xg", "charge_limit": 60, "fans": "perf"}}
GPU = {"name": "RTX 3080", "temp": 62, "power": 148, "clock": 1710, "util": 92, "mem_used": 6246, "mem_total": 16384,
       "procs": [{"name": "Steam", "val": "5,2 Go"}, {"name": "Navigateur", "val": "310 Mo"}]}
TOP = [{"name": "Affichage (KWin)", "val": "1,4 %"}, {"name": "SMOKY Helper", "val": "0,6 %"}, {"name": "Navigateur", "val": "0,4 %"}]
CENTRE = {"wifi": {"present": True, "on": True, "ssid": "eduroam"}, "bt": {"present": True, "on": True, "device": "Clavier"},
          "screen": {"present": True, "output": "eDP-1", "hz": 120, "rates": [60, 120],
                     "rotation": 1, "orientation": "paysage"}, "brightness": {"present": True, "pct": 55},
          "sound": {"present": True, "pct": 40, "muted": False}}
today = datetime.now().replace(second=0, microsecond=0)
PLANNER = {"sessions": [
    {"title": "TD Allemand", "kind": "TD", "start": (today + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
     "end": (today + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M"), "room": "B204", "weekly_until": "", "exdates": []},
    {"title": "CM Automatique", "kind": "CM", "start": (today - timedelta(days=6)).strftime("%Y-%m-%dT08:00"),
     "end": (today - timedelta(days=6)).strftime("%Y-%m-%dT10:00"), "room": "Amphi B",
     "weekly_until": (today + timedelta(days=60)).strftime("%Y-%m-%d"), "exdates": []}],
    "homework": [{"id": "hw1", "title": "Rédaction anglais", "course": "Anglais", "due": today.strftime("%Y-%m-%d"), "done": False}]}


from PySide6.QtCore import QObject, Slot, QPointF


class StubLog(QObject):
    def __init__(self):
        super().__init__()
        self.calls = []

    @Slot(str)
    def record(self, s):
        self.calls.append(s)


QML_UI = os.environ.get("SMOKY_QML_DIR", str(HERE.parents[1] / "system/usr/lib/smoky-ui/qml"))


def find_text(item, text):
    from PySide6.QtQuick import QQuickItem
    if item.property("text") == text and item.isVisible():
        return item
    for c in item.childItems():
        r = find_text(c, text)
        if r is not None:
            return r
    return None


def load(pid, form, w, h):
    v = QQuickView()
    v.engine().addImportPath(QML_UI)
    v._log = StubLog()
    v.rootContext().setContextProperty("stubLog", v._log)
    v.setResizeMode(QQuickView.SizeRootObjectToView)
    v.setColor(QColor("#101014"))
    v.engine().addImportPath(str(HERE / "stubs"))
    v.rootContext().setContextProperty("stubForm", form)
    v.rootContext().setContextProperty("stubFiles", {"state.json": json.dumps(STATE), "planner.json": json.dumps(PLANNER),
                                                      "stats --gpu-seul": json.dumps({"gpu": GPU}),
                                                      "smoky/stats --gpu": json.dumps({"top": TOP, "gpu": GPU}),
                                                      "smoky/stats": json.dumps({"top": TOP}),
                                                      "centre etat": json.dumps(CENTRE)})
    errors = []
    v.statusChanged.connect(lambda s: errors.extend(e.toString() for e in v.errors()))
    v.engine().warnings.connect(lambda ws: errors.extend(x.toString() for x in ws))
    v.setSource(QUrl.fromLocalFile(str(PLASMOIDS / pid / "contents/ui/main.qml")))
    errors += [e.toString() for e in v.errors()]
    v.resize(w, h)
    v.show()
    QTest.qWait(250)
    return v, errors


class Widgets(unittest.TestCase):
    def check(self, pid, form, w, h, shot):
        v, errors = load(pid, form, w, h)
        self.assertEqual([e for e in errors if "propagateSizeHints" not in e], [])
        self.assertIsNotNone(v.rootObject(), pid)
        img = v.grabWindow()
        self.assertFalse(img.isNull())
        out = os.environ.get("SMOKY_WIDGETS_CAPTURE")
        if out:
            img.save(f"{out}/{shot}.png")
        return v

    def test_pastille(self):
        v = self.check("org.smoky.mode", "panel", 520, 38, "pastille")
        self.assertEqual(v.rootObject().property("mode"), "BEAST")

    def test_energie(self):
        v = self.check("org.smoky.energie", "desktop", 300, 440, "energie")
        self.assertTrue(v.rootObject().property("beast"))

    def test_energie_beast_comme_la_maquette(self):
        v, errors = load("org.smoky.energie", "desktop", 300, 440)
        QTest.qWait(150)
        r = v.rootObject()
        self.assertEqual(r.property("bigValue"), "148 W")
        self.assertIn("1\u202f710\u00a0MHz", r.property("bigCaption"))
        self.assertIsNotNone(find_text(r, "CHARGE GPU"))
        self.assertIsNotNone(find_text(r, "Steam"))

    def test_energie_mode_au_doigt(self):
        v, errors = load("org.smoky.energie", "desktop", 300, 440)
        t = find_text(v.rootObject(), "Silent")
        c = t.mapToScene(QPointF(t.width() / 2, t.height() / 2))
        QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, c.toPoint())
        QTest.qWait(60)
        self.assertIn("smokyctl profil silent", v._log.calls)
        self.assertEqual(v.rootObject().property("profile"), "silent")

    def test_toute_petite_vue_a_une_vue_complete(self):
        """Z13, 18 déc. : Plasma récent n'affiche plus la petite vue d'un widget sans vue complète (logo, pastille)."""
        base = PLASMOIDS
        vus = 0
        for qml in sorted(base.glob("org.smoky.*/contents/ui/main.qml")):
            texte = qml.read_text()
            if "compactRepresentation:" in texte:
                vus += 1
                self.assertIn("fullRepresentation:", texte, qml.parts[-4])
        self.assertGreaterEqual(vus, 3)

    def test_energie_tient_dans_le_widget(self):
        """Capture du 17 déc. : la rangée de modes débordait sous le panneau (secteur, 3 applis gourmandes)."""
        global STATE
        old = STATE
        STATE = dict(old, mode="SECTEUR", cpu_watts=4.7, battery={"percent": 59, "watts": 0.0, "minutes_left": None},
                     helper=dict(old["helper"], gpu_current="eco"))
        try:
            for w, h in ((300, 420), (368, 430)):
                v, errors = load("org.smoky.energie", "desktop", w, h)
                r = v.rootObject()
                self.assertLessEqual(r.property("contentHeight"), h, f"{w}×{h}")
                for nom in ("Auto", "Silent", "Équilibré", "Beast"):
                    t = find_text(r, nom)
                    bouton = t.parentItem()
                    bas = bouton.mapToScene(QPointF(0, bouton.height())).y()
                    self.assertLessEqual(bas, h - 12, f"{nom} déborde ({w}×{h})")
                    self.assertGreaterEqual(bouton.height(), 44, "cible tactile")
                self.assertIsNotNone(find_text(r, "Puissance CPU"))
                self.assertIsNotNone(find_text(r, "4,7 W"))
                self.assertIsNone(find_text(r, "0,0 W"))
        finally:
            STATE = old

    def test_energie_batterie_affiche_la_conso(self):
        global STATE
        old = STATE
        STATE = dict(old, mode="SILENT", on_ac=False, cpu_watts=3.1, battery={"percent": 78, "watts": 7.8, "minutes_left": 400})
        try:
            v, errors = load("org.smoky.energie", "desktop", 300, 430)
            self.assertIsNotNone(find_text(v.rootObject(), "7,8 W"))
            self.assertIsNotNone(find_text(v.rootObject(), "Consommation"))
        finally:
            STATE = old

    def test_barre_pastille_mesure_batterie(self):
        v, errors = load("org.smoky.mode", "panel", 520, 38)
        QTest.qWait(150)
        r = v.rootObject()
        self.assertEqual(r.property("stat"), "GPU 62 °C · 148 W")
        self.assertEqual(r.property("battery"), "Secteur · 100 %")

    def test_centre_de_controle(self):
        v = self.check("org.smoky.centre", "desktop", 340, 700, "centre")
        r = v.rootObject()
        QTest.qWait(150)
        for label, cmd in (("80 %", "smokyctl charge 80"), ("Wi-Fi", "/usr/libexec/smoky/centre wifi off"),
                           ("Écran", "/usr/libexec/smoky/centre hz 60"),
                           ("Rotation", "/usr/libexec/smoky/centre tourner")):
            t = find_text(r, label)
            self.assertIsNotNone(t, label)
            c = t.mapToScene(QPointF(t.width() / 2, t.height() / 2))
            QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, c.toPoint())
            QTest.qWait(60)
            self.assertIn(cmd, v._log.calls)
        self.assertIsNotNone(find_text(r, "Retirer le XG Mobile en sécurité"))
        # son (le Wi-Fi seul reste dans la barre, comme la maquette) : toucher au milieu → ~50 %
        from PySide6.QtQuick import QQuickItem
        piste = r.findChild(QQuickItem, "pisteSon")
        self.assertIsNotNone(piste)
        self.assertTrue(piste.isVisible())
        c = piste.mapToScene(QPointF(piste.width() / 2, piste.height() / 2))
        QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, c.toPoint())
        QTest.qWait(60)
        self.assertTrue(any(x.startswith("/usr/libexec/smoky/centre son ") for x in v._log.calls), v._log.calls)

    # ---- centre de contrôle au doigt (Z13 en tablette : pas de survol, cibles ≥ 44 px, rien de coupé)
    def test_centre_cibles_tactiles_44_px(self):
        """Audit du 22 déc. : limite de charge en boutons de 30 px, glissières son/luminosité touchables sur 22 px."""
        v, errors = load("org.smoky.centre", "desktop", 340, 700)
        QTest.qWait(150)
        zones = zones_tactiles(v.rootObject())
        self.assertGreaterEqual(len(zones), 11)              # 6 tuiles, 2 glissières, 3 limites de charge
        petites = [(round(z.width()), round(z.height())) for z in zones if z.width() < 44 or z.height() < 44]
        self.assertEqual(petites, [])

    def test_centre_bouton_de_barre_assez_large(self):
        from PySide6.QtQuick import QQuickItem
        v, errors = load("org.smoky.centre", "panel", 120, 38)
        self.assertEqual([e for e in errors if "propagateSizeHints" not in e], [])
        bouton = v.rootObject().findChild(QQuickItem, "boutonCentre")
        self.assertIsNotNone(bouton)
        self.assertGreaterEqual(bouton.property("largeur"), 44)   # Layout.*Width ; la barre fait 38 px de haut
        texte = (PLASMOIDS / "org.smoky.centre/contents/ui/main.qml").read_text()
        for l in ("Layout.minimumWidth: largeur", "Layout.preferredWidth: largeur", "Layout.fillHeight: true"):
            self.assertIn(l, texte)
        zones = zones_tactiles(bouton)
        self.assertEqual(len(zones), 1)
        self.assertEqual((zones[0].width(), zones[0].height()), (bouton.width(), bouton.height()))   # tout le bouton

    def test_centre_aucun_texte_coupe(self):
        """Audit du 22 déc. : « paysage · toucher pour tourner » coupé en « paysage · toucher p… »."""
        global CENTRE
        old = CENTRE
        try:
            for orientation in ("paysage", "portrait", "paysage inversé", "portrait inversé"):
                for hz, muet in ((120, False), (60, True)):
                    CENTRE = dict(old, screen=dict(old["screen"], orientation=orientation, hz=hz),
                                  bt=dict(old["bt"], device="Clavier +1"),
                                  sound=dict(old["sound"], muted=muet))
                    v, errors = load("org.smoky.centre", "desktop", 340, 700)
                    QTest.qWait(120)
                    coupes = []

                    def tour(it):
                        if it.isVisible() and it.property("truncated"):
                            coupes.append(it.property("text"))
                        for c in it.childItems():
                            tour(c)
                    tour(v.rootObject())
                    self.assertEqual(coupes, [], f"{orientation}, {hz} Hz")
                    self.assertIsNotNone(find_text(v.rootObject(), orientation))
        finally:
            CENTRE = old

    def test_centre_sans_couleur_en_dur(self):
        """Charte : couleurs de Theme seulement (l'audit a trouvé #A4A4AC, #8E8E96, #6A6A72, #FFFFFF)."""
        import re
        texte = (PLASMOIDS / "org.smoky.centre/contents/ui/main.qml").read_text()
        self.assertEqual(re.findall(r'"#[0-9A-Fa-f]{3,8}"', texte), [])

    def test_centre_tuile_son_coupe_et_rend(self):
        global CENTRE
        old = CENTRE
        try:
            for muet, attendu, detail in ((False, "/usr/libexec/smoky/centre muet on", "40 %"),
                                          (True, "/usr/libexec/smoky/centre muet off", "coupé")):
                CENTRE = dict(old, sound=dict(old["sound"], muted=muet))
                v, errors = load("org.smoky.centre", "desktop", 340, 700)
                QTest.qWait(120)
                r = v.rootObject()
                self.assertIsNotNone(find_text(r, detail))
                t = find_text(r, "Son")
                c = t.mapToScene(QPointF(t.width() / 2, t.height() / 2))
                QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, c.toPoint())
                QTest.qWait(60)
                self.assertIn(attendu, v._log.calls)
        finally:
            CENTRE = old

    def test_centre_limite_de_charge_choisie_tout_de_suite(self):
        """Le choix se voit au toucher, sans attendre que smokyd réécrive son état (lu toutes les 5 s)."""
        v, errors = load("org.smoky.centre", "desktop", 340, 700)
        QTest.qWait(120)
        r = v.rootObject()
        self.assertEqual(r.property("chargeAffichee"), "60")
        t = find_text(r, "80 %")
        c = t.mapToScene(QPointF(t.width() / 2, t.height() / 2))
        QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, c.toPoint())
        QTest.qWait(60)
        self.assertIn("smokyctl charge 80", v._log.calls)
        self.assertEqual(r.property("chargeAffichee"), "80")

    def test_centre_glissiere_touchee_au_bord(self):
        """La zone de la glissière dépasse la piste de 22 px : un doigt posé juste au-dessus règle quand même."""
        from PySide6.QtQuick import QQuickItem
        v, errors = load("org.smoky.centre", "desktop", 340, 700)
        QTest.qWait(120)
        piste = v.rootObject().findChild(QQuickItem, "pisteLum")
        self.assertIsNotNone(piste)
        c = piste.mapToScene(QPointF(piste.width() * 0.8, -8))
        QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, c.toPoint())
        QTest.qWait(60)
        self.assertTrue(any(x.startswith("/usr/libexec/smoky/centre lum ") for x in v._log.calls), v._log.calls)

    def test_centre_ne_lit_smokyd_que_panneau_ouvert(self):
        """Le bouton de la barre n'affiche rien de smokyd : pas de « cat state.json » toutes les 5 s pour rien."""
        v, errors = load("org.smoky.centre", "panel", 120, 38)
        QTest.qWait(100)
        sources = [c.property("connectedSources") for c in v.rootObject().childItems()
                   if c.objectName() in ("etatSmokyd", "etatCentre")]
        self.assertEqual(len(sources), 2)
        sources = [s.toVariant() if hasattr(s, "toVariant") else s for s in sources]
        self.assertEqual([list(s) for s in sources], [[], []])

    def test_logo_smoky_ouvre_le_menu(self):
        v = self.check("org.smoky.logo", "panel", 120, 38, "logo")
        r = v.rootObject()
        from PySide6.QtQuick import QQuickItem
        t = r.findChild(QQuickItem, "motSmoky")                    # « smoky » en Unbounded, dégradé de la maquette
        self.assertIsNotNone(t)
        self.assertGreater(t.width(), 40)
        c = t.mapToScene(QPointF(t.width() / 2, t.height() / 2))
        QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, c.toPoint())
        QTest.qWait(60)
        self.assertTrue(any("activateLauncherMenu" in x for x in v._log.calls), v._log.calls)

    def test_aujourdhui(self):
        v = self.check("org.smoky.aujourdhui", "desktop", 320, 260, "aujourdhui")
        rows = v.rootObject().upcoming()
        rows = rows.toVariant() if hasattr(rows, "toVariant") else rows
        titles = [r["x"]["title"] for r in rows]
        if today.hour < 21:                      # le TD commence dans 1 h (le soir, il passe à demain)
            self.assertIn("TD Allemand", titles)
        self.assertTrue(set(titles) <= {"TD Allemand", "CM Automatique"})

    def test_aujourdhui_cocher_un_devoir(self):
        v, errors = load("org.smoky.aujourdhui", "desktop", 320, 300)
        root = v.rootObject()
        root.markDone("hw1")
        QTest.qWait(50)
        self.assertIn("smoky-planner fait hw1", v._log.calls)
        rows = root.homework(); rows = rows.toVariant() if hasattr(rows, "toVariant") else rows
        self.assertEqual(len(rows), 0)                       # disparu tout de suite
        root.undo()
        QTest.qWait(50)
        self.assertIn("smoky-planner afaire hw1", v._log.calls)

    def test_aujourdhui_nuits_du_changement_d_heure(self):
        """Le lendemain était « + 24 h » : le dimanche de 25 h (25 oct. 2026) restait le même jour, et la veille du dimanche de
        23 h (28 mars 2027), il était sauté après 23 h. Séance annulée montrée, devoir de lundi sans « dem. »."""
        code = """
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
import test_widgets as w
from PySide6.QtCore import QDateTime
w.PLANNER = {"sessions": [{"title": "TD", "kind": "TD", "start": "2026-10-19T08:00", "end": "2026-10-19T10:00",
                           "weekly_until": "2026-12-20", "exdates": ["2026-10-26"], "room": ""}],
             "homework": [{"id": "h", "title": "x", "course": "", "due": "2026-10-26", "done": False},
                          {"id": "i", "title": "y", "course": "", "due": "2027-03-28", "done": False}]}
v, _ = w.load("org.smoky.aujourdhui", "desktop", 320, 300)
r = v.rootObject()
js = lambda x: x.toVariant() if hasattr(x, "toVariant") else x
out = []
for quand in ("2026-10-25T00:30:00", "2027-03-27T23:30:00"):
    r.setProperty("now", QDateTime.fromString(quand, "yyyy-MM-ddTHH:mm:ss"))
    out.append([[x["when"] for x in js(r.upcoming())], [h["label"] for h in js(r.homework())]])
print(json.dumps(out))
"""
        import subprocess
        s = subprocess.run([sys.executable, "-c", code, str(HERE)], env=dict(os.environ, TZ="Europe/Paris"),
                           capture_output=True, text=True, timeout=90)
        self.assertEqual(json.loads((s.stdout.splitlines() or ["null"])[-1]),
                         [[[], ["dem.", "28/03"]], [[], ["retard", "dem."]]], s.stderr[-1500:])

    def test_detecteur_partage(self):
        """Même détecteur que les applis (smoky_ui.capture) sur les widgets du bureau, à leurs tailles réelles : rien
        de coupé, rien hors de sa carte, cibles ≥ 44 px. Dans la barre (38 px de haut), seuls les textes comptent."""
        import io
        dossier = next(d for d in (HERE.parents[1] / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
                       if (d / "smoky_ui/capture.py").is_file())
        if str(dossier) not in sys.path:
            sys.path.insert(0, str(dossier))
        from smoky_ui import capture
        for pid, form, w, h in (("energie", "desktop", 300, 430), ("energie", "desktop", 300, 440),
                                ("centre", "desktop", 340, 700), ("aujourdhui", "desktop", 300, 250),
                                ("aujourdhui", "desktop", 300, 560), ("mode", "panel", 520, 38)):
            with self.subTest(widget=pid, largeur=w, hauteur=h):
                v, _ = load("org.smoky." + pid, form, w, h)
                lignes = capture.defauts_qml(v, io.StringIO())
                if form == "panel":
                    lignes = [l for l in lignes if not l.startswith("cible")]
                self.assertEqual(lignes, [])
                v.hide()

    def test_metadonnees(self):
        for pid in ("org.smoky.mode", "org.smoky.energie", "org.smoky.aujourdhui", "org.smoky.centre"):
            meta = json.loads((PLASMOIDS / pid / "metadata.json").read_text())
            self.assertEqual(meta["KPlugin"]["Id"], pid)
            self.assertEqual(meta["KPackageStructure"], "Plasma/Applet")


def zones_tactiles(item, out=None):
    """Zones tactiles visibles et actives (MouseArea) sous un élément."""
    out = [] if out is None else out
    if item.inherits("QQuickMouseArea") and item.isVisible() and item.isEnabled():
        out.append(item)
    for c in item.childItems():
        zones_tactiles(c, out)
    return out


def textes(item, out=None):
    """Textes visibles (QQuickText) sous un élément."""
    out = [] if out is None else out
    if item.inherits("QQuickText") and item.property("text") is not None \
            and item.isVisible() and item.property("text") != "":
        out.append(item)
    for c in item.childItems():
        textes(c, out)
    return out


def planner_charge():
    """4 cours demain (quelle que soit l'heure du test) et 3 devoirs : de quoi dépasser 250 px."""
    demain = today + timedelta(days=1)

    def seance(t, k, h, salle):
        return {"title": t, "kind": k, "start": demain.strftime(f"%Y-%m-%dT{h:02d}:00"),
                "end": demain.strftime(f"%Y-%m-%dT{h + 1:02d}:45"), "room": salle, "weekly_until": "", "exdates": []}
    return {"sessions": [seance("CM Automatique", "CM", 8, "Amphi B"), seance("TD Allemand", "TD", 10, "B204"),
                         seance("TP Électronique", "TP", 13, "Salle C12"), seance("Examen Maths", "Examen", 16, "Gymnase")],
            "homework": [{"id": f"h{i}", "title": t, "course": c, "done": False,
                          "due": (today + timedelta(days=i)).strftime("%Y-%m-%d")}
                         for i, (t, c) in enumerate((("Rédaction anglais", "Anglais"), ("Exercices 4 à 9", "Maths"),
                                                     ("Compte rendu TP", "Électronique")))]}


class AuDoigt(unittest.TestCase):
    """Audit du 22 déc. : les 5 widgets au doigt (Z13 en tablette), charte et débordements."""
    WIDGETS = ("org.smoky.logo", "org.smoky.mode", "org.smoky.centre", "org.smoky.energie", "org.smoky.aujourdhui")

    def setUp(self):
        global STATE, PLANNER
        self._etat, self._planner = STATE, PLANNER

    def tearDown(self):
        global STATE, PLANNER
        STATE, PLANNER = self._etat, self._planner

    def test_aucune_couleur_en_dur(self):
        """Charte : couleurs de Theme seulement (l'audit a trouvé #C8C8CE, #E6E6EA, #9A9AA2, #8E8E96, #FFFFFF…)."""
        import re
        mauvais = []
        for pid in self.WIDGETS:
            for i, l in enumerate((PLASMOIDS / pid / "contents/ui/main.qml").read_text().splitlines(), 1):
                code = l.split("//")[0]
                for m in re.findall(r'"#[0-9A-Fa-f]{3,8}"|"(?:white|black|gray|grey)"|Qt\.rgba\(', code):
                    mauvais.append(f"{pid}:{i} {m}")
        self.assertEqual(mauvais, [])

    def test_cibles_44_px_bureau(self):
        """Énergie : « en direct » se touchait sur ≈ 30 px ; Aujourd'hui : « Planner › » 24 px, « Annuler » ≈ 37 px."""
        global PLANNER
        PLANNER = planner_charge()
        for pid, w, h in (("org.smoky.energie", 300, 440), ("org.smoky.aujourdhui", 300, 560)):
            v, errors = load(pid, "desktop", w, h)
            QTest.qWait(150)
            if pid == "org.smoky.aujourdhui":
                v.rootObject().markDone("h0")                # fait apparaître « Annuler »
                QTest.qWait(80)
                self.assertIsNotNone(find_text(v.rootObject(), "Annuler"))
            zones = zones_tactiles(v.rootObject())
            self.assertGreaterEqual(len(zones), 3, pid)
            petites = [(round(z.width()), round(z.height())) for z in zones if z.width() < 44 or z.height() < 44]
            self.assertEqual(petites, [], pid)

    def test_cibles_de_la_barre_44_px_de_large(self):
        """Barre de 38 px de haut : logo et pastille prennent toute la hauteur et au moins 44 px de large."""
        for pid in ("org.smoky.logo", "org.smoky.mode"):
            v, errors = load(pid, "panel", 520, 38)
            QTest.qWait(120)
            zones = zones_tactiles(v.rootObject())
            self.assertTrue(zones, pid)
            for z in zones:
                self.assertGreaterEqual(z.width(), 44, pid)
                self.assertGreaterEqual(z.height(), 38, pid)

    def test_en_direct_ouvre_helper(self):
        v, errors = load("org.smoky.energie", "desktop", 300, 440)
        QTest.qWait(120)
        t = find_text(v.rootObject(), "en direct")
        self.assertIsNotNone(t)
        c = t.mapToScene(QPointF(t.width() / 2, t.height() + 10))   # doigt posé un peu sous le texte
        QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, c.toPoint())
        QTest.qWait(60)
        self.assertIn("smoky-helper", v._log.calls)

    def test_aujourdhui_s_adapte_a_4_cours_et_3_devoirs(self):
        """Avant : 250 px fixes, les devoirs passaient sous le bord du widget."""
        global PLANNER
        PLANNER = planner_charge()
        v, errors = load("org.smoky.aujourdhui", "desktop", 300, 250)
        QTest.qWait(150)
        r = v.rootObject()
        besoin = r.property("contentHeight")
        self.assertGreater(besoin, 250)                         # la hauteur demandée suit le contenu
        # à la hauteur demandée : tout est dans le widget, rien de coupé
        v.resize(300, int(besoin) + 1)
        QTest.qWait(150)
        for t in textes(r):
            haut = t.mapToScene(QPointF(0, 0)).y()
            self.assertGreaterEqual(haut, 0, t.property("text"))
            self.assertLessEqual(haut + t.height(), besoin + 1, t.property("text"))
            self.assertFalse(t.property("truncated"), t.property("text"))
        for titre in ("Examen Maths", "TP Électronique", "Devoir · Compte rendu TP"):
            self.assertIsNotNone(find_text(r, titre), titre)

    def test_aujourdhui_defile_proprement_si_plus_petit(self):
        """Widget gardé à 250 px par Plasma : la liste défile, coupée au bord (clip), l'en-tête reste visible."""
        from PySide6.QtQuick import QQuickItem
        global PLANNER
        PLANNER = planner_charge()
        v, errors = load("org.smoky.aujourdhui", "desktop", 300, 250)
        QTest.qWait(150)
        f = v.rootObject().findChild(QQuickItem, "defilement")
        self.assertIsNotNone(f)
        self.assertTrue(f.property("clip"))
        self.assertTrue(f.property("interactive"))
        self.assertGreater(f.property("contentHeight"), f.height())
        bas = f.mapToScene(QPointF(0, f.height())).y()
        self.assertLessEqual(bas, 250)
        self.assertIsNotNone(find_text(v.rootObject(), "AUJOURD’HUI"))

    def test_aujourdhui_planner_et_annuler_au_doigt(self):
        """Doigt posé juste au-dessus de « Planner › » (pastille de 24 px) puis sur « Annuler »."""
        global PLANNER
        PLANNER = planner_charge()
        v, errors = load("org.smoky.aujourdhui", "desktop", 300, 560)
        QTest.qWait(150)
        r = v.rootObject()
        t = find_text(r, "Planner ›")
        c = t.parentItem().mapToScene(QPointF(t.parentItem().width() / 2, -8))
        QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, c.toPoint())
        QTest.qWait(60)
        self.assertIn("smoky-planner", v._log.calls)
        r.markDone("h1")
        QTest.qWait(80)
        t = find_text(r, "Annuler")
        bandeau = t.parentItem()
        self.assertGreaterEqual(bandeau.height(), 44)
        c = t.mapToScene(QPointF(t.width() / 2, bandeau.height() / 2 - t.y() - 18))   # haut du bandeau
        QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, c.toPoint())
        QTest.qWait(60)
        self.assertIn("smoky-planner afaire h1", v._log.calls)

    def test_polices_explicites(self):
        """Chaque texte des widgets de bureau est en Inter ou Unbounded (« Plus de cours… » n'avait pas de police)."""
        global PLANNER
        for planner in (planner_charge(), {"sessions": [], "homework": []}):
            PLANNER = planner
            for pid in ("org.smoky.aujourdhui", "org.smoky.energie", "org.smoky.centre"):
                v, errors = load(pid, "desktop", 340, 700)
                QTest.qWait(120)
                autres = sorted({(t.property("text"), t.property("font").family()) for t in textes(v.rootObject())
                                 if t.property("font").family() not in ("Inter", "Unbounded")})
                self.assertEqual(autres, [], pid)

    def test_pastille_avis_visibles_sans_survol(self):
        """XG branché / BEAST arrêté sur batterie n'étaient que dans l'infobulle : rien au doigt."""
        global STATE
        for hint, libelle in (("xg_detected", "XG branché"), ("beast_released", "BEAST arrêté"),
                              ("xg_enabled_but_absent", "XG absent")):
            STATE = dict(self._etat, mode="SECTEUR", hint=hint, egpu_enabled=False)
            v, errors = load("org.smoky.mode", "panel", 520, 38)
            QTest.qWait(150)
            t = find_text(v.rootObject(), libelle)
            self.assertIsNotNone(t, hint)
            droite = t.mapToScene(QPointF(t.width(), 0)).x()
            self.assertLessEqual(droite, v.rootObject().property("largeurVue"), hint)   # compté dans la largeur
            self.assertGreaterEqual(t.property("font").pixelSize(), 11)
            # un toucher ouvre toujours SMOKY Helper (l'explication complète y est)
            c = t.mapToScene(QPointF(t.width() / 2, t.height() / 2))
            QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, c.toPoint())
            QTest.qWait(60)
            self.assertIn("smoky-helper", v._log.calls)
        STATE = dict(self._etat, hint="none")
        v, errors = load("org.smoky.mode", "panel", 520, 38)
        QTest.qWait(150)
        for libelle in ("XG branché", "BEAST arrêté", "XG absent"):
            self.assertIsNone(find_text(v.rootObject(), libelle))


class Sobriete(unittest.TestCase):
    """Rien dans la barre ni sur le bureau ne doit s'animer sans fin : KWin redessinerait l'écran à chaque
    image (vu sur le Z13 : 22–31 % du processeur au repos)."""
    def test_pas_d_animation_infinie(self):
        for f in sorted(PLASMOIDS.glob("org.smoky.*/contents/ui/*.qml")):
            self.assertNotIn("Animation.Infinite", f.read_text(), f.name)

    def test_lectures_espacees(self):
        import re
        for f in sorted(PLASMOIDS.glob("org.smoky.*/contents/ui/*.qml")):
            s = f.read_text()
            for m in re.finditer(r'connectedSources:[^\n]*(stats|state\.json)[^\n]*\n\s*interval: ([\w.]+)', s):
                if m.group(2).isdigit():
                    self.assertGreaterEqual(int(m.group(2)), 5000, f"{f.parent.parent.parent.name} : {m.group(0)[:60]}")
                else:   # période calculée : vérifiée par un test de comportement (ci-dessous pour Énergie)
                    self.assertIn(m.group(2), ("root.periodeMesures", "root.periodeEtat"), f.parent.parent.parent.name)

    def test_aucun_etat_relu_en_boucle(self):
        """L'état et l'emploi du temps arrivent quand ils changent (Suivi) : seul le centre, panneau ouvert, relit."""
        for f in sorted(PLASMOIDS.glob("org.smoky.*/contents/ui/*.qml")):
            if "org.smoky.centre" not in str(f):
                self.assertNotIn("cat /run/smoky", f.read_text(), str(f))
                self.assertNotIn("planner.json\\\"", f.read_text(), str(f))

    def test_energie_carte_graphique_seulement_en_beast(self):
        """Hors BEAST : aucun script Python, les applis viennent avec l'état. En BEAST : toutes les 10 s, 30 s sur batterie,
        par la même commande que la pastille (Plasma n'en lance qu'une)."""
        global STATE
        old = STATE
        gpu = ["/usr/libexec/smoky/stats --gpu-seul"]
        try:
            for etat, sources, periode in ((dict(old, mode="SILENT", on_ac=False), [], 30000),
                                           (dict(old, mode="SECTEUR", on_ac=True), [], 10000),
                                           (old, gpu, 10000), (dict(old, on_ac=False), gpu, 30000)):
                STATE = etat
                v, errors = load("org.smoky.energie", "desktop", 300, 430)
                QTest.qWait(100)
                mesures, = [c for c in v.rootObject().childItems() if c.objectName() == "mesures"]
                self.assertEqual(mesures.property("connectedSources").toVariant(), sources, etat["mode"])
                self.assertEqual(mesures.property("interval"), periode, etat["mode"])
                suivi, = [c for c in v.rootObject().childItems() if c.objectName() == "suivi"]
                self.assertEqual(suivi.property("options"), "" if sources else "--top", etat["mode"])
                self.assertEqual([e for e in errors if "propagateSizeHints" not in e], [])
        finally:
            STATE = old


if __name__ == "__main__":
    unittest.main()
