"""SMOKY FICHIERS, aucune perte (audit v1.21) : coupure à chaque étape, clé retirée, FAT32/exFAT simulés, fichier modifié
pendant la copie, corbeille d'une clé, éjection. Rien n'exige d'être root ni une vraie clé.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/fichiers
"""
import ctypes, errno, os, shutil, socket, subprocess, sys, tempfile, time, unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

LIB = os.environ.get("SMOKY_FICHIERS_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-fichiers"))
sys.path.insert(0, LIB)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from smoky_fichiers import core    # noqa: E402

CORBEILLE = f".Trash-{os.getuid()}"


class Bac(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.d, ignore_errors=True))
        self.src, self.cle = self.d / "pc/Cours", self.d / "cle"
        (self.src / "TD").mkdir(parents=True)
        self.cle.mkdir()
        for nom in ("a.pdf", "b.pdf", "TD/c.pdf"):
            (self.src / nom).write_bytes(b"contenu " + nom.encode())
        p = mock.patch.dict(os.environ, HOME=str(self.d / "pc"), XDG_DATA_HOME=str(self.d / "pc/data"),
                            XDG_CONFIG_HOME=str(self.d / "pc/config"))
        p.start()
        self.addCleanup(p.stop)

    def autre_disque(self):
        """« cle » est un autre disque : renommer de l'un à l'autre est refusé (EXDEV)."""
        vrai = os.rename

        def rename(a, b, **k):
            if str(a).startswith(str(self.cle)) != str(b).startswith(str(self.cle)):
                raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))
            return vrai(a, b, **k)
        return mock.patch.object(os, "rename", rename)

    def pendant_la_copie_de(self, nom, action):
        """Une autre appli agit (`action`) juste après la copie du fichier `nom`."""
        vrai = shutil.copyfile

        def copyfile(s, d, *a, **k):
            r = vrai(s, d, *a, **k)
            if os.path.basename(s) == nom:
                action()
            return r
        return mock.patch.object(shutil, "copyfile", copyfile)

    def deplacer(self, *quoi):
        with self.autre_disque():
            return core.transfer([str(p) for p in quoi or (self.src,)], str(self.cle), move=True)

    def lire(self, racine):
        return {str(p.relative_to(racine)): p.read_bytes() for p in racine.rglob("*") if p.is_file()}


