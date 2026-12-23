"""Aide des tests : exporte depuis la fenêtre et attend la fin (l'export tourne dans un autre processus)."""
import time
from unittest import mock

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog


def lancer(win, vers):
    with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(vers), "")):
        win.export()


def attendre(win, delai=60):
    fin = time.monotonic() + delai
    while getattr(win, "_export", None) is not None:
        if time.monotonic() > fin:
            raise AssertionError("export jamais fini")
        QTest.qWait(10)


def exporter(win, vers):
    lancer(win, vers)
    attendre(win)
