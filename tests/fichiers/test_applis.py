"""SMOKY FICHIERS, « Ouvrir avec » et programmes : lecture des .desktop et de mimeapps.list, découpage d'Exec selon la
spécification, lancement réel d'une fausse appli qui note ses arguments (noms de fichiers hostiles compris), et
« jamais un programme sans confirmation ».
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/fichiers
"""
import json, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock
from urllib.parse import unquote_to_bytes
LIB = os.environ.get("SMOKY_FICHIERS_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-fichiers"))
sys.path.insert(0, LIB)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from smoky_fichiers import applis as P

HOSTILES = ("simple.txt", "deux mots.txt", "l'été \"cité\".txt", "-rf.txt", "--version", "ligne 1\nligne 2.txt",
            "$(touch PIEGE).txt", "`touch PIEGE`; touch PIEGE &.txt", "100%f %U.txt", "\\s\\n.txt", "*.txt")


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()).resolve()
        self.app = self.d / "donnees/applications"
        self.app.mkdir(parents=True)
        self.docs = self.d / "docs"
        self.docs.mkdir()
        self.journal = self.d / "journal"
        self.outil = self.d / "outil note.py"                  # un espace aussi dans le programme
        self.outil.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                              f"open({str(self.journal)!r}, 'a').write(json.dumps([sys.argv[1:], os.getcwd(),"
                              " os.environ.get('PYTHONPATH')]) + '\\n')\n")
        self.outil.chmod(0o755)
        p = mock.patch.dict(os.environ, XDG_DATA_HOME=str(self.d / "maison"), XDG_DATA_DIRS=str(self.d / "donnees"),
                            XDG_CONFIG_HOME=str(self.d / "cfg"), XDG_CONFIG_DIRS=str(self.d / "xdg"))
        p.start()
        self.addCleanup(p.stop)

    def appli(self, ident, exec_=None, base=None, **k):
        k = {"Type": "Application", "Name": ident, "Exec": exec_ or f'"{self.outil}" %F', "MimeType": "text/plain;", **k}
        f = (base or self.app) / f"{ident}.desktop"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("# essai\n[Desktop Entry]\n" + "".join(f"{a}={b}\n" for a, b in k.items() if b)
                     + "[Desktop Action autre]\nName=Autre\nExec=/bin/false\n")
        return f

    def notes(self, n=1):
        fin = time.time() + 10
        while time.time() < fin:
            l = self.journal.read_text().splitlines() if self.journal.exists() else []
            if len(l) >= n:
                return [json.loads(x) for x in l]
            time.sleep(0.02)
        self.fail("l'appli n'a pas été lancée")


class Decoupage(unittest.TestCase):
    def test_exec(self):
        for ligne, attendu in (
                ("kate -b %U", ["kate", "-b", "%U"]),
                ('"/opt/mon appli/x" "a \\"b\\" \\$HOME \\\\ \\`c\\`" %f', ["/opt/mon appli/x", 'a "b" $HOME \\ `c`', "%f"]),
                ("a  'b c'", ["a", "'b", "c'"]),                   # apostrophes : pas des guillemets dans un .desktop
                ('flatpak run --file-forwarding org.x @@u %U @@', ["flatpak", "run", "--file-forwarding", "org.x", "@@u", "%U", "@@"]),
                ('x "" y', ["x", "", "y"]), ("~/x $HOME;ls", ["~/x", "$HOME;ls"])):
            self.assertEqual(P.decouper_exec(ligne), attendu, ligne)
        for faux in ("", "   ", '"ouvert'):
            with self.assertRaises(P.LancementImpossible):
                P.decouper_exec(faux)

    def test_codes(self):
        a = lambda e: {"exec": e, "name": "Mon appli", "icon": "ico", "fichier": "/a/b.desktop"}
        deux = ["/d/a b.txt", "/d/-é.txt"]
        self.assertEqual(P.commandes(a("x %F"), deux), [["x", *deux]])
        self.assertEqual(P.commandes(a("x %f"), deux), [["x", deux[0]], ["x", deux[1]]])
        self.assertEqual(P.commandes(a("x %U"), deux), [["x", "file:///d/a%20b.txt", "file:///d/-%C3%A9.txt"]])
        self.assertEqual(P.commandes(a("x"), deux), [["x", *deux]])           # sans code : ajouté à la fin
        self.assertEqual(P.commandes(a("x --f=%f %% 50%% %c %k %i %d %m"), deux[:1]),
                         [["x", "--f=/d/a b.txt", "%", "50%", "Mon appli", "/a/b.desktop", "--icon", "ico"]])
        self.assertEqual(P.commandes(a("x %%f"), deux[:1]), [["x", "%f", deux[0]]])
        self.assertEqual(P.commandes(a("x -o %u"), []), [["x", "-o"]])

    def test_exec_qui_passe_par_un_shell_refuse(self):
        for e in ('sh -c "cat %f"', '/usr/bin/bash -c "x \'%F\'"', 'env bash -c "x %u"', 'bash -lc "cat %f"', "sh -c %f",
                  'sh -e -c "cat %f"', 'flatpak run --command=sh org.x -c "cat %f"', 'nice /bin/sh -c "cat %f"'):
            with self.assertRaises(P.LancementImpossible, msg=e):
                P.commandes({"exec": e, "name": "x"}, ["/d/a"])
        # le nom arrive ici comme paramètre, pas comme code : sans danger
        self.assertEqual(P.commandes({"exec": 'sh -c "cat \\"\\$1\\"" -- %f'}, ["/d/a b"]), [["sh", "-c", 'cat "$1"', "--", "/d/a b"]])

    def test_nom_non_utf8(self):
        nom = os.fsdecode(b"/d/\xff.txt")
        self.assertEqual(P.adresse(nom), "file:///d/%FF.txt")


