"""SMOKY CAMPUS v1.12 : échéances (état rendu / brouillon / à rendre de chaque devoir, activités datées du
calendrier, regroupement par date), copie hors ligne echeances.json (atomique, .bak, retour arrière).
Aucune vraie Moodle : faux serveur local (fake_moodle) et réponses simulées.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/campus
"""
import json, os, stat, sys, tempfile, time, unittest
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = os.environ.get("SMOKY_CAMPUS_LIB", str(HERE.parents[1] / "system/usr/lib/smoky-campus"))
sys.path[:0] = [str(HERE), LIB]
import fake_moodle  # noqa: E402
from smoky_campus import echeances as ec, moodle as md, store  # noqa: E402

JOUR = 86400
# mercredi 16 décembre 2026, 10 h (heure locale) : jour fixe pour les groupes de dates
NOW = datetime(2026, 12, 16, 10, 0).timestamp()


def devoir(i, due, nom=None, cmid=None):
    return {"id": i, "name": nom or f"Devoir {i}", "course": "Cours", "courseid": 1, "due": int(due), "cmid": cmid}


def etat(e, **k):
    return {"etat": e, "note": "", "prolongation": 0, "modifiable": e != "rendu", "quand": int(NOW - JOUR), **k}


class EtatDuDepot(unittest.TestCase):
    def test_statuts_moodle(self):
        def rep(status, **la):
            return {"lastattempt": {"submission": {"status": status, "timemodified": 5}, **la}}
        self.assertEqual(ec.etat_du_depot(rep("submitted"))["etat"], "rendu")
        self.assertEqual(ec.etat_du_depot(rep("draft"))["etat"], "brouillon")
        self.assertEqual(ec.etat_du_depot(rep("new"))["etat"], "a_rendre")
        self.assertEqual(ec.etat_du_depot(rep("reopened"))["etat"], "a_rendre")       # rouvert par l'enseignant
        self.assertEqual(ec.etat_du_depot({})["etat"], "a_rendre")                    # aucune tentative
        self.assertEqual(ec.etat_du_depot(rep("new", submissionsenabled=False))["etat"], "sans_depot")
        self.assertEqual(ec.etat_du_depot(rep("submitted"))["quand"], 5)

    def test_depot_de_groupe_prioritaire(self):
        r = {"lastattempt": {"submission": {"status": "new"}, "teamsubmission": {"status": "submitted"}}}
        self.assertEqual(ec.etat_du_depot(r)["etat"], "rendu")

    def test_note_et_prolongation(self):
        r = {"lastattempt": {"submission": {"status": "submitted"}, "graded": True, "extensionduedate": 1234},
             "feedback": {"gradefordisplay": "<b>15,50</b>&nbsp;/&nbsp;20,00"}}
        e = ec.etat_du_depot(r)
        self.assertEqual((e["note"], e["prolongation"]), ("15,50 / 20,00", 1234))
        # pas encore corrigé : la note affichée par Moodle (« - ») n'est pas reprise
        self.assertEqual(ec.etat_du_depot({"lastattempt": {"gradingstatus": "notgraded"},
                                           "feedback": {"gradefordisplay": "-"}})["note"], "")


