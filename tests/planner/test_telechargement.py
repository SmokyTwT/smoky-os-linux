"""SMOKY PLANNER : emplois du temps en ligne téléchargés sans figer la fenêtre (v1.16).
Reproduit avec un serveur local lent : avant, refreshSources() et importUrl() téléchargeaient dans le fil de
l'interface (jusqu'à 20 s de fenêtre figée). Maintenant : lecture et analyse dans un fil de fond, résultat posé
dans le fil principal, une seule actualisation à la fois, rien d'appliqué après la fermeture, une erreur réseau ne
perd aucun cours, et un devoir ou un cours ajouté pendant le téléchargement est gardé.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/planner
"""
import os, sys, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LIB = os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner"))
sys.path.insert(0, LIB)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
APP = QGuiApplication.instance() or QGuiApplication([])
from smoky_planner import app as a, model as m  # noqa: E402

LENTEUR = 2.0                                  # secondes avant que le serveur réponde


def calendrier(titre):
    if titre is None:
        return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:1\r\nDTSTART:20261209T080000Z\r\n"
            f"DTEND:20261209T100000Z\r\nSUMMARY:{titre}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")


class Serveur:
    """Serveur .ics local et lent ; compte les demandes par chemin."""

    def __init__(self):
        self.demandes = {}
        self.titre = "TD Physique"
        moi = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                moi.demandes[self.path] = moi.demandes.get(self.path, 0) + 1
                time.sleep(LENTEUR)
                if self.path == "/panne.ics":
                    self.send_response(503); self.end_headers(); return
                corps = calendrier(moi.titre).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/calendar")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *_):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def fermer(self):
        self.srv.shutdown()


