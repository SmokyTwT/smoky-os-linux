"""SMOKY PLANNER, fiabilité (audit v1.18) : coupure pendant une écriture, fichier abîmé, disque plein, réseau absent,
lent ou coupé, calendrier vide ou tronqué, heure fausse. Chaque cas perdait des cours ou bloquait avant la correction.
    python3 -m unittest discover -s tests/planner
"""
import http.server, json, os, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner")))
from smoky_planner import ics, model as m, reminders as r  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
from pont import UNITES, Pont  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "notify"))
from test_avis_repetes import Scene  # noqa: E402

COURS = ("BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:1\nSUMMARY:TD Allemand\nDTSTART:20261210T080000\nDTEND:20261210T100000\n"
         "END:VEVENT\nBEGIN:VEVENT\nUID:2\nSUMMARY:CM Maths\nDTSTART:20261211T080000\nDTEND:20261211T100000\nEND:VEVENT\n"
         "END:VCALENDAR\n")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        os.environ["SMOKY_PLANNER_DIR"] = str(self.d)
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-08T08:30"
        self.f = self.d / "planner.json"
        self.pont = Pont()
        self.addCleanup(self.pont.fermer)
        self.notifs = []
        p = mock.patch.object(r, "notify", lambda *a: self.notifs.append(a[0]))
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        os.environ.pop("SMOKY_PLANNER_NOW", None)
        os.environ.pop("SMOKY_PLANNER_DIR", None)
        self.tmp.cleanup()

    def planner(self, importe="2026-12-07T08:00"):
        p = m.Planner()
        src = p.new_source("ADE", "https://ade.exemple.fr/cal.ics")
        p.import_events(src, ics.parse(COURS))
        src.last_import = importe
        p.save()
        return p


class Fichier(Base):
    def test_donnees_sur_le_disque_avant_le_renommage(self):
        """Sans fsync, une coupure juste après laisse sur btrfs un fichier vide sous le bon nom."""
        ordre, vrai_fsync, vrai_replace = [], os.fsync, Path.replace
        with mock.patch("os.fsync", lambda fd: (ordre.append("fsync"), vrai_fsync(fd))[1]), \
             mock.patch.object(Path, "replace", lambda s, c: (ordre.append(s.name), vrai_replace(s, c))[1]):
            self.planner()
        self.assertIn("fsync", ordre)
        self.assertLess(ordre.index("fsync"), ordre.index("planner.json.tmp"))

    def test_deux_fichiers_abimes_jamais_ecrases(self):
        self.planner().save()
        self.f.write_text('{"sessions": [{"id": "a", "title": "TD All')
        self.f.with_suffix(".json.bak").write_text("")
        p = m.Planner()
        self.assertEqual(p.sessions, [])
        p.add_homework("Exercices", "Maths", "2026-12-09")
        p.save()
        gardes = [f.read_text() for f in self.d.iterdir() if ".abime" in f.name]
        self.assertTrue(any("TD All" in g for g in gardes), "le fichier abîmé a été écrasé")
        self.assertEqual(len(m.Planner().homework), 1)

    def test_la_bonne_copie_n_est_pas_remplacee_par_le_fichier_abime(self):
        self.planner().save()
        self.f.write_text("{")
        p = m.Planner()
        self.assertEqual(len(p.sessions), 2)                          # relu dans la copie de secours
        p.save()
        self.assertEqual(len(json.loads(self.f.with_suffix(".json.bak").read_text())["sessions"]), 2)

    def test_json_valide_mais_pas_un_emploi_du_temps(self):
        for contenu in ("[]", "null", '{"sessions": 3}', '{"sessions": ["x"]}'):
            self.f.write_text(contenu)
            self.assertEqual(m.Planner().sessions, [], contenu)

    def test_cle_inconnue_ajoutee_par_une_version_plus_recente(self):
        """Retour arrière ostree : l'ancienne version doit s'ouvrir sur le fichier de la nouvelle."""
        self.planner()
        d = json.loads(self.f.read_text())
        d["sessions"][0]["couleur"] = "x"
        self.f.write_text(json.dumps(d))
        self.assertEqual(len(m.Planner().sessions), 2)


