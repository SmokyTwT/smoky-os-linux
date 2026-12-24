"""v1.25 : rappel « dernière sauvegarde : il y a N jours » : discret, rare, jamais en jeu ni en silence.
    python3 -m unittest discover -s tests/notify
"""
import importlib.util, json, os, shutil, sys, tempfile, unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_avis_repetes import NOTIFY


class Rappel(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        p = mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.d / "etat"), "XDG_CONFIG_HOME": str(self.d / "conf"),
                                         "XDG_RUNTIME_DIR": str(self.d)})
        p.start(); self.addCleanup(p.stop)
        self.t = 1000.0
        self.neuf()

    def neuf(self):
        spec = importlib.util.spec_from_file_location("smoky_notify", NOTIFY)
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)
        with mock.patch.object(self.m.time, "monotonic", lambda: self.t):
            self.r = self.m.RappelSauvegarde()

    def ecrire(self, ou, d):
        p = self.d / ou
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d))

    def il_y_a(self, jours, ou="etat/smoky/sauvegarde.json", cle="reussie"):
        q = datetime.now().astimezone() - timedelta(days=jours)
        self.ecrire(ou, {cle: {"quand": q.isoformat(timespec="seconds")}})

    def heures(self, n, occupe=False):
        """Une écriture de smokyd par minute pendant n heures ; rappels donnés."""
        dits = []
        for _ in range(n * 60):
            self.t += 60
            with mock.patch.object(self.m.time, "monotonic", lambda: self.t):
                if a := self.r.passer(lambda: occupe):
                    dits.append(a)
        return dits

    def test_trop_vieille_une_fois_par_semaine(self):
        self.il_y_a(20)
        self.assertEqual(self.heures(24), [(20, "tes applis")])
        self.neuf()                                                    # PC redémarré : déjà dit
        self.assertEqual(self.heures(24), [])
        self.il_y_a(8, "etat/smoky/sauvegarde-rappel.json", "rappel")
        self.assertEqual(len(self.heures(3)), 1)

    def test_rien_a_dire(self):
        self.assertEqual(self.heures(3), [])                           # jamais sauvegardé : Helper le montre, pas un avis
        self.il_y_a(14)
        self.assertEqual(self.heures(3), [])
        self.ecrire("etat/smoky/sauvegarde.json", {"reussie": {"quand": "?"}})
        self.assertEqual(self.heures(3), [])

    def test_attend_la_fin_du_jeu_ou_du_cours(self):
        self.il_y_a(20)
        self.assertEqual(self.heures(3, occupe=True), [])
        self.assertEqual(len(self.heures(2)), 1)

    def test_documents_seulement_s_ils_sont_choisis(self):
        self.il_y_a(1)
        self.il_y_a(40, "etat/smoky/sauvegarde-documents.json")
        self.assertEqual(self.heures(3), [])
        self.ecrire("conf/smoky/sauvegarde-documents.json", {"dossiers": ["images"]})
        self.assertEqual(self.heures(3), [(40, "tes documents")])

    def test_texte(self):
        with mock.patch.object(self.m, "notify", return_value="ouvrir") as avis, mock.patch.object(self.m.subprocess, "Popen") as p:
            self.m.rappeler_sauvegarde((20, "tes documents"))
        self.assertEqual(avis.call_args[0][0], "Dernière sauvegarde : il y a 20 jours")
        self.assertEqual(avis.call_args[1]["urgency"], "low")
        self.assertEqual(p.call_args[0][0], ["smoky-helper", "--ouvrir", "sauvegarde"])


if __name__ == "__main__":
    unittest.main()
