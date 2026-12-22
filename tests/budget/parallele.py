"""Tests de SMOKY BUDGET : lancer plusieurs fenêtres en mode capture en même temps.

Chaque capture est un processus à part (police, données et largeur choisies au lancement) qui passe l'essentiel de
son temps à attendre (chargement de Qt, délai avant la capture) : 6 à la fois (sur 4 cœurs) divisent le temps de tests/budget
sans retirer une seule combinaison. Chaque processus a son dossier de données et son HOME (SMOKY_MULTI_INSTANCE :
pas de fenêtre unique partagée). SMOKY_TESTS_PARALLELE=1 les relance un par un (diagnostic).
"""
from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

PARALLELE = max(1, int(os.environ.get("SMOKY_TESTS_PARALLELE", "6")))


def lancer_tous(envs: list, timeout: int = 90) -> list:
    """Lance « python3 -m smoky_budget.app » avec chaque environnement ; résultats dans le même ordre."""
    def un(env):
        return subprocess.run([sys.executable, "-m", "smoky_budget.app"], env=env, capture_output=True, text=True,
                              timeout=timeout)
    with ThreadPoolExecutor(max_workers=PARALLELE) as pool:
        return list(pool.map(un, envs))
