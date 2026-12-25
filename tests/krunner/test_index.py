"""Recherche SMOKY : ce qui est trouvé, dans quel ordre, avec des données saines ou abîmées. Sans D-Bus."""
import contextlib
import io
import os
import random
import re
import subprocess
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import commun as c  # noqa: E402
from smoky_recherche import index as ix  # noqa: E402
from smoky_recherche.reglages import REGLAGES  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.d = c.Donnees().remplir()
        self.addCleanup(self.d.supprimer)
        env = mock.patch.dict(os.environ, self.d.env)
        env.start()
        self.addCleanup(env.stop)
        self.index = ix.Index()

    def textes(self, q, index=None):
        return [r.texte for r in (index or self.index).chercher(q)]

    def un(self, q, sorte):
        r = [x for x in self.index.chercher(q) if x.ident.startswith(sorte + ":")]
        self.assertEqual(len(r), 1, (q, [x.ident for x in r]))
        return r[0]


class Trouver(Base):
    def test_cahier_sans_accent_ni_casse(self):
        for q in ("electro", "ÉLECTRO", "Electromagnetisme", "magnét"):
            self.assertIn("Électromagnétisme", self.textes(q), q)
        self.assertEqual(self.un("algebre", "cahier").detail, "Cahier · Prépa")
        self.assertIn("Algèbre linéaire", self.textes("prepa"))              # par son dossier

    def test_formules(self):
        r = self.un("intégrale", "formule")
        self.assertIn("∫", r.texte)
        self.assertEqual(r.detail, "Électromagnétisme · page 2")
        for q in ("alpha", "matrice", "α + β", "x^2", "1/3"):
            self.assertTrue([x for x in self.index.chercher(q) if x.ident.startswith("formule:")], q)

    def test_formule_d_une_page_retiree_ignoree(self):
        c.ecrire(self.d.notes / "algebre/formules-disparue.json", {"formules": [{"src": r"\oint zeta"}]})
        self.assertFalse(self.textes("zeta"))

    def test_cle_rapide_et_cle_complete_d_accord(self):
        """Une recherche en toutes lettres trouve la même chose avant et après l'analyse complète des formules."""
        for q in ("integrale", "alpha", "beta", "matrice", "frac", "pmatrix"):
            avant = self.textes(q, i := ix.Index())
            i.notes.completer()
            self.assertEqual(avant, self.textes(q, i), q)

    def test_prochaine_seance_seulement(self):
        r = self.un("thermodyn", "cours")
        self.assertEqual((r.texte, r.detail), ("Thermodynamique", "CM · demain à 14:00 · C3"))
        r = self.un("curie", "cours")                                        # séance du 22 supprimée → 29
        self.assertEqual(r.detail, "CM · mar. 29 déc. à 08:00 · Amphi B12")
        self.assertEqual(self.un("mecanique", "cours").detail, "CM · en cours jusqu'à 11:00")
        self.assertFalse(self.textes("histoire"))                            # passé

    def test_devoirs(self):
        self.assertEqual(self.un("exercices", "devoir").detail, "Thermodynamique · pour jeu. 24 déc.")
        self.assertFalse(self.textes("expose"))                              # déjà fait

    def test_campus(self):
        self.assertEqual(self.un("ondes", "moodle").texte, "Optique & ondes")
        self.assertEqual(self.un("phy 204", "moodle").detail, "Cours Moodle · PHY-204")
        self.assertIn("brouillon non envoyé", self.un("compte rendu", "echeance").detail)
        self.assertEqual(self.un("test optique", "activite").texte, "Test optique")
        self.assertNotIn("Devoir rendu optique", self.textes("optique"))

    def test_echeance_reportee_dans_planner_une_seule_fois(self):
        """v1.20 reporte les échéances de la Moodle dans Planner : chacune sortait deux fois."""
        def devoirs(titre):
            c.ecrire(self.d.planner / "planner.json", {"homework": [
                {"id": "campus-0-devoir-1", "title": titre, "course": "Optique", "due": "2026-12-23T10:00", "done": False},
                {"id": "h9", "title": "Test optique", "course": "Optique", "due": "2026-12-22T11:00", "done": False},
                {"id": "h10", "title": "Compte rendu optique", "course": "Autre", "due": "", "done": False}]})
        devoirs("Compte rendu optique")
        idents = lambda q: sorted(x.ident for x in self.index.chercher(q) if x.ident.partition(":")[0] in ("devoir", "echeance", "activite"))
        self.assertEqual(len(idents("compte rendu")), 3)                     # pas de lien : deux devoirs du même nom restent
        liens = {"version": 1, "site": "https://m.example", "liens": {
            "devoir-1": {"id": "campus-0-devoir-1", "titre": "", "due": "", "cree": True},
            "activite-5": {"id": "h9", "titre": "", "due": "", "cree": False}, "devoir-3": "abime"}}
        c.ecrire(self.d.campus / "liens-planner.json", liens)
        self.assertEqual(idents("compte rendu"), ["devoir:h10", "echeance:1"])
        self.assertEqual(idents("test optique"), ["activite:5"])
        devoirs("Labo de lumière")                                           # titre changé à la main dans Planner
        self.assertEqual(idents("labo"), ["devoir:campus-0-devoir-1"])
        self.assertEqual(idents("compte rendu"), ["devoir:h10", "echeance:1"])
        (self.d.campus / "cache.json").unlink()                              # déconnecté de Campus : Planner la montre
        devoirs("Compte rendu optique")
        self.assertEqual(idents("compte rendu"), ["devoir:campus-0-devoir-1", "devoir:h10"])

    def test_liens_d_une_autre_moodle_ou_abimes(self):
        for liens in ({"site": "https://autre.example", "liens": {"devoir-1": {"id": "h1"}}}, {"site": "https://m.example", "liens": 3}, "{"):
            c.ecrire(self.d.campus / "liens-planner.json", liens)
            self.assertEqual(self.un("exercices", "devoir").ident, "devoir:h1")
            self.un("compte rendu", "echeance")

    def test_reglages(self):
        for q, cle in (("batterie 80 %", "charge"), ("ventilateurs", "ventilateurs"), ("clavier", "clavier"),
                       ("regler la limite de charge", "charge"), ("120 hz", "ecran"), ("beast", "mode"), ("carte graph", "gpu")):
            r = [x.ident for x in self.index.chercher(q)]
            self.assertIn("reglage:" + cle, r, q)
        self.assertFalse(self.index.chercher("de la"))

    def test_reglages_existent_dans_helper(self):
        """Chaque carte proposée porte ce titre dans Helper, qui sait l'ouvrir ; il n'en a pas d'autre."""
        sys.path.insert(1, str(Path(__file__).resolve().parents[1] / "helper"))
        from pont import SILENT, Banc, Fenetre
        b = Banc(SILENT); self.addCleanup(b.fermer)
        with Fenetre(b) as f:
            textes = f("textes")
            for cle, titre, _mots in REGLAGES:
                if cle != "nouveautes":                    # montrée seulement après une mise à jour
                    self.assertTrue(any(t.startswith(titre) for t in textes), titre)
                    f("ouvrir", cle)
                    self.assertEqual(f("visee"), cle)
        self.assertEqual([x for x in b.faits() if x.startswith("smokyd")], [])

    def test_requetes_courtes_ou_vides(self):
        for q in ("", "  ", "th", " t ", "é ", "%%%", "\0", "a" * 100000):
            self.assertEqual(self.index.chercher(q), [], repr(q[:9]))

    def test_nom_exact_d_abord(self):
        c.cahier(self.d.notes, "z", "Optique")
        c.cahier(self.d.notes, "a", "Cours d'optique")
        self.assertEqual([r.texte for r in self.index.chercher("optique") if r.ident.startswith("cahier")], ["Optique", "Cours d'optique"])

    def test_nombre_borne(self):
        for i in range(30):
            c.cahier(self.d.notes, f"c{i}", f"Chimie {i}")
        self.assertEqual(len(self.textes("chimie")), ix.PAR_SORTE)


