"""Carte « Sauvegarde » de SMOKY Helper, dans la vraie fenêtre et avec la vraie commande (faux compte) : sauvegarder, choisir
la clé, voir puis restaurer, annuler, erreurs, clavier, noms lus par le lecteur d'écran, fenêtre jamais figée, rien de coupé.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/sauvegarde
SMOKY_CAPTURES=<dossier> : y enregistre les captures.
"""
import json, os, shutil, subprocess, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bac import LIBS, PDF, SYSTEME, Bac, executable          # noqa: E402

HELPER = Path(os.environ.get("SMOKY_HELPER_DIR", SYSTEME / "usr/libexec/smoky-helper"))
CAPTURES = os.environ.get("SMOKY_CAPTURES", "")

PILOTE = r"""
import json, os, sys, time
from pathlib import Path
helper_dir, ui, scenario, largeur = sys.argv[1:5]
sys.path[:0] = [helper_dir, ui]
from PySide6.QtCore import QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QAccessible, QFont, QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
import smoky_helper as h
from smoky_ui import capture
app = QGuiApplication([])
for f in sorted(Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf")):
    QFontDatabase.addApplicationFont(str(f))
app.setFont(QFont(os.environ.get("POLICE", "Inter")))
QAccessible.setActive(True)
helper = h.Helper()
sv = helper.sauvegarde
engine = QQmlApplicationEngine()
engine.addImportPath(ui + "/qml")
engine.rootContext().setContextProperty("helper", helper)
engine.rootContext().setContextProperty("logoUrl", "")
engine.load(QUrl.fromLocalFile(helper_dir + "/main.qml"))
w = capture.fenetre(engine.rootObjects()[0])
w.setWidth(int(largeur)); w.setHeight(int(os.environ.get("HAUTEUR", "2800")))
w.requestActivate()
QTest.qWaitForWindowExposed(w)
s = {"defauts": []}

def tous(nom):
    return [i for i in capture._tous(w.contentItem()) if i.objectName() == nom and i.isVisible()]

def attendre(condition, delai=20):
    fin = time.monotonic() + delai
    while not condition():
        if time.monotonic() > fin:
            raise SystemExit("délai dépassé : " + repr((sv.occupe, sv.erreur, sv.etat)))
        QTest.qWait(20)

def libre():
    return sv.etat["pret"] and not sv.occupe and not sv._lecture

def page():
    f = tous("carteSauvegarde")[0].parentItem()
    while not f.inherits("QQuickFlickable"): f = f.parentItem()
    return f, max(0, f.property("contentHeight") - f.height())

def clic(nom, i=0):
    b = tous(nom)[i]
    f, bas = page()
    y = b.mapToItem(f, QPointF(0, 0)).y()
    if y < 0 or y + b.height() > f.height():              # sous le bord (fenêtre basse) : on fait défiler jusqu'à lui
        f.setProperty("contentY", max(0, min(bas, f.property("contentY") + y - f.height() / 3)))
        QTest.qWait(50)
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, b.mapToScene(QPointF(b.width() / 2, b.height() / 2)).toPoint())
    QTest.qWait(30)
    return b

def texte(nom):
    return next((i.property("text") for i in tous(nom)), None)

def lisibles():
    return [i.property("text") for i in capture._tous(tous("carteSauvegarde")[0]) if i.isVisible() and i.inherits("QQuickText")]

def nom(it):
    return QAccessible.queryAccessibleInterface(it).text(QAccessible.Name)

def image(n):
    QTest.qWait(350)
    f, bas = page()                                       # fenêtre basse : la page entière, écran par écran
    ici, y = f.property("contentY"), 0
    while True:
        f.setProperty("contentY", min(y, bas))
        QTest.qWait(30)
        s["defauts"] += capture.defauts_qml(w, open(os.devnull, "w"))
        if y >= bas: break
        y += f.height() / 2
    f.setProperty("contentY", ici)
    if os.environ.get("SMOKY_CAPTURES"):
        c = tous("carteSauvegarde")[0]
        p = c.mapToScene(QPointF(0, 0))
        r = w.grabWindow()
        k = r.devicePixelRatio()
        r.copy(0, int((p.y() - 14) * k), r.width(), int((c.height() + 28) * k)).save(f"{os.environ['SMOKY_CAPTURES']}/sauvegarde-{n}-{largeur}.png")

try:
    exec(open(sys.argv[5]).read())
finally:                                                  # une commande a sa propre session : elle écrirait encore dans le bac effacé
    fin = time.monotonic() + 30
    while (sv.occupe or sv._lecture) and time.monotonic() < fin:
        QTest.qWait(20)
print("RESULTAT " + json.dumps(s, ensure_ascii=False), flush=True)
os._exit(0)
"""


