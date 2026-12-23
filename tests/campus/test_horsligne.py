"""SMOKY CAMPUS hors ligne (v1.21) : fichiers du même nom, téléchargement repris après une coupure, fichier remplacé par
l'enseignant, place sur le disque. Faux Moodle local.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/campus
"""
import json, os, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_moodle  # noqa: E402
import test_telechargement as tt  # noqa: E402

A, B, C = b"%PDF sujet de janvier " * 40, b"%PDF sujet de mai " * 60, b"%PDF corrige " * 30
TD1 = "/14/mod_folder/content/0/td1.pdf"


class Base(tt.ToutTelecharger):
    def setUp(self):
        s = self.srv
        s.coupes, s.corps, s.reprise, s.etag, s.plages[:], s.retouche = (), {}, True, True, [], lambda etat, base: None
        super().setUp()
        self.d = self.dossier()

    def resynchroniser(self, b=None):
        b = b or self.b
        b.refresh()
        tt.attendre(lambda: not b.busy)

    def noms(self):
        return sorted(p.name for p in self.d.iterdir())


class MemeNom(Base):
    """Trois « sujet.pdf » dans le même cours : seul le premier était téléchargé, sous les trois boutons."""

    def sujets(self, ordre, revision=0):
        contenus = {30: A, 31: B, 32: C}
        self.srv.corps = {f"/{i}/mod_resource/content/{revision}/sujet.pdf": c for i, c in contenus.items()}

        def retouche(etat, base):
            etat["core_course_get_contents:7"] = [{"id": 1, "name": "Annales", "modules": [
                {"id": i, "name": f"Annale {i}", "modname": "resource", "contents": [
                    {"type": "file", "filename": "sujet.pdf", "filesize": len(contenus[i]), "timemodified": 1000,
                     "fileurl": f"{base}/webservice/pluginfile.php/{i}/mod_resource/content/{revision}/sujet.pdf?forcedownload=1"}]}
                for i in ordre]}]
        self.srv.retouche = retouche
        self.resynchroniser()

    def contenu(self, i, b=None):
        """Ce qu'ouvre le bouton de l'annale n° i."""
        f = next(m["files"][0] for s in (b or self.b).sections for m in s["items"] if m["id"] == i)
        return Path(f["path"]).read_bytes()

    def test_chacun_a_sa_place_pour_toujours(self):
        self.sujets((30, 31, 32))
        self.assertEqual(self.b.offlineTotal, 3)
        self.lancer()
        self.assertEqual(self.b.message, "Cours disponible hors ligne : 3 fichiers téléchargés")
        self.assertEqual(self.noms(), ["sujet (2).pdf", "sujet (3).pdf", "sujet.pdf"])
        self.assertEqual([self.contenu(i) for i in (30, 31, 32)], [A, B, C])
        self.assertEqual((self.d / "sujet.pdf").read_bytes(), A)
        n = len(self.srv.telecharges)
        for ordre, revision in (((32, 31, 30), 0), ((31, 32), 4), ((31, 30, 32), 5)):   # rangés autrement, un caché un moment
            self.sujets(ordre, revision)
            relancee = self.a.Backend()                                                  # après avoir fermé Campus
            for b in (self.b, relancee):
                b.openCourse(7)
                self.assertEqual([self.contenu(i, b) for i in ordre], [{30: A, 31: B, 32: C}[i] for i in ordre])
                self.assertEqual(b.offlineLocal, len(ordre))
        self.assertEqual(len(self.srv.telecharges), n)

    def test_deja_telecharge_ni_deplace_ni_repris(self):
        """Venu de la v1.20 : « sujet.pdf » est là, sans liste des places."""
        for contenu, i in ((A, 30), (B, 31)):                   # le premier, ou un autre pris avec son bouton (sa taille)
            with self.subTest(i=i):
                self.store.effacer_sur(self.b.places.path)
                self.d.mkdir(parents=True, exist_ok=True)
                for p in self.d.iterdir():
                    p.unlink()
                (self.d / "sujet.pdf").write_bytes(contenu)
                avant = (self.d / "sujet.pdf").stat()
                self.b.places._d["dossiers"].clear()
                self.sujets((30, 31, 32))
                self.srv.plages.clear()
                self.assertEqual(self.b.offlineLocal, 1)
                self.lancer()
                self.assertEqual(len(self.srv.plages), 2)
                self.assertEqual((self.d / "sujet.pdf").stat().st_mtime_ns, avant.st_mtime_ns)
                self.assertEqual([self.contenu(j) for j in (30, 31, 32)], [A, B, C])
                self.assertEqual(len(self.noms()), 3)

    def test_ordre_change_a_la_premiere_mise_a_jour(self):
        """La place est notée à l'ouverture, avant la mise à jour : le nouveau venu, placé devant, ne la prend pas."""
        self.sujets((30,))
        self.lancer()
        self.store.effacer_sur(self.b.places.path)
        self.b = self.a.Backend()
        self.b.openCourse(7)
        (self.d / "sujet.pdf").write_bytes(A + b" annote")
        self.sujets((31, 30))
        self.assertEqual(self.contenu(30), A + b" annote")
        self.assertEqual(self.b.offlineLocal, 1)

    def test_un_fichier_personnel_n_est_pas_pris(self):
        self.d.mkdir(parents=True)
        (self.d / "sujet (2).pdf").write_bytes(b"a moi")
        self.sujets((30, 31))
        self.lancer()
        self.assertEqual((self.d / "sujet (2).pdf").read_bytes(), b"a moi")
        self.assertEqual(self.noms(), ["sujet (2).pdf", "sujet (3).pdf", "sujet.pdf"])

    def test_liste_abimee_ou_piegee(self):
        """telechargements.json restauré d'ailleurs : aucun nom n'y fait sortir du dossier du cours."""
        self.b.places.path.write_text(json.dumps({"dossiers": {"Automatique L1": {"14/mod_folder/content/td1.pdf": {"nom": "../../x"}}}}))
        self.store.effacer_sur(self.b.places.path.with_name(self.b.places.path.name + ".bak"))
        b = self.a.Backend()
        self.assertEqual({f["dest"].parent for f in b._fichiers_du_cours(7)}, {self.d})

    def test_noms_tres_longs_relus(self):
        """Coupés à 120 caractères (parfois juste après une espace) : la liste se relit, les places aussi."""
        long, ext = "a" * 119 + " suite et fin.pdf", "x." + "e" * 140
        contenus = [{"type": "file", "filename": n, "filesize": 0, "fileurl": f"https://m.example/pluginfile.php/{i}/mod_folder/content/0/f"}
                    for i, n in enumerate((long, long, ext, ext))]
        e = self.b.places
        voulu = {f["id"]: f["dest"] for f in e.fichiers("C", contenus)}
        self.assertEqual(len(set(voulu.values())), 4)
        self.assertLess(max(len(p.name) for p in voulu.values()), 240)
        e.enregistrer()
        self.assertEqual({f["id"]: f["dest"] for f in type(e)().fichiers("C", contenus[::-1])}, voulu)

    def test_ni_jeton_ni_adresse_dans_la_liste(self):
        self.sujets((30, 31))
        self.lancer()
        t = self.b.places.path.read_text()
        self.assertNotIn(fake_moodle.TOKEN, t)
        self.assertNotIn("127.0.0.1", t)
        self.assertEqual(self.b.places.path.stat().st_mode & 0o777, 0o600)