class Deplacement(Bac):
    def test_original_efface_seulement_une_fois_la_copie_ecrite(self):
        """Clé retirée ou coupure juste après « déplacé » : sans syncfs, la copie n'est qu'en mémoire."""
        for quoi, retrait in ((self.src / "a.pdf", "unlink"), (self.src, "rmtree")):
            ordre = []
            libc = mock.Mock(syncfs=lambda fd: ordre.append("écrit") or 0)
            vrai_u, vrai_t = Path.unlink, shutil.rmtree
            with ExitStack() as pile:
                pile.enter_context(mock.patch.object(ctypes, "CDLL", return_value=libc))
                pile.enter_context(mock.patch.object(Path, "unlink", lambda s, **k: (ordre.append("effacé"), vrai_u(s, **k))[1]))
                pile.enter_context(mock.patch.object(shutil, "rmtree", lambda p, **k: (ordre.append("effacé"), vrai_t(p, **k))[1]))
                pile.enter_context(self.autre_disque())
                sans = os.rename
                pile.enter_context(mock.patch.object(os, "rename", lambda a, b: (sans(a, b), ordre.append("nommé"))[0]))
                core.transfer([str(quoi)], str(self.cle), move=True)
            self.assertEqual(ordre, ["écrit", "nommé", "écrit", "effacé"], retrait)

    def test_ecriture_ratee_garde_l_original(self):
        """La clé disparaît pendant l'écriture différée : le noyau ne le dit qu'à syncfs."""
        def syncfs(_fd):
            ctypes.set_errno(errno.EIO)
            return -1
        with mock.patch.object(ctypes, "CDLL", return_value=mock.Mock(syncfs=syncfs)), \
             mock.patch.object(ctypes, "get_errno", return_value=errno.EIO), self.assertRaises(core.FileError) as e:
            self.deplacer()
        self.assertEqual(len(self.lire(self.src)), 3)
        self.assertEqual(self.lire(self.cle), {})                  # rien de douteux sous son vrai nom
        self.assertIn("débranché", str(e.exception))

    def test_fichier_ajoute_ou_modifie_pendant_la_copie(self):
        """Un téléchargement finit, un document est enregistré dans le dossier qu'on déplace : effacer l'original le perdrait."""
        for nom, texte in (("nouveau.pdf", b"arrive pendant la copie"), ("TD/c.pdf", b"corrige pendant la copie")):
            with self.subTest(nom):
                avant = self.lire(self.src)
                with self.pendant_la_copie_de("c.pdf", lambda: (self.src / nom).write_bytes(texte)), \
                     self.assertRaises(core.FileError) as e:
                    self.deplacer()
                self.assertEqual(self.lire(self.src), {**avant, nom: texte})
                self.assertIn("a changé pendant la copie", str(e.exception))

    def test_nom_pris_pendant_la_copie(self):
        """Le nom libre au début ne l'est plus à la fin : l'autre fichier ne doit pas être remplacé."""
        with self.pendant_la_copie_de("a.pdf", lambda: (self.cle / "a.pdf").write_bytes(b"venu d'ailleurs")):
            self.assertEqual(self.deplacer(self.src / "a.pdf"), [str(self.cle / "a (2).pdf")])
        self.assertEqual(self.lire(self.cle), {"a.pdf": b"venu d'ailleurs", "a (2).pdf": b"contenu a.pdf"})

    def test_coupure_a_chaque_etape(self):
        """Courant coupé (l'appli meurt) juste avant chaque appel au disque : chaque fichier existe toujours, entier, dans
        l'original ou sous son vrai nom sur la clé ; jamais un fichier tronqué sous son vrai nom. Et rien ne traîne."""
        attendu = {f"Cours/{n}": c for n, c in self.lire(self.src).items()}
        k = 0
        while True:
            k += 1
            shutil.rmtree(self.cle), self.cle.mkdir()
            shutil.copytree(self.src, self.d / "essai/Cours")
            src, self.src = self.src, self.d / "essai/Cours"
            pid = os.fork()
            if not pid:
                reste = [k]

                def coupe(vrai):
                    def f(*a, **kw):
                        reste[0] -= 1
                        if not reste[0]:
                            os._exit(77)
                        return vrai(*a, **kw)
                    return f
                with self.autre_disque():
                    for m, n in ((os, "rename"), (os, "mkdir"), (os, "unlink"), (os, "rmdir"), (os, "utime"), (os, "sendfile")):
                        setattr(m, n, coupe(getattr(m, n)))
                    try:
                        core.transfer([str(self.src)], str(self.cle), move=True)
                        os._exit(0)
                    except BaseException:
                        os._exit(3)
            code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
            reste, copie = self.lire(self.d / "essai"), self.lire(self.cle)
            visible = {n: c for n, c in copie.items() if not n.startswith(".smoky-copie-")}
            for n, c in attendu.items():
                self.assertIn(c, (reste.get(n), visible.get(n)), f"coupure {k} : {n} perdu")
            for n, c in visible.items():
                self.assertEqual(c, attendu[n], f"coupure {k} : {n} tronqué")
            # la copie suivante au même endroit retire la copie provisoire abandonnée
            core.transfer([str(src / "a.pdf")], str(self.cle), move=False)
            self.assertEqual([p.name for p in self.cle.iterdir() if p.name.startswith(".")], [], f"coupure {k}")
            shutil.rmtree(self.d / "essai")
            self.src = src
            self.assertIn(code, (0, 77))
            if code == 0:
                break
        self.assertGreater(k, 8)

    def test_le_provisoire_d_une_copie_en_cours_n_est_jamais_nettoye(self):
        import fcntl
        (self.cle / ".smoky-copie-0123abcd").write_bytes(b"en cours")
        (self.cle / ".smoky-copie-perso").write_bytes(b"a moi")
        fd = os.open(self.cle, os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_SH)
        core.transfer([str(self.src / "a.pdf")], str(self.cle), move=False)
        self.assertTrue((self.cle / ".smoky-copie-0123abcd").exists())
        os.close(fd)
        core.transfer([str(self.src / "b.pdf")], str(self.cle), move=False)
        self.assertEqual(sorted(p.name for p in self.cle.iterdir()), [".smoky-copie-perso", "a.pdf", "b.pdf"])


    def test_copie_protegee_meme_lancee_pendant_un_nettoyage(self):
        """Une autre fenêtre nettoyait au même instant : la copie partait sans verrou, et la suivante l'effaçait en route."""
        import fcntl
        import threading
        autre = os.open(self.cle, os.O_RDONLY)
        fcntl.flock(autre, fcntl.LOCK_EX)
        fin = threading.Timer(.3, os.close, (autre,))
        fin.start()
        fd = core._reserver(str(self.cle))
        fin.join()
        self.addCleanup(os.close, fd)
        essai = os.open(self.cle, os.O_RDONLY)
        self.addCleanup(os.close, essai)
        with self.assertRaises(BlockingIOError):
            fcntl.flock(essai, fcntl.LOCK_EX | fcntl.LOCK_NB)