class Liste(unittest.TestCase):
    def liste(self, devoirs, etats=None, autres=None, planifies=()):
        return ec.liste(devoirs, {"etats": etats or {}, "autres": autres or []}, "https://moodle.exemple.fr",
                        set(planifies), now=NOW)

    def test_groupes_par_date(self):
        devoirs = [devoir(1, NOW - 3600), devoir(2, NOW + 3600), devoir(3, NOW + JOUR), devoir(4, NOW + 3 * JOUR),
                   devoir(5, NOW + 20 * JOUR), devoir(6, 0), devoir(7, NOW - 2 * JOUR)]
        etats = {str(i): etat("a_rendre") for i in range(1, 7)}
        etats["7"] = etat("rendu", note="12 / 20")
        out = self.liste(devoirs, etats)
        self.assertEqual([(x["id"], x["groupe"]) for x in out],
                         [(1, "En retard"), (2, "Aujourd'hui"), (3, "Demain"), (4, "Dans les 7 jours"),
                          (5, "Plus tard"), (6, "Sans date limite"), (7, "Rendus")])
        self.assertEqual(out[0]["etatTexte"], "En retard")
        self.assertTrue(out[0]["late"] and out[1]["soon"] and out[2]["soon"] and not out[3]["soon"])
        self.assertEqual(out[6]["note"], "12 / 20")
        self.assertTrue(all(x["premier"] and x["nbGroupe"] == 1 for x in out))
        self.assertEqual(out[1]["due"], "aujourd'hui à 11:00")
        self.assertEqual(out[0]["url"], "")                                   # pas de cmid : pas de lien
        self.assertEqual(ec.a_faire(out), 6)

    def test_rendu_jamais_en_retard(self):
        # v1.11 : un devoir déjà déposé devenait rouge « en retard » le lendemain de la date limite
        out = self.liste([devoir(1, NOW - JOUR, cmid=9)], {"1": etat("rendu")})
        self.assertEqual((out[0]["groupe"], out[0]["etatTexte"], out[0]["late"]), ("Rendus", "Rendu", False))
        self.assertEqual(out[0]["url"], "https://moodle.exemple.fr/mod/assign/view.php?id=9")
        self.assertEqual(ec.a_faire(out), 0)

    def test_brouillon_non_envoye_reste_a_faire(self):
        out = self.liste([devoir(1, NOW + 2 * JOUR)], {"1": etat("brouillon")})
        self.assertEqual((out[0]["etatTexte"], out[0]["groupe"]), ("Brouillon non envoyé", "Dans les 7 jours"))
        self.assertEqual(ec.a_faire(out), 1)

    def test_prolongation_personnelle(self):
        out = self.liste([devoir(1, NOW - JOUR)], {"1": etat("a_rendre", prolongation=int(NOW + JOUR))})
        self.assertEqual(out[0]["groupe"], "Demain")
        self.assertTrue(out[0]["due"].endswith("(prolongé)"))

    def test_masques(self):
        devoirs = [devoir(1, NOW - 10 * JOUR), devoir(2, NOW - 10 * JOUR), devoir(3, NOW - 10 * JOUR),
                   devoir(4, NOW - JOUR), devoir(5, NOW - 90 * JOUR), devoir(6, NOW - 10 * JOUR)]
        etats = {"1": etat("rendu"), "2": etat("a_rendre", modifiable=False), "3": etat("a_rendre"),
                 "4": etat("sans_depot"), "5": etat("a_rendre")}
        ids = [x["id"] for x in self.liste(devoirs, etats)]
        # 1 rendu depuis 10 j, 2 plus modifiable, 4 rendu sur papier, 5 trop vieux, 6 état inconnu après 7 j
        self.assertEqual(ids, [3])                    # en retard mais Moodle accepte encore le dépôt

    def test_etat_inconnu_copie_ancienne(self):
        # cache.json d'une version sans échéances : rien ne casse, l'état est « inconnu »
        out = ec.liste([devoir(1, NOW + JOUR)], {}, "", set(), now=NOW)
        self.assertEqual((out[0]["etat"], out[0]["etatTexte"]), ("inconnu", "État inconnu"))
        out = ec.liste([devoir(1, NOW + JOUR)], {"etats": "abîmé", "autres": {"x": 1}}, "", set(), now=NOW)
        self.assertEqual(out[0]["etat"], "inconnu")

    def test_activites_du_calendrier_et_tri(self):
        autres = [{"id": 70, "nom": "Quiz 1", "module": "quiz", "cours": "Cours", "date": int(NOW + 3 * JOUR),
                   "url": "https://moodle.exemple.fr/mod/quiz/view.php?id=4"},
                  {"id": 71, "nom": "Leçon 2", "module": "lesson", "date": int(NOW - JOUR)},
                  {"id": 72, "nom": "Très vieux", "module": "quiz", "date": int(NOW - 30 * JOUR)}, "abîmé"]
        out = self.liste([devoir(1, NOW + 2 * JOUR), devoir(2, NOW + 4 * JOUR)],
                         {"1": etat("a_rendre"), "2": etat("a_rendre")}, autres, planifies=["Devoir 2"])
        self.assertEqual([x["name"] for x in out], ["Leçon 2", "Devoir 1", "Quiz 1", "Devoir 2"])
        self.assertEqual((out[0]["etatTexte"], out[2]["etatTexte"]), ("Leçon en retard", "Test à faire"))
        self.assertEqual([x["premier"] for x in out], [True, True, False, False])
        self.assertEqual(out[1]["nbGroupe"], 3)
        self.assertTrue(out[3]["planned"])
        self.assertEqual(ec.a_faire(out), 4)


