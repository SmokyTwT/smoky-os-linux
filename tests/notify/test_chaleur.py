"""Alerte « Le ventilateur ne tourne pas » : utile, rare, jamais pour ce qui est normal sur le Z13 (mesures v0.87 à v0.90).
    python3 -m unittest discover -s tests/notify
"""
import importlib.util, os, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_avis_repetes import NOTIFY, Scene


def capteurs(racine, cpu, gpu=0, label="cpu_fan", nom="asus"):
    d = racine / "sys/class/hwmon/hwmon5"
    d.mkdir(parents=True, exist_ok=True)
    for f, v in (("name", nom), ("fan1_label", label), ("fan1_input", cpu), ("fan2_label", "gpu_fan"), ("fan2_input", gpu)):
        (d / f).write_text(f"{v}\n")


class Regle(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        p = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.d), "SMOKY_SYSFS_ROOT": str(self.d)})
        p.start(); self.addCleanup(p.stop)
        self.t = 1000.0
        self.n = 0
        self.neuf()
        capteurs(self.d, 0)

    def neuf(self):
        """smoky-notify (re)lancé."""
        spec = importlib.util.spec_from_file_location("smoky_notify", NOTIFY)
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)
        self.c = self.m.Chaleur(self.m.Avis())

    def pendant(self, secondes, temp, fans="auto", courbes=True, pas=3):
        """smokyd écrit toutes les `pas` secondes ; nombre d'alertes."""
        alertes = 0
        for _ in range(int(secondes / pas)):
            self.t += pas; self.n += 1
            st = {"time": self.n, "cpu_temp_c": temp, "helper": {"fans": fans, "fan_curves": courbes}}
            with mock.patch.object(self.m.time, "monotonic", lambda: self.t):
                alertes += self.c.passer(st)
        return alertes

    def test_arrete_et_tres_chaud_une_fois_par_episode(self):
        self.assertEqual(self.pendant(57, 91), 0)
        self.assertEqual(self.pendant(9, 91), 1)
        self.assertEqual(self.pendant(1800, 95), 0)
        self.neuf()                                         # service relancé : déjà dit
        self.assertEqual(self.pendant(300, 95), 0)
        self.assertEqual(self.pendant(30, 72) + self.pendant(300, 90), 0)       # même épisode
        self.assertEqual(self.pendant(30, 50) + self.pendant(120, 90), 1)       # refroidi, puis de nouveau

    def test_pointe_normale_ventilateur_lance(self):
        capteurs(self.d, 6600)
        self.assertEqual(self.pendant(3600, 96), 0)

    def test_demarrage_du_ventilateur(self):
        """Mesuré : il atteint son maximum en 12 à 31 s."""
        self.assertEqual(self.pendant(30, 94), 0)
        capteurs(self.d, 3000)
        self.assertEqual(self.pendant(600, 94), 0)

    def test_gpu_fan_a_zero_est_normal(self):
        capteurs(self.d, 5300, gpu=0)
        self.assertEqual(self.pendant(600, 96), 0)

    def test_silencieux_et_tiede_ou_courbe_usine(self):
        self.assertEqual(self.pendant(3600, 79), 0)
        self.assertEqual(self.pendant(3600, 92, fans="usine"), 0)
        self.assertEqual(self.pendant(3600, 92, courbes=False), 0)

    def test_capteur_absent_ou_inconnu(self):
        for cas in (dict(cpu="", label="cpu_fan"), dict(cpu=0, label="gpu_fan"), dict(cpu=0, nom="autre")):
            capteurs(self.d, **cas)
            self.assertEqual(self.pendant(300, 95), 0, cas)
        shutil.rmtree(self.d / "sys")
        self.assertEqual(self.pendant(300, 95), 0)

    def test_etat_perime_ou_veille(self):
        """smokyd arrêté (même état relu) ou PC en veille : le temps passé ne compte pas."""
        self.pendant(30, 95)
        st = {"time": self.n, "cpu_temp_c": 95, "helper": {"fans": "auto", "fan_curves": True}}
        with mock.patch.object(self.m.time, "monotonic", lambda: self.t + 900):
            self.assertFalse(self.c.passer(st))
        self.t += 900
        self.assertEqual(self.pendant(57, 95), 0)
        self.assertEqual(self.pendant(9, 95), 1)

    def test_etat_incomplet(self):
        for st in ({}, {"time": 1}, {"time": 2, "cpu_temp_c": None}, {"time": 3, "cpu_temp_c": 95}, {"time": 4, "cpu_temp_c": 95, "helper": None}):
            self.assertFalse(self.c.passer(st))

    def test_ventilateur_relu_rarement_quand_il_tourne(self):
        capteurs(self.d, 5000)
        with mock.patch.object(self.m, "ventilateur_cpu", return_value=5000) as lu:
            self.pendant(300, 90)
            self.assertLessEqual(lu.call_count, 11)
            self.pendant(300, 70)
            self.assertLessEqual(lu.call_count, 11)


class Service(unittest.TestCase):
    def test_alerte_critique_avec_bouton(self):
        """Le vrai service, une minute ramenée à presque rien."""
        s = Scene()
        self.addCleanup(s.arreter)
        s.env["SMOKY_SYSFS_ROOT"] = str(s.d)
        capteurs(s.d, 0)
        s.faux("notify-send", "echo helper")
        lanceur = s.d / "lancer.py"
        lanceur.write_text(f"import sys; sys.path.insert(0, {str(Path(NOTIFY).parent)!r})\n"
                           "import smoky_notify as m\nm.Chaleur.DUREE = 0.3\nm.main()\n")
        s.etat()
        with mock.patch(f"{Scene.__module__}.NOTIFY", str(lanceur)):
            s.demarrer()
        for _ in range(8):
            s.etat(cpu_temp_c=91, helper={"fans": "auto", "fan_curves": True})
        s.attendre(lambda: s.appels("smoky-helper")); s.calme()
        self.assertEqual(len(s.avis("Le ventilateur ne tourne pas")), 1)
        self.assertIn("-u critical", s.avis("Le ventilateur")[0])
        self.assertIn("91 °C", s.avis("Le ventilateur")[0])
        self.assertEqual(s.appels("smoky-helper"), ["smoky-helper --ouvrir ventilateurs"])


if __name__ == "__main__":
    unittest.main()