class CleFat(Bac):
    """Ce que font FAT32 et exFAT, simulé : majuscules confondues, noms et tailles refusés, pas de liens ni de droits."""
    def fat(self):
        cle, pile = str(self.cle), ExitStack()

        def vrai_nom(p):
            """Le chemin réellement touché : « a.txt » retrouve « A.txt » déjà là."""
            p = str(p)
            if not p.startswith(cle + "/"):
                return p
            cur = cle
            for part in p[len(cle) + 1:].split("/"):
                deja = [n for n in vrais["listdir"](cur) if n.casefold() == part.casefold()] if vrais["isdir"](cur) else []
                cur = os.path.join(cur, deja[0] if deja else part)
            return cur

        def refuse(p, n):
            raise OSError(n, os.strerror(n), str(p))

        def nom_permis(p):
            if str(p).startswith(cle + "/") and set(':*?"<>|\\') & set(str(p)[len(cle):]):
                refuse(p, errno.EINVAL)
            return vrai_nom(p)
        vrais = {"listdir": os.listdir, "isdir": os.path.isdir, "mkdir": os.mkdir, "symlink": os.symlink, "chmod": os.chmod,
                 "lexists": os.path.lexists, "copyfile": shutil.copyfile, "rename": os.rename}

        def copyfile(s, d, *, follow_symlinks=True):
            d = nom_permis(d)
            if os.path.islink(s) and not follow_symlinks:
                refuse(d, errno.EPERM)
            if os.path.getsize(s) > 4096:                          # « 4 Go »
                Path(d).write_bytes(Path(s).read_bytes()[:4096])
                refuse(d, errno.EFBIG)
            return vrais["copyfile"](s, d)

        def chmod(p, mode, **k):
            if str(p).startswith(cle) and mode & 0o555 != 0o555:   # droits qu'un montage FAT ne sait pas représenter
                refuse(p, errno.EPERM)
            return vrais["chmod"](p, mode, **k)
        for m, n, f in ((os, "mkdir", lambda p, *a, **k: vrais["mkdir"](nom_permis(p), *a, **k)),
                        (os, "symlink", lambda a, b, **k: refuse(b, errno.EPERM) if str(b).startswith(cle) else vrais["symlink"](a, b, **k)),
                        (os, "chmod", chmod), (os.path, "lexists", lambda p: vrais["lexists"](vrai_nom(p))),
                        (os, "rename", lambda a, b, **k: vrais["rename"](vrai_nom(a), nom_permis(b), **k)),
                        (shutil, "copyfile", copyfile)):
            pile.enter_context(mock.patch.object(m, n, f))
        pile.enter_context(self.autre_disque())
        return pile

    def test_deux_noms_aux_majuscules_pres(self):
        """« notes.txt » et « Notes.txt » : la clé n'en garde qu'un. Avant, le second écrasait le premier sans rien dire."""
        for noms in (("notes.txt", "Notes.txt"), ("td/x",)):       # deux fichiers, puis deux dossiers (« TD » et « td »)
            for nom in noms:
                (self.src / nom).parent.mkdir(exist_ok=True)
                (self.src / nom).write_text("contenu de " + nom)
            avant = self.lire(self.src)
            with self.subTest(noms), self.fat(), self.assertRaises(core.FileError) as e:
                core.transfer([str(self.src)], str(self.cle), move=True)
            self.assertEqual(self.lire(self.src), avant)
            self.assertIn("majuscules", str(e.exception))
            for n, c in self.lire(self.cle).items():               # chacun sous son nom, avec son propre contenu
                self.assertEqual(c, avant[n.split("/", 1)[1]])
            shutil.rmtree(self.cle / "Cours")

    def test_dossier_aux_droits_prives(self):
        """La clé n'a pas de droits Unix : ce n'est pas un élément « non copié », et le déplacement va au bout."""
        os.chmod(self.src / "TD", 0o700)
        with self.fat():
            self.assertEqual(core.transfer([str(self.src)], str(self.cle), move=True), [str(self.cle / "Cours")])
        self.assertFalse(self.src.exists())
        self.assertEqual((self.cle / "Cours/TD/c.pdf").read_bytes(), b"contenu TD/c.pdf")

    def test_refus_expliques_sans_perte(self):
        gros, interdit, lien = self.src / "film.mkv", self.src / "TD 3 : graphes.pdf", self.src / "lien"
        gros.write_bytes(b"x" * 5000)
        interdit.write_bytes(b"graphes")
        lien.symlink_to("a.pdf")
        for quoi, mot in ((gros, "4 Go"), (interdit, "interdits"), (lien, "lien")):
            with self.subTest(quoi.name):
                with self.fat(), self.assertRaises(core.FileError) as e:
                    core.transfer([str(quoi)], str(self.cle), move=True)
                self.assertTrue(os.path.lexists(quoi))
                self.assertEqual(self.lire(self.cle), {})
                self.assertIn(mot, str(e.exception))
        for quoi in (interdit, lien):                              # le même dossier, avec la raison du premier refus
            quoi.unlink()
        with self.fat(), self.assertRaises(core.FileError) as e:
            core.transfer([str(self.src)], str(self.cle), move=True)
        self.assertEqual(len(self.lire(self.src)), 4)
        self.assertNotIn("Cours/film.mkv", self.lire(self.cle))    # pas de film tronqué
        self.assertIn("film.mkv) : trop gros pour ce disque", str(e.exception))

    def test_nom_interdit_refuse_avant_de_copier(self):
        (self.src / "TD 3 : graphes.pdf").write_bytes(b"graphes")
        with self.fat(), mock.patch.object(core.os, "rename", side_effect=OSError(errno.EXDEV, "")) as r, \
             self.assertRaises(core.FileError):
            core.transfer([str(self.src / "TD 3 : graphes.pdf")], str(self.cle), move=True)
        self.assertEqual(r.call_count, 1)                          # le provisoire n'a même pas été écrit en entier

    def test_faux_fichiers_et_boucles(self):
        """Tube et prise réseau : ni blocage, ni perte. Lien vers un dossier parent : copié comme lien, sans boucle."""
        os.mkfifo(self.src / "tube")
        with socket.socket(socket.AF_UNIX) as s:
            ici = os.getcwd()
            os.chdir(self.src)                                     # une adresse de prise est limitée à 108 caractères
            try:
                s.bind("prise")
            finally:
                os.chdir(ici)
        (self.src / "TD/boucle").symlink_to("..")
        with self.assertRaises(core.FileError) as e:
            self.deplacer()
        self.assertIn("sauf 2 éléments", str(e.exception))
        self.assertEqual(os.readlink(self.cle / "Cours/TD/boucle"), "..")
        self.assertTrue((self.src / "tube").exists())


