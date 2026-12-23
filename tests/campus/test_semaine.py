"""SMOKY CAMPUS v1.20 : échéances de la Moodle dans les devoirs de Planner (sans doublon, un devoir rendu disparaît) et
mise à jour sans fenêtre. Faux Moodle local, faux trousseau, faux busctl.
    python3 -m unittest discover -s tests/campus
"""
import json, os, stat, subprocess, sys, tempfile, time, unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = os.environ.get("SMOKY_CAMPUS_LIB", str(HERE.parents[1] / "system/usr/lib/smoky-campus"))
PLANNER = os.environ.get("SMOKY_PLANNER_LIB", str(HERE.parents[1] / "system/usr/lib/smoky-planner"))
sys.path[:0] = [str(HERE), LIB, PLANNER]
import fake_moodle  # noqa: E402
from smoky_campus import echeances as ec, versplanner as vp  # noqa: E402
from smoky_planner import model as pm  # noqa: E402

JOUR = 86400
NOW = datetime(2026, 12, 16, 10, 0).timestamp()
SITE = "https://moodle.exemple.fr"


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        p = mock.patch.dict(os.environ, SMOKY_CAMPUS_DIR=str(self.d / "campus"), SMOKY_PLANNER_DIR=str(self.d / "planner"),
                            SMOKY_PLANNER_LIB=PLANNER)
        p.start()
        self.addCleanup(p.stop)