class MemesRegles(Base):
    """Les règles recopiées (pour démarrer vite et sans réseau) restent celles des applis."""

    def test_normaliser_comme_notes(self):
        from smoky_notes import recherche
        for t in ("Œuvre d’Été", "x² ϕ — Σ", "ÇA  va\tbien", "Straße", "ﬁn", "e\u0301"):
            self.assertEqual(ix.normaliser(t), recherche.normaliser(t))

    def test_seances_comme_planner(self):
        import importlib.util                                     # l'ancien Planner complet, figé : la règle à égaler
        f = Path(__file__).resolve().parents[1] / "planner/ancien/smoky_planner/model.py"
        spec = importlib.util.spec_from_file_location("ancien_modele_planner", f)
        model = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(model)
        alea, base = random.Random(4), datetime(2026, 12, 22, 10)
        for i in range(400):
            b = base + timedelta(hours=alea.randint(-2000, 1500))
            e = b + timedelta(minutes=alea.choice((60, 90, 120)))
            jusque = (b.date() + timedelta(days=alea.randint(-3, 120))).isoformat() if alea.random() < .6 else ""
            sauf = [(b.date() + timedelta(weeks=k)).isoformat() for k in range(20) if alea.random() < .3]
            d = c.seance(i, "X", b.isoformat(), e.isoformat(), weekly_until=jusque, exdates=sauf)
            attendu = next(((x, y) for x, y in model.Session(**d).occurrences(base.date() - timedelta(days=1), base.date() + timedelta(days=400))
                            if y > base), None)
            self.assertEqual(ix.Seance(d).prochaine(base), attendu, d)

    def test_echeances_comme_campus(self):
        from smoky_campus import echeances
        alea, now = random.Random(7), float(c.T)
        etats = ["rendu", "brouillon", "a_rendre", "sans_depot", "autre"]
        devoirs = [{"id": i, "name": f"D{i}", "due": alea.choice((0, c.T + alea.randint(-90, 30) * 43200))} for i in range(300)]
        donnees = {"site": "s", "etats": {str(i): {"etat": alea.choice(etats), "modifiable": alea.random() < .5,
                                                   "prolongation": alea.choice((0, 0, c.T + 5000))} for i in range(0, 300, 2)},
                   "autres": [{"id": i, "nom": "A", "date": c.T + alea.randint(-20, 9) * 86400} for i in range(30)]}
        c.ecrire(self.d.campus / "cache.json", {"site": "s", "assignments": devoirs})
        c.ecrire(self.d.campus / "echeances.json", donnees)
        campus = ix.Campus()
        campus.rafraichir()
        attendu = {(x["genre"], x["id"]) for x in echeances.liste(devoirs, donnees, "s", set(), now) if x["groupe"] != "Rendus"}
        obtenu = {("devoir" if g == "echeance" else g, int(i)) for g, i in (x[0].split(":") for x in campus.visibles(now))}
        self.assertEqual(obtenu, attendu)