class CorbeilleCle(Bac):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(core, "_mount_top", lambda _p: self.cle)
        p.start()
        self.addCleanup(p.stop)
        (self.cle / "TP").mkdir()
        (self.cle / "TP/tp1.pdf").write_bytes(b"tp")
        self.vrai_lstat = Path.lstat

    def jeter(self, p):
        """La clé est un autre disque que le compte."""
        def lstat(q):
            st = self.vrai_lstat(q)
            return mock.Mock(st_dev=-1, st_mode=st.st_mode) if q == p else st
        with mock.patch.object(Path, "lstat", lstat):
            return core.move_to_trash(str(p))

    def fenetre(self):
        from PySide6.QtCore import QCoreApplication
        from smoky_fichiers.app import Files
        QCoreApplication.instance() or QCoreApplication([])
        disque = [{"dev": "/dev/sdb1", "disk": "/dev/sdb", "label": "COURS", "mountpoint": str(self.cle), "removable": True}]
        with mock.patch.object(Files, "_scan_drives", lambda _s: disque):
            return Files(str(self.cle / "TP"))

    def test_retrouver_restaurer_et_vider_sur_la_cle(self):
        """Supprimé sur la clé, un fichier restait sur la clé sans qu'aucune « Corbeille » ne le montre ni ne le vide."""
        ici = core.move_to_trash(str(self.src / "a.pdf"))          # dans la corbeille du compte
        t = self.jeter(self.cle / "TP/tp1.pdf")
        self.assertEqual(Path(t), self.cle / CORBEILLE / "files/tp1.pdf")
        f = self.fenetre()
        lieu = next(p for p in f.places if p["name"] == "Corbeille de COURS")
        f.go(lieu["path"])
        self.assertTrue(f.inTrash)
        self.assertEqual((f.title, [e["name"] for e in f.entries]), ("Corbeille", ["tp1.pdf"]))
        f.restore([f.entries[0]["path"]])
        self.assertEqual((self.cle / "TP/tp1.pdf").read_bytes(), b"tp")
        self.assertNotIn("Corbeille de COURS", [p["name"] for p in f.places])
        self.jeter(self.cle / "TP/tp1.pdf")
        f.go(lieu["path"])
        f.emptyTrash()
        self.assertEqual(self.lire(self.cle), {})
        self.assertTrue(Path(ici).exists())                        # celle du compte n'a pas été touchée

    def test_corbeille_piegee(self):
        """Clé d'un autre : sa corbeille ne doit ni recevoir mes fichiers ailleurs, ni déposer un fichier hors de la clé."""
        t = Path(self.jeter(self.cle / "TP/tp1.pdf"))
        info = t.parent.parent / "info/tp1.pdf.trashinfo"
        for piege in ("../pc/.config/autostart/x.desktop", str(self.d / "pc/.config/autostart/x.desktop")):
            info.write_text(f"[Trash Info]\nPath={piege}\n")
            with self.assertRaises(core.FileError):
                core.restore(str(t))
            self.assertFalse((self.d / "pc/.config").exists())
        shutil.rmtree(self.cle / CORBEILLE)
        (self.cle / CORBEILLE).mkdir()
        (self.cle / CORBEILLE / "files").symlink_to(self.src)
        self.assertIsNone(core.corbeille_du_disque(str(self.cle)))
        (self.cle / "TP/tp1.pdf").write_bytes(b"tp")
        with self.assertRaises(core.FileError):
            self.jeter(self.cle / "TP/tp1.pdf")
        self.assertTrue((self.cle / "TP/tp1.pdf").exists())

    def test_vider_une_corbeille_piegee(self):
        """« Vider la corbeille » dans une fausse corbeille qui mène à mes documents les effaçait pour de bon."""
        avant = sorted(self.src.rglob("*"))
        t = self.cle / CORBEILLE
        t.mkdir()
        (t / "files").symlink_to(self.src)
        self.assertEqual(core.corbeille_de(str(t / "files")), t / "files")         # la fenêtre propose « Vider »
        with self.assertRaises(core.FileError):
            core.vider_corbeille(t / "files")
        shutil.rmtree(t)
        (self.d / "ailleurs").mkdir()
        shutil.copytree(self.src, self.d / "ailleurs/files")
        t.symlink_to(self.d / "ailleurs")
        with self.assertRaises(core.FileError):
            core.vider_corbeille(t / "files")
        self.assertTrue(any((self.d / "ailleurs/files").iterdir()))
        self.assertEqual(sorted(self.src.rglob("*")), avant)

    def test_restaurer_depuis_un_dossier_jete(self):
        """Un dossier reçu puis jeté peut contenir sa propre fausse corbeille : elle ne dépose rien hors d'elle."""
        piege = self.src.parent / "recu"
        (piege / "files").mkdir(parents=True)
        (piege / "info").mkdir()
        (piege / "files/x").write_text("[Desktop Entry]")
        (piege / "info/x.trashinfo").write_text(f"[Trash Info]\nPath={self.d}/pc/.config/autostart/x.desktop\n")
        jete = Path(core.move_to_trash(str(piege)))
        with self.assertRaises(core.FileError):
            core.restore(str(jete / "files/x"))
        self.assertFalse((self.d / "pc/.config").exists())


