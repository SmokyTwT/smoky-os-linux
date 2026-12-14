"""Fenêtre « XG Mobile détecté » (smoky_xg.py), avec un faux smokyd sur un vrai socket.
    QT_QPA_PLATFORM=offscreen python3 -m unittest tests/notify/test_xg.py
"""
import os, socket, subprocess, sys, tempfile, threading, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = Path(os.environ.get("SMOKY_HELPER_DIR", ROOT / "system/usr/libexec/smoky-helper"))
XG = DIR / "smoky_xg.py"


class FauxSmokyd(threading.Thread):
    def __init__(self, run, reponse):
        super().__init__(daemon=True)
        self.recu = []
        self.reponse = reponse
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.bind(str(run / "control.sock"))
        self.s.listen(2)
        self.s.settimeout(30)

    def run(self):
        try:
            c, _ = self.s.accept()
        except OSError:
            return
        with c:
            self.recu.append(c.makefile().readline().strip())
            c.sendall((self.reponse + "\n").encode())


def lancer(tmp, **env):
    e = dict(os.environ, QT_QPA_PLATFORM="offscreen", SMOKY_RUN_DIR=str(tmp), XDG_CONFIG_HOME=str(tmp),
             SMOKY_POLICE="classique", SMOKY_XG_REBOOT="true", **env)
    qml = ROOT / "system/usr/lib/smoky-ui/qml"
    if qml.is_dir():
        e["SMOKY_QML_DIR"] = str(qml)
        e["SMOKY_FONTS_DIR"] = str(ROOT / "system/usr/share/fonts/smoky")
    return subprocess.run([sys.executable, str(XG)], env=e, capture_output=True, text=True, timeout=90)


def erreurs_qml(r):
    return [l for l in r.stderr.splitlines() if "xg.qml" in l and ("Error" in l or "Type" in l or "Reference" in l)]


class Fenetre(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_question_affichee(self):
        shot = self.tmp / "q.png"
        r = lancer(self.tmp, SMOKY_XG_SCREENSHOT=str(shot))
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertTrue(shot.is_file())
        self.assertEqual(erreurs_qml(r), [], r.stderr[-1500:])

    def test_beast_envoie_gpu_xg_puis_pret(self):
        faux = FauxSmokyd(self.tmp, "ok gpu xg (au prochain redémarrage)")
        faux.start()
        shot = self.tmp / "pret.png"
        r = lancer(self.tmp, SMOKY_XG_CLIC="beast", SMOKY_XG_SCREENSHOT=str(shot))
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertEqual(faux.recu, ["gpu xg"])
        self.assertEqual(r.stdout.strip(), "beast")
        self.assertEqual(erreurs_qml(r), [])

    def test_erreur_de_smokyd_affichee(self):
        faux = FauxSmokyd(self.tmp, "err XG Mobile non branché : branche-le et ferme le verrou du câble")
        faux.start()
        shot = self.tmp / "err.png"
        r = lancer(self.tmp, SMOKY_XG_CLIC="beast", SMOKY_XG_SCREENSHOT=str(shot))
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertEqual(faux.recu, ["gpu xg"])

    def test_plus_tard_ne_touche_a_rien(self):
        faux = FauxSmokyd(self.tmp, "ok")
        faux.start()
        r = lancer(self.tmp, SMOKY_XG_CLIC="plus-tard")
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertEqual(r.stdout.strip(), "plus-tard")
        self.assertEqual(faux.recu, [])


class Repli(unittest.TestCase):
    """Sans fenêtre possible, smoky-notify garde la notification classique."""
    def test_fenetre_absente(self):
        sys.path.insert(0, str(DIR))
        os.environ["SMOKY_XG_FENETRE"] = "/nulle/part.py"
        import importlib, smoky_notify
        importlib.reload(smoky_notify)
        self.assertFalse(smoky_notify.fenetre_beast())


if __name__ == "__main__":
    unittest.main()
