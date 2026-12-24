"""v1.25 : Documents, Images et Bureau dans la sauvegarde. Ce qui est pris et laissé, copie qui ne recopie pas, anciennes
versions, clé pleine / retirée / qui ment, index piégé, retour d'un fichier sans jamais écraser celui du PC.
    python3 -m unittest discover -s tests/sauvegarde
"""
import errno, json, os, subprocess, sys, unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bac import Bac                                                          # noqa: E402
from smoky_sauvegarde import archive, documents as docs                      # noqa: E402
from smoky_sauvegarde.sources import Erreur                                  # noqa: E402


class Base(Bac):
    def setUp(self):
        super().setUp()
        (self.home / ".config").mkdir()
        self.xdg('XDG_DESKTOP_DIR="$HOME/Bureau"\nXDG_DOCUMENTS_DIR="$HOME/Documents"\nXDG_PICTURES_DIR="$HOME/Mes \\"photos\\""\n')
        self.doc, self.img, self.bureau = self.home / "Documents", self.home / 'Mes "photos"', self.home / "Bureau"
        for d in (self.img, self.bureau):
            d.mkdir()
        self.poser(self.doc / "Fac/TD 1.txt", "td un")
        self.poser(self.doc / "Ressources sso.txt", "x")
        self.poser(self.doc / "Ressources.pdf", "ressources")
        self.poser(self.img / "été/plage.jpg", "sable" * 1000)
        self.poser(self.bureau / "todo.txt", "à faire")

    def xdg(self, texte):
        (self.home / ".config/user-dirs.dirs").write_text("# commentaire\n" + texte)

    def poser(self, p, texte, mtime=1_790_000_000):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(texte)
        os.utime(p, (mtime, mtime))
        return p

    def brancher(self, *cles, nom="MA CLÉ"):
        c = self.cle(nom)
        archive.choisir(str(c))
        docs.choisir(cles or ("documents", "images", "bureau"))
        self.copie = c / "SMOKY Sauvegardes/Mes dossiers"
        return c

    def contenu(self, d=None):
        d = d or self.copie
        return {p.relative_to(d).as_posix(): p.read_text() for p in d.rglob("*") if p.is_file() and p.name != "index.json"}


