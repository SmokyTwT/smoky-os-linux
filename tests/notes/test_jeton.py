"""« Annoter dans Notes » alors que Notes est ouvert : le jeton d'activation Wayland du lancement arrive jusqu'à la fenêtre,
avec le PDF, sert une fois, et n'est écrit nulle part. Que KWin mette vraiment la fenêtre devant se voit sur le Z13.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import os, subprocess, sys, unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import etat_a_part  # noqa: E402,F401
LIB = os.environ.get("SMOKY_NOTES_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-notes"))
sys.path.insert(0, LIB)
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
from smoky_notes import devant, main as principal  # noqa: E402

# Le second lancement de Notes, jusqu'à l'envoi : il s'arrête là puisqu'une fenêtre est déjà ouverte.
SECOND = """
import sys
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QCoreApplication
app = QCoreApplication(sys.argv)
from smoky_notes import main as principal
message = principal.avec_pdf(principal._smoky_ui("ouvrir").message(""), sys.argv[3])
sys.exit(principal.single_instance(sys.argv[2], message) is not None)
"""


class Fenetre:
    def __init__(self):
        self.vus = []

    def isVisible(self):
        return True

    def raise_(self):
        pass

    def activateWindow(self):
        self.vus.append(os.environ.get("XDG_ACTIVATION_TOKEN"))      # ce que Qt donnera à KWin


class Jeton(unittest.TestCase):
    def ouvrir(self, jeton):
        """Lance le second processus avec ce jeton ; renvoie (jetons donnés à Qt, PDF reçus)."""
        fenetre, pdf, cle = Fenetre(), [], f"notes-essai-{os.getpid()}"
        env = {k: v for k, v in os.environ.items() if k not in ("SMOKY_MULTI_INSTANCE", "XDG_ACTIVATION_TOKEN")}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(devant, "bientot") as self.kwin:
            serveur = principal.single_instance(cle)
            self.addCleanup(serveur.close)
            principal.wake_on(serveur, fenetre, lambda e: self.fail(e), pdf.append)
            p = subprocess.Popen([sys.executable, "-c", SECOND, LIB, cle, "/cours/Été 1.pdf"], stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, env={**env, "XDG_ACTIVATION_TOKEN": jeton})
            for _ in range(1000):
                if pdf:
                    break
                QTest.qWait(10)
            sortie = p.communicate(timeout=20)[0]
            self.assertNotIn("XDG_ACTIVATION_TOKEN", os.environ)     # pas pour les programmes lancés ensuite
            serveur.close()
        self.assertEqual((p.returncode, sortie), (0, ""))
        return fenetre.vus, pdf

    def test_du_lanceur_a_la_fenetre(self):
        jeton = "kwin-4b1f-7"
        with mock.patch("builtins.print") as dit, mock.patch("os.write") as ecrit:
            self.assertEqual(self.ouvrir(jeton), ([jeton], ["/cours/Été 1.pdf"]))
        self.assertFalse(self.kwin.called)                  # le jeton suffit
        self.assertNotIn(jeton, repr(dit.mock_calls) + repr(ecrit.mock_calls))

    def test_jeton_douteux_ignore_le_pdf_s_ouvre(self):
        for jeton in ("", "x" * 257, "deux mots", "ligne\nde plus", "é"):
            with self.subTest(jeton=jeton[:12]):
                self.assertEqual(self.ouvrir(jeton), ([None], ["/cours/Été 1.pdf"]))
                self.assertEqual(self.kwin.call_count, 1)

    def test_fichiers_ne_donne_pas_son_propre_jeton(self):
        """Celui qui a lancé Fichiers est déjà utilisé : le transmettre fait demander l'attention au lieu de passer devant."""
        lib = Path(LIB).parent / "smoky-fichiers"
        if not lib.is_dir():
            self.skipTest("SMOKY Fichiers absent d'ici")
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from smoky_fichiers import applis; "
                            "e = applis.environnement(); print('XDG_ACTIVATION_TOKEN' in e, e['TEMOIN'])", str(lib)],
                           capture_output=True, text=True, env={**os.environ, "XDG_ACTIVATION_TOKEN": "vieux", "TEMOIN": "1"})
        self.assertEqual(r.stdout.split(), ["False", "1"], r.stderr[-500:])


# Faux KWin : ses réponses sont celles d'un vrai (5.27.11, écran virtuel), relues par « busctl --json=short ».
BUSCTL = """#!/bin/sh
echo "$@" >> "$JOURNAL"
case "$*" in
  *" Match s smoky-notes") cat "$REPONSE" ;;
  *"getWindowInfo s {n}") echo '{"type":"a{sv}","data":[{"caption":{"type":"s","data":"SMOKY NOTES"},"desktopFile":{"type":"s","data":"smoky-notes"}}]}' ;;
  *"getWindowInfo s {k}") echo '{"type":"a{sv}","data":[{"caption":{"type":"s","data":"smoky-notes"},"desktopFile":{"type":"s","data":"org.kde.konsole"}}]}' ;;
  *" Run ss "*) echo '{"type":"","data":[]}' ;;
  *) exit 1 ;;
esac
"""


class KWin(unittest.TestCase):
    def activer(self, *trouves, reponse=None):
        import json, tempfile
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "busctl").write_text(BUSCTL)
            (d / "busctl").chmod(0o755)
            (d / "journal").touch()
            (d / "reponse").write_text(reponse if reponse is not None else json.dumps({"type": "a(sssida{sv})", "data": [
                [[i, "SMOKY NOTES", "smoky-notes", 100, 0.8, {"subtext": {"type": "s", "data": "…"}}] for i in trouves]]}))
            with mock.patch.dict(os.environ, PATH=f"{t}:{os.environ['PATH']}", JOURNAL=str(d / "journal"), REPONSE=str(d / "reponse")):
                fait = devant.activer()
            return fait, [l.split("Run ss ")[1].strip() for l in (d / "journal").read_text().splitlines() if "Run ss" in l]

    def test_seule_la_fenetre_de_notes_est_activee(self):
        """Un terminal nommé « smoky-notes », l'action « fermer » (1_) et un bureau (8_) ne sont jamais touchés."""
        self.assertEqual(self.activer("8_bureau", "1_{n}", "0_{k}", "0_{n}", "0_{n}"), (True, ["0_{n}"]))
        self.assertEqual(self.activer("0_{k}"), (False, []))
        self.assertEqual(self.activer(), (False, []))

    def test_reponse_inattendue(self):
        for r in ("", "{", "[]", "null", '{"data": 3}', '{"data": [3]}', '{"data": [[[]]]}', '{"data": [[[5]]]}'):
            self.assertEqual(self.activer(reponse=r), (False, []), r)

    def test_sans_kwin_ni_busctl(self):
        with mock.patch.dict(os.environ, PATH="/nulle-part"):
            self.assertFalse(devant.activer())


if __name__ == "__main__":
    unittest.main()
