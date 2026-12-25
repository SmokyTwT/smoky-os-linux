"""Helper : carte « Nouveautés » après une mise à jour.
    python3 tests/lancer.py discover -s tests/helper -p test_nouveautes.py
"""
import json, os, unittest
from pathlib import Path

from pont import SILENT, SYSTEME, Banc, Fenetre

NOUV = Path(os.environ.get("SMOKY_NOUVEAUTES", SYSTEME / "usr/share/smoky/nouveautes.json"))


class Contenu(unittest.TestCase):
    def test_fichier_lisible_et_trie(self):
        e = json.loads(NOUV.read_text())
        self.assertTrue(e)
        for x in e:
            self.assertRegex(x["version"], r"^\d+\.\d+$")
            self.assertTrue(x["points"])
            for p in x["points"]:
                self.assertLess(len(p), 200, "une phrase courte par point")


class Carte(unittest.TestCase):
    """v1.15 : trois points au plus, « Tout voir (N) » déplie, « Compris » reste au même endroit."""
    def ouvrir(self, versions, os_="1.14", vue="", **env):
        b = self.b = Banc(SILENT); self.addCleanup(b.fermer)
        (b.d / "os-release").write_text(f'PRETTY_NAME="SMOKY OS {os_} (Fedora 44)"\n' if os_ else 'PRETTY_NAME="SMOKY OS"\n')
        (b.d / "n.json").write_text(json.dumps([{"version": v, "points": p} for v, p in versions]))
        self.vues = b.d / "home/.config/smoky/nouveautes-vues"
        if vue:
            self.vues.write_text(vue + "\n")
        f = Fenetre(b, SMOKY_OS_RELEASE=str(b.d / "os-release"), SMOKY_NOUVEAUTES=str(b.d / "n.json"), **env)
        self.addCleanup(f.fermer)
        return f

    def montre(self, f):
        t = f("textes")
        return [x for x in t if x.startswith("Version ")], [x[3:] for x in t if x.startswith("•  ")]

    def versions(self, os_, vue="", numeros=("0.52", "0.50", "0.49", "0.48", "0.47", "0.40")):
        return [v[8:] for v in self.montre(self.ouvrir([(v, [f"point {v}"]) for v in numeros], os_, vue))[0]]

    def test_quelles_versions(self):
        self.assertEqual(self.versions("0.50"), ["0.50"])                          # première fois ; 0.52 pas encore installée
        self.assertEqual(self.versions("0.50", "0.40"), ["0.50", "0.49", "0.48"])  # trois au plus
        self.assertEqual(self.versions("0.50", "0.50"), [])
        siecle = ("1.00", "0.99", "0.98", "0.10")                                  # 1.00 vient après 0.99
        self.assertEqual(self.versions("1.00", "0.98", siecle), ["1.00", "0.99"])
        self.assertEqual(self.versions("0.99", "", siecle), ["0.99"])
        self.assertEqual(self.versions(""), [])

    def test_dix_points(self):
        """Une version de 10 points longs (< 200 caractères), comme la v1.14."""
        points = [f"SMOKY Appli {i} : " + "une nouveauté décrite en une phrase assez longue, comme dans la v1.14 ; " * 2 for i in range(1, 11)]
        f = self.ouvrir([("1.14", points)])
        place = lambda n: next(g["place"] for g in f("gestes") if g["nom"].startswith(n))
        for largeur in (400, 460, 860):
            f("taille", l=largeur, h=9000)
            compris = place("Compris")
            self.assertEqual(self.montre(f)[1], points[:3])
            self.assertLess(place("Tout voir (10)")[1], 600)                       # la batterie et les modes suivent
            self.assertEqual(f("coupes"), [])
            f.toucher("Tout voir (10)")
            self.assertEqual(self.montre(f)[1], points)
            self.assertEqual((place("Compris"), f("coupes")), (compris, []))
            f.toucher("Réduire")
            self.assertEqual(self.montre(f)[1], points[:3])
        f.toucher("Compris")
        self.assertEqual((self.montre(f), self.vues.read_text().strip()), (([], []), "1.14"))

    def test_plusieurs_versions_trois_points_en_tout(self):
        f = self.ouvrir([("1.15", ["a", "b"]), ("1.14", ["c", "d"]), ("1.13", ["e"])], "1.15", "1.12")
        self.assertEqual(self.montre(f), (["Version 1.15", "Version 1.14"], ["a", "b", "c"]))      # pas de version sans point
        f.toucher("Tout voir (5)")
        self.assertEqual(self.montre(f), (["Version 1.15", "Version 1.14", "Version 1.13"], list("abcde")))
        f = self.ouvrir([("1.13", ["un", "deux", "trois"])], "1.13")
        self.assertFalse([n for n in f.gestes() if n.startswith("Tout voir")])


if __name__ == "__main__":
    unittest.main()