class OuvrirAvec(Base):
    def ids(self, f, toutes=False):
        return [a["id"] for a in P.applis_pour(str(f), toutes)]

    def test_noms_hostiles_arrivent_intacts(self):
        self.appli("note")
        self.appli("adresse", f'"{self.outil}" %u')
        for i, nom in enumerate(HOSTILES):
            f = self.docs / nom
            f.write_text("x")
            P.ouvrir_avec("note.desktop", [str(f)])
            self.assertEqual(self.notes(2 * i + 1)[-1][0], [str(f)], nom)
            P.ouvrir_avec("adresse.desktop", [str(f)])
            uri = self.notes(2 * i + 2)[-1][0]
            self.assertEqual(len(uri), 1)
            self.assertEqual(os.fsdecode(unquote_to_bytes(uri[0].removeprefix("file://"))), str(f))
        self.assertEqual(sorted(p.name for p in self.docs.iterdir()), sorted(HOSTILES), "rien n'a été exécuté")
        self.assertEqual(self.notes()[0][1], str(self.docs))

    def test_nom_de_fichier_jamais_execute_par_une_appli_a_shell(self):
        self.appli("connexion", 'bash -lc "cat %f"')            # options regroupées : le nom devenait du code
        f = self.docs / "x;touch PIEGE"
        f.write_text("x")
        with self.assertRaises(P.LancementImpossible):
            P.ouvrir_avec("connexion.desktop", [str(f)])
        time.sleep(0.5)
        self.assertFalse((self.docs / "PIEGE").exists())

    def test_jamais_de_shell(self):
        self.appli("note")
        vus = []
        P.ouvrir_avec("note.desktop", [str(self.docs / "a")], popen=lambda cmd, **k: vus.append((cmd, k)))
        self.assertIsInstance(vus[0][0], list)
        self.assertFalse(vus[0][1].get("shell"))
        self.assertNotIn("shell=True", Path(P.__file__).read_text())
        self.appli("console", Terminal="true")
        P.ouvrir_avec("console.desktop", [str(self.docs / "a b")], popen=lambda cmd, **k: vus.append((cmd, k)))
        self.assertEqual(vus[1][0], ["konsole", "-e", str(self.outil), str(self.docs / "a b")])

    def test_pythonpath_de_fichiers_pas_transmis(self):
        self.appli("note")
        with mock.patch.dict(os.environ, PYTHONPATH=LIB):
            P.ouvrir_avec("note.desktop", [str(self.docs)])
        self.assertIsNone(self.notes()[0][2])

    def test_associations(self):
        f = self.docs / "a.py"
        f.write_text("x = 1\n")
        self.appli("editeur"); self.appli("python", MimeType="text/x-python;"); self.appli("autre", MimeType="image/png;")
        self.appli("cachee", NoDisplay="true"); self.appli("supprimee", Hidden="true")
        self.appli("gnome", OnlyShowIn="GNOME;"); self.appli("paskde", NotShowIn="KDE;")
        self.appli("absente", TryExec="/nulle/part/x")
        self.assertEqual(self.ids(f), ["python.desktop", "editeur.desktop"])           # le plus précis d'abord
        self.assertEqual(self.ids(f, True), ["python.desktop", "editeur.desktop", "autre.desktop"])
        (self.d / "xdg").mkdir(); (self.d / "cfg").mkdir()
        (self.d / "xdg/mimeapps.list").write_text("[Default Applications]\ntext/x-python=python.desktop;\n")
        (self.d / "cfg/mimeapps.list").write_text("[Default Applications]\ntext/x-python=inconnue.desktop;editeur.desktop;\n"
                                                  "[Added Associations]\ntext/x-python=autre.desktop;\n"
                                                  "[Removed Associations]\ntext/x-python=python.desktop;\n")
        r = P.applis_pour(str(f))
        self.assertEqual([(a["id"], a["defaut"]) for a in r], [("editeur.desktop", True), ("autre.desktop", False)])

    def test_masquee_dans_le_compte_et_sous_dossier(self):
        self.appli("editeur")
        self.appli("editeur", base=self.d / "maison/applications", Hidden="true")
        self.appli("okular", base=self.app / "kde")
        (self.docs / "a.txt").write_text("x")
        self.assertEqual(self.ids(self.docs / "a.txt"), ["kde-okular.desktop"])

    def test_nom_francais_et_fichier_abime(self):
        self.appli("x", **{"Name[fr]": "Éditeur\\sde texte"})
        (self.app / "casse.desktop").write_bytes(b"\xff\xfe[Desktop\x00")
        self.assertEqual([a["name"] for a in P.applis().values()], ["Éditeur de texte"])

    def test_programme_absent(self):
        self.appli("x", "/nulle/part/outil %f")
        with self.assertRaisesRegex(P.LancementImpossible, "introuvable"):
            P.ouvrir_avec("x.desktop", [str(self.docs)])
        with self.assertRaises(P.LancementImpossible):
            P.ouvrir_avec("../../x.desktop", [str(self.docs)])