class Actualisation(Base):
    def test_le_telechargement_ne_tient_pas_le_verrou(self):
        """La fenêtre enregistre sous le même verrou, dans son fil graphique : elle se figeait jusqu'à 20 s."""
        p, libre = self.planner(), []

        def fetch(url):
            import fcntl
            with open(self.f.with_suffix(".lock"), "w") as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    libre.append(True)
                except OSError:
                    libre.append(False)
            return COURS
        self.assertEqual(r.actualiser(p, fetch), [])
        self.assertEqual(libre, [True])

    def test_ecriture_de_l_appli_pendant_le_telechargement_gardee(self):
        def fetch(url):
            q = m.Planner()
            q.add_homework("Exercices", "Maths", "2026-12-09")
            q.save()
            return COURS
        r.actualiser(self.planner(), fetch)
        self.assertEqual([h.title for h in m.Planner().homework], ["Exercices"])

    def test_calendrier_vide_ne_vide_pas_l_emploi_du_temps(self):
        """ADE en maintenance ou jeton expiré : un calendrier valide, sans aucun cours."""
        r.actualiser(self.planner(), lambda u: "BEGIN:VCALENDAR\nEND:VCALENDAR\n")
        self.assertEqual(len(m.Planner().sessions), 2)

    def test_sans_reseau_les_essais_s_espacent(self):
        """Le service de session lance l'actualisation ; ici elle échoue à chaque fois (l'agenda reste à relire)."""
        self.planner()
        f = self.d / "systemctl"
        f.write_text(f'#!/bin/sh\necho "$*" >> {self.d}/appels\n'); f.chmod(0o755)
        with mock.patch.dict(os.environ, PATH=f"{self.d}:{os.environ['PATH']}"), \
             mock.patch.object(self.pont.time, "monotonic", lambda: t[0]):
            t = [0.0]
            while t[0] < 3600:                                       # une heure, un passage toutes les 30 s
                self.pont("planner", True)
                self.pont("planner_attendre")
                t[0] += 30
        appels = (self.d / "appels").read_text().splitlines()
        self.assertEqual(set(appels), {"--user start smoky-planner-actualiser.service"})
        self.assertGreaterEqual(len(appels), 3)
        self.assertLessEqual(len(appels), 8)                         # 120 avant

    def test_heure_fausse_puis_corrigee(self):
        """Importé pendant que l'horloge disait 2031 : l'emploi du temps n'était plus jamais actualisé."""
        appels = []
        r.actualiser(self.planner(importe="2031-01-01T00:00"), lambda u: (appels.append(u), COURS)[1])
        self.assertEqual(len(appels), 1)
        self.assertEqual(m.Planner().sources[0].last_import, "2026-12-08T08:30")

    def test_actualisation_a_le_droit_au_reseau(self):
        """v1.18 : « RestrictAddressFamilies=AF_UNIX » coupait l'actualisation toutes les 12 h, sans un mot."""
        for u in ("smoky-planner-actualiser.service", "smoky-campus-echeances.service"):
            ligne = next(l for l in (UNITES / u).read_text().splitlines() if l.startswith("RestrictAddressFamilies="))
            self.assertLessEqual({"AF_UNIX", "AF_INET", "AF_INET6"}, set(ligne.split("=", 1)[1].split()))


class Rappels(Base):
    def test_disque_plein_ne_repete_pas_le_rappel(self):
        """Le vrai service, et un fichier des rappels impossible à écrire : un seul avis, et il continue."""
        self.planner()
        (self.d / "rappels.json").mkdir()                            # le remplacer échoue, comme sur un disque plein (même en root)
        s = Scene(SMOKY_PLANNER_DIR=str(self.d), SMOKY_PLANNER_NOW="2026-12-10T07:50")
        self.addCleanup(s.arreter)
        s.etat(); s.demarrer()
        for _ in range(4):
            s.etat()
        s.calme()
        self.assertEqual(len(s.avis("Dans 10 min : TD Allemand")), 1)
        self.assertIsNone(s.p.poll())

    def test_etat_des_rappels_abime(self):
        for contenu in ("[]", "3", '{"cours:a:b": 5}', '{"cours:a:b": "demain"}'):
            (self.d / "rappels.json").write_text(contenu)
            self.assertEqual(self.pont("rappels_lus"), {}, contenu)


class Serveur(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        corps = COURS.encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        try:
            if self.path == "/coupe":
                self.wfile.write(corps[:len(corps) // 2])            # connexion coupée au milieu
            elif self.path == "/goutte":
                for o in corps:
                    self.wfile.write(bytes([o]))
                    self.wfile.flush()
                    time.sleep(0.1)
            else:
                self.wfile.write(corps)
        except OSError:
            pass

    def log_message(self, *a):
        pass


class Reseau(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Serveur)
        cls.s.daemon_threads = True
        threading.Thread(target=cls.s.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.s.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.s.shutdown()
        cls.s.server_close()

    def test_calendrier_complet(self):
        self.assertEqual(len(ics.parse(ics.fetch(self.url + "/ok"))), 2)

    def test_connexion_coupee_refusee(self):
        """La moitié des cours disparaissait de l'emploi du temps, sans erreur."""
        with self.assertRaises(ValueError):
            ics.fetch(self.url + "/coupe")

    def test_serveur_au_compte_goutte(self):
        """Le délai de 20 s valait par morceau reçu : un serveur très lent bloquait les rappels sans limite."""
        t = time.monotonic()
        with self.assertRaises(Exception):
            ics.fetch(self.url + "/goutte", total=1)
        self.assertLess(time.monotonic() - t, 5)


class Repetition(unittest.TestCase):
    def test_intervalle_nul(self):
        """INTERVAL=0 : boucle sans fin, la fenêtre et les rappels restaient bloqués."""
        fini = []
        from datetime import datetime
        d = datetime(2026, 12, 10, 8)                                # un jeudi, répété le lundi, une seule fois
        rr = {"FREQ": "WEEKLY", "INTERVAL": "0", "BYDAY": "MO", "UNTIL": "20261220T000000"}
        t = threading.Thread(target=lambda: fini.append(ics.expand(d, d, rr, [])), daemon=True)
        t.start()
        t.join(3)
        self.assertTrue(fini, "ics.expand ne finit jamais")
        self.assertEqual([b.day for b, _ in fini[0]], [14])


if __name__ == "__main__":
    unittest.main()