class Telechargement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serveur = Serveur()

    @classmethod
    def tearDownClass(cls):
        cls.serveur.fermer()

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-08T10:40"
        self.serveur.demandes.clear()
        self.serveur.titre = "TD Physique"
        self.b = a.Backend(m.Planner(Path(self.d.name) / "planner.json"))

    def tearDown(self):
        self.b.arreter()
        os.environ.pop("SMOKY_PLANNER_NOW", None)
        self.d.cleanup()

    def attendre(self, condition, delai=10):
        fin = time.monotonic() + delai
        while time.monotonic() < fin:
            QTest.qWait(20)
            if condition():
                return
        self.fail("délai dépassé")

    def fil_fini(self):
        return self.b._fil is None or not self.b._fil.is_alive()

    def test_import_par_adresse_sans_figer(self):
        t = time.monotonic()
        self.b.importUrl(self.serveur.url + "/l1.ics", "L1")
        self.assertLess(time.monotonic() - t, LENTEUR / 2)           # rendu tout de suite à la fenêtre
        self.assertEqual(self.b.events, [])
        self.attendre(lambda: self.b.events)
        self.assertEqual([e["title"] for e in self.b.events], ["TD Physique"])
        self.assertIn("1 séance importée depuis « L1 »", self.b.message)
        self.assertEqual([s.name for s in m.Planner(Path(self.d.name) / "planner.json").sources], ["L1"])

    def test_actualisation_sans_figer_et_sans_ecraser(self):
        self.b.importUrl(self.serveur.url + "/l1.ics", "L1")
        self.attendre(lambda: self.b.events)
        self.serveur.titre = "TD Physique quantique"
        t = time.monotonic()
        self.b.refreshSources()
        self.assertLess(time.monotonic() - t, LENTEUR / 2)
        # pendant le téléchargement : un devoir et un cours à la main
        self.assertTrue(self.b.saveSession({"title": "CM Maths", "kind": "", "date": "2026-12-10", "start": 480,
                                            "end": 600, "room": "", "teacher": "", "weeks": 0}))
        self.b.p.add_homework("Exercices 1 à 3", "CM Maths", "2026-12-11")
        self.b._commit()
        self.attendre(lambda: "TD Physique quantique" in [e["title"] for e in self.b.events])
        self.assertEqual(sorted(e["title"] for e in self.b.events), ["CM Maths", "TD Physique quantique"])
        relu = m.Planner(Path(self.d.name) / "planner.json")
        self.assertEqual([h.title for h in relu.homework], ["Exercices 1 à 3"])
        self.assertEqual(sorted(s.title for s in relu.sessions), ["CM Maths", "TD Physique quantique"])

    def _cours(self, titre, debut, uid, **autres):
        return {"title": titre, "kind": "", "start": debut, "end": debut[:11] + "23:00", "uid": uid, **autres}

    def test_adresse_redonnee_apres_une_restauration(self):
        """v1.21 : l'adresse à clé personnelle n'est jamais dans une sauvegarde. Redonnée sur le PC neuf, elle créait un second
        emploi du temps : chaque cours en double, et l'ancien jamais mis à jour."""
        p = self.b.p
        fac = p.new_source("Fac")
        p.import_events(fac, [self._cours("Vieux TD", "2026-11-02T08:00", "0"), self._cours("TD Physique", "2026-12-09T09:00", "1"),
                              self._cours("Cours annulé", "2026-12-10T08:00", "2")])
        autre = p.new_source("Sport")
        p.import_events(autre, [self._cours("Escalade", "2026-12-09T18:00", "sport")])
        p.save()
        self.b.importUrl(self.serveur.url + "/l1.ics?authtoken=X", "")
        self.attendre(lambda: "importée" in self.b.message)
        relu = m.Planner(Path(self.d.name) / "planner.json")
        self.assertEqual(sorted((s.title, s.source) for s in relu.sessions), [
            ("Cours annulé", f"ics:{fac.id}"), ("Escalade", f"ics:{autre.id}"), ("TD Physique", f"ics:{fac.id}"),
            ("Vieux TD", "manuel")][1:])                          # disparu en ligne : retiré ; passé : gardé
        self.assertEqual([(s.name, bool(s.url)) for s in relu.sources], [("Fac", True), ("Sport", False)])

    def test_autre_calendrier_du_meme_nom_jamais_melange(self):
        p = self.b.p
        fac = p.new_source("L1")
        p.import_events(fac, [self._cours("Cours du fichier", "2026-12-10T08:00", "fichier")])
        p.save()
        self.b.importUrl(self.serveur.url + "/l1.ics", "L1")
        self.attendre(lambda: len(self.b.p.sources) == 2)
        self.assertEqual(sorted(s.title for s in self.b.p.sessions), ["Cours du fichier", "TD Physique"])

    def test_calendrier_vide_en_ligne_garde_les_cours(self):
        """v1.18 : serveur de l'université en maintenance, calendrier valide mais sans aucun cours."""
        self.b.importUrl(self.serveur.url + "/l1.ics", "L1")
        self.attendre(lambda: self.b.events)
        self.serveur.titre = None
        self.b.refreshSources()
        self.attendre(lambda: "vide en ligne" in self.b.message)
        self.assertEqual([e["title"] for e in self.b.events], ["TD Physique"])

    def test_fiche_ouverte_pendant_l_actualisation(self):
        """Actualisation 1,5 s après l'ouverture de Planner, fiche d'un cours importé ouverte entre-temps : enregistrer
        modifiait un cours disparu, donc en ajoutait un second à la main ; supprimer ne faisait rien, sans le dire."""
        self.b.importUrl(self.serveur.url + "/l1.ics", "L1")
        self.attendre(lambda: self.b.events)
        fiche, d = self.b.events[0], self.b.sessionInfo(self.b.events[0]["id"])
        self.b.refreshSources()
        self.attendre(self.fil_fini); QTest.qWait(50)
        self.assertTrue(self.b.saveSession({**d, "title": "TD Physique salle B", "date": fiche["date"]}))
        self.assertEqual([e["title"] for e in self.b.events], ["TD Physique salle B"])       # un seul cours
        self.b.refreshSources()
        self.attendre(self.fil_fini); QTest.qWait(50)
        self.b.deleteSession(fiche["id"], fiche["date"], True)
        self.assertEqual(self.b.events, [])

    def test_cours_disparu_pendant_qu_on_le_modifie(self):
        self.b.importUrl(self.serveur.url + "/l1.ics", "L1")
        self.attendre(lambda: self.b.events)
        fiche, d = self.b.events[0], self.b.sessionInfo(self.b.events[0]["id"])
        self.b.p.import_events(self.b.p.sources[0], [])                 # l'université l'a retiré
        self.assertTrue(self.b.saveSession({**d, "date": fiche["date"]}))
        self.assertEqual((self.b.events, self.b.message), ([], "Ce cours n'est plus dans l'emploi du temps."))
        self.b.say("")
        self.b.deleteSession(fiche["id"], fiche["date"], True)
        self.assertEqual(self.b.message, "Ce cours n'est plus dans l'emploi du temps.")
        self.b.say("")
        self.assertEqual(self.b.sessionInfo(fiche["id"]), {})
        self.assertEqual(self.b.message, "Ce cours n'est plus dans l'emploi du temps.")

    def test_seances_simultanees_sans_identifiant_restent_distinctes(self):
        p, ev = self.b.p, {"title": "TD", "kind": "TD", "start": "2026-12-09T08:00", "end": "2026-12-09T10:00"}
        src = p.new_source("L1")
        for _ in range(2):
            p.import_events(src, [dict(ev), dict(ev), {**ev, "title": "TP"}])
            self.assertEqual(len({s.id for s in p.sessions}), 3)

    def test_une_seule_actualisation_a_la_fois(self):
        self.b.importUrl(self.serveur.url + "/l1.ics", "L1")
        self.attendre(lambda: self.b.events)
        self.serveur.demandes.clear()
        for _ in range(3):
            self.b.refreshSources()
        self.attendre(self.fil_fini)
        self.assertEqual(self.serveur.demandes, {"/l1.ics": 1})

    def test_adresse_en_cours_de_telechargement_pas_redemandee(self):
        """Échec au hasard du test précédent : dès que le fil prenait l'adresse, elle n'était plus « en attente » et la
        demande suivante la téléchargeait une seconde fois. Ici, on attend exprès que le serveur l'ait reçue."""
        self.b.importUrl(self.serveur.url + "/l1.ics", "L1")
        self.attendre(lambda: self.b.events)
        self.serveur.demandes.clear()
        self.b.refreshSources()
        self.attendre(lambda: self.serveur.demandes)                    # téléchargement en cours
        self.b.refreshSources()
        self.attendre(self.fil_fini)
        self.assertEqual(self.serveur.demandes, {"/l1.ics": 1})
        self.b.refreshSources()                                         # fini : une nouvelle demande repart
        self.attendre(lambda: self.serveur.demandes == {"/l1.ics": 2})
        self.attendre(self.fil_fini)

    def test_erreur_reseau_ne_perd_aucun_cours(self):
        self.b.importUrl(self.serveur.url + "/l1.ics", "L1")
        self.attendre(lambda: self.b.events)
        self.b.p.sources[0].url = self.serveur.url + "/panne.ics"       # le site de l'université tombe
        self.b._commit()
        self.b.refreshSources()
        self.attendre(lambda: "Téléchargement impossible" in self.b.message)
        self.assertEqual([e["title"] for e in self.b.events], ["TD Physique"])
        self.assertEqual([s.title for s in m.Planner(Path(self.d.name) / "planner.json").sessions], ["TD Physique"])

    def test_adresse_refusee(self):
        self.b.importUrl("ftp://exemple.fr/l1.ics", "L1")
        self.attendre(lambda: "Téléchargement impossible" in self.b.message)
        self.assertIn("https://", self.b.message)
        self.assertEqual(self.b.events, [])

    def test_fermeture_pendant_un_telechargement(self):
        self.b.importUrl(self.serveur.url + "/l1.ics", "L1")
        QTest.qWait(100)                                                # le fil attend le serveur
        t = time.monotonic()
        self.b.arreter(attente=LENTEUR * 3)
        self.assertLess(time.monotonic() - t, LENTEUR * 2)
        self.assertTrue(self.fil_fini())
        QTest.qWait(200)                                                # aucun résultat posé après la fermeture
        self.assertEqual(self.b.events, [])
        self.assertFalse((Path(self.d.name) / "planner.json").exists())
        self.b.refreshSources()                                         # fermé : plus rien n'est lancé
        self.assertTrue(self.fil_fini())


if __name__ == "__main__":
    unittest.main()
