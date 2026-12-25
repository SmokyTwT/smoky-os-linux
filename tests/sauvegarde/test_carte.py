"""Carte « Sauvegarde » de SMOKY Helper, dans la vraie fenêtre et avec la vraie commande (faux compte) : sauvegarder, choisir la clé, voir
puis restaurer, annuler, documents, erreurs, clavier. Textes et commandes de l'ancienne carte : tests/helper/test_commandes.py.
    python3 tests/lancer.py discover -s tests/sauvegarde -p test_carte.py
"""
import os, shutil, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parents[1] / "helper"))
from bac import LIBS, PDF, Bac, executable          # noqa: E402
from pont import FONTS, Fenetre                     # noqa: E402

FAIRE, AUTO, VOIR = "Sauvegarder maintenant", "Sauvegarde automatique chaque jour", "Voir la sauvegarde du "


class Carte(Bac):
    def setUp(self):
        super().setUp()
        self.remplir()
        self.commande = executable(self.d / "commande",
                                   f'#!/bin/sh\nPYTHONPATH="{LIBS}/smoky-sauvegarde" exec "{sys.executable}" -m smoky_sauvegarde.app "$@"\n')

    def env(self, **plus):
        return {**os.environ, "SMOKY_RUN_DIR": str(self.d / "run"), "SMOKY_NOUVEAUTES": "/dev/null", "SMOKY_ESSAIS": "/dev/null",
                "SMOKY_MULTI_INSTANCE": "1", "SMOKY_SAUVEGARDE_CMD": str(self.commande), "SMOKY_FONTS_DIR": str(FONTS), **plus}

    def ouvrir(self, **env):
        f = Fenetre(self, **env)
        self.addCleanup(lambda: f.p.poll() is None and f.fermer())
        f.attendre(lambda: f.gestes().get(FAIRE, (0,))[0] or "Indisponible" in f("textes"))
        return f

    def toucher(self, f, debut, n=0):
        """Touche le n-ième bouton dont le nom commence ainsi, puis attend que la commande ait fini."""
        nom = [x for x in f.gestes() if x.startswith(debut)][n]
        self.assertEqual(f.toucher(nom), "touché")
        self.libre(f)

    def libre(self, f):
        f.attendre(lambda: f.gestes().get(FAIRE, (0,))[0]); f("passer", ms=60)

    def dit(self, f, debut):
        return next((t for t in f("textes") if t.startswith(debut)), None)

    def test_parcours_complet(self):
        self.cle("CLÉ <b>USB")
        f = self.ouvrir()
        self.assertTrue(self.dit(f, "Aucune sauvegarde"))
        self.assertNotIn("Restaurer une sauvegarde", f.gestes())
        self.toucher(f, "Sauvegarder sur : CLÉ <b>USB")
        g = f.gestes()
        self.assertEqual((g["Sauvegarder sur : CLÉ <b>USB"][1], g["Sauvegarder sur : ce PC, dossier Documents"][1]), (True, False))
        self.assertTrue(self.dit(f, "Dossier de sauvegarde changé"))
        f("clic", FAIRE); f("vivre", ms=20)
        self.assertEqual(f.gestes()["Sauvegarde en cours…"][0], False)
        self.libre(f)
        self.assertTrue(self.dit(f, "Dernière sauvegarde : aujourd'hui à ") and self.dit(f, "Sauvegarde faite et relue "))
        # quelque chose change, puis on restaure : aperçu, premier toucher (arme), second (fait)
        budget = self.home / ".local/share/smoky-budget/budget.json"
        avant = budget.read_bytes()
        budget.write_text('{"operations": []}')
        self.toucher(f, "Restaurer une sauvegarde")
        self.assertEqual(len([x for x in f.gestes() if x.startswith(VOIR)]), 1)
        self.toucher(f, VOIR)
        self.assertTrue(self.dit(f, "•  Budget : 1 fichier remplacé"))
        self.toucher(f, "Restaurer cette sauvegarde")
        self.assertEqual(budget.read_text(), '{"operations": []}')
        self.toucher(f, "Toucher encore : remplacer les fichiers")
        self.assertEqual(budget.read_bytes(), avant)
        self.assertTrue(self.dit(f, "Restauré"))
        self.toucher(f, "Annuler"); self.toucher(f, "Toucher encore")
        self.assertEqual(budget.read_text(), '{"operations": []}')
        self.assertTrue(self.dit(f, "Restauration annulée : tout est comme avant"))
        self.toucher(f, "Voir ce qui n'est pas sauvegardé")
        self.assertEqual(len([t for t in f("textes") if "trousseau" in t]), 1)
        self.assertIn("Pas chiffrée : garde-la chez toi", " ".join(f("textes")))
        self.assertEqual(f("coupes"), [])

    def test_erreurs_en_francais(self):
        """Appli ouverte, clé retirée : dit en toutes lettres."""
        self.cle()
        self.cli("dossier", str(self.d / "medias/MA CLÉ")); self.cli("faire")
        (self.home / "Documents/SMOKY Notes/Physique/notebook.json").write_text('{"name": "Physique", "pages": []}')
        self.appli_ouverte("/usr/bin/python3", "-m", "smoky_notes.main")
        f = self.ouvrir()
        self.toucher(f, "Restaurer une sauvegarde"); self.toucher(f, VOIR)
        self.assertTrue(self.dit(f, "Ferme d'abord : Notes"))
        self.assertNotIn("Restaurer cette sauvegarde", f.gestes())
        Path(os.environ["SMOKY_MOUNTS"]).write_text("")
        self.toucher(f, FAIRE)
        self.assertIn("« MA CLÉ » n'est pas branché", " ".join(f("textes")))
        self.assertTrue(self.dit(f, "Dernière sauvegarde : aujourd'hui "))           # elle reste connue sans la clé

    def test_pc_neuf_ce_qu_il_reste_a_faire(self):
        """Après une restauration sur un PC neuf, la carte garde à l'écran quoi reconnecter, même rouverte."""
        cle = self.cle()
        self.cli("dossier", str(cle)); self.cli("faire")
        for x in ("Documents", ".local", ".config"):
            shutil.rmtree(self.home / x)
        self.cli("dossier", str(cle))
        f = self.ouvrir()
        self.toucher(f, "Restaurer une sauvegarde"); self.toucher(f, VOIR)
        self.assertTrue(any("reconnecte-toi à la Moodle" in t for t in f("textes")))
        self.toucher(f, "Restaurer cette sauvegarde"); self.toucher(f, "Toucher encore")
        self.assertTrue(self.dit(f, "Restauré. Il reste à faire : c'est écrit dans la carte"))
        f.fermer()
        f = self.ouvrir()
        rappels = lambda: [t.split(" :")[0][3:] for t in f("textes") if t.startswith("•  ")]
        self.assertEqual(rappels(), ["Campus", "NAS", "Planner › Importer", "Sauvegarde automatique"])
        self.toucher(f, AUTO)
        self.assertEqual(len(rappels()), 3)
        self.toucher(f, "Annuler"); self.toucher(f, "Toucher encore")
        self.assertEqual(rappels(), [])

    def test_lecture_en_route_pendant_une_commande(self):
        """L'état lu avant la fin d'une commande répond après elle : la carte gardait cet état périmé (« restauration à annuler »)."""
        self.cli("faire")
        (self.home / ".local/share/smoky-budget/budget.json").write_text('{"operations": []}')
        self.cli("restaurer", next(iter((self.home / "Documents/SMOKY Sauvegardes").glob("*.zip"))).name, "--oui")
        # chaque lecture est faite tout de suite, puis rendue 0,6 s plus tard
        executable(self.d / "traine", f'''#!/bin/sh
if [ "$1" = etat ]; then r=$("{self.commande}" "$@"); sleep .6; echo "$r"; else exec "{self.commande}" "$@"; fi
''')
        f = self.ouvrir(SMOKY_SAUVEGARDE_CMD=str(self.d / "traine"))
        annuler = lambda: [n for n in f.gestes() if n.startswith("Annuler")]
        self.assertTrue(annuler())
        f("ouvrir", "mode")                                          # la carte sort de l'écran, puis revient : elle relit
        f("clic", annuler()[0]); f("vivre", ms=30)
        f("clic", next(n for n in f.gestes() if n.startswith("Toucher encore")))
        f.attendre(lambda: not annuler())
        f("passer", ms=2500)
        self.assertEqual(annuler(), [])
        self.assertIsNone(self.dit(f, "Restauration interrompue"))

    def test_fenetre_jamais_figee(self):
        """Une clé qui met 2 s à répondre : la fenêtre continue de vivre."""
        executable(self.d / "lente", f'#!/bin/sh\nsleep 2\nexec "{self.commande}" "$@"\n')
        f = self.ouvrir(SMOKY_SAUVEGARDE_CMD=str(self.d / "lente"))
        f("clic", FAIRE); f("vivre", ms=200)
        self.assertIn("Sauvegarde en cours…", f("textes"))
        f("clic", "Voir ce qui n'est pas sauvegardé"); f("vivre", ms=50)
        self.assertIn("Masquer le détail", f("textes"))
        self.assertIn("Sauvegarde en cours…", f("textes"))
        self.libre(f)

    def test_clavier_et_automatique(self):
        self.cle(); self.cli("faire")
        f = self.ouvrir()
        for _ in range(120):
            if f("touche", "Tab") == AUTO:
                break
        f("touche", "Entrée")
        self.libre(f)
        self.assertTrue(f.gestes()[AUTO][1])
        self.assertIn("enable --now smoky-sauvegarde.timer", self.journal.read_text())
        self.assertNotEqual(f("touche", "Tab"), "")                 # le focus est resté dans la carte

    def test_mes_documents(self):
        """v1.25 : taille montrée avant de choisir, refus clair sans clé, copie, fichier retrouvé et remis à côté du sien."""
        img = self.home / "Images"
        img.mkdir()
        (img / ("vacances à la mer avec un nom vraiment très long " * 3 + ".jpg")).write_bytes(PDF)
        (img / "plage.jpg").write_bytes(PDF)
        (img / "mot de passe.txt").write_text("x")
        self.cle("CLÉ <b>USB")
        f = self.ouvrir()
        self.toucher(f, "Choisir les dossiers à sauvegarder")
        self.assertIn("2 fichiers", " ".join(f("textes")))
        self.assertIn("choisis-en un d'abord", " ".join(f("textes")))
        self.toucher(f, "Sauvegarder sur : CLÉ")
        self.toucher(f, "Sauvegarder le dossier Images")
        self.assertTrue(self.dit(f, "Images : pas encore copiés, touche « Sauvegarder maintenant »"))
        self.toucher(f, "Fermer le choix des dossiers"); self.toucher(f, "Choisir les dossiers à sauvegarder")
        f.attendre(lambda: self.dit(f, "Place libre sur la clé : "))
        self.assertIn("mot de passe.txt", " ".join(f("textes")))
        self.toucher(f, FAIRE)
        self.assertTrue(self.dit(f, "Images : aujourd'hui à "))
        self.assertIn(", 2 documents copiés", self.dit(f, "Sauvegarde faite et relue "))
        self.toucher(f, "Fermer le choix des dossiers")
        (img / "plage.jpg").write_text("ma version")
        self.toucher(f, "Retrouver un fichier sauvegardé")
        f("ecrire", "jpg")
        self.toucher(f, "Chercher dans la copie")
        f.attendre(lambda: [n for n in f.gestes() if n.startswith("Remettre plage.jpg")])
        self.assertEqual(len([n for n in f.gestes() if n.startswith("Remettre ")]), 2)
        self.assertEqual([x for x in f("coupes") if not x.startswith("vacances")], [])      # un nom de fichier finit par « … »
        self.toucher(f, "Remettre plage.jpg")
        self.assertEqual(((img / "plage.jpg").read_text(), len(list(img.glob("plage (copie du*")))), ("ma version", 1))
        self.toucher(f, "PC neuf"); self.toucher(f, "Toucher encore")
        self.assertTrue(self.dit(f, "0 fichier remis, 1 différent gardé"))

    def test_autre_dossier(self):
        (self.home / "Disque externe").mkdir()
        (self.d / "outils").mkdir()
        executable(self.d / "outils/kdialog", f"#!/bin/sh\necho '{self.home}/Disque externe'\n")
        f = self.ouvrir(PATH=f"{self.d}/outils:{os.environ['PATH']}")
        self.toucher(f, "Sauvegarder dans un autre dossier")
        f.attendre(lambda: any("~/Disque externe/SMOKY Sauvegardes" in t for t in f("textes")))
        self.assertTrue(f.gestes()["Sauvegarder dans un autre dossier"][1])

    def test_outil_absent_ou_muet(self):
        f = self.ouvrir(SMOKY_SAUVEGARDE_CMD=str(self.d / "nulle-part"))
        self.assertIn("Outil de sauvegarde introuvable", f("textes"))
        executable(self.d / "muette", "#!/bin/sh\nexit 1\n")
        f = self.ouvrir(SMOKY_SAUVEGARDE_CMD=str(self.d / "muette"))
        self.assertIn("La sauvegarde s'est arrêtée sans répondre", f("textes"))


if __name__ == "__main__":
    unittest.main()
