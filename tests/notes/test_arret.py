"""Fin de session (extinction à batterie critique, mise à jour, déconnexion) : rien de ce qui est écrit n'est perdu.
Plasma ferme d'abord les fenêtres (closeEvent), puis systemd arrête ce qui reste par SIGTERM.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/notes
"""
import json, os, signal, subprocess, sys, tempfile, unittest
from pathlib import Path

LIB = os.environ.get("SMOKY_NOTES_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-notes"))
# Le vrai main(), avec un trait à peine écrit : l'enregistrement différé est repoussé loin pour ne rien masquer.
PROGRAMME = """
import os, sys
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QInputDialog
from smoky_notes import main as p, model as m
voulu = sys.argv[2]
class Fenetre(p.NotesWindow):
    def __init__(self):
        super().__init__()
        self.save_timer.setInterval(60_000)
        QTimer.singleShot(200, self.ecrire)
    def ecrire(self):
        self.nb.pages[0].strokes.append(m.Stroke("stylo", "auto", 2.6, [(100 + 5 * i, 50, .5) for i in range(12)]))
        self.nb.pages[0].dirty = True
        self.schedule_save()
        if voulu == "fermer":
            self.close()
            return
        QTimer.singleShot(200, lambda: print("pret", flush=True))
        if voulu == "dialogue":
            QInputDialog.getText(self, "Nouveau cahier", "Nom :")
p.NotesWindow = Fenetre
sys.argv = ["smoky-notes"]
sys.exit(p.main())
"""


class Arret(unittest.TestCase):
    def lancer(self, voulu):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        d = Path(t.name)
        sys.path.insert(0, LIB)
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "SMOKY_MULTI_INSTANCE": "1", "SMOKY_NOTES_DIR": str(d / "notes"),
               "XDG_STATE_HOME": str(d / "etat"), "XDG_CONFIG_HOME": str(d / "config"), "HOME": str(d)}
        # un cahier existe déjà : la fenêtre s'ouvre dessus
        subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from smoky_notes import model as m; "
                        "m.Notebook.create('Maths').save()", LIB], env=env, check=True, timeout=60)
        p = subprocess.Popen([sys.executable, "-c", PROGRAMME, LIB, voulu], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(p.kill)
        if voulu != "fermer":
            self.assertEqual(p.stdout.readline().strip(), "pret")
            p.send_signal(signal.SIGTERM)
        _, err = p.communicate(timeout=30)
        traits = [len(json.loads(f.read_text())["strokes"]) for f in (d / "notes").glob("*/page-*.json")]
        self.assertEqual(sum(traits), 1, err)
        self.assertEqual(p.returncode, 0, err)

    def test_fenetre_fermee_par_plasma(self):
        self.lancer("fermer")

    def test_arret_par_systemd(self):
        self.lancer("sigterm")

    def test_arret_pendant_une_question_ouverte(self):
        self.lancer("dialogue")


if __name__ == "__main__":
    unittest.main()
