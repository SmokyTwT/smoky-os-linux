"""SMOKY CAMPUS v1.12 : cache.json écrit de façon sûre (fsync, droits 0600, copie .bak relue si le fichier est
abîmé) sans changer son format : la v1.11 (retour arrière ostree) le relit tel quel, et la v1.12 relit le sien.
    python3 -m unittest discover -s tests/campus
"""
import json, os, stat, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, os.environ.get("SMOKY_CAMPUS_LIB", str(HERE.parents[1] / "system/usr/lib/smoky-campus")))
from smoky_campus import store  # noqa: E402

DONNEES = {"site": "https://moodle.exemple.fr", "fetched": 1, "user": "Étudiant", "userid": 7, "sitename": "Moodle",
           "courses": [{"id": 11, "fullname": "Cours"}], "contents": {}, "grades": {}, "assignments": []}


def lecture_v111(path):
    """Ce que fait Cache.__init__ en v1.11 : json.loads du fichier entier, {} si illisible."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


class CacheSur(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.f = Path(self.tmp.name) / "smoky-campus" / "cache.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_format_inchange_relu_par_la_v111(self):
        c = store.Cache(self.f)
        c.data = dict(DONNEES)
        c.save()
        self.assertEqual(lecture_v111(self.f), DONNEES)
        self.assertEqual(stat.S_IMODE(self.f.stat().st_mode), 0o600)

    def test_fichier_de_la_v111_relu(self):
        # écrit par la v1.11 (cache.tmp puis renommage, droits par défaut) : relu tel quel, puis réécrit en sûr
        self.f.parent.mkdir(parents=True)
        self.f.write_text(json.dumps(DONNEES, ensure_ascii=False))
        (self.f.parent / "cache.tmp").write_text("{")                       # reste d'une v1.11 interrompue
        c = store.Cache(self.f)
        self.assertEqual(c.data, DONNEES)
        c.data["user"] = "Autre"
        c.save()
        self.assertEqual(json.loads((self.f.parent / "cache.json.bak").read_text()), DONNEES)
        c.clear()
        self.assertEqual(list(self.f.parent.iterdir()), [])                 # déconnexion : rien ne reste

    def test_fichier_abime_relu_depuis_bak(self):
        c = store.Cache(self.f)
        c.data = dict(DONNEES)
        c.save()
        c.data["fetched"] = 2
        c.save()
        self.f.write_text('{"site": "https://moodle.exemple.fr", "cour')     # coupure pendant une écriture
        self.assertEqual(store.Cache(self.f).data["fetched"], 1)
        c2 = store.Cache(self.f)
        c2.save()                                                            # le fichier abîmé ne remplace pas le .bak
        self.assertEqual(json.loads((self.f.parent / "cache.json.bak").read_text())["fetched"], 1)
        self.assertEqual(sorted(p.name for p in self.f.parent.iterdir()), ["cache.json", "cache.json.bak"])

    def test_rien_ou_illisible(self):
        self.assertEqual(store.Cache(self.f).data, {})
        self.f.parent.mkdir(parents=True)
        self.f.write_text("[1, 2]")                                          # pas un objet : ignoré
        self.assertEqual(store.Cache(self.f).data, {})


if __name__ == "__main__":
    unittest.main()
