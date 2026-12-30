"""L'aide commune tests/composants.py : une appli lancée depuis une copie du dépôt charge les composants de cette copie,
même si /usr/lib/smoky-ui mène ailleurs ; dans l'image installée, rien n'est posé."""
import shutil, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import composants  # noqa: E402


class Aide(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d)

    def test_image_installee_rien_n_est_pose(self):
        env = {}
        self.assertEqual(composants.poser(self.d / "absent", env), composants.INSTALLE)
        self.assertEqual(env, {})

    def test_copie_du_depot_et_choix_deja_fait(self):
        copie = self.d / "qml"
        (copie / "Smoky").mkdir(parents=True)
        (copie / "Smoky/qmldir").write_text("module Smoky\n")
        env = {}
        self.assertEqual(composants.poser(copie, env), copie)
        self.assertEqual(env, {"SMOKY_QML_DIR": str(copie)})
        self.assertEqual(composants.poser(composants.ATTENDU, env), copie)     # une valeur déjà choisie est gardée

    def test_une_appli_charge_la_copie_choisie(self):
        """Vraie appli, deux copies des composants : c'est bien le dossier posé qui est chargé, trace de Qt à l'appui."""
        # plus aucune appli en QML dans le système : l'ancien Campus, gardé avec ses tests
        ici = Path(__file__).resolve().parents[1]
        lib = f'{ici / "campus/anciens"}:{composants.ATTENDU.resolve().parent}'      # et smoky_ui, à côté des composants
        appli = ["-m", "smoky_campus.app"]
        for nom in ("une", "autre"):
            copie = self.d / nom / "qml"
            shutil.copytree(composants.ATTENDU, copie)
            env = dict(composants.os.environ)
            env.pop("SMOKY_QML_DIR", None)
            composants.poser(copie, env)
            with self.subTest(copie=nom):
                lu = composants.charge("CAMPUS", appli, env, PYTHONPATH=lib)
                if lu is None:
                    self.skipTest("ce Qt ne donne pas la trace des imports")
                self.assertEqual(lu, copie.resolve())


if __name__ == "__main__":
    unittest.main()