class DansPlanner(Base):
    UN = {501: ("TD 1", "Automatique", NOW + 2 * JOUR)}

    def reporter(self, devoirs, etats=None, autres=(), now=NOW):
        """devoirs : {n° : (nom, cours, échéance)} ; etats : {n° : état}. Rend les devoirs de Planner par titre."""
        a = [{"id": i, "name": n, "course": c, "due": int(d)} for i, (n, c, d) in devoirs.items()]
        e = {str(i): {"etat": x, "modifiable": x != "rendu", "quand": int(now)} for i, x in (etats or {}).items()}
        vp.reporter(SITE, ec.liste(a, {"etats": e, "autres": list(autres)}, SITE, set(), now), now)
        return {h.title: h for h in pm.Planner().homework}

    def test_devoir_ordinaire_et_sans_doublon(self):
        quiz = {"id": 77, "nom": "Quiz 1", "module": "quiz", "cours": "Automatique", "date": int(NOW + 3 * JOUR)}
        for _ in range(3):
            h = self.reporter(self.UN, {501: "a_rendre"}, [quiz])
        self.assertEqual(sorted(h), ["Quiz 1", "TD 1"])
        self.assertEqual((h["TD 1"].course, h["TD 1"].due, h["TD 1"].done), ("Automatique", "2026-12-18T10:00", False))
        self.assertRegex(h["TD 1"].id, r"^campus-[0-9a-f]{8}-devoir-501$")       # sûr dans la commande du widget
        f = self.d / "campus/liens-planner.json"
        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)

    def test_rien_n_est_reecrit_sans_changement(self):
        self.reporter(self.UN)
        f = self.d / "planner/planner.json"
        avant = f.stat().st_mtime_ns, f.stat().st_ino
        self.reporter(self.UN)
        self.assertEqual((f.stat().st_mtime_ns, f.stat().st_ino), avant)         # le widget n'est pas réveillé

    def test_devoir_deja_note_a_la_main_repris(self):
        p = pm.Planner()
        p.add_homework("td 1", "", "2026-12-17")
        p.add_homework("TD 1", "Physique", "2026-12-20")                         # même titre, autre cours : à part
        p.save()
        self.reporter(self.UN)
        self.assertEqual([(h.title, h.course, h.due) for h in pm.Planner().homework],
                         [("td 1", "", "2026-12-17"), ("TD 1", "Physique", "2026-12-20")])
        self.reporter(self.UN, {501: "rendu"})
        self.assertEqual([h.done for h in pm.Planner().homework], [True, False])
        self.reporter({9: ("Autre", "Chimie", NOW - JOUR)})                      # disparu : ce qui est noté à la main reste
        self.assertEqual(len(pm.Planner().homework), 2)

    def test_meme_titre_dans_deux_cours(self):
        self.reporter({1: ("TD 1", "Maths", NOW + JOUR), 2: ("TD 1", "Physique", NOW + JOUR)})
        self.assertEqual(sorted(h.course for h in pm.Planner().homework), ["Maths", "Physique"])

    def test_rendu_puis_rouvert(self):
        self.reporter(self.UN)
        self.assertTrue(self.reporter(self.UN, {501: "rendu"})["TD 1"].done)
        self.assertFalse(self.reporter(self.UN, {501: "a_rendre"})["TD 1"].done)

    def test_coche_par_smoky_reste_coche(self):
        self.reporter(self.UN)
        p = pm.Planner()
        p.homework[0].done = True
        p.save()
        self.assertTrue(self.reporter(self.UN, {501: "a_rendre"})["TD 1"].done)

    def test_supprime_par_smoky_ne_revient_pas_sauf_demande(self):
        self.reporter(self.UN)
        p = pm.Planner()
        p.homework.clear()
        p.save()
        self.assertEqual(self.reporter(self.UN), {})
        vp.ajouter(SITE, {"genre": "devoir", "id": 501, "name": "TD 1", "course": "Automatique", "ts": NOW + 2 * JOUR})
        self.assertTrue(self.reporter(self.UN, {501: "rendu"})["TD 1"].done)

    def test_date_reportee_par_l_enseignant_sauf_choix_de_smoky(self):
        self.reporter(self.UN)
        plus_tard = {501: ("TD 1", "Automatique", NOW + 5 * JOUR)}
        self.assertEqual(self.reporter(plus_tard)["TD 1"].due, "2026-12-21T10:00")
        p = pm.Planner()
        p.homework[0].due = "2026-12-19"
        p.save()
        self.assertEqual(self.reporter(self.UN)["TD 1"].due, "2026-12-19")

    def test_retire_de_la_moodle(self):
        reste = {502: ("TD 2", "Automatique", NOW + 3 * JOUR)}
        self.reporter({**self.UN, **reste})
        self.assertEqual(sorted(self.reporter(reste)), ["TD 2"])

    def test_change_par_smoky_puis_absent_de_la_moodle(self):
        """Cours masqué un moment par l'enseignant : le devoir corrigé à la main disparaissait avec la correction."""
        reste = {502: ("TD 2", "Automatique", NOW + 3 * JOUR)}
        self.reporter({**self.UN, **reste})
        p = pm.Planner()
        next(h for h in p.homework if h.title == "TD 1").due = "2026-12-19"
        p.save()
        self.assertEqual(self.reporter(reste)["TD 1"].due, "2026-12-19")
        self.assertEqual({k: h.due for k, h in self.reporter({**self.UN, **reste}).items()}["TD 1"], "2026-12-19")
        self.assertEqual(len(pm.Planner().homework), 2)                  # revenu : retrouvé, pas doublé

    def test_reponse_demesuree(self):
        """Une Moodle déréglée ou hostile ne remplit pas Planner et ne retient pas son verrou pendant des minutes."""
        elements = [{"genre": "devoir", "id": i, "name": f"D{i}", "course": "", "ts": NOW + JOUR + i, "groupe": "Plus tard"}
                    for i in range(20_000)]
        t = time.monotonic()
        for _ in range(3):                                               # ni d'un coup, ni heure après heure
            vp.reporter(SITE, elements, NOW)
        self.assertLess(time.monotonic() - t, 5)
        self.assertEqual(len(pm.Planner().homework), vp.SUIVIS_MAX)

    def test_une_date_absurde_ne_bloque_pas_les_autres(self):
        """Date en millisecondes ou démesurée : toute la mise à jour échouait, à chaque heure, et la fenêtre restait vide."""
        for fou in (int(NOW) * 1000, 10 ** 18, 10 ** 30, -10 ** 14):
            for etats in ({}, {"1": {"etat": "a_rendre", "prolongation": fou}}):
                devoirs = [{"id": 1, "name": "fou", "course": "", "due": int(NOW + JOUR) if etats else fou},
                           {"id": 2, "name": "vrai", "course": "", "due": int(NOW + JOUR)}]
                autres = [{"id": 3, "nom": "test fou", "module": "quiz", "cours": "", "date": fou, "url": ""}]
                elements = ec.liste(devoirs, {"etats": etats, "autres": autres}, SITE, set(), NOW)
                vp.reporter(SITE, elements, NOW)
                self.assertIn("vrai", [h.title for h in pm.Planner().homework])

    def test_liste_vide_moodle_en_panne_planner_garde_tout(self):
        self.reporter(self.UN)
        self.assertEqual(sorted(self.reporter({})), ["TD 1"])

    def test_deja_en_retard_a_la_decouverte_reste_dans_campus(self):
        self.assertEqual(self.reporter({9: ("Vieux", "Maths", NOW - 3 * JOUR)}, {9: "a_rendre"}), {})
        self.reporter(self.UN)                                                   # devient en retard ensuite : reste
        self.assertIn("TD 1", self.reporter(self.UN, {501: "a_rendre"}, now=NOW + 3 * JOUR))

    def test_liens_perdus(self):
        self.reporter(self.UN)
        for f in (self.d / "campus").glob("liens-planner.json*"):
            f.unlink()
        self.reporter(self.UN)
        self.assertEqual(len(pm.Planner().homework), 1)

    def test_planner_illisible_jamais_ecrase(self):
        (self.d / "planner").mkdir()
        f = self.d / "planner/planner.json"
        f.write_text('{"sessions": [{"id"')
        vp.reporter(SITE, ec.liste([{"id": 1, "name": "x", "course": "", "due": int(NOW + JOUR)}], {}, SITE, set(), NOW), NOW)
        self.assertEqual(f.read_text(), '{"sessions": [{"id"')