class Fichier(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.f = Path(self.tmp.name) / "echeances.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_ecriture_atomique_et_bak(self):
        e = ec.Echeances(self.f)
        e.data = {"site": "s", "etats": {"1": etat("a_rendre")}, "autres": []}
        e.save()
        self.assertFalse(e.bak.exists())                       # rien d'antérieur
        self.assertEqual(stat.S_IMODE(self.f.stat().st_mode), 0o600)
        e.data["etats"]["1"] = etat("rendu")
        e.save()
        self.assertEqual(json.loads(e.bak.read_text())["etats"]["1"]["etat"], "a_rendre")
        self.assertEqual(json.loads(self.f.read_text())["etats"]["1"]["etat"], "rendu")
        self.assertEqual(sorted(p.name for p in self.f.parent.iterdir()), ["echeances.json", "echeances.json.bak"])

    def test_fichier_abime_relu_depuis_bak(self):
        e = ec.Echeances(self.f)
        e.data = {"site": "s", "etats": {"1": etat("rendu")}, "autres": []}
        e.save(); e.save()
        self.f.write_text('{"site": "s", "etats": {"1"')          # coupure de courant pendant une écriture
        self.assertEqual(ec.Echeances(self.f).data["etats"]["1"]["etat"], "rendu")
        e2 = ec.Echeances(self.f)
        e2.save()                                                   # le .bak abîmé n'écrase pas le bon
        self.assertEqual(json.loads(e2.bak.read_text())["etats"]["1"]["etat"], "rendu")
        self.f.write_text('["pas", "un", "objet"]')
        e.bak.unlink()
        self.assertEqual(ec.Echeances(self.f).data, {})

    def test_version_plus_recente_gardee(self):
        # fichier écrit par une version future : ses clés inconnues et son numéro de version survivent
        self.f.write_text(json.dumps({"version": 3, "site": "s", "etats": {}, "autres": [], "rappels": {"1": 3600}}))
        e = ec.Echeances(self.f)
        e.data["etats"] = {"1": etat("rendu")}
        e.save()
        d = json.loads(self.f.read_text())
        self.assertEqual((d["version"], d["rappels"]), (3, {"1": 3600}))

    def test_effacer(self):
        e = ec.Echeances(self.f)
        e.data = {"site": "s", "etats": {}, "autres": []}
        e.save(); e.save()
        e.clear()
        self.assertEqual(list(self.f.parent.iterdir()), [])

    def test_autre_moodle_ignoree(self):
        e = ec.Echeances(self.f)
        e.data = {"site": "https://a.exemple.fr", "etats": {"1": etat("rendu")}, "autres": []}
        self.assertEqual(e.pour("https://b.exemple.fr"), {})
        self.assertEqual(e.pour("https://a.exemple.fr")["etats"]["1"]["etat"], "rendu")


class Synchro(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.url = fake_moodle.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SMOKY_CAMPUS_DIR"] = self.tmp.name + "/data"
        os.environ["SMOKY_CAMPUS_FILES"] = self.tmp.name + "/docs"
        self.srv.refus, self.srv.pannes, self.srv.appels[:] = set(), set(), []
        self.m = md.Moodle(self.url, fake_moodle.TOKEN)
        self.cache = store.sync(self.m, store.Cache())

    def tearDown(self):
        self.srv.refus, self.srv.pannes = set(), set()
        self.tmp.cleanup()

    def test_etats_et_calendrier(self):
        ech = ec.Echeances()
        r = ec.synchroniser(self.m, self.cache, ech)
        self.assertEqual(r, {"ok": 2, "erreurs": 0, "calendrier": True})
        etats = ech.data["etats"]
        self.assertEqual((etats["501"]["etat"], etats["502"]["etat"], etats["502"]["note"]),
                         ("brouillon", "rendu", "16,00 / 20,00"))
        self.assertEqual([a["nom"] for a in ech.data["autres"]], ["Quiz 1", "Leçon piégée"])   # devoirs : par leur état
        # « Ouvrir » ne mène qu'à la Moodle : adresse locale ou d'un autre site retirée
        self.assertEqual([a["url"] for a in ech.data["autres"]], [self.url + "/mod/quiz/view.php?id=40", ""])
        self.assertEqual(self.srv.appels.count("mod_assign_get_submission_status"), 2)
        out = ec.liste(self.cache.data["assignments"], ech.pour(self.m.site), self.m.site, set())
        self.assertEqual([(x["name"], x["etatTexte"]) for x in out],
                         [("TD 1 à rendre", "Brouillon non envoyé"), ("Quiz 1", "Test à faire"),
                          ("Leçon piégée", "Leçon à faire"), ("Rédaction", "Rendu")])
        self.assertEqual(out[0]["url"], self.url + "/mod/assign/view.php?id=12")
        # relu depuis le disque (hors ligne), sans le jeton
        texte = (store.data_dir() / "echeances.json").read_text()
        self.assertNotIn(fake_moodle.TOKEN, texte)
        self.assertEqual(ec.Echeances().data["etats"]["501"]["etat"], "brouillon")

    def test_panne_garde_la_copie_precedente(self):
        ech = ec.Echeances()
        ec.synchroniser(self.m, self.cache, ech)
        self.srv.pannes = {"mod_assign_get_submission_status", "core_calendar_get_action_events_by_timesort"}
        r = ec.synchroniser(self.m, self.cache, ech)
        self.assertEqual(r, {"ok": 0, "erreurs": 2, "calendrier": False})
        self.assertEqual(ech.data["etats"]["502"]["etat"], "rendu")
        self.assertEqual([a["nom"] for a in ech.data["autres"]], ["Quiz 1", "Leçon piégée"])

    def test_fonction_fermee_ne_deconnecte_pas(self):
        # « accessexception » sur une fonction absente du service : pas une connexion expirée
        self.srv.refus = {"mod_assign_get_submission_status", "core_calendar_get_action_events_by_timesort"}
        r = ec.synchroniser(self.m, self.cache, ec.Echeances())
        self.assertEqual((r["ok"], r["calendrier"]), (0, False))

    def test_moodle_injoignable(self):
        hors = md.Moodle("http://127.0.0.1:9", fake_moodle.TOKEN, timeout=2)
        ech = ec.Echeances()
        ech.data = {"site": hors.site, "etats": {"501": etat("rendu")}, "autres": []}
        r = ec.synchroniser(hors, self.cache, ech)
        self.assertEqual(r["ok"], 0)
        self.assertEqual(ech.data["etats"]["501"]["etat"], "rendu")

    def test_changement_de_moodle_oublie_les_etats(self):
        ech = ec.Echeances()
        ech.data = {"site": "https://autre.exemple.fr", "etats": {"501": etat("rendu")}, "autres": [{"nom": "x"}],
                    "inconnue": 1}
        self.srv.pannes = {"mod_assign_get_submission_status", "core_calendar_get_action_events_by_timesort"}
        ec.synchroniser(self.m, self.cache, ech)
        self.assertEqual((ech.data["etats"], ech.data["autres"], ech.data["inconnue"]), ({}, [], 1))


class RetourArriere(unittest.TestCase):
    """Une version d'avant les échéances (v1.11) ne connaît que cache.json : elle ne lit, n'écrit ni n'efface
    echeances.json. Le format de cache.json ne change pas (clés de v1.11)."""

    @classmethod
    def setUpClass(cls):
        cls.srv, cls.url = fake_moodle.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SMOKY_CAMPUS_DIR"] = self.tmp.name + "/data"

    def tearDown(self):
        self.tmp.cleanup()

    def test_ancienne_version_ne_touche_pas_aux_echeances(self):
        m = md.Moodle(self.url, fake_moodle.TOKEN)
        cache = store.sync(m, store.Cache())
        ec.synchroniser(m, cache, ec.Echeances())
        f = store.data_dir() / "echeances.json"
        avant = f.read_bytes()
        self.assertEqual(set(cache.data), {"site", "fetched", "user", "userid", "sitename", "courses", "contents",
                                           "grades", "assignments"})                  # clés de v1.11
        self.assertEqual(set(cache.data["assignments"][0]), {"id", "course", "courseid", "name", "due", "cmid", "intro"})
        store.sync(m, store.Cache())            # ce que fait la v1.11 à chaque mise à jour…
        store.Cache().clear()                   # … et à la déconnexion
        self.assertEqual(f.read_bytes(), avant)


if __name__ == "__main__":
    unittest.main()
