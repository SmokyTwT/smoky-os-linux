"""SMOKY CAMPUS, aucune perte (audit v1.21) : sujet annoté puis « Tout télécharger », coupure juste après un téléchargement.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/campus
"""
import os, sys, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_telechargement as tt  # noqa: E402


class Fichiers(tt.ToutTelecharger):
    def test_sujet_annote_jamais_remplace(self):
        """Annoter un PDF change sa taille : Campus le croyait incomplet et le remplaçait par l'original. Ici sans version
        connue (téléchargé avant la v1.21) ; la suite est dans test_horsligne.py."""
        self.lancer()
        td = self.dossier() / "td1.pdf"
        original = td.read_bytes()
        for annotation in (b" annote", b" encore"):
            td.write_bytes(original + annotation)
            self.b.places._d["dossiers"].clear()
            self.lancer()
            self.assertEqual(td.read_bytes(), original)
        gardes = sorted(p for p in self.dossier().iterdir() if "gardé du" in p.name)
        self.assertEqual({p.read_bytes() for p in gardes}, {original + b" annote", original + b" encore"})
        self.assertTrue(all(p.suffix == ".pdf" for p in gardes))
        self.assertIn("gardé", self.b.message)
        self.lancer()                                                        # rien à refaire : pas de copie de plus
        self.assertEqual(len([p for p in self.dossier().iterdir() if "gardé du" in p.name]), 2)

    def test_meme_contenu_pas_de_copie(self):
        self.lancer()
        d = self.dossier()
        avant = sorted(p.name for p in d.iterdir())
        m = self.b._moodle()
        url = next(f["url"] for f in self.b._fichiers_du_cours(7) if f["name"] == "td1.pdf")
        m.download(url, d / "td1.pdf")
        self.assertEqual(sorted(p.name for p in d.iterdir()), avant)

    def test_sur_le_disque_avant_son_vrai_nom(self):
        ordre, vf, vr = [], os.fsync, os.replace
        url = next(f["url"] for f in self.b._fichiers_du_cours(7) if f["name"] == "td1.pdf")
        with mock.patch.object(os, "fsync", lambda fd: (ordre.append("écrit"), vf(fd))[1]), \
             mock.patch.object(os, "replace", lambda x, y: (ordre.append("nommé"), vr(x, y))[1]):
            self.b._moodle().download(url, self.docs / "td1.pdf")
        self.assertEqual(ordre, ["écrit", "nommé"])


for nom in [n for n in dir(tt.ToutTelecharger) if n.startswith("test_")]:
    setattr(Fichiers, nom, None)
del nom

if __name__ == "__main__":
    unittest.main()