class Carte(Bac):
    def setUp(self):
        super().setUp()
        self.remplir()
        lib = LIBS / "smoky-sauvegarde"
        self.commande = executable(self.d / "commande", f'#!/bin/sh\nPYTHONPATH="{lib}" exec "{sys.executable}" -m smoky_sauvegarde.app "$@"\n')

    def piloter(self, scenario, largeur=460, erreurs_qml=True, **env):
        (self.d / "pilote.py").write_text(PILOTE)
        (self.d / "scenario.py").write_text(scenario)
        fontes = SYSTEME / "usr/share/fonts/smoky"
        e = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "SMOKY_RUN_DIR": str(self.d / "run"), "SMOKY_NOUVEAUTES": "/dev/null",
             "SMOKY_ESSAIS": "/dev/null", "SMOKY_SAUVEGARDE_CMD": str(self.commande), "SMOKY_FONTS_DIR": str(fontes),
             "SMOKY_CAPTURES": CAPTURES, **env}
        r = subprocess.run([sys.executable, str(self.d / "pilote.py"), str(HELPER), str(LIBS / "smoky-ui"), "-", str(largeur),
                            str(self.d / "scenario.py")], env=e, capture_output=True, text=True, timeout=120)
        self.assertEqual([l for l in r.stderr.splitlines() if ".qml" in l and ("Error" in l or "loop" in l)], [])
        ligne = next((l for l in r.stdout.splitlines() if l.startswith("RESULTAT ")), None)
        self.assertIsNotNone(ligne, r.stdout + r.stderr[-2500:])
        return json.loads(ligne[9:])

    PARCOURS = r"""
if float(w.height()) < 1000:                              # fenêtre basse : la carte ne lit rien tant qu'on n'a pas défilé jusqu'à elle
    QTest.qWait(600)
    s["avant_ecran"] = sv.etat["pret"]
    page()[0].setProperty("contentY", page()[1])
attendre(libre)
s["vide"] = [texte("sauvegardeTitre"), len(tous("ouvrirRestauration"))]
image("vide")
clic("sauvegardeCle")
attendre(lambda: libre() and sv.etat["cle"])
s["cle"] = [sv.etat["cle"], tous("sauvegardeCle")[0].property("active"), tous("sauvegardeIci")[0].property("active"), sv.avis]
clic("sauvegarderMaintenant")
s["en_cours"] = [sv.occupe, texte("sauvegarderMaintenant"), tous("sauvegarderMaintenant")[0].isEnabled()]
attendre(lambda: libre() and sv.etat["sauvegardes"])
s["faite"] = [texte("sauvegardeTitre")[:36], sv.avis[:26], tous("sauvegarderMaintenant")[0].isEnabled()]
image("faite")
# quelque chose change, puis on restaure : aperçu, premier toucher (arme), second (fait)
budget = Path(os.environ["HOME"], ".local/share/smoky-budget/budget.json")
avant = budget.read_bytes()
budget.write_text('{"operations": []}')
clic("ouvrirRestauration")
s["liste"] = len(tous("sauvegardeDatee"))
clic("sauvegardeDatee")
attendre(lambda: libre() and "nom" in sv.apercu)
s["apercu"] = [l for l in lisibles() if l.startswith("•  ")]
image("apercu")
clic("restaurerSauvegarde")
s["arme"] = [budget.read_text(), nom(tous("restaurerSauvegarde")[0])]
image("confirmer")
clic("restaurerSauvegarde")
attendre(lambda: libre() and sv.etat["annuler"])
s["restaure"] = [budget.read_bytes() == avant, sv.avis, len(tous("sauvegardeApercu"))]
image("restauree")
if os.environ.get("SMOKY_CAPTURES"):
    w.grabWindow().save(f"{os.environ['SMOKY_CAPTURES']}/sauvegarde-fenetre-{largeur}.png")
clic("annulerRestauration"); clic("annulerRestauration")
attendre(lambda: libre() and not sv.etat["annuler"])
s["annule"] = [budget.read_text(), sv.avis]
clic("sauvegardeExclus")
image("exclus")
s["exclus"] = [l for l in lisibles() if "trousseau" in l]
s["non_chiffree"] = texte("sauvegardeNonChiffree")
"""

    def parcours(self, largeur, **env):
        self.cle("CLÉ <b>USB")
        s = self.piloter(self.PARCOURS, largeur, **env)
        self.assertFalse(s.get("avant_ecran", False))
        self.assertEqual(s["vide"], ["Aucune sauvegarde", 0])
        self.assertEqual(s["cle"], ["CLÉ <b>USB", True, False, "Dossier de sauvegarde changé"])
        self.assertEqual(s["en_cours"], ["faire", "Sauvegarde en cours…", False])
        self.assertEqual(s["faite"], ["Dernière sauvegarde : aujourd'hui à ", "Sauvegarde faite et relue ", True])
        self.assertEqual(s["liste"], 1)
        self.assertTrue(any(l.startswith("•  Budget : 1 fichier remplacé") for l in s["apercu"]), s["apercu"])
        self.assertEqual(s["arme"], ['{"operations": []}', "Toucher encore : remplacer les fichiers"])
        self.assertEqual(s["restaure"], [True, "Restauré", 0])
        self.assertEqual(s["annule"], ['{"operations": []}', "Restauration annulée : tout est comme avant"])
        self.assertEqual(len(s["exclus"]), 1)
        self.assertIn("n'est pas chiffrée", s["non_chiffree"])
        self.assertEqual(s["defauts"], [])

    def test_parcours_complet_400(self):
        self.parcours(400)

    def test_parcours_complet_460(self):
        self.parcours(460)

    def test_parcours_complet_770(self):
        self.parcours(770)

    def test_parcours_complet_fenetre_basse_police_classique(self):
        self.parcours(400, HAUTEUR="600", POLICE="Nunito")            # taille minimale de Helper

    def test_erreurs_en_francais_dans_la_carte(self):
        """Clé retirée, appli ouverte, police classique : dit en toutes lettres, rien de coupé."""
        self.cle()
        self.cli("dossier", str(self.d / "medias/MA CLÉ"))
        self.cli("faire")
        (self.home / "Documents/SMOKY Notes/Physique/notebook.json").write_text('{"name": "Physique", "pages": []}')
        self.appli_ouverte("/usr/bin/python3", "-m", "smoky_notes.main")
        s = self.piloter(r"""
attendre(libre)
clic("ouvrirRestauration"); clic("sauvegardeDatee")
attendre(lambda: libre() and "nom" in sv.apercu)
s["ouverte"] = [[l for l in lisibles() if l.startswith("Ferme d")], len(tous("restaurerSauvegarde"))]
image("appli-ouverte")
Path(os.environ["SMOKY_MOUNTS"]).write_text("")
clic("sauvegarderMaintenant")
attendre(libre)
s["retiree"] = [texte("sauvegardeProbleme"), texte("sauvegardeTitre")[:34]]
image("cle-retiree")
""", POLICE="Nunito")
        self.assertEqual(s["ouverte"], [["Ferme d'abord : Notes"], 0])
        self.assertIn("« MA CLÉ » n'est pas branché", s["retiree"][0])
        self.assertEqual(s["retiree"][1], "Dernière sauvegarde : aujourd'hui ")          # la dernière sauvegarde reste connue sans la clé
        self.assertEqual(s["defauts"], [])

    def test_pc_neuf_ce_qu_il_reste_a_faire(self):
        """Après une restauration sur un PC neuf, la carte garde à l'écran quoi reconnecter (l'avis ne durait qu'un instant et
        ne parlait que de Planner)."""
        cle = self.cle()
        self.cli("dossier", str(cle))
        self.cli("faire")
        for x in ("Documents", ".local", ".config"):
            shutil.rmtree(self.home / x)
        self.cli("dossier", str(cle))
        for largeur in (400, 770):
            s = self.piloter(r"""
attendre(libre)
if not sv.etat["annuler"]:
    clic("ouvrirRestauration"); clic("sauvegardeDatee")
    attendre(lambda: libre() and "nom" in sv.apercu)
    s["apercu"] = [l for l in lisibles() if "reconnecte-toi à la Moodle" in l]
    image("neuf-apercu")
    clic("restaurerSauvegarde"); clic("restaurerSauvegarde")
    attendre(lambda: libre() and sv.etat["annuler"])
    s["avis"] = sv.avis
s["rappels"] = [i.property("text") for i in tous("sauvegardeRappel")]
image("neuf-restauree")
if "avis" not in s:
    clic("sauvegardeAuto")
    attendre(lambda: libre() and sv.etat["auto"])
    s["apres_auto"] = len(tous("sauvegardeRappel"))
    clic("annulerRestauration"); clic("annulerRestauration")
    attendre(lambda: libre() and not sv.etat["annuler"])
    s["annulee"] = len(tous("sauvegardeRappel"))
""", largeur)
            self.assertEqual([r.split(" :")[0] for r in s["rappels"]],
                             ["•  Campus", "•  NAS", "•  Planner › Importer", "•  Sauvegarde automatique"])
            self.assertEqual(s["defauts"], [])
            if largeur == 400:
                self.assertEqual((len(s["apercu"]), s["avis"]), (1, "Restauré. Il reste à faire : c'est écrit dans la carte"))
        self.assertEqual((s["apres_auto"], s["annulee"]), (3, 0))

    def test_lecture_en_route_pendant_une_annulation(self):
        """Retour dans la fenêtre puis « Annuler » aussitôt : la lecture partie avant l'annulation répond après elle. La carte
        gardait cet état périmé (« restauration à annuler », voire « interrompue : annule-la »)."""
        self.cli("faire")
        (self.home / ".local/share/smoky-budget/budget.json").write_text('{"operations": []}')
        self.cli("restaurer", next(iter((self.home / "Documents/SMOKY Sauvegardes").glob("*.zip"))).name, "--oui")
        executable(self.d / "traine", f'''#!/bin/sh
if [ "$1" = etat ] && [ -e "{self.d}/trainer" ]; then
    rm "{self.d}/trainer"; r=$("{self.commande}" "$@"); touch "{self.d}/lu"; sleep 3; echo "$r"
else exec "{self.commande}" "$@"; fi
''')
        s = self.piloter(r"""
attendre(libre)
s["avant"] = bool(sv.etat["annuler"])
d = Path(sys.argv[5]).parent
(d / "trainer").touch()
sv.lire()
attendre((d / "lu").exists)                               # l'état d'avant est lu, pas encore rendu
sv.annuler()
attendre(lambda: not sv.occupe)
s["encore"] = sv._lecture
attendre(lambda: not sv._lecture and not sv.occupe)
s["apres"] = [sv.etat["annuler"], sv.etat["probleme"]]
""", SMOKY_SAUVEGARDE_CMD=str(self.d / "traine"))
        self.assertEqual((s["avant"], s["encore"], s["apres"]), (True, True, ["", ""]))

    def test_fenetre_jamais_figee(self):
        """Une clé qui met 2 s à répondre : la fenêtre continue de vivre."""
        executable(self.d / "lente", f'#!/bin/sh\nsleep 2\nexec "{self.commande}" "$@"\n')
        s = self.piloter(r"""
attendre(libre)
trous, dernier = [], [time.monotonic()]
t = QTimer()
def battre():
    n = time.monotonic(); trous.append(n - dernier[0]); dernier[0] = n
t.timeout.connect(battre); t.start(10)
debut = time.monotonic()
clic("sauvegarderMaintenant")
attendre(lambda: not sv.occupe)
s["duree"], s["trou"] = time.monotonic() - debut, max(trous)
""", SMOKY_SAUVEGARDE_CMD=str(self.d / "lente"))
        self.assertGreater(s["duree"], 2)
        self.assertLess(s["trou"], 0.8)

    def test_l_etat_lu_pendant_une_sauvegarde_n_est_pas_garde(self):
        """Une lecture commencée avant la fin d'une commande rend l'état d'avant : la carte le gardait (« Annuler la
        restauration » proposé après l'annulation), sa relecture étant refusée puisqu'une lecture était en cours."""
        lent = f'''#!/bin/sh
if [ "$1" = etat ] && [ -e "{self.d}/lent" ]; then
  r=$("{self.commande}" "$@"); rm "{self.d}/lent"
  while [ ! -e "{self.d}/reponds" ]; do sleep 0.05; done
  echo "$r"; exit
fi
exec "{self.commande}" "$@"
'''
        executable(self.d / "lente", lent)
        s = self.piloter(r"""
bac = Path(sys.argv[5]).parent
attendre(libre)
(bac / "lent").touch()
sv.lire()
attendre(lambda: not (bac / "lent").exists())             # l'état d'avant est lu, pas encore rendu
clic("sauvegarderMaintenant")
attendre(lambda: not sv.occupe)
(bac / "reponds").touch()
attendre(libre)
s["titre"] = texte("sauvegardeTitre")
""", SMOKY_SAUVEGARDE_CMD=str(self.d / "lente"))
        self.assertIn("aujourd'hui", s["titre"])

    def test_clavier_et_lecteur_d_ecran(self):
        self.cle()
        self.cli("faire")
        s = self.piloter(r"""
attendre(libre)
def tab():
    QTest.keyClick(w, Qt.Key_Tab); QTest.qWait(15)
    return nom(w.activeFocusItem())
s["noms"] = []
for _ in range(40):
    n = tab()
    if n in s["noms"]:
        break
    s["noms"].append(n)
for _ in range(40):
    if tab() == "Sauvegarde automatique chaque jour":
        break
QTest.keyClick(w, Qt.Key_Return)
attendre(lambda: libre() and sv.etat["auto"])
i = w.activeFocusItem()
s["auto"] = [i is not None and i.objectName(), bool(QAccessible.queryAccessibleInterface(tous("sauvegardeAuto")[0]).state().checked)]
""")
        for n in ("Sauvegarder maintenant", "Sauvegarder sur : ce PC, dossier Documents", "Sauvegarder sur : MA CLÉ",
                  "Sauvegarder dans un autre dossier", "Sauvegarde automatique chaque jour", "Restaurer une sauvegarde",
                  "Voir ce qui n'est pas sauvegardé"):
            self.assertIn(n, s["noms"])
        self.assertEqual(s["auto"], ["sauvegardeAuto", True])      # Entrée l'a basculée, le focus est resté
        self.assertIn("enable --now smoky-sauvegarde.timer", self.journal.read_text())

    def test_mes_documents(self):
        """v1.25 : taille montrée avant de choisir, refus clair sans clé, copie, fichier retrouvé et remis à côté du sien."""
        img = self.home / "Images"
        img.mkdir()
        (img / ("vacances à la mer avec un nom vraiment très long " * 3 + ".jpg")).write_bytes(PDF)
        (img / "plage.jpg").write_bytes(PDF)
        (img / "mot de passe.txt").write_text("x")
        cle = self.cle("CLÉ <b>USB")
        for largeur, env in ((400, {"POLICE": "Nunito", "HAUTEUR": "600"}), (460, {}), (770, {})):
            self.cli("dossier", "defaut")
            self.cli("documents", "choisir", "aucun")
            shutil.rmtree(cle / "SMOKY Sauvegardes", ignore_errors=True)
            (img / "plage.jpg").write_bytes(PDF)
            for f in img.glob("*(copie du*"):
                f.unlink()
            (self.home / ".local/state/smoky/sauvegarde-documents.json").unlink(missing_ok=True)
            s = self.piloter(r"""
if float(w.height()) < 1000:
    QTest.qWait(600); page()[0].setProperty("contentY", page()[1])
attendre(libre)
clic("documentsChoisir")
attendre(lambda: libre() and sv.mesure)
s["sans_cle"] = [texte("documentsPlace"), [i.property("text") for i in tous("documentsTaille")]]
image("docs-sans-cle")
clic("sauvegardeCle"); attendre(lambda: libre() and sv.etat["cle"])
clic("documentsDossier", 1); attendre(lambda: libre() and sv.etat["documents"]["choix"])
s["choisi"] = [sv.etat["documents"]["choix"], sv.avis, texte("documentsTitre")]
sv.mesurer(); attendre(libre)
s["place"] = [texte("documentsPlace")[:26], sv.mesure["laisses"]]
clic("sauvegarderMaintenant"); attendre(lambda: libre() and sv.etat["documents"]["faits"])
s["faite"] = [texte("documentsTitre")[:23], sv.avis[-20:]]
image("docs-faite")
clic("documentsChoisir")
(Path(os.environ["HOME"]) / "Images/plage.jpg").write_text("ma version")
clic("documentsRetrouver")
champ = tous("documentsMot")[0]; champ.forceActiveFocus()
for c in "jpg": QTest.keyClick(w, c)
clic("documentsChercher"); attendre(lambda: libre() and sv.trouves)
s["trouves"] = len(tous("documentsTrouve"))
image("docs-trouves")
i = [t.property("text") for t in tous("documentsTrouve")].index("plage.jpg")
clic("documentsTrouve", i); attendre(lambda: libre() and "à côté" in sv.avis)
s["remis"] = [(Path(os.environ["HOME"]) / "Images/plage.jpg").read_text(), len(list((Path(os.environ["HOME"]) / "Images").glob("plage (copie du*")))]
clic("documentsTout"); clic("documentsTout"); attendre(lambda: libre() and "remis" in sv.avis)
s["tout"] = sv.avis
""", largeur, **env)
            self.assertIn("choisis-en un d'abord", s["sans_cle"][0])
            self.assertIn("2 fichiers", s["sans_cle"][1][1])
            self.assertEqual(s["choisi"], [["images"], "Sauvegardés avec le reste : Images",
                                           "Images : pas encore copiés, touche « Sauvegarder maintenant »"])
            self.assertTrue(s["place"][0].startswith("Place libre sur la clé : "), s["place"])
            self.assertTrue(any("mot de passe.txt" in x for x in s["place"][1]))
            self.assertEqual(s["faite"], ["Images : aujourd'hui à ", ", 2 documents copiés"])
            self.assertEqual((s["trouves"], s["remis"], s["tout"]), (2, ["ma version", 1], "0 fichier remis, 1 différent gardé"))
            self.assertEqual(s["defauts"], [])

    def test_autre_dossier(self):
        """Le sélecteur de dossier (chargé au premier usage) s'ouvre, et son choix devient le dossier de sauvegarde."""
        (self.home / "Disque externe").mkdir()
        s = self.piloter(r"""
from PySide6.QtCore import QMetaObject
from PySide6.QtQuick import QQuickItem
attendre(libre)
charge = [i for i in capture._tous(tous("carteSauvegarde")[0]) if i.inherits("QQuickLoader")][0]
s["avant"] = charge.property("item") is None
clic("sauvegardeAutreDossier")
d = charge.property("item")
s["ouvert"] = bool(d.property("visible"))
d.setProperty("selectedFolder", QUrl.fromLocalFile(os.environ["HOME"] + "/Disque externe"))
QTest.qWait(200)
QMetaObject.invokeMethod(d, "accept")
attendre(lambda: libre() and not sv.etat["defaut"])
s["dossier"] = [sv.etat["dossier"], tous("sauvegardeAutreDossier")[0].property("active")]
""")
        self.assertEqual(s, {"avant": True, "ouvert": True, "defauts": [],
                             "dossier": ["~/Disque externe/SMOKY Sauvegardes", True]})

    def test_lue_seulement_a_l_ecran_et_outil_absent(self):
        """Rien n'est lancé tant que la carte est sous le bas de la fenêtre ; sans l'outil, elle le dit."""
        executable(self.d / "commande", f'#!/bin/sh\necho appel >> "{self.d}/appels"\nexit 1\n')
        (self.d / "run").mkdir()
        (self.d / "run/state.json").write_text('{"mode": "SECTEUR", "on_ac": true, "battery": {"percent": 60}, "helper": {}}')
        s = self.piloter(r"""
QTest.qWait(700)
s["avant"] = Path(sys.argv[5]).with_name("appels").exists()
f = tous("carteSauvegarde")[0].parentItem()
while not f.inherits("QQuickFlickable"): f = f.parentItem()
f.setProperty("contentY", f.property("contentHeight") - f.height())
attendre(lambda: sv.erreur)
s["apres"] = [Path(sys.argv[5]).with_name("appels").exists(), sv.erreur]
""", HAUTEUR="600")
        self.assertEqual((s["avant"], s["apres"]), (False, [True, "La sauvegarde s'est arrêtée sans répondre"]))
        s = self.piloter("attendre(lambda: sv.erreur); s['e'] = [texte('sauvegardeTitre'), texte('sauvegardeProbleme')]\nimage('absent')",
                         SMOKY_SAUVEGARDE_CMD=str(self.d / "nulle-part"))
        self.assertEqual((s["e"], s["defauts"]), (["Indisponible", "Outil de sauvegarde introuvable"], []))

    def test_dates(self):
        r = subprocess.run([sys.executable, "-c", (
            "import sys; sys.path.insert(0, sys.argv[1]); import sauvegarde as s; from datetime import datetime\n"
            "n = datetime.fromisoformat('2026-12-22T09:00:00').astimezone()\n"
            "f = lambda d: s.depuis(datetime.fromisoformat(d).astimezone().isoformat(), n)\n"
            "print(f('2026-12-22T08:05:00'), f('2026-12-21T23:50:00'), f('2026-12-02T10:00:00'), s.depuis('?'), s.taille(3 << 20), sep='|')"),
            str(HELPER)], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "Aujourd'hui à 08:05|Hier à 23:50|Il y a 20 jours|Date inconnue|3,0 Mo", r.stderr)


if __name__ == "__main__":
    unittest.main()
