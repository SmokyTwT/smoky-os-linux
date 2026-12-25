"""smoky-sauvegarde : ce qui entre dans l'archive (vraies données de chaque appli), et surtout ce qui arrive quand ça se
passe mal : disque plein, clé retirée, coupure, archive abîmée ou piégée, appli ouverte, restauration interrompue.
    python3 -m unittest discover -s tests/sauvegarde
"""
import errno, hashlib, json, os, random, re, shutil, signal, subprocess, sys, threading, time, unittest, warnings, zipfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bac import LIBS, PDF, ROOT, SECRETS, SYSTEME, Bac, executable          # noqa: E402
from smoky_sauvegarde import archive, restauration, sources                 # noqa: E402
from smoky_sauvegarde.sources import Erreur                                 # noqa: E402

DONNEES = ("Documents/SMOKY Notes", ".local/share/smoky-budget", ".local/share/smoky-planner", ".local/share/smoky-campus",
           ".config")


def decalee(secondes):
    """Horloge de l'archive décalée : plusieurs sauvegardes à des heures différentes sans attendre."""
    class Date(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(seconds=secondes)
    return mock.patch.object(archive, "datetime", Date)


class Ecrire(Bac):
    def setUp(self):
        super().setUp()
        self.remplir()

    def archive(self, r):
        return Path(r["dossier"]) / r["nom"]

    def test_aller_retour_complet(self):
        avant = self.photo()
        r = archive.faire()
        self.assertEqual((r["abimes"], r["laisses"]), ([], ["Campus : « sso.json » peut contenir un secret"]))
        a = self.archive(r)
        self.assertEqual(archive.verifier(a)["nom"], r["nom"])
        for x in DONNEES:                                       # PC neuf : plus rien
            shutil.rmtree(self.home / x)
        res = restauration.restaurer(a)
        self.assertEqual([x["appli"] for x in res["applis"]], ["notes", "budget", "planner", "campus", "reglages"])
        self.assertEqual(res["sans_adresse"], ["Fac"])           # la clé n'était pas dans l'archive : à redonner
        apres = self.photo()
        # à l'octet près, sauf les fichiers dont un secret a été retiré et ceux qu'on ne prend pas
        changes = {k for k in avant if apres.get(k) != avant[k]}
        self.assertEqual(changes, {
            ".local/share/smoky-planner/planner.json", ".local/share/smoky-planner/planner.json.bak",
            ".local/share/smoky-campus/cache.json", ".local/share/smoky-campus/sso.json", ".config/smoky/nas.json",
            ".config/smoky/police"})
        self.assertEqual(set(apres) - set(avant), set())
        # relu par les vraies applis
        from smoky_budget.model import Budget
        from smoky_campus import store
        from smoky_notes.model import Folders, Notebook, list_notebooks
        from smoky_planner.model import Planner
        nb = Notebook.open(self.cahier)
        self.assertEqual((len(nb.pages), len(nb.pages[0].strokes), nb.pages[0].formulas[0].source, nb.pages[1].infinite),
                         (4, 1, r"\int_0^1 x^2", True))
        self.assertEqual((self.cahier / "source-1.pdf").read_bytes(), PDF)
        self.assertEqual(len(list_notebooks()), 2)
        self.assertEqual(Folders.load().get(Folders.load().folder_of(self.cahier))["nom"], "Semestre 1")
        b = Budget.load()
        self.assertEqual((len(b.operations), [x.name for x in b.accounts][1], len(b.transfers), b.goals[0].name),
                         (2, "Livret A", 1, "Vélo"))
        p = Planner()
        self.assertEqual((p.sessions[0].notes, p.homework[0].title), ("https://zoom.us/j/123?pwd=lienducours", "DM 3"))
        self.assertEqual({s.name: s.url.split("?")[-1] for s in p.sources}, {"Fac": "", "ADE": "resources=12,45&projectId=3"})
        self.assertEqual(store.Cache().data["courses"][0]["files"][0]["url"],
                         "https://moodle.fac.fr/pluginfile.php/9/TD1.pdf?forcedownload=1")
        self.assertEqual(json.loads((self.home / ".config/smoky/nas.json").read_text())["adresse"], "192.168.1.20")

    def test_aucun_secret_dans_l_archive(self):
        (self.cahier / "mots de passe.json").write_text('{"x": "JETONMOODLE"}')
        a = self.archive(archive.faire())
        with zipfile.ZipFile(a) as z:
            noms = z.namelist()
            tout = a.read_bytes() + b"".join(z.read(n) for n in noms)
        for s in SECRETS:
            self.assertNotIn(s.encode(), tout, s)
        self.assertFalse((self.d / "secret-tool.log").exists())  # le trousseau n'est jamais interrogé
        self.assertEqual([n for n in noms if re.search(r"sso|passe|police|\.tmp|\.lock|Campus/", n)], [])
        self.assertIn(b"N'EST PAS CHIFFR", zipfile.ZipFile(a).read("LISEZ-MOI.txt"))

    def test_positions_de_lecture_jamais_prises(self):
        """« Où on en était » (Notes, Visionneuse) nomme des cahiers et des PDF : ça reste sur la tablette."""
        sys.path.insert(0, str(LIBS / "smoky-ui"))
        self.addCleanup(sys.path.remove, str(LIBS / "smoky-ui"))
        from smoky_ui import positions
        self.assertEqual(positions.dossier_etat(), self.home / ".local/state/smoky")
        for appli in ("notes", "visionneuse"):
            p = positions.Positions(positions.dossier_etat() / f"{appli}-positions.json")
            p.noter(str(self.home / "Documents/ORDONNANCE.pdf"), {"page": 3, "y": 0.1})
            self.assertTrue(p.enregistrer())
        r = archive.faire()
        with zipfile.ZipFile(self.archive(r)) as z:
            self.assertEqual([n for n in z.namelist() if "position" in n], [])
            self.assertNotIn(b"ORDONNANCE", b"".join(z.read(n) for n in z.namelist()))
        self.assertFalse(any("position" in x for x in r["laisses"]))

    def test_adresses_a_cle(self):
        for u in ("https://calendar.google.com/calendar/ical/moi%40gmail.com/private-0123456789abcdef/basic.ics",
                  "https://outlook.office365.com/owa/calendar/6f1b2c3d-1111-2222-3333-444455556666@fac.fr/x/calendar.ics",
                  "https://edt.fac.fr/hp/Telechargements/ical/Edt_MOI.ics?version=2025.0.2&idICal=4F3A2B1C0D9E8F7A&param=643d5b31",
                  "https://0750001a.index-education.net/pronote/ical/Edt.ics?icalsecurise=8A7B6C5D4E3F&version=2025.0.2",
                  "https://nuage.fac.fr/remote.php/dav/public-calendars/AbCdEfGhIjKlMnOp?export",
                  "https://moi:secret@fac.fr/edt.ics", "https://fac.fr/edt.ics?token=x", "https://fac.fr/cal/a8f5f167f44f4964e6c998dee827110c.ics"):
            self.assertTrue(sources.adresse_secrete(u), u)
        for u in ("https://ade.fac.fr/jsp/custom/modules/plannings/anonymous_cal.jsp?data=8241fc3873200214&nbWeeks=4",
                  "https://www.fac.fr/emploi-du-temps-licence-informatique-2026/groupe-3.ics", "webcal://fac.fr/l1.ics?groupe=2"):
            self.assertFalse(sources.adresse_secrete(u), u)

    def test_droits_et_nom(self):
        r = archive.faire()
        a = self.archive(r)
        self.assertEqual((a.stat().st_mode & 0o777, a.parent.stat().st_mode & 0o777), (0o600, 0o700))
        self.assertEqual(a.parent, self.home / "Documents/SMOKY Sauvegardes")
        self.assertRegex(a.name, r"^SMOKY-\d{4}-\d\d-\d\d-\d{6}\.zip$")
        self.assertEqual([f.name for f in a.parent.iterdir()], [a.name])

    def test_disque_plein(self):
        bonne = self.archive(archive.faire())
        sommes = hashlib.sha256(bonne.read_bytes()).digest()
        ecrits = 0
        vrai = zipfile.ZipFile.writestr

        def plein(z, *a, **k):                                   # plein en pleine écriture
            nonlocal ecrits
            ecrits += 1
            if ecrits > 4:
                raise OSError(errno.ENOSPC, "No space left on device")
            return vrai(z, *a, **k)
        with mock.patch.object(zipfile.ZipFile, "writestr", plein), self.assertRaisesRegex(Erreur, "plus assez de place"):
            archive.faire()
        with mock.patch.object(archive.os, "fsync", side_effect=OSError(errno.ENOSPC, "x")), \
                self.assertRaisesRegex(Erreur, "plus assez de place"):
            archive.faire()                                      # … ou seulement au moment de vider le cache
        self.assertEqual([f.name for f in bonne.parent.iterdir()], [bonne.name])      # pas de reste, l'ancienne intacte
        self.assertEqual(hashlib.sha256(bonne.read_bytes()).digest(), sommes)

    def test_disque_vraiment_plein(self):
        """Un vrai petit disque (tmpfs de 100 ko) : l'erreur vient du noyau."""
        cle = self.cle()
        script = (f'mount -t tmpfs -o size=100k petit "{cle}" && "{sys.executable}" -m smoky_sauvegarde.app dossier "{cle}" && '
                  f'"{sys.executable}" -m smoky_sauvegarde.app faire; code=$?; ls -A "{cle}/SMOKY Sauvegardes"; exit $code')
        essai = subprocess.run(["unshare", "-rm", "sh", "-c", f'mount -t tmpfs petit "{cle}"'], capture_output=True)
        if essai.returncode:
            self.skipTest("montage isolé interdit ici")
        r = subprocess.run(["unshare", "-rm", "sh", "-c", script], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "PYTHONPATH": str(LIBS / "smoky-sauvegarde")})
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("plus assez de place", r.stderr)
        self.assertEqual(len(r.stdout.splitlines()), 1, r.stdout)        # seulement « Dossier de… » : aucun reste sur la clé

    def test_cle_retiree_pendant_la_copie(self):
        cle = self.cle()
        archive.choisir(str(cle))
        vrai = archive._remplir

        def retirer(*a):
            r = vrai(*a)
            shutil.rmtree(cle)
            self.montages()
            return r
        with mock.patch.object(archive, "_remplir", retirer), self.assertRaisesRegex(Erreur, "clé ou le disque a été retiré"):
            archive.faire()
        with self.assertRaisesRegex(Erreur, "« MA CLÉ » n'est pas branché"):
            archive.faire()
        cle.mkdir()                                              # dossier resté après un arrachage : toujours pas la clé
        with self.assertRaisesRegex(Erreur, "n'est pas branché"):
            archive.faire()
        self.assertEqual(list(cle.iterdir()), [])                # jamais écrit sur le disque interne à la place
        for n, texte in ((errno.EIO, "retiré"), (errno.EROFS, "lecture seule"), (errno.EFBIG, "FAT32"), (errno.EACCES, "droit")):
            self.assertIn(texte, archive.en_clair(OSError(n, "x")))

    def test_coupure_au_milieu(self):
        """Courant coupé (SIGKILL) pendant l'écriture, puis juste avant le renommage : jamais une sauvegarde de plus."""
        self.archive(archive.faire())
        d = archive.dossier_defaut()
        for ou in ("_entree", "verifier"):
            code = (f"import os, signal\nfrom smoky_sauvegarde import archive\nvrai, n = archive.{ou}, [0]\n"
                    f"def coupe(*a):\n n[0] += 1\n if n[0] == {5 if ou == '_entree' else 1}: os.kill(os.getpid(), signal.SIGKILL)\n"
                    f" return vrai(*a)\narchive.{ou} = coupe\narchive.faire()\n")
            r = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": str(LIBS / "smoky-sauvegarde")})
            self.assertEqual(r.returncode, -signal.SIGKILL)
            self.assertEqual(len(list(d.glob(".SMOKY-*.tmp"))), 1)
            self.assertEqual(len(archive.liste(d)), 1)
        (d / ".SMOKY-autrecompte0-ab.tmp").write_text("pas à nous")
        with decalee(5):
            archive.faire()
        self.assertEqual([f.name for f in d.glob(".*")], [".SMOKY-autrecompte0-ab.tmp"])    # nos restes balayés, pas ceux d'un autre
        self.assertEqual(len(archive.liste(d)), 2)

    def test_copie_relue_mauvaise_jetee(self):
        """La clé rend autre chose que ce qu'on lui a donné : vu à la relecture, rien n'est gardé."""
        vrai = archive.verifier

        def abime(p):
            b = bytearray(p.read_bytes())
            b[len(b) // 3] ^= 0xFF
            p.write_bytes(b)
            return vrai(p)
        with mock.patch.object(archive, "verifier", abime), self.assertRaisesRegex(Erreur, "elle a été jetée"):
            archive.faire()
        self.assertEqual(list(archive.dossier_defaut().iterdir()), [])

    def test_appli_qui_enregistre_pendant_la_copie(self):
        """Notes enregistre sans arrêt (renommages successifs) : l'archive contient toujours un cahier entier."""
        from smoky_notes.model import Notebook
        nb, fin = Notebook.open(self.cahier), threading.Event()

        def ecrire():
            while not fin.wait(0.15):
                nb.add_page()
                nb.save(only_dirty=False)
        t = threading.Thread(target=ecrire)
        t.start()
        try:
            a = self.archive(archive.faire())
        finally:
            fin.set()
            t.join()
        with zipfile.ZipFile(a) as z:
            base = f"notes/{self.cahier.name}/"
            pages = json.loads(z.read(base + "notebook.json"))["pages"]
            self.assertEqual([p["id"] for p in pages if base + f"page-{p['id']}.json" not in z.namelist()], [])

    def test_garde_les_dernieres_et_rien_d_autre(self):
        archive.reglages()
        c = {**archive.lire_json(archive.chemin_reglages()), "garder": 3}
        archive.ecrire_json(archive.chemin_reglages(), c)
        premiere = self.archive(archive.faire())
        d = premiere.parent
        # dans le même dossier : l'archive d'un autre PC, une copie abîmée, un fichier au nom ressemblant
        autre = d / "SMOKY-2020-01-01-000000.zip"
        with mock.patch.object(archive, "reglages", lambda: {**c, "identifiant": "0" * 12, "dossier": "", "montage": "", "auto": False}):
            self.archive(archive.faire()).rename(autre)
        (d / "SMOKY-2020-01-02-000000.zip").write_bytes(b"PK abime")
        (d / "SMOKY-notes.zip").write_text("à moi")
        etrangers = {autre.name, "SMOKY-2020-01-02-000000.zip", "SMOKY-notes.zip"}
        noms = [premiere.name]
        for i in range(1, 6):
            with decalee(10 * i):
                noms.append(archive.faire()["nom"])
        self.assertEqual({f.name for f in d.iterdir()} - etrangers, set(noms[-3:]))
        # horloge revenue en arrière : la nouvelle, seule vérifiée à l'instant, n'est pas celle qu'on efface
        with decalee(-86400 * 40):
            vieille = archive.faire()["nom"]
        self.assertTrue((d / vieille).exists())
        self.assertTrue(etrangers <= {f.name for f in d.iterdir()})
        # un fichier déjà abîmé avant la copie : aucune ancienne n'est poussée dehors
        (self.home / ".local/share/smoky-budget/budget.json").write_text('{"operations": [')
        n = len(list(d.iterdir()))
        with decalee(100):
            r = archive.faire()
        self.assertEqual((r["abimes"], r["effacees"], len(list(d.iterdir()))), (["Budget : budget.json"], [], n + 1))

    def test_dossier_choisi(self):
        cle = self.cle()
        c = archive.choisir(str(cle))
        self.assertEqual((c["dossier"], c["montage"]), (str(cle / "SMOKY Sauvegardes"), str(cle)))
        self.assertEqual(archive.cles(), [{"nom": "MA CLÉ", "chemin": str(cle)}])
        self.assertEqual(os.readlink(archive.lien_dossier()), c["dossier"])
        self.assertEqual(Path(archive.faire()["dossier"]), cle / "SMOKY Sauvegardes")
        self.assertEqual(archive.choisir(c["dossier"])["dossier"], c["dossier"])          # pas de dossier dans le dossier
        for mauvais in ("relatif", str(self.d / "absent"), str(self.home / "Documents/SMOKY Notes"), str(self.cahier)):
            with self.assertRaises(Erreur):
                archive.choisir(mauvais)
        self.assertEqual(archive.reglages()["dossier"], c["dossier"])
        self.assertEqual(archive.choisir("")["dossier"], "")

    def test_lien_dans_un_cahier_jamais_suivi(self):
        (self.d / "ailleurs.json").write_text('{"prive": 1}')
        (self.cahier / "page-lien.json").symlink_to(self.d / "ailleurs.json")
        r = archive.faire()
        self.assertIn(f"Notes : « {self.cahier.name}/page-lien.json » est un lien", r["laisses"])
        self.assertNotIn(b"prive", b"".join(zipfile.ZipFile(self.archive(r)).read(n) for n in zipfile.ZipFile(self.archive(r)).namelist()))


class Restaurer(Bac):
    def setUp(self):
        super().setUp()
        self.remplir()
        r = archive.faire()
        self.a = Path(r["dossier"]) / r["nom"]

    def modifier(self):
        from smoky_budget.model import Budget
        from smoky_notes.model import Notebook
        nb = Notebook.open(self.cahier)
        nb.pages[0].strokes.clear()
        nb.pages[0].dirty = True
        self.nouvelle = nb.add_page().id
        nb.save()
        Notebook.create("Chimie")
        b = Budget.load()
        b.add("depense", 999, "Courses", "Après", "2026-12-14")
        b.save()

    def test_montrer_remplacer_annuler(self):
        self.modifier()
        avant = self.photo()
        p = restauration.apercu(self.a)
        self.assertEqual(self.photo(), avant)                    # montrer n'écrit rien
        r = {x["appli"]: x for x in p["applis"]}
        self.assertEqual((r["notes"]["cahiers"], r["notes"]["retires"] > 0, r["budget"]["remplaces"] > 0),
                         (["Maths L1 : é & œ"], True, True))
        self.assertEqual([r[k]["remplaces"] + r[k]["ajoutes"] + r[k]["retires"] for k in ("planner", "campus", "reglages")],
                         [0, 0, 0])                              # secrets absents de l'archive : pas une différence
        restauration.restaurer(self.a)
        self.assertFalse((self.cahier / f"page-{self.nouvelle}.json").exists())
        self.assertTrue((self.home / "Documents/SMOKY Notes/Chimie/notebook.json").exists())     # créé depuis : gardé
        from smoky_planner.model import Planner
        self.assertIn("CLEPERSO", Planner().sources[0].url)      # l'adresse à clé du PC est gardée
        self.assertEqual(restauration.annulable()["archive"], self.a.name)
        restauration.annuler()
        self.assertEqual(self.photo(), avant)
        self.assertIsNone(restauration.annulable())
        self.assertEqual(restauration.restaurer(self.a, ["budget"])["applis"][0]["appli"], "budget")
        self.assertEqual({k for k, v in self.photo().items() if avant.get(k) != v} - {
            f".local/share/smoky-budget/{n}.json" for n in ("budget", "comptes", "epargne")} - {
            f".local/share/smoky-budget/{n}.json.bak" for n in ("budget", "comptes", "epargne")}, set())
        self.assertIn(b"MOTDEPASSENAS", self.photo()[".config/smoky/nas.json"])        # et le fichier du PC n'est pas appauvri

    def test_annuler_ne_perd_pas_ce_qui_a_ete_ecrit_depuis(self):
        self.modifier()
        restauration.restaurer(self.a)
        f = self.home / ".local/share/smoky-budget/budget.json"
        f.write_text('{"ecrit": "depuis"}')
        restauration.annuler()
        self.assertNotIn("depuis", f.read_text())
        restauration.annuler()                                   # annuler l'annulation : tout revient
        self.assertEqual(f.read_text(), '{"ecrit": "depuis"}')

    def test_refuse_si_l_appli_est_ouverte(self):
        self.modifier()
        avant = self.photo()
        self.appli_ouverte("/usr/bin/smoky-planner", "--actualiser", pid=1)       # relit le fichier : ne gêne pas
        self.appli_ouverte("/usr/bin/python3", "-m", "smoky_campus.app", "smokycampus://token=x", pid=2)
        self.appli_ouverte("/usr/bin/python3", "-m", "smoky_nas.app", "sync", pid=3)
        self.appli_ouverte("/usr/bin/python3", "-m", "smoky_notes.main", pid=4)
        self.assertEqual(restauration.apercu(self.a)["ouvertes"], ["Notes", "la synchro du NAS"])
        with self.assertRaisesRegex(Erreur, "ferme d'abord Notes et la synchro du NAS"):
            restauration.restaurer(self.a)
        with self.assertRaisesRegex(Erreur, "ferme d'abord la synchro du NAS"):
            restauration.restaurer(self.a, ["budget"])
        self.assertEqual(self.photo(), avant)
        self.assertEqual(list(restauration.dossier_avant().iterdir()), [])
        self.assertEqual(sources.applis_ouvertes([("campus", "cache.json"), ("reglages", "smoky/nas.json")]), ["Campus", "NAS"])

    def test_applis_en_rust_ouvertes(self):
        """Budget, Planner et NAS ne s'appellent plus « python3 -m … » : la fenêtre ouverte doit rester reconnue."""
        voulus = [("budget", "budget.json"), ("planner", "planner.json"), ("reglages", "smoky/nas.json")]
        self.appli_ouverte("smoky-planner", "devoir", "Lire", pid=1)
        self.appli_ouverte("smoky-planner", "--actualiser", pid=2)
        self.appli_ouverte("smoky-nas", "--version", pid=5)
        self.assertEqual(sources.applis_ouvertes(voulus), [])
        self.appli_ouverte("/usr/bin/smoky-planner", pid=3)
        self.appli_ouverte("smoky-budget", "--ouvrir", "x", pid=4)
        self.appli_ouverte("/usr/bin/smoky-nas", pid=6)
        self.assertEqual(sources.applis_ouvertes(voulus), ["Budget", "NAS", "Planner"])
        self.assertEqual(sources.applis_ouvertes(voulus[:1]), ["Budget"])
        self.appli_ouverte("/usr/bin/smoky-nas", "sync", pid=7)                    # synchro de fond : quoi qu'on remette
        self.assertEqual(sources.applis_ouvertes(voulus[:1]), ["Budget", "la synchro du NAS"])

    def test_fichiers_en_rust_ouvert(self):
        """SMOKY Fichiers garde ses favoris en mémoire ; il s'ouvre aussi sur un dossier."""
        voulus = [("reglages", "smoky-fichiers.json")]
        self.appli_ouverte("smoky-fichiers", "--capture", "/tmp/x.png", pid=1)
        self.assertEqual(sources.applis_ouvertes(voulus), [])
        for pid, args in enumerate(([], ["/home/x/Images"], ["file:///home/x"]), 2):
            self.appli_ouverte("/usr/bin/smoky-fichiers", *args, pid=pid)
            self.assertEqual(sources.applis_ouvertes(voulus), ["Fichiers"])
            self.assertEqual(sources.applis_ouvertes([("budget", "budget.json")]), [])
            (self.d / f"proc/{pid}/cmdline").write_bytes(b"autre\0")

    def test_appli_ouverte_pendant_le_remplacement(self):
        """Notes ouvert juste après le contrôle : il réécrirait ses anciennes pages. Tout est remis, et c'est dit."""
        self.modifier()
        avant, vrai = self.photo(), restauration._poser

        def poser(source, dest, mtime):
            if "smoky-sauvegarde" not in str(dest) and not (self.d / "proc/4242").exists():
                self.appli_ouverte("/usr/bin/python3", "-m", "smoky_notes.main")
            return vrai(source, dest, mtime)
        with mock.patch.object(restauration, "_poser", poser), \
                self.assertRaisesRegex(Erreur, "Notes.*tout a été remis comme avant"):
            restauration.restaurer(self.a)
        self.assertEqual(self.photo(), avant)
        self.assertIsNone(restauration.interrompue())

    def test_vrai_processus_vu(self):
        """Reconnu dans le vrai /proc, tel que le lance /usr/bin/smoky-notes."""
        (self.d / "smoky_notes").mkdir()
        (self.d / "smoky_notes/main.py").write_text("print('pret', flush=True)\nimport time; time.sleep(60)\n")
        p = subprocess.Popen([sys.executable, "-m", "smoky_notes.main"], cwd=self.d, stdout=subprocess.PIPE)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        p.stdout.readline()
        with mock.patch.dict(os.environ, SMOKY_PROC="/proc"):
            self.assertIn("Notes", sources.applis_ouvertes([("notes", "a/notebook.json")]))

    def test_erreur_en_plein_remplacement(self):
        """Le disque se remplit au 3e fichier remplacé : tout est remis, à l'octet près."""
        self.modifier()
        avant = self.photo()
        vrai, n = restauration._poser, [0]

        def plein(source, dest, mtime):
            if "smoky-sauvegarde" not in str(dest):              # pas les copies mises de côté : les vrais fichiers
                n[0] += 1
                if n[0] == 3:
                    raise OSError(errno.ENOSPC, "x")
            return vrai(source, dest, mtime)
        with mock.patch.object(restauration, "_poser", plein), self.assertRaisesRegex(Erreur, "tout a été remis comme avant"):
            restauration.restaurer(self.a)
        self.assertEqual(self.photo(), avant)
        self.assertIsNone(restauration.interrompue())

    def test_coupure_en_pleine_restauration(self):
        """Courant coupé au 3e remplacement : la sauvegarde s'arrête (elle copierait un mélange), « annuler » remet tout."""
        self.modifier()
        avant = self.photo()
        code = ("import os, signal\nfrom pathlib import Path\nfrom smoky_sauvegarde import restauration as r\nvrai, n = r._poser, [0]\n"
                "def coupe(s, d, m):\n if 'smoky-sauvegarde' not in str(d):\n  n[0] += 1\n"
                "  if n[0] == 3: os.kill(os.getpid(), signal.SIGKILL)\n return vrai(s, d, m)\nr._poser = coupe\n"
                f"r.restaurer(Path({str(self.a)!r}))\n")
        r = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": str(LIBS / "smoky-sauvegarde")})
        self.assertEqual(r.returncode, -signal.SIGKILL)
        self.assertNotEqual(self.photo(), avant)
        self.assertTrue(restauration.annulable()["interrompue"])
        for f in (archive.faire, lambda: restauration.restaurer(self.a)):
            with self.assertRaisesRegex(Erreur, "restauration a été interrompue"):
                f()
        restauration.annuler()
        self.assertEqual(self.photo(), avant)
        self.assertIsNone(restauration.interrompue())

    def test_coupure_pendant_l_annulation(self):
        """Courant coupé pendant « annuler » : on peut encore revenir aux fichiers d'avant la restauration."""
        self.modifier()
        avant = self.photo()
        restauration.restaurer(self.a)
        code = ("import os, signal\nfrom smoky_sauvegarde import restauration as r\nvrai, n = r._poser, [0]\n"
                "def coupe(s, d, m):\n if 'smoky-sauvegarde' not in str(d):\n  n[0] += 1\n"
                "  if n[0] == 3: os.kill(os.getpid(), signal.SIGKILL)\n return vrai(s, d, m)\nr._poser = coupe\nr.annuler()\n")
        r = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": str(LIBS / "smoky-sauvegarde")})
        self.assertEqual(r.returncode, -signal.SIGKILL)
        self.assertTrue(restauration.annulable()["interrompue"])
        restauration.annuler()                                   # l'annulation coupée est défaite…
        self.assertIsNone(restauration.interrompue())
        self.assertIsNotNone(restauration.annulable())           # … et la restauration s'annule toujours
        restauration.annuler()
        self.assertEqual(self.photo(), avant)

    def test_coupure_ou_erreur_a_chaque_ecriture(self):
        """Coupure, puis erreur du disque, à CHAQUE appel qui le modifie, pendant restaurer et pendant annuler : jamais de
        mélange sans moyen de revenir, aucune copie provisoire oubliée, et « rien n'a changé » n'est dit que si c'est vrai."""
        b = self.home / ".local/share/smoky-budget/budget.json"
        b.write_text('{"v": 1}')
        (self.cahier / "page-neuve.json").write_text("{}")
        shutil.rmtree(self.home / "Documents/SMOKY Notes/Physique")
        modele, restaure, avant = self.d / "modele", self.d / "restaure", self.photo()
        shutil.copytree(self.home, modele, symlinks=True)
        restauration.restaurer(self.a)
        shutil.copytree(self.home, restaure, symlinks=True)
        apres = self.photo()
        appels = ("replace", "unlink", "mkdir", "fsync", "utime", "rmdir")

        def essai(k, f, coupure):
            """(code de sortie, message) d'un fils dont le k-ième appel est fatal ou rate. 0 : k dépasse le nombre d'appels."""
            r, w = os.pipe()
            if not (pid := os.fork()):
                n = [0]

                def rate(vrai):
                    def appel(*a, **kw):
                        n[0] += 1
                        if n[0] == k:
                            if coupure:
                                os._exit(77)
                            raise OSError(errno.EIO, "x")
                        return vrai(*a, **kw)
                    return appel
                for nom in appels:
                    setattr(os, nom, rate(getattr(os, nom)))
                try:
                    f()
                except BaseException as e:
                    os.write(w, f"{type(e).__name__} {e}".encode()[:4000])
                os._exit(78 if n[0] >= k else 0)
            os.close(w)
            with os.fdopen(r, "rb") as t:
                message = t.read().decode()
            return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), message

        for nom, depart, f, debut, fin in (("restaurer", modele, lambda: restauration.restaurer(self.a), avant, apres),
                                           ("annuler", restaure, restauration.annuler, apres, avant)):
            for coupure in (True, False):
                for k in range(1, 400):
                    shutil.rmtree(self.home)
                    shutil.copytree(depart, self.home, symlinks=True)
                    code, message = essai(k, f, coupure)
                    if not code:
                        break
                    with self.subTest(nom, coupure=coupure, k=k, message=message):
                        if message:
                            self.assertRegex(message, "^Erreur ")
                        if restauration.interrompue():
                            self.assertTrue(coupure, "interrompue alors qu'une seule écriture a raté")
                            restauration.annuler()
                            self.assertEqual(self.photo(), debut)
                            self.assertIsNone(restauration.interrompue())
                        else:
                            self.assertIn(self.photo(), (debut, fin))
                            if "rien n'a changé" in message or "comme avant" in message:
                                self.assertEqual(self.photo(), debut)
                self.assertGreater(k, 40)
                self.assertEqual(self.photo(), fin)

    def test_tout_perdu(self):
        """PC neuf : plus aucun dossier d'appli. Chaque fichier revient à l'octet près, sauf les secrets retirés."""
        avant = self.photo()
        for d in ("Documents/SMOKY Notes", ".local", ".config"):
            shutil.rmtree(self.home / d)
        r = restauration.restaurer(self.a)
        apres, m = self.photo(), archive.verifier(self.a)
        self.assertEqual(r["change"], len(m["fichiers"]))
        self.assertEqual(r["sans_adresse"], ["Fac"])
        with zipfile.ZipFile(self.a) as z:
            for x in m["fichiers"]:
                f = (sources.racine(x["appli"]) / x["rel"]).relative_to(self.home).as_posix()
                self.assertEqual(apres[f], z.read(f"{x['appli']}/{x['rel']}"), f)
                if x["appli"] in ("notes", "budget"):
                    self.assertEqual(apres[f], avant[f], f)

    def test_mise_de_cote_durable_avant_de_remplacer(self):
        """fsync du fichier ne garde pas son renommage : sans celui des dossiers, une coupure peut perdre « avant/ » alors que
        le remplacement, lui, est sur le disque. Tout « avant/ » est donc sûr avant le journal, puis les vrais dossiers."""
        self.modifier()
        suite, vrai = [], (archive.fsync_dossier, archive.ecrire_json)

        def fsync(d):
            suite.append(Path(d))
            vrai[0](d)

        def ecrire(p, d):
            suite.append(d.get("etat"))
            vrai[1](p, d)
        with mock.patch.object(archive, "fsync_dossier", fsync), mock.patch.object(archive, "ecrire_json", ecrire):
            restauration.restaurer(self.a)
        d = restauration._journaux()[0][0]
        avant_journal = suite[:suite.index("en cours")]
        voulus = {p.parent for p in (d / "avant").rglob("*")} | {d, d.parent, d.parent.parent}
        self.assertEqual(voulus - set(avant_journal), set())
        self.assertIn(self.cahier, suite[suite.index("en cours"):suite.index("fini")])

    def test_horloge_qui_recule(self):
        """Horloge en avance d'un an pendant trois restaurations, puis remise à l'heure : la dernière mise de côté reste la
        dernière (elle était effacée aussitôt, et « annuler » défaisait une restauration plus ancienne)."""
        f = self.home / ".local/share/smoky-budget/budget.json"

        class Avance(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.now(tz) + timedelta(days=365)
        with mock.patch.object(restauration, "datetime", Avance):
            for i in range(3):
                f.write_text(f'{{"v": {i}}}')
                restauration.restaurer(self.a)
        f.write_text('{"v": "précieux"}')
        restauration.restaurer(self.a)
        restauration.annuler()
        self.assertEqual(f.read_text(), '{"v": "précieux"}')

    def test_archive_abimee(self):
        """Tronquée ou modifiée n'importe où : refusée, ou (octet sans effet) contenu exactement identique."""
        self.modifier()
        avant, bon = self.photo(), self.a.read_bytes()
        m = archive.verifier(self.a)
        alea, refus = random.Random(7), 0
        essais = [bon[:n] for n in (0, 10, len(bon) // 2, len(bon) - 1)]
        for _ in range(150):
            b = bytearray(bon)
            b[alea.randrange(len(b))] ^= 1 << alea.randrange(8)
            essais.append(bytes(b))
        for b in essais:
            self.a.write_bytes(b)
            try:
                self.assertEqual(archive.verifier(self.a), m)
            except Erreur:
                refus += 1
        self.assertGreater(refus, 130)
        self.a.write_bytes(bon[:len(bon) // 3] + bytes(400) + bon[len(bon) // 3 + 400:])
        (self.cahier / "source-1.pdf").unlink()                  # le trou est dans le PDF : il faut maintenant le relire
        avant = self.photo()
        with self.assertRaisesRegex(Erreur, "source-1.pdf"):
            restauration.restaurer(self.a)
        self.assertEqual(self.photo(), avant)
        self.assertEqual(list(restauration.dossier_avant().iterdir()), [])
        self.assertIn("INUTILISABLE", (self.a.write_bytes(bon[:-30]), self.cli("liste"))[1])

    def pieger(self, fichiers, comment=None, extra=(), attr=0o100600, taille=None, **autres):
        """Archive bien formée (sommaire juste), au contenu hostile."""
        p = self.d / "piege.zip"
        p.unlink(missing_ok=True)
        m = {"format": 1, "createur": "smoky-sauvegarde", "identifiant": "a" * 12, "nom": p.name, "quand": "2026-12-22T10:00:00+01:00",
             "laisses": [], "abimes": [], "adresses_retirees": [], **autres, "fichiers": [
                 {"appli": a, "rel": r, "taille": len(c) if taille is None else taille, "mtime": 1, "sha256": hashlib.sha256(c).hexdigest()}
                 for a, r, c in fichiers]}
        brut = json.dumps(m).encode()
        with zipfile.ZipFile(p, "w") as z:
            for n, c in [(f"{a}/{r}", c) for a, r, c in fichiers] + list(extra) + [("LISEZ-MOI.txt", b"")]:
                i = zipfile.ZipInfo(n)
                i.external_attr = attr << 16
                z.writestr(i, c)
            z.writestr("manifeste.json", brut)
            z.comment = comment if comment is not None else hashlib.sha256(brut).hexdigest().encode()
        return p

    def test_autre_version(self):
        """Archive d'une version plus récente : refusée avec le bon conseil. D'une plus ancienne (Budget d'avant les comptes) :
        tout Budget revient à cet état, sans mélange, et « annuler » rend les fichiers que l'archive ne connaissait pas."""
        x = b'{"operations": []}'
        with self.assertRaisesRegex(Erreur, "version plus récente"):
            restauration.restaurer(self.pieger([("budget", "budget.json", x)], format=2))
        avant = self.photo()
        r = restauration.restaurer(self.pieger([("budget", "budget.json", x)], cle_inconnue=1))
        self.assertGreater(r["applis"][0]["retires"], 0)
        self.assertEqual([p.name for p in sources.racine("budget").glob("*.json*")], ["budget.json"])
        restauration.annuler()
        self.assertEqual(self.photo(), avant)

    # ------------------------------------------------------------ v1.21 : ce qui reste à faire, et ce qui se perdait
    def echeances(self, *numeros):
        """Campus relit la Moodle et reporte ses échéances dans Planner."""
        from smoky_campus import echeances, versplanner
        t, site = time.time(), "https://moodle.fac.fr"
        with mock.patch.dict(os.environ, SMOKY_PLANNER_LIB=str(LIBS / "smoky-planner")):
            versplanner.reporter(site, echeances.liste([{"id": i, "name": f"DM {i}", "course": "Analyse", "due": int(t + 86400 * i)}
                                                        for i in numeros], {}, site, set(), t), t)

    def devoirs(self):
        from smoky_planner.model import Planner
        return sorted(h.title for h in Planner().homework)

    def test_pc_neuf_dit_quoi_reconnecter(self):
        """Depuis la clé, sur un compte vide : tout revient (fichiers à part compris), et ce qui n'est pas dans l'archive
        est dit en clair, sans jamais montrer un secret ; Helper le redit tant que la restauration est annulable."""
        from smoky_budget.model import Budget
        self.echeances(5, 6)
        planner = self.home / ".local/share/smoky-planner"
        (planner / "semaine.json").write_text('{"fuseaux": {}}')
        (Budget.load().path.with_name("fixes.json")).write_text('{"format": 1, "sautees": []}')
        cle = self.cle()
        self.cli("dossier", str(cle))
        self.cli("faire")
        avant = self.photo()
        for x in ("Documents", ".local", ".config"):
            shutil.rmtree(self.home / x)
        self.cli("dossier", str(cle))
        nom = json.loads(self.cli("liste", "--json"))["sauvegardes"][0]["nom"]
        for args in ((), ("--oui",)):
            t = self.cli("restaurer", nom, *args)
            for attendu in ("À faire ensuite :", "Campus : reconnecte-toi à la Moodle", "NAS : redonne ton mot de passe",
                            "Planner › Importer : redonne l'adresse de Fac", "Sauvegarde automatique : désactivée sur ce PC"):
                self.assertIn(attendu, t)
            self.assertEqual([x for x in SECRETS if x in t], [])
        self.assertEqual({k for k in avant if k not in self.photo()}, {      # exclus exprès, et dits par « Ce qui n'y est pas »
            ".config/smoky/police", ".local/share/smoky-campus/sso.json", "Documents/SMOKY Campus/Analyse/TD1.pdf"})
        self.assertEqual(len(json.loads(self.cli("etat", "--json"))["annulable"]["rappels"]), 4)
        self.assertEqual(self.devoirs(), ["DM 3", "DM 5", "DM 6"])

    def test_places_des_fichiers_de_campus(self):
        """telechargements.json (v1.21) revient entier, même pour un cours ou un fichier dont le nom parle de jetons ou de mots
        de passe. Restauré sans Documents/SMOKY Campus : tout est « à télécharger », rien n'est annoncé hors ligne."""
        from smoky_campus import horsligne, store
        cours = "Sécurité : tokens et mots de passe"
        f = lambda n, rang: {"type": "file", "filename": n, "filesize": len(PDF), "timemodified": 5,
                             "fileurl": f"https://moodle.fac.fr/pluginfile.php/{rang}/mod_resource/content/1/{n}?token=JETONCOPIE77"}
        contenus = [f("sujet.pdf", 1), f("sujet.pdf", 2), f("Token ring.pdf", 3), {**f("x.pdf", 4),
                    "fileurl": "https://drive.fac.fr/x.pdf?id=4&key=CLEPERSO9f8e7d"}]
        c = store.Cache()
        c.data.update(courses=[{"id": 1, "fullname": cours}], contents={"1": [{"name": "S1", "modules": [
            {"id": 9, "name": "TD", "modname": "folder", "contents": contenus}]}]})
        c.save()
        places = horsligne.Emplacements()
        for x in places.fichiers(cours, contenus):
            x["dest"].parent.mkdir(parents=True, exist_ok=True)
            recu = x["dest"].with_name("recu")
            recu.write_bytes(PDF)
            places.ranger(x, recu)
        noms = lambda: {x["id"]: (x["dest"].name, e.etat(x)) for e in [horsligne.Emplacements()] for x in e.fichiers(cours, contenus[::-1])}
        avant = noms()
        self.assertEqual({e for _, e in avant.values()}, {"present"})
        r = archive.faire()
        with zipfile.ZipFile(Path(r["dossier"]) / r["nom"]) as z:
            brut = z.read("campus/telechargements.json").decode()
        self.assertEqual([s for s in SECRETS if s in brut], [])
        shutil.move(self.home / "Documents/SMOKY Sauvegardes", self.d / "medias/copie")
        for x in ("Documents", ".local", ".config"):
            shutil.rmtree(self.home / x)
        restauration.restaurer(self.d / "medias/copie" / r["nom"])
        self.assertEqual({k: n for k, (n, _) in noms().items() if "drive" not in k}, {k: n for k, (n, _) in avant.items() if "drive" not in k})
        self.assertEqual({e for _, e in noms().values()}, {"absent"})
        # la vraie fenêtre de Campus ne prétend pas les avoir
        p = subprocess.run([sys.executable, "-c", (
            "from PySide6.QtGui import QGuiApplication; g = QGuiApplication([])\nfrom smoky_campus.app import Backend\n"
            "b = Backend(); print(b.offlineTotal, b.offlineLocal, dict(b.locaux), dict(b.nouvelles))")], capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": f"{LIBS / 'smoky-campus'}:{LIBS / 'smoky-ui'}", "QT_QPA_PLATFORM": "offscreen",
                 "SMOKY_CAMPUS_NO_SYNC": "1"})
        self.assertEqual(p.stdout.strip(), "4 0 {} {}", p.stderr[-1500:])

    def test_meme_pc_ne_demande_pas_de_se_reconnecter(self):
        """Fausse manœuvre sur le même PC : comptes et adresses sont toujours là, rien n'est à redonner."""
        self.modifier()
        self.assertEqual(restauration.apercu(self.a)["rappels"], [])
        r = restauration.restaurer(self.a)
        self.assertEqual((r["rappels"], restauration.annulable()["rappels"]), ([], []))

    def test_planner_seul_ne_perd_pas_les_echeances_de_campus(self):
        """Planner seul remis à avant : les échéances Moodle arrivées depuis reviennent à la mise à jour suivante. Campus les
        prenait pour des devoirs supprimés par Smoky. Un devoir vraiment supprimé avant ne revient pas."""
        from smoky_planner.model import Planner
        self.echeances(5, 6, 7)
        p = Planner()
        p.homework = [h for h in p.homework if h.title != "DM 7"]            # supprimé par Smoky
        p.save()
        avant = self.photo()
        restauration.restaurer(self.a, ["planner"])
        self.assertEqual(self.devoirs(), ["DM 3"])
        self.echeances(5, 6, 7)
        self.assertEqual(self.devoirs(), ["DM 3", "DM 5", "DM 6"])
        restauration.annuler()
        self.assertEqual({k: v for k, v in self.photo().items() if not k.endswith(".bak")},
                         {k: v for k, v in avant.items() if not k.endswith(".bak")})

    def test_refuse_pendant_la_mise_a_jour_des_echeances(self):
        """Programme sans fenêtre lancé par les rappels : il réécrirait Campus et Planner juste après la restauration."""
        self.modifier()
        for f in (".local/share/smoky-campus/cache.json", ".local/share/smoky-planner/planner.json"):
            (self.home / f).unlink()
        self.appli_ouverte("/usr/bin/python3", "-P", "-m", "smoky_campus.auto")
        avant = self.photo()
        for appli in ("campus", "planner"):
            with self.assertRaisesRegex(Erreur, "mise à jour des échéances"):
                restauration.restaurer(self.a, [appli])
        self.assertEqual(self.photo(), avant)
        restauration.restaurer(self.a, ["budget"])               # sans rapport : pas retenu

    def test_archive_piegee(self):
        x = b'{"name": "x"}'
        self.assertEqual(restauration.apercu(self.pieger([("notes", "Bien/notebook.json", x)]))["change"], 1)     # témoin
        avant = self.photo()
        pieges = {f"{a}/{r}": ([(a, r, x)], {}) for a, r in (
            ("notes", "../../.bashrc.json"), ("notes", "a/../../x.json"), ("notes", "/etc/x.json"), ("notes", "a/b/c.json"),
            ("notes", "..\\x.json"), ("notes", "a/.cache.json"), ("notes", "a/x.desktop"), ("notes", "a//x.json"), ("notes", "a\x07/x.json"),
            ("budget", "../autostart/x.json"), ("campus", "sso.json"), ("reglages", "autostart/x.desktop"), ("reglages", "smoky/police"),
            ("reglages", "smoky/../kdeglobals"), ("systeme", "x.json"), ("../notes", "x.json"))}
        pieges["lien"] = ([("notes", "a/page-1.json", b"/etc/passwd")], {"attr": 0o120777})
        pieges["en trop"] = ([("notes", "a/x.json", x)], {"extra": [("notes/a/cache.json", x)]})
        pieges["en trop, dehors"] = ([("notes", "a/x.json", x)], {"extra": [("../../x", x)]})
        pieges["doublon"] = ([("notes", "a/x.json", x)] * 2, {})
        pieges["sommaire modifié"] = ([("notes", "a/x.json", x)], {"comment": b"0" * 64})
        pieges["taille menteuse"] = ([("notes", "a/x.json", x)], {"taille": 5})
        for nom, (fichiers, k) in pieges.items():
            with self.subTest(nom):
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")              # zipfile signale le doublon
                    p = self.pieger(fichiers, **k)
                for f in (archive.verifier, restauration.apercu, restauration.restaurer):
                    with self.assertRaises(Erreur):
                        f(p)
        lien = self.d / "SMOKY-lien.zip"
        lien.symlink_to(self.a)
        with self.assertRaises(Erreur):
            archive.verifier(lien)
        self.assertEqual(self.photo(), avant)
        self.assertEqual(sorted(p.name for p in self.d.iterdir() if p.name in ("x", "x.json", "autostart")), [])

    def test_archive_bombe_refusee_sans_la_lire(self):
        """300 Mo de zéros tassés en 300 ko : un JSON ou le LISEZ-MOI se lit en mémoire, il est refusé sur sa taille."""
        gros = bytes(300 << 20)
        for x, lisezmoi in (([("notes", "a/x.json", gros)], b""), ([("notes", "a/x.json", b"{}")], gros)):
            bon = self.pieger([(a, r, b"{}") for a, r, _ in x])
            with zipfile.ZipFile(bon) as z:
                m = json.loads(z.read("manifeste.json"))
            for f, (_, _, c) in zip(m["fichiers"], x):
                f.update(taille=len(c), sha256=hashlib.sha256(c).hexdigest())
            brut = json.dumps(m).encode()
            with zipfile.ZipFile(bon, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
                for n, c in (("notes/a/x.json", x[0][2]), ("LISEZ-MOI.txt", lisezmoi), ("manifeste.json", brut)):
                    z.writestr(n, c)
                z.comment = hashlib.sha256(brut).hexdigest().encode()
            with mock.patch.object(archive, "lire", side_effect=AssertionError("lu")), \
                    self.assertRaisesRegex(Erreur, "démesuré"):
                archive.verifier(bon)

    def test_lien_sur_le_chemin_de_la_restauration(self):
        """Le cahier est devenu un lien vers un autre dossier : on n'écrit pas au bout."""
        ailleurs = self.d / "ailleurs"
        ailleurs.mkdir()
        shutil.rmtree(self.cahier)
        self.cahier.symlink_to(ailleurs)
        with self.assertRaisesRegex(Erreur, "est un lien"):
            restauration.restaurer(self.a)
        self.assertEqual(list(ailleurs.iterdir()), [])

    def test_planner_verrouille(self):
        """Les rappels importent l'emploi du temps : on attend leur verrou, puis on renonce sans rien changer."""
        import fcntl
        f = self.home / ".local/share/smoky-planner/planner.json"
        f.write_text('{"sessions": []}')
        with open(f.with_suffix(".lock"), "w") as v:
            fcntl.flock(v, fcntl.LOCK_EX)
            vrai = archive.verrou_planner
            with mock.patch.object(archive, "verrou_planner", lambda: vrai(0.3)), \
                    self.assertRaisesRegex(Erreur, "réessaie dans une minute"):
                restauration.restaurer(self.a, ["planner"])
        self.assertEqual(f.read_text(), '{"sessions": []}')

    def test_commande(self):
        self.modifier()
        self.assertIn(self.a.name, self.cli("liste"))
        self.assertIn("toutes les sommes sont justes", self.cli("verifier", self.a.name))
        avant = self.photo()
        t = self.cli("restaurer", self.a.name)
        self.assertIn("Budget : ", t)
        self.assertIn("Pour restaurer : ajoute --oui", t)
        self.assertEqual(self.photo(), avant)
        self.assertIn("Restauré", self.cli("restaurer", str(self.a), "--oui", "--appli", "budget"))
        self.assertIn("remis comme avant", self.cli("annuler"))
        self.assertEqual(self.photo(), avant)
        self.assertIn("n'existe pas", self.cli("verifier", "SMOKY-2000-01-01-000000.zip", code=1))
        self.assertIn("appli inconnue", self.cli("restaurer", self.a.name, "--appli", "jeux", code=1))
        self.assertIn("n'est PAS chiffrée", self.cli("--aide"))
        r = json.loads(self.cli("etat", "--json"))
        self.assertEqual((r["derniere"]["nom"], r["auto"], r["annulable"]), (self.a.name, False, None))


class Automatique(Bac):
    def setUp(self):
        super().setUp()
        self.remplir()
        self.unites = SYSTEME / "usr/lib/systemd/user"

    def test_desactive_par_defaut(self):
        self.assertIn("désactivée", archive.faire(auto=True)["saute"])
        self.assertFalse(archive.dossier_defaut().exists())
        if (ROOT / "build/build.sh").is_file():
            for l in (ROOT / "build/build.sh").read_text().splitlines():
                self.assertFalse("enable" in l and "smoky-sauvegarde" in l, l)

    def test_ne_fait_rien_pour_rien(self):
        archive.regler_auto(True)
        self.assertEqual(self.journal.read_text(), "--user enable --now smoky-sauvegarde.timer\n")
        self.batterie(39, False)
        self.assertIn("batterie sous 40 %", archive.faire(auto=True)["saute"])
        self.batterie(39, True)                                  # branché : oui, et la batterie du stylet (3 %) ne compte pas
        self.assertIn("nom", archive.faire(auto=True))
        self.batterie(80, False)
        self.assertIn("rien n'a changé", archive.faire(auto=True)["saute"])
        self.assertEqual(len(archive.liste(archive.dossier_defaut())), 1)
        (self.home / ".config/smoky/hz-auto").write_text("oui\n")
        self.assertIn("nom", archive.faire(auto=True))
        for f in archive.dossier_defaut().iterdir():
            f.unlink()                                           # sauvegardes effacées : on en refait une même sans changement
        self.assertIn("nom", archive.faire(auto=True))
        archive.choisir(str(self.cle()))
        self.montages()
        self.assertIn("n'est pas branché", archive.faire(auto=True)["saute"])
        archive.regler_auto(False)
        self.assertIn("désactivée", archive.faire(auto=True)["saute"])
        self.assertIn("disable --now", self.journal.read_text())

    def test_echec_note_et_dit(self):
        archive.regler_auto(True)
        d = archive.dossier_defaut()
        d.rmdir()
        d.write_text("un fichier à la place du dossier")
        self.cli("faire", "--auto", code=1)
        e = json.loads(self.cli("etat", "--json"))
        self.assertTrue(e["echec"]["message"])
        self.assertIn("Sauvegarde automatique échouée", (self.d / "notify-send.log").read_text())
        d.unlink()
        self.cli("faire")
        self.assertIsNone(json.loads(self.cli("etat", "--json"))["echec"])

    def test_disque_du_pc_plein(self):
        """Le disque du PC est plein. Copie dans Documents : l'échec est dit même si la note ne s'écrit pas (il était muet).
        Copie sur une clé : elle est bonne et relue, donc pas annoncée comme ratée."""
        from smoky_sauvegarde import app
        archive.regler_auto(True)
        vrai = archive.ecrire_json

        def plein(p, d):
            if p == archive.chemin_etat():
                raise OSError(errno.ENOSPC, "x")
            vrai(p, d)
        with mock.patch.object(archive, "ecrire_json", plein):
            with mock.patch.object(archive, "faire", side_effect=Erreur("plus assez de place")), self.assertRaises(Erreur):
                app._faire(["--auto"])
            self.assertIn("plus assez de place", (self.d / "notify-send.log").read_text())
            archive.choisir(str(self.cle()))
            r = archive.faire(auto=True)
        archive.verifier(Path(r["dossier"]) / r["nom"])

    def test_minuteur_pendant_une_sauvegarde_demandee(self):
        """Bouton touché à l'heure du minuteur : la copie se fait déjà, ce n'est pas une panne à annoncer."""
        archive.regler_auto(True)
        with archive.verrou():
            self.assertIn("déjà en cours", self.cli("faire", "--auto"))
            self.cli("faire", code=1)                            # demandée à la main : dit clairement
        self.assertFalse((self.d / "notify-send.log").exists())
        self.assertIsNone(json.loads(self.cli("etat", "--json"))["echec"])

    # ------------------------------------------------------------ v1.21 : relecture hebdomadaire, au passage du minuteur
    def abimer(self, p):
        """Un octet change au milieu d'un PDF, comme sur une clé usée : même taille, même date."""
        with zipfile.ZipFile(p) as z:
            i = next(i for i in z.infolist() if i.filename.endswith("source-1.pdf"))
        s, b = p.stat(), bytearray(p.read_bytes())
        b[i.header_offset + 30 + len(i.filename.encode()) + i.compress_size // 2] ^= 0xff
        p.write_bytes(b)
        os.utime(p, ns=(s.st_atime_ns, s.st_mtime_ns))

    def avis(self):
        f = self.d / "notify-send.log"
        return f.read_text() if f.exists() else ""

    def passage(self, jours):
        """Le minuteur passe dans `jours` jours."""
        with decalee(86400 * jours):
            return archive.faire(auto=True)

    def test_relecture_trouve_une_sauvegarde_abimee(self):
        """Rien n'a changé et la dernière sauvegarde est morte : c'était « rien à faire » pour toujours."""
        archive.regler_auto(True)
        self.batterie(80, True)
        nom = self.passage(0)["nom"]
        d = archive.dossier_defaut()
        self.abimer(d / nom)
        self.assertIn("rien n'a changé", self.passage(1)["saute"])           # une relecture par semaine, pas par jour
        with decalee(86400 * 8):
            from smoky_sauvegarde import app
            r = app._faire(["--auto"])[0]
        self.assertEqual(r["mauvaise"]["nom"], nom)
        self.assertNotEqual(r["nom"], nom)                       # une bonne est refaite aussitôt
        archive.verifier(d / r["nom"])
        self.assertTrue((d / nom).exists())                      # jamais effacée d'office
        self.assertEqual({a["nom"]: a["bonne"] for a in archive.liste(d)}, {nom: False, r["nom"]: True})
        self.assertIn("ne se relit plus", self.avis())
        self.assertIn("vient d'être faite", self.avis())
        self.assertNotIn("mauvaise", self.passage(9))            # dit une fois

    def test_relecture_sobre(self):
        """Jamais sur batterie, au plus une archive par semaine, chacune son tour ; une bonne archive ne dit rien."""
        archive.regler_auto(True)
        self.batterie(80, True)
        noms = []
        for j in (0, 1):
            (self.home / ".config/smoky/hz-auto").write_text(f"{j}\n")
            noms.append(self.passage(j)["nom"])
        lues, vrai = [], archive._relire
        with mock.patch.object(archive, "_relire", lambda p: lues.append(p.name) or vrai(p)):
            self.batterie(80, False)
            self.passage(9)
            self.assertEqual(lues, [])
            self.batterie(80, True)
            for j, attendu in ((9, noms[:1]), (10, noms[:1]), (15, noms[:1]), (16, noms), (23, noms + noms[:1])):
                self.assertIn("saute", self.passage(j))
                self.assertEqual(lues, attendu, j)
            archive.faire()                                      # demandée à la main : pas plus lente
        self.assertEqual((len(lues), self.avis()), (3, ""))

    def test_relecture_faux_contact_et_cle_retiree(self):
        """Une erreur de lecture passagère ou une clé retirée n'accuse pas l'archive ; « verifier » lève une accusation."""
        archive.regler_auto(True)
        archive.choisir(str(self.cle()))
        self.batterie(80, True)
        r = self.passage(0)
        vrai, essais = archive.verifier, []

        def faux_contact(p):
            essais.append(p)
            if len(essais) == 1:
                raise Erreur("lecture impossible")
            return vrai(p)
        with mock.patch.object(archive, "verifier", faux_contact):
            self.assertNotIn("mauvaise", self.passage(8))
        self.assertEqual(len(essais), 2)

        def retiree(p):
            self.montages()
            raise Erreur("clé retirée")
        with mock.patch.object(archive, "verifier", retiree):
            self.assertNotIn("mauvaise", self.passage(16))
        self.assertNotIn("mauvaises", archive.lire_json(archive.chemin_etat()))
        self.montages(Path(archive.reglages()["montage"]))
        with mock.patch.object(archive, "_relire", return_value="illisible"), mock.patch.object(archive, "_faire", return_value={}):
            self.assertEqual(self.passage(24)["mauvaise"]["raison"], "illisible")
        self.assertFalse(archive.liste(Path(r["dossier"]))[0]["bonne"])
        self.cli("verifier", r["nom"])
        self.assertTrue(archive.liste(Path(r["dossier"]))[0]["bonne"])

    def test_minuteur_refuse(self):
        with mock.patch.dict(os.environ, FAUX_CODE="1"), self.assertRaisesRegex(Erreur, "n'a pas pu être activé"):
            archive.regler_auto(True)
        self.assertFalse(archive.reglages()["auto"])

    def test_unites_systemd(self):
        s, t = ((self.unites / f"smoky-sauvegarde.{x}").read_text() for x in ("service", "timer"))
        self.assertIn("\nConditionPathIsDirectory=%E/smoky/sauvegarde-dossier\n", s)
        self.assertIn("\nExecStart=/usr/bin/smoky-sauvegarde faire --auto\n", s)
        self.assertIn("\nPersistent=true\n", t)
        self.assertNotRegex(t, r"(?m)^WakeSystem")               # ne réveille jamais le PC
        self.assertRegex(t, r"(?m)^OnCalendar=\*-\*-\* \d\d:\d\d$")
        lien = archive.lien_dossier()
        self.assertEqual(lien.relative_to(sources.config()).as_posix(), "smoky/sauvegarde-dossier")
        if not shutil.which("systemd-analyze"):
            self.skipTest("systemd-analyze absent")
        # la condition suit le lien : vraie avec la clé, fausse sans (systemd ne lance alors même pas Python)
        condition = lambda: subprocess.run(["systemd-analyze", "condition", f"ConditionPathIsDirectory={lien}"],
                                           capture_output=True).returncode == 0
        self.assertFalse(condition())
        cle = self.cle("CLE")
        archive.choisir(str(cle))
        self.assertTrue(condition())
        shutil.rmtree(cle)
        self.assertFalse(condition())
        os.makedirs(self.d / "run", exist_ok=True)
        r = subprocess.run(["systemd-analyze", "verify", "--user", str(self.unites / "smoky-sauvegarde.timer")], capture_output=True,
                           text=True, env={**os.environ, "XDG_RUNTIME_DIR": str(self.d / "run")})
        self.assertEqual([l for l in r.stderr.splitlines() if "smoky-sauvegarde." in l and "is not executable" not in l], [])

    def test_lanceur(self):
        f = SYSTEME / "usr/bin/smoky-sauvegarde"
        self.assertIn("-m smoky_sauvegarde.app", f.read_text())
        self.assertEqual(subprocess.run(["sh", "-n", str(f)]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
