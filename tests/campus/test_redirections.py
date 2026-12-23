"""SMOKY CAMPUS : le jeton Moodle ne quitte jamais la Moodle par une redirection, ni le chiffrement (v1.20).

Le jeton est dans l'adresse d'un fichier (« …?token=… », imposé par Moodle) et bien des serveurs recopient l'adresse
entière quand ils redirigent : urllib suivait, et le jeton partait en clair ou chez quelqu'un d'autre.
    python3 -m unittest discover -s tests/campus
"""
import os, stat, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, os.environ.get("SMOKY_CAMPUS_LIB", str(HERE.parents[1] / "system/usr/lib/smoky-campus")))
from smoky_campus import moodle as md

JETON = "jeton0secret"


class Serveur(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.server.vues.append(self.path)
        vers = self.server.vers.pop(0) if self.server.vers else None
        self.send_response(302 if vers else 200)
        if vers:
            self.send_header("Location", vers.replace("{ADRESSE}", self.path))
        self.send_header("Content-Length", "0" if vers else "5")
        self.end_headers()
        if not vers:
            self.wfile.write(b"cours")

    do_POST = do_GET


class Redirections(unittest.TestCase):
    def serveur(self):
        s = ThreadingHTTPServer(("127.0.0.1", 0), Serveur)
        s.vues, s.vers = [], []
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (s.shutdown(), s.server_close()))
        return s, f"http://127.0.0.1:{s.server_port}"

    def setUp(self):
        self.srv, self.url = self.serveur()
        self.ailleurs, self.autre = self.serveur()
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dest = Path(t.name) / "cours.pdf"
        self.m = md.Moodle(self.url, JETON)

    def telecharger(self, *vers):
        self.srv.vers = list(vers)
        return self.m.download(self.url + "/pluginfile.php/1/cours.pdf", self.dest)

    def test_jeton_recopie_vers_un_autre_serveur(self):
        with self.assertRaisesRegex(md.MoodleError, "hors de la Moodle"):
            self.telecharger(self.autre + "{ADRESSE}")
        self.assertEqual(self.ailleurs.vues, [])
        self.assertFalse(list(self.dest.parent.iterdir()))

    def test_jeton_code_dans_l_adresse(self):
        with self.assertRaises(md.MoodleError):
            self.telecharger(self.autre + "/?retour=" + "".join(f"%{ord(c):02x}" for c in JETON))
        self.assertEqual(self.ailleurs.vues, [])

    def test_jamais_du_https_vers_le_http(self):
        self.m.site = "https://moodle.univ.example"            # la requête, elle, part vers le faux serveur
        self.srv.vers = [self.url + "/ailleurs"]
        import urllib.request
        with self.assertRaisesRegex(md.MoodleError, "non chiffrée"):
            self.m._ouvrir(urllib.request.Request(self.url + "/x")).close()
        self.assertEqual(self.srv.vues, ["/x"])

    def test_redirection_dans_la_moodle_suivie(self):
        self.assertEqual(self.telecharger("{ADRESSE}").read_bytes(), b"cours")

    def test_hebergeur_de_fichiers_sans_jeton_suivi(self):
        """Moodle peut ranger ses fichiers chez un hébergeur (adresse signée, sans le jeton)."""
        self.assertEqual(self.telecharger(self.autre + "/objet?signature=abc").read_bytes(), b"cours")
        self.assertEqual(self.ailleurs.vues, ["/objet?signature=abc"])

    def test_reponse_sans_fin(self):
        with mock.patch.object(md, "REPONSE_MAX", 3), self.assertRaisesRegex(md.MoodleError, "trop grosse"):
            self.m.site_info()


class ConnexionEnAttente(unittest.TestCase):
    def test_secret_jamais_lisible_par_d_autres(self):
        """Le « passport » signe le retour de connexion : 0600 dès la création, pas après."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtGui import QGuiApplication
        self.app = QGuiApplication.instance() or QGuiApplication([])
        from smoky_campus import app as ca
        ancien = os.umask(0o022)
        self.addCleanup(os.umask, ancien)
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, SMOKY_CAMPUS_DIR=t), \
                mock.patch.object(ca.QDesktopServices, "openUrl"), mock.patch.object(ca.os, "chmod"):
            ca.Backend().ssoStart("https://moodle.univ.example")
            self.assertEqual(stat.S_IMODE((Path(t) / "sso.json").stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
