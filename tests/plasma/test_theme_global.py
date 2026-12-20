"""Thème global SMOKY (org.smoky.desktop), v1.01 : écran de chargement de session et sélecteur de fenêtres.
    python3 -m unittest discover -s tests/plasma

Mesuré sur le Z13 (20 déc.) : Plasma avait recopié le thème dans ~/.config/kdedefaults (ksplashrc :
Engine=KSplashQML, Theme=org.smoky.desktop ; kwinrc : [TabBox] LayoutName=org.kde.breeze.desktop), alors que
le thème n'avait pas d'écran de chargement et que ce sélecteur n'existe plus dans Plasma 6.8.
"""
import configparser, os, subprocess, sys, tempfile, unittest
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[2]
SHARE = Path(os.environ.get("SMOKY_SHARE", ROOT / "system/usr/share"))
LNF = SHARE / "plasma/look-and-feel/org.smoky.desktop"
SCRIPT = Path(os.environ.get("SMOKY_APPLIQUER_THEME", ROOT / "system/usr/libexec/smoky/appliquer-theme"))
# sélecteurs livrés par KWin 6.8 (liste relevée sur le Z13 : /usr/share/kwin/tabbox)
SELECTEURS_KWIN = {"big_icons", "compact", "coverswitch", "flipswitch", "sidebar", "thumbnail_grid"}


def lire_defaults():
    """Le fichier defaults d'un thème global : groupes « [fichier][groupe] » → {clé: valeur}."""
    groupes, courant = {}, None
    for ligne in (LNF / "contents/defaults").read_text().splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#"):
            continue
        if ligne.startswith("["):
            courant = groupes.setdefault(ligne, {})
        else:
            k, v = ligne.split("=", 1)
            courant[k.strip()] = v.strip()
    return groupes


class Defaults(unittest.TestCase):
    def test_selecteur_qui_existe(self):
        g = lire_defaults()
        self.assertIn(g["[kwinrc][WindowSwitcher]"]["LayoutName"], SELECTEURS_KWIN)

    def test_ecran_de_chargement_du_theme(self):
        self.assertEqual(lire_defaults()["[KSplash]"]["Theme"], "org.smoky.desktop")
        self.assertTrue((LNF / "contents/splash/Splash.qml").is_file())
        self.assertTrue((LNF / "contents/splash/images/logo.png").is_file())