class Corbeille(Bac):
    def test_noms_longs_et_non_utf8(self):
        """Un nom de 250 octets, ou venu d'un vieux zip : impossible à supprimer avant."""
        for nom in ("é" * 122 + ".pdf", os.fsdecode(b"r\xe9sum\xe9.pdf"), "x." + "y" * 240):
            p = self.src / nom
            p.write_bytes(b"1")
            t = core.move_to_trash(str(p))
            p.write_bytes(b"2")
            t2 = core.move_to_trash(str(p))
            self.assertEqual([core.restore(x) for x in (t,)], [str(p)])
            self.assertEqual(p.read_bytes(), b"1")
            p.unlink()
            self.assertEqual(core.restore(t2), str(p))
            p.unlink()
        self.assertEqual(list((core.trash_dir().parent / "info").iterdir()), [])

    def test_lien_casse_orphelin_garde(self):
        files = core.trash_dir()
        files.mkdir(parents=True)
        (files / "a.pdf").symlink_to("/disparu")                   # laissé par une autre appli, sans fiche
        t = core.move_to_trash(str(self.src / "a.pdf"))
        self.assertEqual(os.readlink(files / "a.pdf"), "/disparu")
        self.assertEqual(Path(t).read_bytes(), b"contenu a.pdf")

    def test_annuler_garde_les_deux_versions(self):
        """Fichier recréé après la suppression, et version jetée modifiée depuis : « Annuler » ne détruit ni l'une ni l'autre."""
        t = core.move_to_trash(str(self.src))
        (Path(t) / "a.pdf").write_bytes(b"modifie dans la corbeille")
        self.src.mkdir()
        (self.src / "a.pdf").write_bytes(b"recree")
        self.assertEqual(core.restore(t), str(self.src.with_name("Cours (2)")))
        self.assertEqual((self.src / "a.pdf").read_bytes(), b"recree")
        self.assertEqual((self.src.with_name("Cours (2)") / "a.pdf").read_bytes(), b"modifie dans la corbeille")

    def test_vider_garde_la_fiche_de_ce_qui_resiste(self):
        a, b = (core.move_to_trash(str(self.src / n)) for n in ("a.pdf", "b.pdf"))
        vrai = Path.unlink

        def unlink(p, **k):
            if str(p) == a:
                raise PermissionError(errno.EACCES, "refusé")
            return vrai(p, **k)
        from smoky_fichiers.app import Files
        from PySide6.QtCore import QCoreApplication
        QCoreApplication.instance() or QCoreApplication([])
        f = Files(str(self.src))
        with mock.patch.object(Path, "unlink", unlink):
            f.emptyTrash()
        self.assertFalse(Path(b).exists())
        self.assertEqual(core.restore(a), str(self.src / "a.pdf"))
        self.assertIn("1 impossible", f.message)

    def test_vider_un_dossier_en_lecture_seule(self):
        os.chmod(self.src / "TD", 0o555)
        t = core.move_to_trash(str(self.src))
        self.assertEqual(core.vider_corbeille(core.trash_dir()), (1, 0))
        self.assertFalse(Path(t).exists())


