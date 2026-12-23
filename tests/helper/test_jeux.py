"""Carte « Réglage des jeux » de SMOKY Helper (v1.22) : quatre choix, écrits dans ~/.config/smoky/jeu.conf."""
import unittest

import test_automatique as base

# faux smoky-jeu (le vrai « regler » est testé en Rust : smokyd/tests/prereglage.rs)
FAUX = """#!/bin/sh
[ "$1" = regler ] || exit 2
mkdir -p "$XDG_CONFIG_HOME/smoky" && echo "prereglage=$2" > "$XDG_CONFIG_HOME/smoky/jeu.conf"
"""


class Jeux(unittest.TestCase):
    setUp, piloter = base.Carte.setUp, base.Carte.piloter

    def test_choisir_au_doigt(self):
        faux = self.d / "smoky-jeu"
        faux.write_text(FAUX)
        faux.chmod(0o755)
        s = self.piloter(r"""
helper.montrer.emit("jeux"); QTest.qWait(300)
conf = Path(os.environ["XDG_CONFIG_HOME"], "smoky/jeu.conf")
s["depart"] = [helper.prereglage, conf.exists()]
def bouton(libelle):
    t = next(i for i in capture._tous(tous("choixPrereglage")[0]) if i.property("text") == libelle)
    while not t.inherits("QQuickAbstractButton") and t.property("pressed") is None: t = t.parentItem()
    return t
for libelle in ("Perf max", "Qualité", "Équilibré"):
    b = bouton(libelle)
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, b.mapToScene(QPointF(b.width() / 2, b.height() / 2)).toPoint()); QTest.qWait(50)
    s[libelle] = [helper.prereglage, conf.read_text().strip().splitlines()[-1], b.height() >= 44]
if os.environ.get("SMOKY_CAPTURES"): w.grabWindow().save(os.environ["SMOKY_CAPTURES"] + "/carte-jeux.png")
""", SMOKY_JEU=str(faux))
        self.assertEqual(s["depart"], ["jeu", False])                      # rien n'est changé tant qu'on ne choisit pas
        for libelle, cle in (("Perf max", "perf"), ("Qualité", "qualite"), ("Équilibré", "equilibre")):
            self.assertEqual(s[libelle], [cle, "prereglage=" + cle, True])


if __name__ == "__main__":
    unittest.main()
