"""Tests du client Moodle de SMOKY CAMPUS contre un faux serveur Moodle."""
import base64, hashlib, os, stat, sys, tempfile, unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, os.environ.get("SMOKY_CAMPUS_LIB", str(HERE.parents[1] / "system/usr/lib/smoky-campus")))
import fake_moodle
from smoky_campus import moodle as md, store


class Client(unittest.TestCase):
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

    def tearDown(self):
        self.tmp.cleanup()

    def test_adresse_normalisee(self):
        self.assertEqual(md.normalize_site("moodle.univ.fr/login/index.php"), "https://moodle.univ.fr")
        self.assertEqual(md.normalize_site("https://ent.univ.fr/moodle/my/"), "https://ent.univ.fr/moodle")
        with self.assertRaises(md.MoodleError):
            md.normalize_site("http://moodle.univ.fr")          # non chiffré : refusé

    def test_parametres_moodle(self):
        self.assertEqual(md.flatten({"courseids": [7, 9], "x": True}), [("courseids[0]", "7"), ("courseids[1]", "9"), ("x", "1")])

    def test_connexion_mot_de_passe(self):
        m = md.Moodle(self.url)
        self.assertEqual(m.public_config()["typeoflogin"], 1)
        with self.assertRaises(md.AuthError):
            m.login("etudiant", "faux")
        self.assertEqual(m.login("etudiant", "secret"), fake_moodle.TOKEN)

    def test_retour_sso_signe(self):
        passport = "abc123"
        sig = hashlib.md5((self.url + passport).encode()).hexdigest()
        good = base64.b64encode(f"{sig}:::jetonSSO:::prive".encode()).decode()
        self.assertEqual(md.Moodle.parse_sso(f"smokycampus://token={good}", self.url, passport), "jetonSSO")
        bad = base64.b64encode(b"0000:::vole").decode()
        with self.assertRaises(md.AuthError):
            md.Moodle.parse_sso(f"smokycampus://token={bad}", self.url, passport)
        self.assertIn("passport=abc123", md.Moodle(self.url).sso_url(passport))

    def test_synchro_et_hors_ligne(self):
        m = md.Moodle(self.url, fake_moodle.TOKEN)
        cache = store.sync(m, store.Cache())
        self.assertEqual([c["fullname"] for c in cache.data["courses"]], ["Automatique L1", "Allemand"])
        self.assertEqual(cache.data["assignments"][0]["name"], "TD 1 à rendre")
        self.assertEqual(cache.data["grades"]["7"][0]["gradeitems"][0]["gradeformatted"], "14,50")
        again = store.Cache()                     # relu depuis le disque (mode hors ligne)
        self.assertEqual(again.data["user"], "Smoky Test")
        self.assertEqual(len(again.data["contents"]["7"]), 2)

    def test_telechargement(self):
        m = md.Moodle(self.url, fake_moodle.TOKEN)
        cache = store.sync(m, store.Cache())
        f = cache.data["contents"]["7"][0]["modules"][0]["contents"][0]
        dest = store.files_dir() / "Automatique L1" / f["filename"]
        m.download(f["fileurl"], dest)
        self.assertEqual(dest.read_bytes(), fake_moodle.PDF)
        self.assertFalse(any(dest.parent.glob("*.part")))
        with self.assertRaises(md.MoodleError):
            m.download("https://ailleurs.example/x.pdf", dest)      # hors Moodle : refusé

    def test_jeton_jamais_vers_un_site_qui_commence_pareil(self):
        # Audit v0.95 : « url.startswith(site) » laissait passer https://moodle.univ.fr.evil.example/…
        # et https://moodle.univ.fr@evil.example/… : le jeton serait parti chez un autre hôte.
        m = md.Moodle("https://moodle.univ.fr", "JETON")
        for piege in ("https://moodle.univ.fr.evil.example/pluginfile.php/1/x.pdf",
                      "https://moodle.univ.fr@evil.example/pluginfile.php/1/x.pdf",
                      "https://moodle.univ.fr:8443/pluginfile.php/1/x.pdf",
                      "http://moodle.univ.fr/pluginfile.php/1/x.pdf"):
            with self.subTest(url=piege), self.assertRaisesRegex(md.MoodleError, "hors de la Moodle"):
                m.download(piege, Path(self.tmp.name) / "x.pdf")          # refusé AVANT toute connexion
        m2 = md.Moodle("https://univ.fr/moodle", "JETON")
        with self.assertRaisesRegex(md.MoodleError, "hors de la Moodle"):
            m2.download("https://univ.fr/moodle-pirate/pluginfile.php/1/x.pdf", Path(self.tmp.name) / "x.pdf")
        self.assertTrue(m2.meme_site("https://univ.fr/moodle/pluginfile.php/1/x.pdf"))
        self.assertTrue(m.meme_site("https://MOODLE.univ.fr/webservice/pluginfile.php/1/x.pdf"))

    def test_jeton_refuse(self):
        m = md.Moodle(self.url, "mauvais")
        with self.assertRaises(md.AuthError):
            m.site_info()
        with self.assertRaises(md.MoodleError):
            m.download(self.url + "/webservice/pluginfile.php/11/x.pdf", Path(self.tmp.name) / "x.pdf")
        self.assertFalse((Path(self.tmp.name) / "x.pdf.part").exists())

    def test_trousseau(self):
        vault = Path(self.tmp.name) / "vault"
        fake = Path(self.tmp.name) / "secret-tool"
        fake.write_text(f"""#!/bin/sh
case "$1" in
  store) cat > {vault} ;;
  lookup) [ -f {vault} ] && cat {vault} ;;
  clear) rm -f {vault} ;;
esac
""")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        os.environ["SMOKY_SECRET_TOOL"] = str(fake)
        try:
            k = store.Keyring()
            self.assertTrue(k.store(self.url, "tok-secret"))
            self.assertEqual(k.lookup(self.url), "tok-secret")
            k.clear(self.url)
            self.assertIsNone(k.lookup(self.url))
            # Le jeton n'est jamais écrit dans les données de l'appli
            store.sync(md.Moodle(self.url, fake_moodle.TOKEN), store.Cache())
            self.assertNotIn(fake_moodle.TOKEN, (Path(os.environ["SMOKY_CAMPUS_DIR"]) / "cache.json").read_text())
        finally:
            os.environ.pop("SMOKY_SECRET_TOOL")

    def test_nom_de_fichier_sur(self):
        self.assertEqual(store.safe_name('Cours: "chap/1"?.pdf'), "Cours chap 1 .pdf")
        self.assertEqual(store.safe_name("../.."), "fichier")


if __name__ == "__main__":
    unittest.main()
