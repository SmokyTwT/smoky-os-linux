"""SMOKY CAMPUS, fiabilité (audit v1.18) : connexion coupée, réponse HTTP abîmée, trousseau verrouillé, devoir ajouté à
Planner pendant qu'une autre appli écrit. Faux Moodle local.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/campus
"""
import http.client, os, sys, threading, time, unittest, urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_telechargement as tt  # noqa: E402
from smoky_campus import store  # noqa: E402


class Reseau(tt.ToutTelecharger):
    """Même fenêtre et même faux Moodle que « Tout télécharger »."""

    def tearDown(self):
        self.srv.coupes = ()
        super().tearDown()

    def test_connexion_coupee_jamais_prise_pour_un_cours_complet(self):
        """La moitié du PDF était rangée comme « hors ligne ✓ », et seule cette moitié s'ouvrait ensuite."""
        self.srv.coupes = ("td1.pdf",)
        self.lancer()
        self.assertFalse((self.dossier() / "td1.pdf").exists())
        self.assertEqual([p.name for p in self.dossier().iterdir() if "td1" in p.name and not p.name.startswith(".")], [])
        self.assertIn("2 / 4 fichiers téléchargés, 2 en erreur", self.b.message)
        self.srv.coupes = ()
        self.lancer()                                                       # repris à l'essai suivant
        self.assertTrue((self.dossier() / "td1.pdf").exists())

    def test_reponse_http_abimee_n_arrete_pas_les_autres(self):
        """http.client.HTTPException n'est pas une OSError : les deux fils mouraient et Campus annonçait « Cours
        disponible hors ligne »."""
        # deux fichiers se téléchargent en même temps : la panne est choisie par adresse, jamais par un remplacement
        # limité à un fil (il toucherait aussi l'autre)
        vrai = urllib.request.OpenerDirector.open

        def ouvrir(self, req, *a, **k):
            if "/chapitre1.pdf" in getattr(req, "full_url", str(req)):
                raise http.client.IncompleteRead(b"")
            return vrai(self, req, *a, **k)
        with mock.patch.object(urllib.request.OpenerDirector, "open", ouvrir), mock.patch.object(threading, "excepthook"):
            self.lancer()
        self.assertNotIn("Cours disponible hors ligne", self.b.message)
        self.assertIn("2 / 4 fichiers téléchargés, 2 en erreur", self.b.message)      # avant : 1, la panne était perdue


# les essais hérités sont déjà lancés par test_telechargement.py
for nom in [n for n in dir(tt.ToutTelecharger) if n.startswith("test_")]:
    setattr(Reseau, nom, None)
del nom


class Trousseau(unittest.TestCase):
    def outil(self, corps, mode=0o755):
        import tempfile
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        f = Path(t.name) / "secret-tool"
        f.write_text(corps)
        f.chmod(mode)
        p = mock.patch.dict(os.environ, SMOKY_SECRET_TOOL=str(f))
        p.start()
        self.addCleanup(p.stop)
        return store.Keyring()

    def test_trousseau_verrouille(self):
        """KWallet attend son mot de passe : secret-tool ne répond pas. Campus ne s'ouvrait pas du tout."""
        import subprocess
        k = self.outil("#!/bin/sh\n")
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("secret-tool", 15)):
            self.assertIsNone(k.lookup("https://m"))
            self.assertFalse(k.store("https://m", "jeton"))
            k.clear("https://m")

    def test_outil_illisible(self):
        k = self.outil("pas un programme")
        self.assertIsNone(k.lookup("https://m"))


class Planner(tt.ToutTelecharger):
    def test_devoir_ajoute_sous_le_verrou(self):
        """Les rappels ou la fenêtre de Planner écrivent au même moment : le devoir, ou leur écriture, était perdu."""
        from smoky_planner import model as pm
        p = pm.Planner()
        p.homework.clear()                       # v1.20 : la mise à jour les y met déjà ; supprimés, puis redemandés
        p.save()
        aid = self.b.assignments[0]["id"]
        with p.locked():                                                     # Planner est en train d'écrire
            t = threading.Thread(target=self.b.addToPlanner, args=(aid,), daemon=True)
            t.start()
            time.sleep(0.4)
            self.assertTrue(t.is_alive(), "Campus a écrit sans attendre")
            p.add_homework("Autre devoir", "", "2026-12-20")
            p.save()
        t.join(5)
        self.assertEqual(sorted(h.title for h in pm.Planner().homework),
                         sorted(["Autre devoir", self.b.assignments[0]["name"]]))


for nom in [n for n in dir(tt.ToutTelecharger) if n.startswith("test_")]:
    setattr(Planner, nom, None)
del nom

if __name__ == "__main__":
    unittest.main()