class Abime(Base):
    ORDURES = ("", "{", "[]", "null", "3", '{"sessions": 3, "homework": {"a": 1}, "courses": "x", "assignments": [1, null], "pages": 5}',
               '{"sessions": [{}, null, {"id": 1, "start": "hier", "end": 4}], "homework": [{"due": 12}, {"title": null, "due": "2026-99-99"}],'
               ' "courses": [{}], "assignments": [{"due": "x", "id": []}], "name": ["a"], "pages": [{}, 3], "dossiers": [1], "rangement": []}',
               "[" * 200000, "\udcff".encode("utf-8", "surrogateescape"), b"\xff\xfe\x00")

    def fichiers(self):
        return [self.d.planner / "planner.json", self.d.campus / "cache.json", self.d.campus / "echeances.json",
                self.d.notes / "dossiers.json", self.d.notes / "algebre/notebook.json", self.d.notes / "algebre/formules-p0.json"]

    def test_un_fichier_abime_n_emporte_pas_les_autres(self):
        temoins = {"electro": "notes", "thermodynamique": "planner", "ondes": "campus"}
        for f in self.fichiers():
            bon = f.read_bytes()
            for o in self.ORDURES:
                f.write_bytes(o if isinstance(o, bytes) else o.encode())
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    for q, ou in temoins.items():
                        r = self.textes(q)
                        if ou not in str(f.parent) or "algebre" in str(f):
                            self.assertTrue(r, (f.name, o[:30], q))
                    self.assertIn("Ventilateurs", self.textes("ventilateurs"))
                self.assertEqual(err.getvalue(), "", (f.name, o[:30]))
            f.write_bytes(bon)
        self.assertTrue(self.textes("ondes"))

    def test_devoir_a_la_date_impossible_n_emporte_pas_planner(self):
        for due in ("0001-01-01", "9999-12-31T23:59"):
            c.ecrire(self.d.planner / "planner.json", {"homework": [
                {"id": "a", "title": "Chimie un", "due": due}, {"id": "b", "title": "Chimie deux", "due": "2026-12-30"}]})
            self.assertEqual(sorted(self.textes("chimie")), ["Chimie deux", "Chimie un"], due)

    def test_copie_de_secours(self):
        for f in self.fichiers():
            f.with_name(f.name + ".bak").write_bytes(f.read_bytes())
            f.write_text("{coupé")
        for q in ("algebre", "prepa", "matrice", "thermodyn", "ondes", "test optique"):
            self.assertTrue(self.textes(q), q)

    def test_tube_a_la_place_du_fichier(self):
        """Ouvrir un tube bloquerait pour toujours : il est ignoré."""
        f = self.d.planner / "planner.json"
        f.unlink()
        os.mkfifo(f)
        self.assertTrue(self.textes("electro"))

    def test_rien_du_tout(self):
        self.d.supprimer()
        self.assertEqual(self.textes("thermodynamique"), [])
        self.assertEqual(self.textes("ventilateurs"), ["Ventilateurs"])

    def test_source_en_panne(self):
        err = io.StringIO()
        with mock.patch.object(ix.Planner, "chercher", side_effect=RuntimeError("thermodynamique")), contextlib.redirect_stderr(err):
            self.assertTrue(self.textes("ondes"))
        self.assertEqual(err.getvalue(), "recherche : Planner ignoré (RuntimeError)\n")


