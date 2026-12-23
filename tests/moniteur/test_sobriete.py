"""SMOKY Moniteur sobre (v1.13) : il ne garde plus la RTX éveillée et ne relève rien quand sa fenêtre n'est pas vue.

Avant : nvidia-smi à chaque relevé (1 s) dès que la RTX était éveillée. Mesuré sur le Z13 (v1.10) : la carte s'endort
≈ 15 s après la dernière question ; le Moniteur ouvert la gardait donc éveillée (D0 au repos : 4,4 W, v1.03). Et le
minuteur d'une seconde tournait aussi fenêtre réduite (lecture de tout /proc chaque seconde pour rien).
Faux /sys, faux state.json, faux nvidia-smi qui note ses appels, horloge simulée.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/moniteur
"""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_moniteur import LIB, ROOT, ecrire, faux_z13  # noqa: E402
from test_ergonomie import DEFAUTS, FONTS, MINI  # noqa: E402

RTX = "/sys/bus/pci/devices/0000:01:00.0/power/runtime_status"


class Horloge:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FauxNvidia(unittest.TestCase):
    """Faux Z13 + faux nvidia-smi : `self.appels()` = les questions posées, `self.charge(n)` = ce qu'il répond."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        faux_z13(self.d, rtx="active")
        self.journal = self.d / "appels"
        self.sortie = self.d / "sortie"
        self.charge(0)
        self.smi = self.d / "nvidia-smi"
        self.smi.write_text(f"#!/bin/sh\necho \"$*\" >> '{self.journal}'\ncat '{self.sortie}'\n")
        self.smi.chmod(0o755)
        self._env = {k: os.environ.get(k) for k in ("SMOKY_RACINE", "SMOKY_NVIDIA_SMI")}
        os.environ.update(SMOKY_RACINE=str(self.d), SMOKY_NVIDIA_SMI=str(self.smi))
        for m in [m for m in sys.modules if m.startswith("smoky_moniteur")]:
            del sys.modules[m]
        sys.path.insert(0, LIB)
        from smoky_moniteur import core
        self.core = core
        self.horloge = Horloge()
        self.m = core.Moniteur(horloge=self.horloge)

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def charge(self, pourcent):
        self.sortie.write_text(f"{pourcent}, 52, 9.50\n")

    def etat(self, valeur):
        ecrire(self.d, RTX, valeur)

    def appels(self):
        return self.journal.read_text().splitlines() if self.journal.exists() else []

    def rtx(self, avance=0.0):
        self.horloge.t += avance
        return [c for c in self.m.releve()["cartes"] if "RTX" in c["nom"]][0]


class RtxJamaisGardeeEveillee(FauxNvidia):
    def test_endormie_aucune_commande(self):
        for etat in ("suspended", "suspending", "resuming", "error"):
            self.etat(etat)
            for _ in range(5):
                carte = self.rtx(1)
                self.assertFalse(carte["eveillee"])
                self.assertNotIn("charge", carte)
        self.assertEqual(self.appels(), [], "nvidia-smi lancé alors que la carte dormait")

    def test_eveillee_au_repos_relue_toutes_les_30_s(self):
        carte = self.rtx()
        self.assertEqual(len(self.appels()), 1)
        self.assertEqual(self.appels()[0].split()[:2], ["-i", "00000000:01:00.0"])    # cette carte seule
        self.assertEqual((carte["charge"], carte["degres"], carte["watts"], carte["repos"]), (0, 52, 9.5, True))
        for _ in range(29):                              # 29 relevés d'une seconde : aucune nouvelle question
            carte = self.rtx(1)
            self.assertEqual(carte["degres"], 52)        # dernières valeurs gardées
        self.assertEqual(len(self.appels()), 1)
        self.rtx(1)                                      # 30 s après la première question
        self.assertEqual(len(self.appels()), 2)

    def test_en_jeu_relue_toutes_les_2_5_s(self):
        self.charge(87)
        carte = self.rtx()
        self.assertFalse(carte["repos"])
        self.rtx(1); self.rtx(1)
        self.assertEqual(len(self.appels()), 1)
        self.rtx(0.5)
        self.assertEqual(len(self.appels()), 2)

    def test_rendormie_puis_reveillee(self):
        self.rtx()
        self.etat("suspended")
        carte = self.rtx(1)
        self.assertNotIn("degres", carte)                # rien de périmé affiché pendant la veille
        self.etat("active")
        self.charge(40)
        carte = self.rtx(1)                              # réveillée par un jeu : question tout de suite
        self.assertEqual((len(self.appels()), carte["charge"]), (2, 40))

    def test_nvidia_smi_en_echec_pas_de_rafale(self):
        self.sortie.write_text("NVIDIA-SMI has failed\n")
        carte = self.rtx()
        self.assertNotIn("charge", carte)
        for _ in range(10):
            self.rtx(1)
        self.assertEqual(len(self.appels()), 1)

    def test_texte(self):
        self.charge(12)
        self.assertIn("RTX (NVIDIA) : réveillée · 12 % · 52 °C", self.core.texte(self.m.releve()))


class PauseFenetreCachee(FauxNvidia):
    """Le minuteur s'arrête quand la fenêtre est cachée, réduite ou non exposée, et repart à son retour."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtGui import QGuiApplication
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def compteur(self):
        moniteur = self.m
        compte = {"releves": 0, "repartir": 0}
        vrai_releve, vrai_repartir = moniteur.releve, moniteur.repartir

        def releve(processus=True):
            compte["releves"] += 1
            return vrai_releve(processus)

        def repartir():
            compte["repartir"] += 1
            vrai_repartir()
        moniteur.releve, moniteur.repartir = releve, repartir
        return compte

    def attendre(self, ms):
        from PySide6.QtCore import QDeadlineTimer, QEventLoop
        fin = QDeadlineTimer(ms)
        while not fin.hasExpired():
            self.app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)

    def test_cachee_puis_reduite_puis_revue(self):
        from PySide6.QtGui import QWindow
        sys.path.insert(0, LIB)
        from smoky_moniteur.app import build_backend
        compte = self.compteur()
        mon = build_backend()(40, coeur=self.m)
        f = QWindow()
        f.resize(400, 300)
        f.show()
        mon.suivre(f)
        self.attendre(300)
        self.assertTrue(mon.actif)
        self.assertGreater(compte["releves"], 2)

        f.hide()
        self.assertFalse(mon.actif)
        avant = compte["releves"]
        self.attendre(300)
        self.assertEqual(compte["releves"], avant, "relevés fenêtre cachée")

        repartis = compte["repartir"]
        f.show()
        self.attendre(200)
        self.assertTrue(mon.actif)
        self.assertEqual(compte["repartir"], repartis + 1)   # courbes et écarts repartent de maintenant
        self.assertGreater(compte["releves"], avant)

        f.showMinimized()
        self.assertFalse(mon.actif)
        avant = compte["releves"]
        self.attendre(300)
        self.assertEqual(compte["releves"], avant, "relevés fenêtre réduite")
        f.showNormal()
        self.assertTrue(mon.actif)
        f.close()

    def test_non_exposee(self):
        """Sous Wayland, une fenêtre sur un autre bureau ou suspendue par KWin reste « visible » mais n'est plus
        exposée : Qt envoie un événement Expose et isExposed() rend False."""
        from PySide6.QtCore import QCoreApplication, QEvent, QObject, Signal
        from PySide6.QtGui import QWindow
        sys.path.insert(0, LIB)
        from smoky_moniteur.app import build_backend

        class FausseFenetre(QObject):
            visibilityChanged = Signal(QWindow.Visibility)
            expose = True

            def isExposed(self):
                return self.expose

            def visibility(self):
                return QWindow.Visibility.Windowed

        compte = self.compteur()
        mon = build_backend()(40, coeur=self.m)
        f = FausseFenetre()
        mon.suivre(f)
        self.assertTrue(mon.actif)
        f.expose = False
        QCoreApplication.sendEvent(f, QEvent(QEvent.Type.Expose))
        self.assertFalse(mon.actif)
        avant = compte["releves"]
        self.attendre(250)
        self.assertEqual(compte["releves"], avant)
        f.expose = True
        QCoreApplication.sendEvent(f, QEvent(QEvent.Type.Expose))
        self.assertTrue(mon.actif)

    def test_repartir_vide_les_courbes(self):
        for _ in range(5):
            self.rtx(1)
        self.m.repartir()
        r = self.m.releve()
        self.assertEqual(len(r["histo"]["cpu"]), 1)


