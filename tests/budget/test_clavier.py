"""SMOKY BUDGET au clavier et au lecteur d'écran (v1.17) : lignes d'opérations et de dépenses fixes atteintes par Tab,
parcourues aux flèches, activées par Entrée ou Espace ; fiche qui garde le focus puis le rend ; « − » et « + » nommés ;
anneau de focus au clavier seulement ; confirmation inchangée avant d'arrêter ou de supprimer. Et le grand chiffre
« Reste ce mois », qui tient dans sa carte sans ellipse. Vrais événements (QTest) dans la vraie fenêtre.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/budget
"""
import json, os, subprocess, sys, tempfile, textwrap, unittest
from pathlib import Path
LIB = os.environ.get("SMOKY_BUDGET_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-budget"))
sys.path.insert(0, LIB)
os.environ["SMOKY_BUDGET_TODAY"] = "2026-12-08"
from smoky_budget import model as m
UI = next((str(d) for d in (Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
           if (d / "smoky_ui/capture.py").is_file()), str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-ui"))
FONTS = next((str(d) for d in (Path(__file__).resolve().parents[2] / "system/usr/share/fonts/smoky",
                               Path("/usr/share/fonts/smoky")) if d.is_dir()), "")

COMMUN = textwrap.dedent('''
    import json, os, sys
    from pathlib import Path
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QAccessible, QFont, QFontDatabase, QGuiApplication, QKeyEvent
    from PySide6.QtTest import QTest
    qapp = QGuiApplication([])
    for f in sorted(Path(sys.argv[1]).glob("*.ttf")) if sys.argv[1] else []:
        QFontDatabase.addApplicationFont(str(f))
    qapp.setFont(QFont("Inter"))
    from smoky_budget import app, model as m
    from smoky_ui import capture

    def ouvrir(budget):
        k = app.Backend(budget)
        moteur = app.moteur(k)
        w = capture.fenetre(moteur.rootObjects()[0])
        w.requestActivate()
        QTest.qWaitForWindowExposed(w)
        QTest.qWait(200)
        return k, moteur, w
''')

CLAVIER = COMMUN + textwrap.dedent('''
    QAccessible.setActive(True)
    k, moteur, w = ouvrir(m.Budget.load())
    w.setProperty("width", 1180)
    captures = os.environ.get("SMOKY_BUDGET_CAPTURES", "")
    defauts = []

    def image(nom):
        QTest.qWait(250)
        defauts.extend(f"{nom} : {d}" for d in capture.defauts_qml(w, open(os.devnull, "w")))
        if captures:
            w.grabWindow().save(f"{captures}/budget-clavier-{nom}.png")

    def touche(t, n=1, mod=Qt.NoModifier):
        for _ in range(n):
            QTest.keyClick(w, t, mod)
            QTest.qWait(20)

    def nom(it=None):
        i = QAccessible.queryAccessibleInterface(it or w.activeFocusItem())
        return i.text(QAccessible.Name) if i else ""

    def desc():
        return QAccessible.queryAccessibleInterface(w.activeFocusItem()).text(QAccessible.Description)

    def anneaux():
        return sum(1 for i in capture._tous(w.contentItem()) if i.objectName() == "anneauFocus" and i.isVisible())

    def tous(n):
        return [i for i in capture._tous(w.contentItem()) if i.objectName() == n and i.isVisible()]

    def jusqu_a(debut, maxi=60, t=Qt.Key_Tab):
        for _ in range(maxi):
            touche(t)
            if nom().startswith(debut):
                return True
        return False

    def visible():                                # la ligne qui a le focus est entière dans la liste
        it, l = w.activeFocusItem(), tous("listeOperations")[0]
        y = it.mapToItem(l, QPointF(0, 0)).y()
        return y >= -1 and y + it.height() <= l.height() + 1

    def cliquer(it):
        p = it.mapToScene(QPointF(it.width() / 2, it.height() / 2))
        QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, QPoint(round(p.x()), round(p.y())))
        QTest.qWait(50)

    def arretees():                                # arrêtée : plus comptée à partir du mois prochain (encore listée)
        return sum(1 for f in k.b.recurring if f.end)

    s = {}
    # ---- à la souris d'abord : la fiche s'ouvre, le focus ne bouge pas, aucun anneau
    avant = w.activeFocusItem()
    cliquer(tous("ligneOperation")[0])
    s["souris"] = [w.property("fiche") != "", w.activeFocusItem() is avant or w.activeFocusItem() == avant, anneaux()]
    touche(Qt.Key_Escape)
    s["souris_fermee"] = [w.property("fiche"), anneaux()]
    # ---- lignes d'opérations
    s["atteinte"] = jusqu_a("Modifier : ")
    s["ligne1"] = [nom(), desc(), anneaux(), str(QAccessible.queryAccessibleInterface(w.activeFocusItem()).role())]
    image("operations")
    touche(Qt.Key_Down)
    s["ligne2"] = [nom(), anneaux()]
    touche(Qt.Key_End); QTest.qWait(250)
    s["fin"] = [nom(), visible()]
    touche(Qt.Key_Home); QTest.qWait(250)
    s["debut"] = [nom(), visible()]
    touche(Qt.Key_Tab)
    s["sortie"] = nom()                            # une seule étape de Tab pour toute la liste
    touche(Qt.Key_Backtab)
    s["rentree"] = nom()
    s["ouvertures"] = []
    for t in (Qt.Key_Return, Qt.Key_Space, Qt.Key_Enter):
        touche(t); QTest.qWait(50)
        s["ouvertures"].append([k.operationDetail(w.property("fiche")).get("label"), nom(), anneaux()])
        if t == Qt.Key_Return:
            image("fiche")
            # Tab fait le tour de la fiche dans les deux sens, jamais la page derrière
            vus = []
            for _ in range(40):
                touche(Qt.Key_Tab)
                if nom() == "Fermer sans enregistrer":
                    break
                vus.append(nom())
            s["tour"] = vus
            touche(Qt.Key_Backtab)
            s["tour_arriere"] = nom()
            # supprimer : le premier appui ne fait qu'armer, Échap désarme sans fermer la fiche
            jusqu_a("Supprimer")
            n = len(k.operations)
            touche(Qt.Key_Return)
            s["arme"] = [len(k.operations) == n, w.property("fiche") != ""]
            touche(Qt.Key_Escape)
            s["desarme"] = [len(k.operations) == n, w.property("fiche") != ""]
        touche(Qt.Key_Escape); QTest.qWait(50)
        s["ouvertures"][-1] += [w.property("fiche"), nom()]
    # supprimer pour de bon au clavier : deux appuis, puis le focus revient dans la liste
    touche(Qt.Key_Return); QTest.qWait(50)
    jusqu_a("Supprimer")
    n = len(k.operations)
    touche(Qt.Key_Space, 2); QTest.qWait(100)
    s["supprimee"] = [n - len(k.operations), w.property("fiche"), nom().startswith("Modifier : ")]
    # cliquer une ligne quand la liste a le focus : l'anneau s'efface
    cliquer(tous("ligneOperation")[0]); touche(Qt.Key_Escape)
    s["clic_efface"] = anneaux()
    # ouverte à la souris puis Tab : on entre dans la fiche, pas dans la page derrière
    cliquer(tous("ligneOperation")[0]); touche(Qt.Key_Tab); QTest.qWait(50)
    s["souris_puis_tab"] = nom()
    touche(Qt.Key_Escape)
    # ---- dépenses fixes
    w.setProperty("page", "fixes"); QTest.qWait(100)
    s["fixe"] = [jusqu_a("Arrêter : "), nom(), desc(), anneaux()]
    image("fixes")
    touche(Qt.Key_Return)
    s["fixe_armee"] = [nom(), arretees()]
    image("fixes-armee")
    touche(Qt.Key_Escape)
    s["fixe_desarmee"] = [nom(), arretees()]
    s["fixe_tenue"] = []                           # touche gardée enfoncée : ses répétitions ne confirment rien
    for t in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
        for repetee in (False, True, True, True):
            qapp.sendEvent(w, QKeyEvent(QEvent.KeyPress, t, Qt.NoModifier, "", repetee))
        qapp.sendEvent(w, QKeyEvent(QEvent.KeyRelease, t, Qt.NoModifier, "", False))
        s["fixe_tenue"].append([nom(), arretees()])
        touche(Qt.Key_Escape)
    touche(Qt.Key_Space, 2); QTest.qWait(100)
    s["fixe_arretee"] = [arretees(), nom().startswith("Arrêter : ")]
    jour = tous("jourFixe")[0]
    s["jour"] = []
    for debut in ("Un jour plus tôt", "Un jour plus tard"):
        ok = jusqu_a(debut); touche(Qt.Key_Return)
        s["jour"].append([ok, jour.property("value"), nom(jour), desc()])
    # ---- plus aucun bouton visible sans nom, sur toutes les pages
    s["sans_nom"] = []
    for page in ("mois", "fixes", "budgets", "comptes", "epargne", "graphiques"):
        w.setProperty("page", page); QTest.qWait(100)
        for i in capture._tous(w.contentItem()):
            if i.isVisible() and i.activeFocusOnTab() and i.objectName() not in ("listeOperations", "listeFixes"):
                if len(nom(i).strip()) < 2:
                    s["sans_nom"].append([page, nom(i), i.metaObject().className()])
    s["defauts"] = defauts
    print("RESULTAT " + json.dumps(s, ensure_ascii=False), flush=True)
    os._exit(0)                                    # pas de démontage : l'ordre de destruction n'est pas l'objet du test
''')

# Le grand chiffre : dans la carte (marge de 18 px comprise), jamais élidé, et rien d'autre poussé dehors
RESTE = COMMUN + textwrap.dedent('''
    import tempfile
    s, gardes = [], []
    for police in ("Inter", "Nunito"):
        qapp.setFont(QFont(police))
        for centimes in (188306, 1234567):
            b = m.Budget.load(Path(tempfile.mkdtemp()) / "budget.json")
            b.add(m.EXPENSE, centimes, "Loyer", "Loyer", "2026-12-02")
            k, moteur, w = ouvrir(b)
            for largeur in (760, 960, 1180):
                w.setProperty("width", largeur); QTest.qWait(80)
                reste = next(i for i in capture._tous(w.contentItem()) if i.objectName() == "reste")
                texte = next(i for i in capture._tous(reste) if i.metaObject().indexOfProperty("contentWidth") >= 0)
                carte = reste
                while not carte.metaObject().className().startswith("Glass"):
                    carte = carte.parentItem()
                bord = carte.mapToScene(QPointF(carte.width() - 18, 0)).x()
                fins = [i.mapToScene(QPointF(i.width(), 0)).x() for i in capture._tous(carte) if i.objectName() == "tuileBilan"]
                fins.append(texte.mapToScene(QPointF(max(texte.width(), texte.property("contentWidth")), 0)).x())
                s.append([police, largeur, texte.property("text"), round(max(fins) - bord, 1), texte.property("truncated"),
                          reste.property("pixelSize")])
                if os.environ.get("SMOKY_BUDGET_CAPTURES"):
                    w.grabWindow().save(f"{os.environ['SMOKY_BUDGET_CAPTURES']}/budget-reste-{police}-{centimes}-{largeur}.png")
            gardes.append((k, moteur, w))
            w.hide()
    print("RESULTAT " + json.dumps(s, ensure_ascii=False), flush=True)
    os._exit(0)                                    # pas de démontage : l'ordre de destruction n'est pas l'objet du test
''')


def lancer(test, pilote, d):
    env = {**os.environ, "SMOKY_BUDGET_DIR": d, "HOME": d, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": os.pathsep.join((LIB, UI))}
    r = subprocess.run([sys.executable, "-c", pilote, FONTS], env=env, capture_output=True, text=True, timeout=120)
    ligne = next((l for l in r.stdout.splitlines() if l.startswith("RESULTAT ")), None)
    test.assertIsNotNone(ligne, r.stdout + r.stderr)
    test.assertNotRegex(r.stderr, r"main\.qml.*(Error|Unable|loop)")
    return json.loads(ligne[len("RESULTAT "):])


class Clavier(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = tempfile.mkdtemp()
        b = m.Budget.load(Path(d) / "budget.json")
        for i in range(1, 9):
            b.add(m.EXPENSE, 1000 + i, "Courses", f"Achat {i}", f"2026-12-0{i}")
        b.add_recurring("Loyer", 48000, m.EXPENSE, "Loyer", 27, "2026-12")
        b.add_recurring("Forfait", 999, m.EXPENSE, "Abonnements", 28, "2026-12")
        b.add_goal("Vacances", 120000, "2027-06", 5000)
        b.save()
        cls.s = lancer(cls("test_lignes_d_operations"), CLAVIER, d)

    def test_souris_inchangee(self):
        s = self.s
        self.assertEqual((s["souris"], s["souris_fermee"]), ([True, True, 0], ["", 0]))
        self.assertEqual(s["clic_efface"], 0)

    def test_lignes_d_operations(self):
        s, e = self.s, " €"
        self.assertTrue(s["atteinte"])
        self.assertEqual(s["ligne1"], [f"Modifier : Achat 8, −10,08{e}", "Courses", 1, "Role.Button"])
        self.assertEqual(s["ligne2"], [f"Modifier : Achat 7, −10,07{e}", 1])
        self.assertEqual(s["fin"], [f"Modifier : Achat 1, −10,01{e}", True])
        self.assertEqual(s["debut"], [s["ligne1"][0], True])
        self.assertFalse(s["sortie"].startswith("Modifier : "), s["sortie"])
        self.assertEqual(s["rentree"], s["ligne1"][0])

    def test_fiche_au_clavier(self):
        s = self.s
        self.assertEqual(s["ouvertures"], [["Achat 8", "Fermer sans enregistrer", 1, "", s["ligne1"][0]]] * 3)
        for attendu in ("Dépense", "Montant", "Date", "Libellé", "Courses", "Supprimer l'opération", "Enregistrer"):
            self.assertIn(attendu, s["tour"])
        self.assertLess(len(s["tour"]), 40)                         # Tab est bien revenu au début
        self.assertFalse({"Mois", "Exporter en CSV", "Mois précédent"} & set(s["tour"]), "page derrière la fiche atteinte")
        self.assertEqual(s["tour_arriere"], "Enregistrer")
        self.assertEqual(s["souris_puis_tab"], "Fermer sans enregistrer")

    def test_supprimer_demande_toujours_confirmation(self):
        s = self.s
        self.assertEqual((s["arme"], s["desarme"]), ([True, True], [True, True]))
        self.assertEqual(s["supprimee"], [1, "", True])

    def test_depenses_fixes(self):
        s = self.s
        self.assertEqual(s["fixe"][0], True)
        self.assertRegex(s["fixe"][1], r"^Arrêter : \w+, .*€, le \d+$")
        self.assertEqual(s["fixe"][2:], ["Action à confirmer : activer deux fois de suite", 1])
        self.assertRegex(s["fixe_armee"][0], r"^Activer encore pour arrêter ")
        self.assertEqual((s["fixe_armee"][1], s["fixe_desarmee"]), (0, [s["fixe"][1], 0]))
        self.assertEqual(s["fixe_tenue"], [s["fixe_armee"]] * 3)
        self.assertEqual(s["fixe_arretee"], [1, True])

    def test_boutons_nommes(self):
        self.assertEqual(self.s["jour"], [[True, 4, "Le 4 du mois", "Le 4 du mois"], [True, 5, "Le 5 du mois", "Le 5 du mois"]])
        self.assertEqual(self.s["sans_nom"], [])

    def test_aucun_defaut_d_ergonomie(self):
        self.assertEqual(self.s["defauts"], [])


class GrandChiffre(unittest.TestCase):
    def test_reste_dans_sa_carte(self):
        """« −1 883,06 € » sortait de sa carte de 2 px à 760 et 960 px, « −12 345,67 € » de 38 px (v1.16)."""
        res = lancer(self, RESTE, tempfile.mkdtemp())
        self.assertEqual(len(res), 12)
        for police, largeur, texte, depasse, tronque, taille in res:
            with self.subTest(police=police, largeur=largeur, texte=texte):
                self.assertRegex(texte, r"^−(1\s883,06|12\s345,67)\s€$")
                self.assertLessEqual(depasse, 0)
                self.assertFalse(tronque)
                self.assertGreaterEqual(taille, 34)            # reste le plus grand chiffre de la fenêtre


if __name__ == "__main__":
    unittest.main()