class Ejecter(Bac):
    CLE = {"dev": "/dev/sdb1", "disk": "/dev/sdb", "label": "COURS", "removable": True, "eteignable": False}

    def test_tout_est_ecrit_avant_de_demonter(self):
        ordre = []
        with mock.patch.object(ctypes, "CDLL", return_value=mock.Mock(syncfs=lambda fd: ordre.append("écrit") or 0)):
            ok, _ = core.eject({**self.CLE, "mountpoint": str(self.cle)},
                               run=lambda c: ordre.append(c[1]) or subprocess.CompletedProcess(c, 0, "", ""))
        self.assertEqual((ok, ordre), (True, ["écrit", "unmount"]))

    def test_ecriture_ratee_ou_trop_longue(self):
        """Jamais « tu peux le retirer » si des données n'ont pas pu être écrites ou s'écrivent encore."""
        with mock.patch.object(ctypes, "CDLL", return_value=mock.Mock(syncfs=lambda fd: -1)), \
             mock.patch.object(ctypes, "get_errno", return_value=errno.EIO):
            ok, msg = core.eject({**self.CLE, "mountpoint": str(self.cle)},
                                 run=lambda c: subprocess.CompletedProcess(c, 0, "", ""))
        self.assertFalse(ok)
        self.assertIn("n'a pas tout enregistré", msg)

        def lent(c):
            raise subprocess.TimeoutExpired(c, 120)
        ok, msg = core.eject(self.CLE, run=lent)
        self.assertFalse(ok)
        self.assertIn("ne le retire pas", msg)