class Reprise(Base):
    GROS = bytes(range(256)) * 4096                                                  # 1 Mo

    def setUp(self):
        super().setUp()
        self.srv.corps = {TD1: self.GROS}
        self.srv.coupes = ("td1.pdf",)
        self.m, self.dest = self.b._moodle(), self.docs / "x/td1.pdf"
        self.adresse = self.url + "/webservice/pluginfile.php" + TD1

    def essai(self):
        self.srv.plages.clear()
        try:
            self.m.download(self.adresse, self.dest)
        except self.a.MoodleError as e:
            self.assertNotIn(fake_moodle.TOKEN, str(e))
            return str(e)
        self.assertEqual([p.name for p in self.dest.parent.iterdir()], ["td1.pdf"])
        return self.dest.read_bytes()

    def test_la_suite_seulement(self):
        self.assertIn("reprendra la suite", self.essai())
        self.assertFalse(self.dest.exists())
        self.assertIn("reprendra la suite", self.essai())                               # coupé une deuxième fois
        self.srv.coupes = ()
        self.assertEqual(self.essai(), self.GROS)
        self.assertEqual(self.srv.plages, [("td1.pdf", f"bytes={len(self.GROS) * 3 // 4}-")])

    def test_recommence_quand_la_suite_n_est_pas_sure(self):
        autre = self.GROS[::-1]
        for cas, regler, voulu in (
                ("Range ignoré", lambda s: setattr(s, "reprise", False), self.GROS),
                ("fichier remplacé, même taille", lambda s: s.corps.update({TD1: autre}), autre),
                ("fichier raccourci", lambda s: s.corps.update({TD1: b"%PDF court"}), b"%PDF court"),
                ("ETag disparu", lambda s: setattr(s, "etag", False), self.GROS)):
            with self.subTest(cas):
                self.srv.coupes, self.srv.corps, self.srv.reprise, self.srv.etag = ("td1.pdf",), {TD1: self.GROS}, True, True
                self.assertIn("reprendra", self.essai())
                self.srv.coupes = ()
                regler(self.srv)
                self.assertEqual(self.essai(), voulu)
                self.dest.unlink()

    def test_sans_repere_rien_n_est_garde(self):
        self.srv.etag = False
        self.assertIn("incomplet", self.essai())
        self.assertEqual(list(self.dest.parent.iterdir()), [])

    def test_jeton_expire_ne_perd_pas_ce_qui_est_recu(self):
        self.essai()
        self.m.token, vrai = "perime", self.m.token
        self.assertEqual(self.essai(), "Invalid token")
        self.m.token, self.srv.coupes = vrai, ()
        self.assertEqual(self.essai(), self.GROS)
        self.assertTrue(self.srv.plages[0][1])

    def test_place_verifiee_sans_compter_ce_qui_est_deja_recu(self):
        def retouche(etat, base):
            etat["core_course_get_contents:7"][1]["modules"][0]["contents"][0]["filesize"] = len(self.GROS)
        self.srv.retouche = retouche
        self.resynchroniser()
        self.lancer()                                                                    # td1.pdf coupé à la moitié
        self.assertFalse((self.d / "td1.pdf").exists())
        (self.d / ".retire.pdf.part.tmp").write_bytes(b"x")                              # reste d'un fichier retiré
        self.srv.coupes = ()
        orig = self.store.espace_libre
        try:
            for libre, passe in ((len(self.GROS) // 2 - 1, False), (len(self.GROS) // 2 + 100, True)):
                self.store.espace_libre = lambda p: self.a.MARGE_DISQUE + libre
                self.lancer()
                self.assertEqual((self.d / "td1.pdf").exists(), passe, self.b.message)
                self.assertEqual("insuffisant" in self.b.message, not passe)
        finally:
            self.store.espace_libre = orig
        self.assertEqual((self.d / "td1.pdf").read_bytes(), self.GROS)
        self.assertEqual([p.name for p in self.d.iterdir() if p.name.startswith(".")], [])


class NouvelleVersion(Base):
    NEUF = b"%PDF td1 corrige par l'enseignant" + b"y" * (len(fake_moodle.PDF) - 33)       # même taille : la date le dit

    def remplacer(self, contenu, date):
        self.srv.corps = {TD1: contenu}

        def retouche(etat, base):
            for f in etat["core_course_get_contents:7"][1]["modules"][0]["contents"][:1]:
                f.update(filesize=len(contenu), timemodified=date)
            for f in etat["core_course_get_contents:7"][0]["modules"][0]["contents"] + etat["core_course_get_contents:7"][1]["modules"][0]["contents"][1:]:
                f["timemodified"] = 1000
        self.srv.retouche = retouche
        self.resynchroniser()

    def setUp(self):
        super().setUp()
        self.remplacer(fake_moodle.PDF, 1000)
        self.lancer()
        self.td = self.d / "td1.pdf"
        self.assertEqual((self.td.read_bytes(), self.b.nouvelles), (fake_moodle.PDF, {}))

    def gardes(self):
        return [p.read_bytes() for p in self.d.iterdir() if "gardé du" in p.name]

    def test_signale_puis_telecharge(self):
        self.assertEqual(self.b.offlineLocal, 3)
        self.remplacer(self.NEUF, 2000)
        self.assertEqual((self.b.nouvelles, self.b.offlineLocal), ({str(self.td): True}, 2))
        self.assertIn(str(self.td), self.b.locaux)                                       # l'ancien s'ouvre toujours
        self.srv.telecharges.clear()
        self.lancer()
        self.assertEqual(self.srv.telecharges, ["td1.pdf"])
        self.assertEqual((self.td.read_bytes(), self.b.nouvelles, self.gardes()), (self.NEUF, {}, []))    # jamais annoté

    def test_annote_garde_a_cote(self):
        self.td.write_bytes(fake_moodle.PDF + b" annote")
        self.srv.telecharges.clear()
        self.lancer()                                                                    # l'enseignant n'a rien changé
        self.assertEqual((self.srv.telecharges, self.td.read_bytes()), ([], fake_moodle.PDF + b" annote"))
        self.remplacer(self.NEUF, 2000)
        url = next(f["url"] for f in self.b._fichiers_du_cours(7) if f["name"] == "td1.pdf")
        self.b.updateFile(url)
        tt.attendre(lambda: not self.b.busy)
        self.assertEqual(self.b.message, "Mis à jour : td1.pdf ; ta version modifiée est gardée à côté")
        self.assertEqual((self.td.read_bytes(), self.gardes()), (self.NEUF, [fake_moodle.PDF + b" annote"]))

    def test_date_changee_mais_pas_le_contenu(self):
        """La Moodle date de nouveau un fichier identique : la version annotée reste à sa place, sans double."""
        self.td.write_bytes(fake_moodle.PDF + b" annote")
        self.remplacer(fake_moodle.PDF, 3000)
        self.assertEqual(self.b.nouvelles, {str(self.td): True})
        self.lancer()
        self.assertEqual((self.td.read_bytes(), self.gardes(), self.b.nouvelles), (fake_moodle.PDF + b" annote", [], {}))

    def test_annote_pendant_le_telechargement(self):
        self.remplacer(self.NEUF, 2000)
        f = next(f for f in self.b._fichiers_du_cours(7) if f["name"] == "td1.pdf")

        def ranger(recu):
            self.td.write_bytes(b"annote entre-temps")
            return self.b.places.ranger(f, recu)
        self.b._moodle().download(f["url"], f["dest"], ranger=ranger)
        self.assertEqual((self.td.read_bytes(), self.gardes()), (self.NEUF, [b"annote entre-temps"]))


for cls in (Base, MemeNom, Reprise, NouvelleVersion):
    for nom in [n for n in dir(tt.ToutTelecharger) if n.startswith("test_")]:
        setattr(cls, nom, None)
del cls, nom

if __name__ == "__main__":
    unittest.main()