class FenetreRtxAuRepos(FauxNvidia):
    """L'appli entière, RTX éveillée au repos : une seule question en 2 s, et rien de coupé (note la plus longue)."""

    def ouvrir(self, largeur, police):
        shot = Path(os.environ.get("SMOKY_MONITEUR_CAPTURE_RTX", self.d / "m.png"))
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=LIB, HOME=str(self.d),
                   SMOKY_MONITEUR_SCREENSHOT=str(shot), SMOKY_MONITEUR_DELAY="2200", SMOKY_MONITEUR_WIDTH=str(largeur),
                   SMOKY_POLICE=police, **FONTS)
        qml = ROOT / "system/usr/lib/smoky-ui/qml"
        if qml.is_dir():
            env["SMOKY_QML_DIR"] = str(qml)
        r = subprocess.run([sys.executable, "-m", "smoky_moniteur.app"], env=env, capture_output=True, text=True, timeout=60)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        self.assertEqual([l for l in r.stderr.splitlines() if "main.qml" in l], [])
        return [l for l in r.stderr.splitlines() if l.startswith(DEFAUTS)]

    def test_une_question_et_zero_defaut(self):
        for largeur, police in ((MINI, "maquette"), (1180, "classique")):
            with self.subTest(largeur=largeur, police=police):
                self.journal.unlink(missing_ok=True)
                self.assertEqual(self.ouvrir(largeur, police), [])
                self.assertEqual(len(self.appels()), 1, self.appels())   # 2 relevés, la carte au repos : 1 question

    def test_endormie_zero_question(self):
        self.etat("suspended")
        self.assertEqual(self.ouvrir(MINI, "classique"), [])
        self.assertEqual(self.appels(), [])


if __name__ == "__main__":
    unittest.main()
