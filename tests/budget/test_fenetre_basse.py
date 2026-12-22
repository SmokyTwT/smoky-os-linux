"""SMOKY Budget dans une fenêtre basse (560 px, la plus petite, ou clavier tactile ouvert) et avec de gros montants.
Trouvé par le détecteur de la v1.15 (cartes Glass, hauteur) : sur la page Mois, la liste des opérations n'avait plus de
hauteur et « Exporter » sortait de la fenêtre ; « + Ajouter » (Fixes), trois postes et le total (Budgets) aussi, sans
pouvoir défiler. Et un revenu d'un million s'affichait « 1 234 567,… » dans sa tuile.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/budget
"""
import tempfile, unittest
from pathlib import Path

import test_comptes as tc                    # pas « from … import FenetreComptes » : ses tests tourneraient deux fois
from parallele import lancer_tous


class FenetreBasse(unittest.TestCase):
    def verifier(self, cas, remplir, hauteur):
        envs = []
        for page, largeur, police in cas:
            d = tempfile.mkdtemp()
            remplir(tc.m.Budget.load(Path(d) / "budget.json")).save()
            envs.append(dict(tc.FenetreComptes().env(d, page, largeur, police), SMOKY_BUDGET_HEIGHT=str(hauteur)))
        for (page, largeur, police), r in zip(cas, lancer_tous(envs)):
            with self.subTest(page=page, largeur=largeur, police=police):
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertNotIn("Binding loop", r.stderr)
                self.assertEqual([l for l in r.stderr.splitlines() if l.startswith(tc.DEFAUTS)], [])

    def test_560_px_de_haut(self):
        self.verifier([(p, l, f) for p in ("mois", "fixes", "budgets", "comptes") for l in (760, 960, 1180)
                       for f in ("maquette", "classique")], lambda b: tc.jeu_de_comptes(b)[0], 560)

    def test_un_million_sans_ellipse(self):
        def remplir(b):
            b.add("revenu", 123456789, "Job", "Vente", "2026-12-05")
            b.add("depense", 234567891, "Loyer", "Achat", "2026-12-06")
            b.add_goal("Appartement", 345678912, "2028-06", initial=123456789)
            return b
        self.verifier([(p, l, f) for p in ("mois", "comptes", "epargne", "graphiques") for l in (760, 1180)
                       for f in ("maquette", "classique")], remplir, 820)


if __name__ == "__main__":
    unittest.main()