class Appli(Bac):
    def fenetre(self, dossier):
        from PySide6.QtCore import QCoreApplication
        from smoky_fichiers.app import Files
        self.qapp = QCoreApplication.instance() or QCoreApplication([])
        return Files(str(dossier))

    def attendre(self, f):
        fin = time.monotonic() + 20
        while f.busy and time.monotonic() < fin:
            self.qapp.processEvents()
        self.assertFalse(f.busy, "resté « en cours »")

    def test_deplacement_arrete_en_route(self):
        """Le 2e élément est refusé : le 1er est déplacé, « Déplacer ici » reprend avec ce qui reste (avant : bloqué sur le 1er)."""
        a, b, c = (self.src / n for n in ("a.pdf", "b.pdf", "TD"))
        f = self.fenetre(self.cle)
        f.cut([str(a), str(b), str(c)])
        vrai = shutil.copyfile

        def copyfile(s, d, **k):
            if os.path.basename(s) == "b.pdf":
                raise OSError(errno.EIO, "")
            return vrai(s, d, **k)
        with self.autre_disque():
            with mock.patch.object(shutil, "copyfile", copyfile):
                f.paste()
                self.attendre(f)
            self.assertIn("1 sur 3 déplacés avant", f.message)
            self.assertEqual(f.clipboardCount, 2)
            f.paste()
            self.attendre(f)
        self.assertEqual(self.lire(self.cle), {"a.pdf": b"contenu a.pdf", "b.pdf": b"contenu b.pdf", "TD/c.pdf": b"contenu TD/c.pdf"})
        self.assertEqual(f.clipboardCount, 0)

    def test_erreur_imprevue_ne_bloque_pas(self):
        f = self.fenetre(self.cle)
        f.copy([str(self.src)])
        with mock.patch.object(core, "transfer", side_effect=ValueError("imprévu")):
            f.paste()
            self.attendre(f)
        self.assertIn("imprévu", f.message)

    def test_fenetre_fermee_pendant_une_copie(self):
        """Fermer la fenêtre coupait la copie, sans un mot : elle va maintenant au bout et le dit."""
        notes = self.d / "notes"
        bin_ = self.d / "bin"
        bin_.mkdir()
        (bin_ / "notify-send").write_text(f"#!/bin/sh\nfor m; do :; done\necho \"$m\" > '{notes}'\n")
        (bin_ / "notify-send").chmod(0o755)
        code = f"""
import shutil, sys, time
sys.path.insert(0, {LIB!r})
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from smoky_fichiers import app
vrai = shutil.copyfile
def lent(s, d, **k):
    time.sleep(.4)
    return vrai(s, d, **k)
shutil.copyfile = lent
class F(app.Files):
    def __init__(self, *a):
        super().__init__(*a)
        def agir():
            self.copy([{str(self.src)!r}])
            self.paste()
            QTimer.singleShot(50, QGuiApplication.instance().quit)
        QTimer.singleShot(50, agir)
app.Files = F
sys.argv = ["f", {str(self.cle)!r}]
sys.exit(app.main())
"""
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=90,
                           env={**os.environ, "SMOKY_MULTI_INSTANCE": "1", "PATH": f"{bin_}:{os.environ['PATH']}"})
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertEqual(len(self.lire(self.cle)), 3, r.stderr[-800:])
        self.assertEqual(notes.read_text().strip(), "1 élément collé")

    def test_dossier_de_20000_fichiers(self):
        gros = self.d / "gros"
        gros.mkdir()
        for i in range(20000):
            os.close(os.open(gros / f"f{i}", os.O_CREAT | os.O_WRONLY))
        f = self.fenetre(self.cle)
        t = time.process_time()                                    # temps de calcul : la machine de test est partagée
        f.go(str(gros))
        self.assertEqual(f.count, 20000)
        self.assertLess(time.process_time() - t, 3)


if __name__ == "__main__":
    unittest.main()