class SansFenetre(Base):
    def setUp(self):
        super().setUp()
        self.srv, self.url = fake_moodle.start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.c = self.d / "campus"
        self.c.mkdir()
        self.ancien = {"site": self.url, "fetched": 5, "userid": 42, "courses": [{"id": 7}, {"id": 9}],
                       "contents": {"7": ["garde"]}, "assignments": []}
        (self.c / "cache.json").write_text(json.dumps(self.ancien))
        self.outil("secret-tool", f"echo {fake_moodle.TOKEN}")
        self.outil("busctl", """echo 'aoao 1 "/org/freedesktop/secrets/collection/kdewallet/1" 0'""")

    def outil(self, nom, corps):
        f = self.d / nom
        f.write_text(f"#!/bin/sh\necho x >> {self.d}/{nom}.appels\n{corps}\n")
        f.chmod(0o755)

    def lancer(self):
        return subprocess.run([sys.executable, "-P", "-m", "smoky_campus.auto"], capture_output=True, text=True, timeout=60,
                              cwd=self.d, env={**os.environ, "PYTHONPATH": LIB, "SMOKY_BUSCTL": str(self.d / "busctl"),
                                               "SMOKY_SECRET_TOOL": str(self.d / "secret-tool"), "PYTHONDONTWRITEBYTECODE": "1"})

    def test_echeances_relues_et_reportees(self):
        r = self.lancer()
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(sorted(h.title for h in pm.Planner().homework), ["Leçon piégée", "Quiz 1", "TD 1 à rendre"])
        cache = json.loads((self.c / "cache.json").read_text())
        self.assertEqual(len(cache["assignments"]), 2)
        self.assertEqual((cache["contents"], cache["fetched"]), ({"7": ["garde"]}, 5))       # le reste garde sa date
        self.assertNotIn("core_course_get_contents", self.srv.appels)            # léger : ni contenus ni notes
        self.assertNotIn("gradereport_user_get_grade_items", self.srv.appels)
        for f in self.d.rglob("*.json*"):
            self.assertNotIn(fake_moodle.TOKEN, f.read_text(), f.name)

    def test_trousseau_ferme_rien_n_est_demande(self):
        """Fermé, « secret-tool lookup » ferait surgir la demande de mot de passe de KWallet."""
        for corps in ("""echo 'aoao 0 1 "/org/x/1"'""", "exit 1"):
            self.outil("busctl", corps)
            self.assertEqual(self.lancer().returncode, 4)
        self.assertFalse((self.d / "secret-tool.appels").exists())
        self.assertEqual(self.srv.appels, [])

    def test_hors_ligne_rien_ne_change_et_rien_d_indiscret(self):
        self.assertEqual(self.lancer().returncode, 0)
        avant = {f: f.read_bytes() for f in (*self.c.glob("*.json"), *(self.d / "planner").glob("*.json"))}
        self.srv.pannes.update(("core_enrol_get_users_courses", "mod_assign_get_assignments"))
        r = self.lancer()
        self.assertEqual(r.returncode, 1)
        self.assertIn("MoodleError", r.stderr)
        self.assertNotIn("127.0.0.1", r.stderr)
        self.assertNotIn(fake_moodle.TOKEN, r.stderr)
        self.assertEqual({f: f.read_bytes() for f in avant}, avant)

    def test_jeton_refuse_trousseau_intact(self):
        self.outil("secret-tool", "echo perime")
        self.assertEqual(self.lancer().returncode, 3)
        self.assertEqual(len((self.d / "secret-tool.appels").read_text().split()), 1)        # lu, jamais effacé
        self.assertEqual(json.loads((self.c / "cache.json").read_text()), self.ancien)


if __name__ == "__main__":
    unittest.main()
