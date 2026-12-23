"""Lance une suite de tests comme « python3 -m unittest », mêmes arguments :  python3 tests/lancer.py discover -s tests/planner

Une différence : le ramasse-miettes de Python ne passe qu'entre deux tests, dans le fil principal. Une suite ouvre des
dizaines de fenêtres Qt dans le même programme ; laissé libre, il détruisait parfois celles des tests précédents depuis un fil
de travail (« Timers cannot be stopped from another thread »), et la suite entière plantait ou se bloquait au hasard (CI du
23 déc. 2026). Une appli, elle, garde les mêmes objets du début à la fin.
"""
import gc
import sys
import unittest


class Resultat(unittest.TextTestResult):
    def stopTest(self, test):
        super().stopTest(test)
        gc.collect()


if __name__ == "__main__":
    gc.disable()
    sys.path[0] = ""                     # comme « -m unittest » : le dossier courant, pas celui de ce fichier
    unittest.main(module=None, testRunner=unittest.TextTestRunner(resultclass=Resultat, verbosity=1 + ("-v" in sys.argv)))
