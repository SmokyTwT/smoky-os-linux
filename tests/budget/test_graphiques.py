"""SMOKY BUDGET : page Graphiques (revenus et dépenses sur 6 ou 12 mois, dépenses par catégorie), lecture seule.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/budget
"""
import hashlib, json, os, subprocess, sys, tempfile, textwrap, unittest
from pathlib import Path
LIB = os.environ.get("SMOKY_BUDGET_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-budget"))
sys.path.insert(0, LIB)
os.environ["SMOKY_BUDGET_TODAY"] = "2026-12-08"
from smoky_budget import model as m
# dépôt : system/usr/lib/smoky-ui ; dans l'image (verifier-image.sh) : /usr/lib/smoky-ui
UI = next((str(d) for d in (Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-ui", Path("/usr/lib/smoky-ui"))
           if (d / "smoky_ui/capture.py").is_file()), str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-ui"))
sys.path.insert(0, UI)
from smoky_ui.capture import DEFAUTS          # tronqué, déborde, hors cadre, cible < 44
sys.path.insert(0, str(Path(__file__).resolve().parent))
from parallele import lancer_tous            # plusieurs fenêtres de capture à la fois

_FONTS = Path(__file__).resolve().parents[2] / "system/usr/share/fonts/smoky"
POLICES = {"SMOKY_FONTS_DIR": str(_FONTS), "SMOKY_POLICE": "maquette"} if _FONTS.is_dir() else {}


def fresh():
    d = tempfile.mkdtemp()
    return m.Budget.load(Path(d) / "budget.json")


def une_annee(b):
    """Un an d'étudiant (janv. → déc. 2026) : loyer et bourse fixes, un job variable, toutes les catégories de
    dépenses, un livret et des virements (qui ne comptent jamais), une catégorie d'une autre version (« Logement »)."""
    b.add_recurring("Loyer résidence universitaire CROUS bâtiment B", 64850, m.EXPENSE, "Loyer", 5, "2026-01")
    b.add_recurring("Bourse CROUS échelon 4", 45000, m.INCOME, "Bourse", 5, "2026-01")
    b.apply_recurring()
    livret = b.add_account("Livret A", 120000)
    cats = [c for c, _ in m.EXPENSE_CATEGORIES if c != "Loyer"]
    for mois in range(1, 13):
        for i, c in enumerate(cats):
            b.add(m.EXPENSE, 1000 + 731 * ((mois * 7 + i * 3) % 11), c, "", f"2026-{mois:02d}-0{1 + i % 8}")
        b.add(m.INCOME, 20000 + 12345 * (mois % 5), "Job", "Job étudiant bibliothèque", f"2026-{mois:02d}-03",
              account=livret.id if mois % 2 else m.PRINCIPAL)
        b.transfer(m.PRINCIPAL, livret.id, 15000, f"2026-{mois:02d}-07", "Épargne du mois")
    b.add(m.EXPENSE, 123456, "Logement", "Caution", "2026-11-02")
    return b


class Calculs(unittest.TestCase):
    def test_mois_par_mois(self):
        b = fresh()
        b.add(m.EXPENSE, 1250, "Courses", "", "2026-12-03")
        b.add(m.INCOME, 45000, "Bourse", "", "2026-12-05")
        b.add(m.EXPENSE, 700, "Sorties", "", "2026-10-31")
        b.add(m.EXPENSE, 999, "Courses", "", "2026-06-30")                     # avant la période de 6 mois
        b.add(m.INCOME, 5000, "Job", "", "2027-01-02")                         # après
        livret = b.add_account("Livret A")
        b.transfer(m.PRINCIPAL, livret.id, 30000, "2026-12-06")                # ni dépense ni revenu
        t = b.monthly_totals("2026-12", 6)
        self.assertEqual([x["key"] for x in t], ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"])
        self.assertEqual([(x["income"], x["expense"]) for x in t],
                         [(0, 0), (0, 0), (0, 0), (0, 700), (0, 0), (45000, 1250)])
        self.assertEqual(t[-1]["balance"], 45000 - 1250)
        self.assertEqual(t[3]["balance"], -700)
        # sur 12 mois, en passant l'année : l'opération de juin entre, celle de janvier 2027 aussi
        t = b.monthly_totals("2027-01", 12)
        self.assertEqual((t[0]["key"], t[-1]["key"]), ("2026-02", "2027-01"))
        self.assertEqual((t[4]["expense"], t[-1]["income"]), (999, 5000))
        # même résultat que le bilan du mois, tous comptes confondus
        b2 = une_annee(fresh())
        for x in b2.monthly_totals("2026-12", 12):
            s = b2.summary(x["key"])
            self.assertEqual((x["income"], x["expense"]), (s["income"], s["expense"]), x["key"])

    def test_par_categorie(self):
        b = fresh()
        b.add(m.EXPENSE, 6000, "Courses", "", "2026-12-02")
        b.add(m.EXPENSE, 4000, "Courses", "", "2026-08-02")
        b.add(m.EXPENSE, 3000, "Sorties", "", "2026-11-02")
        b.add(m.EXPENSE, 3000, "Logement", "", "2026-10-02")                   # catégorie inconnue : gardée
        b.add(m.EXPENSE, 9900, "Sorties", "", "2026-06-30")                    # hors période
        b.add(m.INCOME, 45000, "Bourse", "", "2026-12-05")                     # un revenu n'est pas une dépense
        r = b.category_breakdown("2026-12", 6)
        self.assertEqual([(c["name"], c["total"], c["percent"]) for c in r],
                         [("Courses", 10000, 62), ("Sorties", 3000, 19), ("Logement", 3000, 19)])   # 62,5 · 18,75 · 18,75
        self.assertEqual(sum(c["percent"] for c in r), 100)
        self.assertEqual(r[2]["color"], m.COLORS["Autre"])
        self.assertEqual(r[0]["color"], m.COLORS["Courses"])
        self.assertEqual(fresh().category_breakdown("2026-12", 12), [])
        self.assertEqual(len(b.category_breakdown("2026-12", 12)), 3)
        self.assertEqual(b.category_breakdown("2026-12", 12)[0]["name"], "Sorties")      # 30 € + 99 € de juin : en tête sur 12 mois
        self.assertEqual(b.category_breakdown("2026-12", 12)[0]["total"], 3000 + 9900)

    def test_pour_cent_qui_font_100(self):
        self.assertEqual(m.percentages([1, 1, 1]), [34, 33, 33])
        self.assertEqual(m.percentages([5, 3, 2]), [50, 30, 20])
        self.assertEqual(sum(m.percentages([1] * 7)), 100)
        self.assertEqual(sum(m.percentages([123456, 777, 1, 1, 98765])), 100)
        self.assertEqual(m.percentages([]), [])
        self.assertEqual(m.percentages([0, 0]), [0, 0])

    def test_echelle(self):
        self.assertEqual(m.nice_scale(150000), (150000, 50000))               # 1 500 € : pas de 500 €
        self.assertEqual(m.nice_scale(194075), (200000, 50000))
        self.assertEqual(m.nice_scale(4567), (6000, 2000))
        self.assertEqual(m.nice_scale(0), (1000, 250))                         # rien : 10 € de haut
        for top in (1, 999, 12345, 64850, 99999, 100001, 123456789):
            haut, pas = m.nice_scale(top)
            self.assertGreaterEqual(haut, top)
            self.assertLessEqual(haut // pas, 4)
            self.assertEqual(haut % pas, 0)
            mantisse = pas
            while mantisse >= 1000 and mantisse % 10 == 0:
                mantisse //= 10
            self.assertIn(mantisse, (100, 200, 250, 500), pas)              # 1, 2, 2,5 ou 5 × 10ⁿ euros
        self.assertEqual(m.euros_ronds(150000), "1\u202f500 €")
        self.assertEqual(m.euros_ronds(25050), "250,50 €")
        self.assertEqual(m.euros_ronds(0), "0 €")


class LectureSeule(unittest.TestCase):
    """Les graphiques ne font que lire : aucun fichier écrit, rien à craindre d'un retour arrière ostree."""
    def test_rien_n_est_ecrit(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QCoreApplication
        QCoreApplication.instance() or QCoreApplication([])
        from smoky_budget import app
        b = une_annee(fresh())
        b.save()
        empreinte = lambda: {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(b.path.parent.iterdir())}
        avant = empreinte()
        k = app.Backend(m.Budget.load(b.path))
        for n in (12, 6, 7):
            k.setPeriode(n)
            k.evolution, k.repartition
        k.prevMonth()
        k.evolution, k.repartition
        self.assertEqual(empreinte(), avant)


class LienQml(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QCoreApplication
        cls.qapp = QCoreApplication.instance() or QCoreApplication([])
        from smoky_budget import app
        cls.app = app

    def test_evolution(self):
        k = self.app.Backend(une_annee(fresh()))
        self.assertEqual(k.periode, 6)
        e = k.evolution
        self.assertEqual(len(e["months"]), 6)
        self.assertEqual(e["range"], "juil. 2026 – déc. 2026")
        self.assertEqual([c["label"] for c in e["months"]], ["juil.", "août", "sept.", "oct.", "nov.", "déc."])
        self.assertEqual([c["year"] for c in e["months"]], ["2026", "", "", "", "", ""])
        dec = e["months"][-1]
        s = k.b.summary("2026-12")
        self.assertEqual((dec["long"], dec["income"], dec["expense"], dec["balance"]),
                         ("Décembre 2026", m.euros(s["income"]), m.euros(s["expense"]), m.euros(s["balance"], sign=True)))
        self.assertFalse(e["empty"])
        # hauteurs : fractions du haut de l'échelle, la plus haute barre sous la graduation du haut
        haut = max(max(c["incomeRatio"], c["expenseRatio"]) for c in e["months"])
        self.assertTrue(0.5 < haut <= 1.0, haut)
        self.assertEqual((e["ticks"][0]["ratio"], e["ticks"][-1]["ratio"]), (0.0, 1.0))
        self.assertEqual(e["ticks"][0]["label"], "0 €")
        # 12 mois, puis un mois plus tôt : la période glisse avec les flèches et passe l'année
        k.setPeriode(12)
        k.prevMonth()
        e = k.evolution
        self.assertEqual((len(e["months"]), e["range"]), (12, "déc. 2025 – nov. 2026"))
        self.assertEqual([c["year"] for c in e["months"]][:2], ["2025", "2026"])  # sous le 1er mois et sous janvier
        self.assertEqual(e["months"][0]["income"], m.euros(0))
        k.setPeriode(5)                                                          # autre valeur : 6 mois
        self.assertEqual(k.periode, 6)

    def test_repartition(self):
        k = self.app.Backend(une_annee(fresh()))
        r = k.repartition
        cats = [c["name"] for c in r["categories"]]
        self.assertEqual(cats[0], "Loyer")                                       # 6 × 648,50 €
        self.assertEqual(cats[1], "Logement")                                    # la caution de novembre, gardée
        self.assertEqual(len(cats), len(m.EXPENSE_CATEGORIES) + 1)
        self.assertEqual(sum(int(c["percent"].split("\u00a0")[0]) for c in r["categories"]), 100)
        self.assertAlmostEqual(sum(c["fraction"] for c in r["categories"]), 1.0)
        total = sum(x["expense"] for x in k.b.monthly_totals("2026-12", 6))
        self.assertEqual((r["total"], r["average"], r["range"]), (m.euros(total), m.euros(total // 6), "juil. 2026 – déc. 2026"))
        self.assertTrue(all(c["percent"].endswith("\u00a0%") for c in r["categories"]))   # « 37 % » jamais coupé

    def test_vide(self):
        k = self.app.Backend(fresh())
        self.assertTrue(k.evolution["empty"])
        self.assertTrue(k.repartition["empty"])
        self.assertEqual(k.evolution["ticks"][-1]["label"], "10 €")


# Touche une colonne comme un doigt (événements souris envoyés à la vraie fenêtre), glisse, puis flèches du clavier :
# le mois montré sous le graphique suit.
TOUCHER = textwrap.dedent('''
    import json, sys
    from pathlib import Path
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    qapp = QGuiApplication([])
    from smoky_budget import app, model as m
    from smoky_ui import capture
    k = app.Backend(m.Budget.load())
    k.setPeriode(12)
    moteur = app.moteur(k)
    racine = moteur.rootObjects()[0]
    racine.setProperty("width", 770)
    racine.setProperty("page", "graphiques")
    w = capture.fenetre(racine)
    QTest.qWaitForWindowExposed(w)
    QTest.qWait(400)

    def trouver(nom):
        return next(it for it in capture._tous(w.contentItem()) if it.objectName() == nom)

    zone = trouver("zoneGraphique")

    def point(i):
        g, l = zone.property("gouttiere"), zone.property("largeurCol")
        p = zone.mapToScene(QPointF(g + (i + 0.5) * l, zone.height() / 2))
        return QPoint(round(p.x()), round(p.y()))

    def lire():
        QTest.qWait(50)
        return [trouver("detailMois").property("text"),
                trouver("detailRevenus").property("value"), trouver("detailDepenses").property("value")]

    sortie = {"debut": lire(), "largeur": zone.property("largeurCol")}
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, point(2))
    sortie["toucher"] = lire()
    QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, point(4))
    for i in (5, 6, 7):
        QTest.mouseMove(w, point(i))
    QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, point(7))
    sortie["glisser"] = lire()
    QTest.keyClick(w, Qt.Key_Left)
    sortie["clavier"] = lire()
    k.nextMonth()                                   # autre période : retour au dernier mois
    sortie["apres"] = lire()
    print("RESULTAT " + json.dumps(sortie, ensure_ascii=False))
''')


class FenetreGraphiques(unittest.TestCase):
    # largeurs du Z13 à 125 % (770 : tablette, onglets en haut ; 960 ; 1180), deux polices, 6 et 12 mois
    RIEN_DE_COUPE = [(l, f, p) for l in (770, 960, 1180) for f in ("maquette", "classique")
                     for p in ((12,) if l == 770 else (6, 12) if f == "maquette" else (6,))]
    # 770 px sur un autre mois : « ↺ », 5 onglets, le pictogramme Graphiques et le mois le plus large en Inter
    # (« mars 2026 ») tiennent dans la barre de titre, sur la page Graphiques comme sur la page Mois
    BARRE = ("graphiques", "mois")
    VIDE = (770, 1180)

    @staticmethod
    def env(d, largeur, police, periode, shot=None, page="graphiques", mois=""):
        return {**os.environ, "SMOKY_MULTI_INSTANCE": "1", "SMOKY_BUDGET_DIR": d, "QT_QPA_PLATFORM": "offscreen",
                "SMOKY_BUDGET_SCREENSHOT": shot or str(Path(d) / "b.png"), "SMOKY_BUDGET_PAGE": page,
                **({"SMOKY_BUDGET_MONTH": mois} if mois else {}),
                "SMOKY_BUDGET_WIDTH": str(largeur), "SMOKY_BUDGET_PERIODE": str(periode), "PYTHONPATH": LIB, "HOME": d,
                **POLICES, **({"SMOKY_POLICE": police} if POLICES else {})}

    @classmethod
    def setUpClass(cls):
        """Toutes les fenêtres de la classe en un seul lot (plusieurs à la fois) ; chaque test relit les siennes."""
        envs, cls.shots = [], []
        for largeur, police, periode in cls.RIEN_DE_COUPE:
            d = tempfile.mkdtemp()
            une_annee(m.Budget.load(Path(d) / "budget.json")).save()
            shot = (os.environ.get("SMOKY_BUDGET_GRAPHIQUES_CAPTURE")
                    if (largeur, police, periode) == (1180, "maquette", 12) else None)
            cls.shots.append(shot or str(Path(d) / "b.png"))
            envs.append(cls.env(d, largeur, police, periode, shot))
        for page in cls.BARRE:
            d = tempfile.mkdtemp()
            une_annee(m.Budget.load(Path(d) / "budget.json")).save()
            envs.append(cls.env(d, 770, "maquette", 6, page=page, mois="2026-03"))
        for largeur in cls.VIDE:
            envs.append(cls.env(tempfile.mkdtemp(), largeur, "maquette", 6))
        res = lancer_tous(envs)
        n, b = len(cls.RIEN_DE_COUPE), len(cls.BARRE)
        cls.r_coupe, cls.r_barre, cls.r_vide = res[:n], res[n:n + b], res[n + b:]

    def test_rien_de_coupe(self):
        for (largeur, police, periode), shot, r in zip(self.RIEN_DE_COUPE, self.shots, self.r_coupe):
            with self.subTest(largeur=largeur, police=police, periode=periode):
                log = "\n".join(l for l in r.stderr.splitlines() if "propagateSizeHints" not in l)
                self.assertEqual(r.returncode, 0, log)
                self.assertNotRegex(log, r"qml.*(Error|Unable)|TypeError|ReferenceError|Invalid|Cannot", log)
                self.assertTrue(Path(shot).is_file(), log[-1500:])
                coupes = [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]
                self.assertEqual(coupes, [], f"défauts à {largeur} px ({police}, {periode} mois)")

    def test_barre_de_titre_etroite(self):
        for page, r in zip(self.BARRE, self.r_barre):
            with self.subTest(page=page):
                self.assertEqual(r.returncode, 0, r.stderr)
                coupes = [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]
                self.assertEqual(coupes, [], f"défauts à 770 px sur la page {page} (mars 2026)")

    def test_page_vide(self):
        for largeur, r in zip(self.VIDE, self.r_vide):
            with self.subTest(largeur=largeur):
                self.assertEqual(r.returncode, 0, r.stderr)
                coupes = [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]
                self.assertEqual(coupes, [], f"défauts à {largeur} px sur la page Graphiques vide")

    def test_toucher_une_colonne(self):
        d = tempfile.mkdtemp()
        b = une_annee(m.Budget.load(Path(d) / "budget.json"))
        b.save()
        env = {**os.environ, "SMOKY_MULTI_INSTANCE": "1", "SMOKY_BUDGET_DIR": d, "QT_QPA_PLATFORM": "offscreen",
               "PYTHONPATH": os.pathsep.join((LIB, UI)), "HOME": d}
        r = subprocess.run([sys.executable, "-c", TOUCHER], env=env, capture_output=True, text=True, timeout=90)
        ligne = next((l for l in r.stdout.splitlines() if l.startswith("RESULTAT ")), None)
        self.assertIsNotNone(ligne, r.stdout + r.stderr)
        res = json.loads(ligne[len("RESULTAT "):])
        mois = b.monthly_totals("2026-12", 12)

        def attendu(i):
            x = mois[i]
            nom = m.month_label(x["key"])
            return [nom[0].upper() + nom[1:], m.euros(x["income"]), m.euros(x["expense"])]
        self.assertGreaterEqual(res["largeur"], 44)                             # 12 colonnes de 44 px au moins à 770 px
        self.assertEqual(res["debut"], attendu(11))                             # le mois affiché
        self.assertEqual(res["toucher"], attendu(2))                            # mars 2026
        self.assertEqual(res["glisser"], attendu(7))                            # le doigt a glissé jusqu'à août
        self.assertEqual(res["clavier"], attendu(6))                            # ← : juillet
        self.assertEqual(res["apres"][0], "Janvier 2027")                       # nouvelle période : son dernier mois


if __name__ == "__main__":
    unittest.main()