class Affichage(Base):
    def test_texte_externe(self):
        mechant = "Chimie <b>gras</b><img src=x>\n\x07\u202egnp.exe\u200b & 1 < 2"
        c.cahier(self.d.notes, "m", mechant)
        r = self.un("chimie", "cahier")
        self.assertEqual(r.texte, "Chimie ‹b>gras‹/b>‹img src=x> gnp.exe & 1 < 2")
        c.cahier(self.d.notes, "long", "Biologie " + "é" * 5000)
        self.assertLessEqual(len(self.un("biologie", "cahier").texte), 160)

    def test_nom_de_repertoire_illisible(self):
        os.makedirs(os.fsencode(self.d.notes) + b"/geo\xff")
        (Path(os.fsdecode(os.fsencode(self.d.notes) + b"/geo\xff")) / "notebook.json").write_text('{"name": "G\\ud800ologie"}')
        r = self.un("ologie", "cahier")
        self.assertEqual(r.ident, "cahier:geo=ED=B3=BF")
        (r.texte + r.ident + r.detail).encode("utf-8")                       # sinon D-Bus refuserait la réponse


class Economie(Base):
    def test_relu_seulement_si_change(self):
        with mock.patch.object(ix.json, "loads", wraps=ix.json.loads) as lus:
            self.textes("optique")
            premier = lus.call_count
            self.assertGreater(premier, 0)
            for q in ("optique", "thermo", "alpha", "x^2"):
                self.textes(q)
            self.assertEqual(lus.call_count, premier)
            c.cahier(self.d.notes, "algebre", "Topologie", pages=1)
            self.assertEqual(self.textes("topologie"), ["Topologie"])
            self.assertEqual(lus.call_count, premier + 1)                    # ce cahier et rien d'autre
            self.assertFalse(self.textes("algebre"))
        c.ecrire(self.d.planner / "planner.json", {"homework": [{"id": "n", "title": "Nouveau devoir"}]})
        self.assertEqual(self.textes("nouveau devoir"), ["Nouveau devoir"])

    def test_cahier_supprime_oublie(self):
        self.textes("matrice")
        for f in (self.d.notes / "algebre").iterdir():
            f.unlink()
        (self.d.notes / "algebre").rmdir()
        self.assertFalse(self.textes("algebre") + [t for t in self.textes("pmatrix")])
        self.assertFalse([s for s in self.index.notes.cles if "pmatrix" in s])

    def test_lecture_seule(self):
        avant = self.d.photo()
        for q in ("optique", "thermo", "x^2", "batterie 80 %"):
            self.textes(q)
        self.assertEqual(self.d.photo(), avant)

    def test_ni_reseau_ni_qt_ni_budget(self):
        code = ("import sys, os; sys.path[:0] = sys.argv[1:]; from smoky_recherche.index import Index; i = Index();\n"
                "vus = []; sys.addaudithook(lambda e, a: vus.append((e, str(a[0]))) if e in ('open', 'os.scandir', 'os.listdir') or e.startswith('socket') else None)\n"
                "r = [x.texte + x.detail for q in ('loyer', 'secret', '487', 'budget', 'x^2', 'optique') for x in i.chercher(q)]\n"
                "print(any(m.split('.')[0] in ('socket', 'ssl', 'PySide6') or m == 'urllib.request' for m in sys.modules),"
                " any('budget' in a.lower() or e.startswith('socket') for e, a in vus), any('487' in t or 'oyer' in t for t in r), len(r) > 0)")
        r = subprocess.run([sys.executable, "-c", code, str(c.LIB / "smoky-recherche"), str(c.LIB / "smoky-ui")], capture_output=True, text=True,
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(r.stdout.split(), ["False", "False", "False", "True"], r.stderr)

    def test_grand_compte(self):
        """200 cahiers et 2 000 séances. Pas de chronomètre absolu : une question coûte une petite fraction du premier
        index, et chercher ne dépend pas d'un travail refait à chaque lettre."""
        import time
        for i in range(200):
            c.cahier(self.d.notes, f"n{i}", f"Cahier numéro {i} de physique", [rf"\frac{{x_{{{i}}}}}{{2}}"])
        c.ecrire(self.d.planner / "planner.json", {"sessions": [
            c.seance(i, f"Physique {i % 40}", f"2027-01-{1 + i % 28:02}T08:00", f"2027-01-{1 + i % 28:02}T10:00", room=f"B{i}") for i in range(2000)]})
        t = time.perf_counter()
        self.assertEqual(len(self.textes("physique")), 2 * ix.PAR_SORTE)
        self.index.notes.completer()
        premier = time.perf_counter() - t
        durees = []
        for q in ("phys", "physi", "physiq", "physique", "cahier", "numero 1", "b19"):
            t = time.perf_counter()
            self.assertTrue(self.textes(q), q)
            durees.append(time.perf_counter() - t)
        self.assertLess(sorted(durees)[3], premier / 2)


if __name__ == "__main__":
    unittest.main()