class EcranDeChargement(unittest.TestCase):
    """Splash.qml chargé comme le fait ksplashqml : plein écran, « stage » fourni de l'extérieur."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtQml import QQmlEngine, QQmlComponent
        from PySide6.QtCore import QUrl
        cls.app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
        cls.engine = QQmlEngine()
        cls.comp = QQmlComponent(cls.engine, QUrl.fromLocalFile(str(LNF / "contents/splash/Splash.qml")))

    def creer(self, w=1536, h=960):
        self.assertFalse(self.comp.isError(), [e.toString() for e in self.comp.errors()])
        o = self.comp.create()
        self.assertIsNotNone(o, [e.toString() for e in self.comp.errors()])
        o.setProperty("width", w); o.setProperty("height", h)
        return o

    def couleurs_points(self, o):
        from PySide6.QtQuick import QQuickItem
        points = o.findChild(QQuickItem, "points")
        return [c.property("color").name() for c in points.childItems() if c.property("radius") == 4]

    def test_logo_centre_comme_plymouth(self):
        from PySide6.QtQuick import QQuickItem
        for w, h in ((1536, 960), (1920, 1200), (960, 1536)):          # 125 %, 100 %, tablette verticale
            with self.subTest(ecran=(w, h)):
                o = self.creer(w, h)
                logo = o.findChild(QQuickItem, "logo")
                self.assertEqual(logo.property("sourceSize").width(), 1000)  # le fichier est bien lu
                lw, lh = logo.width(), logo.height()
                self.assertAlmostEqual(lw, w * 0.46, delta=1)
                self.assertAlmostEqual(lh / lw, 247 / 1000, delta=0.01)  # proportions du logo gardées
                self.assertAlmostEqual(logo.x() + lw / 2, w / 2, delta=1)
                self.assertAlmostEqual(logo.y() + lh / 2, h * 0.42, delta=1)
                points = o.findChild(QQuickItem, "points")
                self.assertLess(points.y() + points.height(), h)         # rien hors de l'écran
                self.assertEqual(o.property("color").name(), "#070709")

    def test_points_suivent_les_etapes(self):
        o = self.creer()
        allumes = []
        for etape in range(0, 7):
            o.setProperty("stage", etape)
            allumes.append(o.property("allumes"))
        self.assertEqual(allumes, [0, 1, 1, 2, 2, 3, 3])
        self.assertEqual(len(self.couleurs_points(o)), 3)


def faux_kconfig(dossier: Path):
    """kreadconfig6 / kwriteconfig6 minimaux (--file chemin absolu, --group, --key, valeur ou --delete)."""
    code = r'''#!/usr/bin/env python3
import configparser, sys
a = sys.argv[1:]; o = {}; reste = []
i = 0
while i < len(a):
    if a[i] in ("--file", "--group", "--key"): o[a[i]] = a[i + 1]; i += 2
    else: reste.append(a[i]); i += 1
c = configparser.ConfigParser(interpolation=None, strict=False); c.optionxform = str
c.read(o["--file"])
g, k = o["--group"], o["--key"]
if sys.argv[0].endswith("kreadconfig6"):
    print(c.get(g, k, fallback="")); sys.exit(0)
if "--delete" in reste:
    if c.has_section(g): c.remove_option(g, k)
else:
    if not c.has_section(g): c.add_section(g)
    c.set(g, k, reste[0])
with open(o["--file"], "w") as f: c.write(f, space_around_delimiters=False)
with open(o["--file"] + ".ecritures", "a") as f: f.write(" ".join(a) + "\n")
'''
    for nom in ("kreadconfig6", "kwriteconfig6"):
        (dossier / nom).write_text(code); (dossier / nom).chmod(0o755)
    (dossier / "plasma-apply-cursortheme").write_text("#!/bin/sh\n"); (dossier / "plasma-apply-cursortheme").chmod(0o755)


def lire_ini(f: Path, groupe, cle):
    c = configparser.ConfigParser(interpolation=None, strict=False); c.optionxform = str
    c.read(f)
    return c.get(groupe, cle, fallback=None)


@unittest.skipUnless(SCRIPT.exists(), "script absent")
class Reparation(unittest.TestCase):
    def preparer(self, defauts=None, perso=None, selecteurs=("thumbnail_grid", "sidebar")):
        d = Path(tempfile.mkdtemp(prefix="selecteur")); self.d = d
        self.cfg = d / "cfg"; (self.cfg / "smoky").mkdir(parents=True); (self.cfg / "kdedefaults").mkdir()
        for marque in ("theme-v3", "curseur-v1", "maquette-v1"):              # le reste du thème est déjà fait
            (self.cfg / "smoky" / marque).write_text("x")
        if defauts is not None:
            (self.cfg / "kdedefaults/kwinrc").write_text(f"[TabBox]\nLayoutName={defauts}\n\n[org.kde.kdecoration2]\nlibrary=org.kde.breeze\n")
        if perso is not None:
            (self.cfg / "kwinrc").write_text(f"[TabBox]\nLayoutName={perso}\nHighlightWindows=false\n")
        b = d / "bin"; b.mkdir(); faux_kconfig(b)
        sel = d / "tabbox"; sel.mkdir()
        for s in selecteurs:
            (sel / s).mkdir()
        self.env = dict(os.environ, XDG_CONFIG_HOME=str(self.cfg), HOME=str(d), PATH=f"{b}:{os.environ['PATH']}",
                        SMOKY_SELECTEURS=str(sel), SMOKY_LOOKANDFEEL=str(d / "lnf"))

    def lancer(self, fois=2):
        for _ in range(fois):                       # 2e ouverture de session : plus rien à faire
            r = subprocess.run(["bash", str(SCRIPT)], env=self.env, capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)

    def ecritures(self, f):
        e = Path(str(f) + ".ecritures")
        return e.read_text().splitlines() if e.exists() else []

    def test_valeur_cassee_des_defauts_remplacee(self):
        self.preparer(defauts="org.kde.breeze.desktop")
        self.lancer()
        f = self.cfg / "kdedefaults/kwinrc"
        self.assertEqual(lire_ini(f, "TabBox", "LayoutName"), "thumbnail_grid")
        self.assertEqual(lire_ini(f, "org.kde.kdecoration2", "library"), "org.kde.breeze")   # le reste intact
        self.assertEqual(len(self.ecritures(f)), 1)                                            # une seule fois

    def test_valeur_cassee_choisie_retiree_sans_toucher_au_reste(self):
        self.preparer(perso="org.kde.breeze.desktop")
        self.lancer()
        f = self.cfg / "kwinrc"
        self.assertIsNone(lire_ini(f, "TabBox", "LayoutName"))
        self.assertEqual(lire_ini(f, "TabBox", "HighlightWindows"), "false")

    def test_selecteur_existant_jamais_touche(self):
        self.preparer(defauts="sidebar", perso="coverswitch")
        self.lancer()
        self.assertEqual(self.ecritures(self.cfg / "kdedefaults/kwinrc"), [])
        self.assertEqual(self.ecritures(self.cfg / "kwinrc"), [])

    def test_breeze_garde_s_il_existe_encore(self):
        # si un Plasma futur livre de nouveau ce sélecteur (dossier KWin ou thème global), on n'y touche pas
        self.preparer(defauts="org.kde.breeze.desktop", selecteurs=("thumbnail_grid", "org.kde.breeze.desktop"))
        self.lancer()
        self.assertEqual(self.ecritures(self.cfg / "kdedefaults/kwinrc"), [])
        self.preparer(defauts="org.kde.breeze.desktop")
        (self.d / "lnf/org.kde.breeze.desktop/contents/windowswitcher").mkdir(parents=True)
        self.lancer()
        self.assertEqual(self.ecritures(self.cfg / "kdedefaults/kwinrc"), [])

    def test_compte_sans_fichier_kwin(self):
        self.preparer()
        self.lancer()
        self.assertFalse((self.cfg / "kwinrc").exists())
        self.assertFalse((self.cfg / "kdedefaults/kwinrc").exists())


if __name__ == "__main__":
    unittest.main()