class Copier(Base):
    def test_vrais_dossiers_du_compte(self):
        self.assertEqual([docs.racine(k) for k in docs.DOSSIERS], [self.doc, self.img, self.bureau])
        self.xdg('XDG_DOCUMENTS_DIR="$HOME/"\nXDG_PICTURES_DIR="/nulle/part"\n')       # « pas de dossier », et disque absent
        self.assertEqual([docs.racine(k) for k in docs.DOSSIERS], [None, None, self.bureau])
        (self.home / ".config/user-dirs.dirs").unlink()                               # jamais créé : noms habituels
        (self.home / "Pictures").mkdir()
        self.assertEqual(docs.racine("images"), self.home / "Pictures")

    def test_rien_sans_choix_et_refus_du_meme_disque(self):
        self.assertEqual(docs.faire(), {"saute": "aucun dossier choisi"})
        docs.choisir(["documents"])
        with self.assertRaisesRegex(Erreur, "autre disque"):
            docs.faire()
        self.assertFalse((self.doc / "SMOKY Sauvegardes/Mes dossiers").exists())
        self.assertIn("autre disque", docs.mesurer()["raison"])
        with self.assertRaisesRegex(Erreur, "inconnu"):
            docs.choisir(["../etc"])

    def test_ce_qui_est_pris_et_laisse(self):
        self.brancher()
        dehors = self.poser(self.d / "dehors/prive.txt", "DEHORS")
        (self.doc / "lien.txt").symlink_to(dehors)
        (self.doc / "dossier lié").symlink_to(dehors.parent)
        for n in ("mot de passe wifi.txt", "Mots_de_passe.ods", "coffre.kdbx", "id_ed25519", "serveur.pem", "Mots de passe/liste.txt",
                  ".cache", ".git/config", "film.mkv.part", "~$rapport.docx", "node_modules/a.js", "SMOKY Notes/Maths/page-1.json",
                  "SMOKY Sauvegardes/x.zip"):
            self.poser(self.doc / n, "SECRET")
        for n in ("Secrétariat.txt", "Le token ring.txt"):                              # le second : dit, jamais en silence
            self.poser(self.doc / n, "ok")
        self.poser(self.doc / "Compte : bilan?.txt", "nom refusé en vfat")
        self.poser(self.doc / "a.txt", "1"); self.poser(self.doc / "A.txt", "2")
        os.mkfifo(self.doc / "tube")
        r = docs.faire()
        self.assertEqual(self.contenu(), {
            "Documents/Fac/TD 1.txt": "td un", "Documents/Ressources.pdf": "ressources", "Documents/Secrétariat.txt": "ok",
            "Documents/Ressources sso.txt": "x", "Documents/A.txt": "2", "Images/été/plage.jpg": "sable" * 1000, "Bureau/todo.txt": "à faire"})
        dits = "\n".join(r["laisses"])
        for n in ("lien.txt", "dossier lié", "mot de passe wifi.txt", "Mots_de_passe.ods", "coffre.kdbx", "id_ed25519", "serveur.pem",
                  "Mots de passe", "Le token ring.txt", "Compte : bilan?.txt", "a.txt"):
            self.assertIn(n, dits)
        self.assertNotIn("Ressources", dits)                             # « sso » au milieu d'un mot ordinaire
        self.assertNotIn("node_modules", dits)
        self.assertEqual(oct((self.copie / "Documents/Ressources.pdf").stat().st_mode & 0o777), "0o600")

    def test_bureau_dans_documents_pas_en_double(self):
        self.xdg('XDG_DESKTOP_DIR="$HOME/Documents/Bureau"\nXDG_DOCUMENTS_DIR="$HOME/Documents"\n')
        self.poser(self.doc / "Bureau/todo.txt", "ici")
        self.brancher("documents", "bureau")
        docs.faire()
        self.assertEqual([n for n in self.contenu() if "todo" in n], ["Bureau/todo.txt"])

    def test_ne_recopie_pas_ce_qui_n_a_pas_change(self):
        self.brancher()
        self.assertEqual(docs.faire()["copies"], 5)
        with mock.patch.object(docs, "_copier", side_effect=AssertionError("recopié")):
            self.assertEqual(docs.faire()["copies"], 0)
        os.utime(self.doc / "Fac/TD 1.txt")                          # date changée, même contenu : pas une version de plus
        self.assertEqual(docs.faire()["copies"], 0)
        self.assertFalse((self.copie / docs.ANCIENNES).exists())
        with mock.patch.object(docs, "_copier", side_effect=AssertionError("recopié")):
            docs.faire()
        (self.copie / "Bureau/todo.txt").unlink()                    # effacé à la main sur la clé : remis
        self.assertEqual(docs.faire()["copies"], 1)

    def test_anciennes_versions_gardees_puis_oubliees(self):
        self.brancher()
        docs.faire()
        self.poser(self.doc / "Fac/TD 1.txt", "td deux", 1_790_000_500)
        (self.bureau / "todo.txt").unlink()
        r = docs.faire()
        self.assertEqual((r["copies"], r["retires"]), (1, 1))
        c = self.contenu()
        self.assertEqual(c["Documents/Fac/TD 1.txt"], "td deux")
        self.assertEqual({n.split("/", 2)[2]: t for n, t in c.items() if n.startswith(docs.ANCIENNES)},
                         {"Documents/Fac/TD 1.txt": "td un", "Bureau/todo.txt": "à faire"})
        self.assertFalse((self.copie / "Bureau").exists())

        class Tard(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.now(tz) + timedelta(days=docs.VERSIONS + 1)
        intrus = self.poser(self.copie / docs.ANCIENNES / "à moi.txt", "pas fait par SMOKY")
        with mock.patch.object(docs, "datetime", Tard):
            docs.faire()
        self.assertEqual([n for n in self.contenu() if n.startswith(docs.ANCIENNES)], [f"{docs.ANCIENNES}/{intrus.name}"])

    def test_fichier_change_sur_la_cle_garde_en_ancienne_version(self):
        """La copie se lit partout : un devoir corrigé directement sur la clé, à la fac, n'existe nulle part ailleurs."""
        self.brancher()
        docs.faire()
        self.poser(self.copie / "Documents/Fac/TD 1.txt", "td un, corrigé à la fac", mtime=1_790_100_000)
        self.poser(self.copie / "Documents/Ressources.pdf", "annotées !", mtime=1_790_100_000)      # même taille
        self.poser(self.copie / "Documents/exposé.txt", "écrit sur la clé", mtime=1_790_100_000)
        self.poser(self.doc / "exposé.txt", "écrit sur le PC")
        self.poser(self.doc / "Ressources.pdf", "nouvelle version")
        docs.faire()
        c = self.contenu()
        self.assertEqual((c["Documents/Fac/TD 1.txt"], c["Documents/exposé.txt"]), ("td un", "écrit sur le PC"))
        self.assertEqual({v for r, v in c.items() if r.startswith(docs.ANCIENNES)},
                         {"td un, corrigé à la fac", "annotées !", "écrit sur la clé"})
        trouve = [x for x in docs.chercher("td 1") if x["ancienne"]]
        self.assertEqual(docs.remettre(trouve[0]["ref"])["resultat"], "à côté")
        self.assertEqual(docs.faire()["copies"], 1)                  # le fichier remis à côté, rien d'autre

    def test_dossier_absent_n_est_pas_un_dossier_vide(self):
        """Disque de Documents pas monté, ou sous-dossier illisible : la copie ne croit pas que tout a été supprimé."""
        self.brancher()
        docs.faire()
        avant = self.contenu()
        self.doc.rename(self.home / "ailleurs")
        docs.faire()
        self.assertEqual(self.contenu(), avant)
        (self.home / "ailleurs").rename(self.doc)
        vrai = os.scandir

        def refuse(p):
            if str(p).endswith("Fac"):
                raise PermissionError(13, "non")
            return vrai(p)
        with mock.patch.object(docs.os, "scandir", refuse):
            r = docs.faire()
        self.assertEqual(self.contenu(), avant)
        self.assertIn("illisible", "".join(r["laisses"]))

    def test_dossier_retire_du_choix_reste_sur_la_cle(self):
        self.brancher()
        docs.faire()
        docs.choisir(["documents"])
        docs.faire()
        self.assertIn("Images/été/plage.jpg", self.contenu())

    def test_pas_assez_de_place_rien_ne_bouge(self):
        self.brancher()
        docs.faire()
        self.poser(self.doc / "gros.bin", "g" * 5000)
        (self.bureau / "todo.txt").unlink()
        avant = self.contenu()
        with mock.patch.object(docs, "_libre", return_value=docs.RESERVE + 4000):
            with self.assertRaisesRegex(Erreur, "pas assez de place.*Rien n'a été copié"):
                docs.faire()
        self.assertEqual(self.contenu(), avant)

    def test_cle_retiree_ou_qui_ment(self):
        self.brancher()
        with mock.patch.object(docs, "_synchroniser", side_effect=OSError(errno.EIO, "retirée")):
            with self.assertRaisesRegex(Erreur, "retiré"):
                docs.faire()
        self.assertEqual(self.contenu(), {})                          # aucun .tmp, aucun fichier à moitié
        with mock.patch.object(docs, "_empreinte", return_value="0" * 64):
            with self.assertRaisesRegex(Erreur, "abîmée"):
                docs.faire()
        self.assertEqual(self.contenu(), {})
        self.assertIsNone(docs.etat()["derniere"])
        self.montages()
        with self.assertRaisesRegex(Erreur, "pas branché"):
            docs.faire()
        self.assertIn("saute", docs.faire(auto=True))

    def test_coupure_puis_reprise(self):
        """Tué en plein travail : le lot fini reste, le provisoire est effacé, le reste est repris."""
        self.brancher()
        vrai, n = docs._copier, [0]

        def coupe(f, tmp):
            n[0] += 1
            if n[0] == 4:
                tmp.write_text("à moitié")
                raise SystemExit
            return vrai(f, tmp)
        with mock.patch.object(docs, "LOT_FICHIERS", 2), mock.patch.object(docs, "_copier", coupe):
            with self.assertRaises(SystemExit):
                docs.faire()
        self.assertTrue(list(self.copie.glob(".smoky-*.tmp")))
        with mock.patch.object(docs, "_copier", side_effect=vrai) as suite:
            docs.faire()
        self.assertEqual((suite.call_count, len(self.contenu())), (3, 5))

    def test_automatique_en_pause(self):
        self.brancher()
        os.environ["XDG_RUNTIME_DIR"] = str(self.d / "run")
        self.poser(self.d / "run/smoky-notify/pause", "")
        r = docs.faire(auto=True)
        self.assertEqual(r["copies"], 0)
        self.assertIn("en pause", r["arret"])
        self.assertIsNone(docs.etat()["derniere"])
        self.assertEqual(docs.faire()["copies"], 5)                   # demandée : elle va au bout
        self.batterie(30, False)
        self.assertIn("saute", docs.faire(auto=True))

    def test_fichier_modifie_pendant_la_copie(self):
        self.brancher("bureau")
        with mock.patch.object(archive, "_pareil", return_value=False):
            r = docs.faire()
        self.assertEqual((r["copies"], self.contenu()), (0, {}))
        self.assertIn("repris la prochaine fois", r["laisses"][0])

    def test_deux_pc_sur_la_meme_cle(self):
        self.brancher()
        docs.faire()
        i = json.loads((self.copie / "index.json").read_text())
        (self.copie / "index.json").write_text(json.dumps({**i, "identifiant": "autrepc"}))
        r = docs.faire()
        self.assertTrue(r["dossier"].endswith("Mes dossiers 2"))
        self.assertIn("Bureau/todo.txt", self.contenu())

    def test_lien_pose_sur_la_cle_jamais_traverse(self):
        c = self.brancher("bureau")
        docs.faire()
        victime = self.poser(self.d / "victime/todo.txt", "intact")
        self.poser(self.bureau / "todo.txt", "nouveau", 1_790_000_900)
        (self.copie / "Bureau/todo.txt").unlink()
        (self.copie / "Bureau").rmdir()
        (self.copie / "Bureau").symlink_to(victime.parent)
        with self.assertRaisesRegex(Erreur, "raccourci"):
            docs.faire()
        self.assertEqual(victime.read_text(), "intact")
        self.assertTrue(c.is_dir())


class Remettre(Base):
    def setUp(self):
        super().setUp()
        self.brancher()
        docs.faire()

    def test_chercher(self):
        self.assertEqual([x["ref"] for x in docs.chercher("ETE plage")], ["Images/été/plage.jpg"])
        self.assertEqual(docs.chercher("  "), [])
        self.poser(self.doc / "Fac/TD 1.txt", "td deux", 1_790_000_500)
        docs.faire()
        self.assertEqual([x["ancienne"] for x in docs.chercher("td 1")], [False, True])

    def test_fichier_supprime(self):
        p = self.img / "été/plage.jpg"
        p.unlink(); p.parent.rmdir()
        r = docs.remettre("Images/été/plage.jpg")
        self.assertEqual((r["resultat"], p.read_text(), int(p.stat().st_mtime)), ("remis", "sable" * 1000, 1_790_000_000))
        self.assertEqual(docs.remettre("Images/été/plage.jpg")["resultat"], "identique")

    def test_jamais_par_dessus_le_fichier_du_pc(self):
        p = self.poser(self.doc / "Fac/TD 1.txt", "plus récent, pas sauvegardé", 1_799_000_000)
        for attendu in ("TD 1 (copie du 21-09-2026).txt", "TD 1 (copie du 21-09-2026, 2).txt"):
            with mock.patch.dict(os.environ, TZ="Europe/Paris"):
                r = docs.remettre("Documents/Fac/TD 1.txt")
            self.assertEqual((r["resultat"], r["nom"]), ("à côté", attendu))
            self.assertEqual((p.parent / attendu).read_text(), "td un")
        self.assertEqual(p.read_text(), "plus récent, pas sauvegardé")
        self.assertEqual(list(p.parent.glob(".smoky-*")), [])

    def test_ancienne_version(self):
        self.poser(self.doc / "Fac/TD 1.txt", "td deux", 1_790_000_500)
        docs.faire()
        vieux = next(x for x in docs.chercher("td 1") if x["ancienne"])
        self.assertEqual(docs.remettre(vieux["ref"])["resultat"], "à côté")

    def test_copie_abimee_ou_disparue(self):
        q = self.copie / "Bureau/todo.txt"
        (self.bureau / "todo.txt").unlink()
        q.write_bytes(b"x" * q.stat().st_size)
        with self.assertRaisesRegex(Erreur, "abîmée"):
            docs.remettre("Bureau/todo.txt")
        q.unlink()
        with self.assertRaisesRegex(Erreur, "n'est plus sur la clé"):
            docs.remettre("Bureau/todo.txt")
        self.assertEqual(list(self.bureau.iterdir()), [])

    def test_index_piege(self):
        i = json.loads((self.copie / "index.json").read_text())
        x = i["fichiers"]["Bureau/todo.txt"]
        for ref in ("Bureau/../.bashrc", "Bureau/.config/x", "/etc/passwd", "Ailleurs/x", "Documents//x", "Documents/", "Bureau/a\nb",
                    "Documents/id_rsa"):
            i["fichiers"][ref] = x
            self.assertFalse(docs.permis(ref), ref)
        i["fichiers"]["Bureau/faux.txt"] = {**x, "sha256": "zz"}
        (self.copie / "index.json").write_text(json.dumps(i))
        self.assertEqual(len(docs._index(self.copie)["fichiers"]), 5)
        with self.assertRaisesRegex(Erreur, "pas dans la copie"):
            docs.remettre("Bureau/../.bashrc")

    def test_lien_sur_le_pc_jamais_traverse(self):
        (self.img / "été/plage.jpg").unlink(); (self.img / "été").rmdir()
        (self.d / "victime").mkdir()
        (self.img / "été").symlink_to(self.d / "victime")
        with self.assertRaisesRegex(Erreur, "raccourci"):
            docs.remettre("Images/été/plage.jpg")
        self.assertEqual(list((self.d / "victime").iterdir()), [])

    def test_pc_neuf(self):
        attendu = {p.relative_to(self.home).as_posix(): p.read_text() for r in (self.doc, self.img, self.bureau)
                   for p in r.rglob("*.*") if p.is_file()}
        for p in list(attendu)[1:]:
            (self.home / p).unlink()
        garde = self.home / list(attendu)[0]
        garde.write_text("ma version")
        (self.home / ".config/smoky/sauvegarde.json").unlink()       # autre identifiant : la copie de l'ancien PC est trouvée
        archive.choisir(str(self.d / "medias/MA CLÉ"))
        r = docs.tout_remettre()
        self.assertEqual((r["gardes"], r["rates"]), (1, []))
        self.assertEqual(garde.read_text(), "ma version")
        for p, t in list(attendu.items())[1:]:
            self.assertEqual((self.home / p).read_text(), t)


class Commande(Base):
    def test_commande(self):
        c = self.cle()
        self.assertIn("[ ] Documents : 16 octets, 3 fichiers", self.cli("documents"))
        self.cli("dossier", str(c))
        self.assertIn("Documents, Bureau", self.cli("documents", "choisir", "documents", "bureau"))
        self.assertIn("rien à sauvegarder", self.cli("faire", code=1))        # aucune donnée d'appli… mais les documents sont copiés
        self.assertIn("Bureau/todo.txt", self.cli("documents", "chercher", "todo"))
        (self.bureau / "todo.txt").unlink()
        self.assertIn("Remis", self.cli("documents", "remettre", "Bureau/todo.txt"))
        self.assertIn("déjà là", self.cli("documents", "remettre", "--tout"))
        e = json.loads(self.cli("etat", "--json"))["documents"]
        self.assertEqual((e["choix"], e["derniere"]["fichiers"], e["echec"]), (["documents", "bureau"], 4, None))
        self.assertIn("0 octets à copier", self.cli("documents"))

    def test_une_ancienne_version_ne_perd_rien(self):
        """Retour arrière : l'ancienne appli réécrit sauvegarde.json et liste le même dossier ; le choix vit ailleurs."""
        self.brancher("bureau")
        docs.faire()
        self.assertNotIn("dossiers", json.loads((self.home / ".config/smoky/sauvegarde.json").read_text()))
        self.assertEqual(archive.liste(archive.destination(archive.reglages())), [])       # « Mes dossiers » n'est pas une archive
        self.assertEqual(docs.choix(), ["bureau"])

    def test_echec_automatique_dit(self):
        self.remplir()
        self.brancher("bureau")
        self.cli("auto", "oui")
        with mock.patch.object(docs, "_libre", return_value=0):
            from smoky_sauvegarde import app
            r, _ = app.executer(["faire", "--auto"])
        self.assertIn("nom", r)                                       # l'archive des applis est faite quand même
        self.assertIn("pas assez de place", r["documents"]["erreur"])
        self.assertIn("pas assez de place", docs.etat()["echec"]["message"])
        self.assertIn("Copie de tes documents échouée", (self.d / "notify-send.log").read_text())


if __name__ == "__main__":
    unittest.main()
