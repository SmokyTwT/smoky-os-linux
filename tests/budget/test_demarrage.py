"""SMOKY BUDGET : démarrage léger (v1.17, « faible empreinte »).
Mesuré : les cinq pages autres que « Mois » et la fiche étaient créées au lancement sans être vues (≈ 35 ms, ≈ 5 Mo). Elles le
sont maintenant à leur première visite, puis gardées. Ce test garde ce gain sans chronomètre, et vérifie qu'une page
apparaît complète dès le changement d'onglet et ne perd ni la saisie en cours ni le défilement quand on y revient.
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
PAGES = {"fixes": "listeFixes", "budgets": "pageBudgets", "comptes": "tuileTotal", "epargne": "listeObjectifs",
         "graphiques": "pageGraphiques"}

PILOTE = textwrap.dedent('''
    import json, os, sys
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    qapp = QGuiApplication([])
    from smoky_budget import app, model as m
    from smoky_ui import capture
    PAGES = json.loads(sys.argv[1])
    k = app.Backend(m.Budget.load())
    moteur = app.moteur(k)
    w = capture.fenetre(moteur.rootObjects()[0])
    QTest.qWaitForWindowExposed(w)
    QTest.qWait(500)                                    # bien après la première image : rien n'arrive en retard

    def tous(nom, visibles=False):
        return [i for i in capture._tous(w.contentItem()) if i.objectName() == nom and (i.isVisible() or not visibles)]

    noms = list(PAGES.values()) + ["fiche"]
    s = {"au_depart": [n for n in noms if tous(n)], "elements": len(list(capture._tous(w.contentItem())))}
    # changement d'onglet : la page est là tout de suite, sans repasser par la boucle d'événements ; les autres pas
    s["visites"] = {}
    for page, nom in PAGES.items():
        w.setProperty("page", page)
        s["visites"][page] = [len(tous(nom, True)), sum(1 for n in noms if tous(n, True))]
    w.setProperty("fiche", "export")
    s["fiche"] = len(tous("fiche", True))
    w.setProperty("fiche", "")
    s["fiche_fermee"] = len(tous("fiche", True))
    # saisie en cours et défilement gardés (mêmes objets, pas de nouvelle création)
    w.setProperty("page", "fixes"); QTest.qWait(100)
    liste, champ = tous("listeFixes")[0], tous("libelleFixe")[0]
    champ.setProperty("text", "Forfait mobi"); liste.setProperty("contentY", 120.0)
    w.setProperty("page", "mois"); QTest.qWait(100)
    s["cachee"] = len(tous("listeFixes", True))
    w.setProperty("page", "fixes"); QTest.qWait(100)
    s["retour"] = [champ.property("text"), liste.property("contentY"), len(tous("listeFixes")), champ.isVisible()]
    print("RESULTAT " + json.dumps(s, ensure_ascii=False), flush=True)
    os._exit(0)                                         # pas de démontage : son ordre n'est pas l'objet du test
''')


class Demarrage(unittest.TestCase):
    def test_pages_creees_a_la_premiere_visite_puis_gardees(self):
        d = tempfile.mkdtemp()
        b = m.Budget.load(Path(d) / "budget.json")
        for i in range(20):                             # la liste des fixes dépasse la fenêtre : elle défile
            b.add_recurring(f"Abonnement {i}", 500 + i, m.EXPENSE, "Abonnements", 1 + i, "2026-12")
        b.save()
        env = {**os.environ, "SMOKY_BUDGET_DIR": d, "HOME": d, "QT_QPA_PLATFORM": "offscreen",
               "PYTHONPATH": os.pathsep.join((LIB, UI))}
        r = subprocess.run([sys.executable, "-c", PILOTE, json.dumps(PAGES)], env=env, capture_output=True, text=True, timeout=90)
        ligne = next((l for l in r.stdout.splitlines() if l.startswith("RESULTAT ")), None)
        self.assertIsNotNone(ligne, r.stdout + r.stderr)
        self.assertNotRegex(r.stderr, r"main\.qml.*(Error|Unable|loop)")
        s = json.loads(ligne[len("RESULTAT "):])
        self.assertEqual(s["au_depart"], [], "créé au lancement sans être vu")
        self.assertLess(s["elements"], 700)             # ≈ 350 ; 1 056 quand tout était créé d'office
        self.assertEqual(s["visites"], {p: [1, 1] for p in PAGES})
        self.assertEqual((s["fiche"], s["fiche_fermee"], s["cachee"]), (1, 0, 0))
        self.assertEqual(s["retour"], ["Forfait mobi", 120.0, 1, True])


if __name__ == "__main__":
    unittest.main()