class Programmes(Base):
    def fichier(self, nom, contenu, x):
        f = self.docs / nom
        f.write_bytes(contenu)
        f.chmod(0o755 if x else 0o644)
        return str(f)

    def test_nature(self):
        for nom, contenu, x, attendu in (
                ("script", b"#!/bin/sh\n", True, "programme"), ("script.sh", b"#!/bin/sh\n", False, ""),
                ("App.AppImage", b"\x7fELF\x02\x01", True, "programme"), ("a.desktop", b"[Desktop Entry]\n", False, "raccourci"),
                ("Cours.pdf", b"%PDF-1.7", True, ""), ("notes.txt", b"salut", True, ""),       # clé exFAT : tout est « x »
                ("Setup.EXE", b"MZ", False, "windows"), ("x.jar", b"PK\x03\x04", False, "java"), ("vide", b"", True, "")):
            self.assertEqual(P.nature(self.fichier(nom, contenu, x)), attendu, nom)
        (self.docs / "photo.jpg").symlink_to(self.docs / "a.desktop")       # déguisé par un lien
        self.assertEqual(P.nature(str(self.docs / "photo.jpg")), "raccourci")
        self.assertEqual(P.nature(str(self.docs)), "")
        self.assertEqual(P.nature("/nulle/part"), "")

    def test_lancer(self):
        P.lancer(str(self.outil))
        self.assertEqual(self.notes()[0][:2], [[], str(self.d)])
        r = self.appli("lien", f'"{self.outil}" --salut "deux mots" %U', base=self.docs)
        self.assertEqual(P.commande_de(str(r))[0], [str(self.outil), "--salut", "deux mots"])
        P.lancer(str(r))
        self.assertEqual(self.notes(2)[1][0], ["--salut", "deux mots"])
        with self.assertRaises(P.LancementImpossible):
            P.lancer(self.fichier("a.txt", b"x", False))
        with self.assertRaises(P.LancementImpossible):                      # ELF annoncé, mais abîmé
            P.lancer(self.fichier("faux", b"\x7fELF", True))


if __name__ == "__main__":
    unittest.main()
