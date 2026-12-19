"""Script unique de la barre (v0.92) = les 4 anciens scripts empilés, sur le faux Plasma (node).
Les 4 anciens sont figés dans tests/barre/anciens/ (référence) : pour chaque bureau de départ, on lance
les 4 à la suite puis le script unique seul, et l'état final de la barre et du dock doit être le même.
    python3 -m unittest discover -s tests/barre
"""
import json, os, shutil, subprocess, tempfile, unittest
from pathlib import Path

ICI = Path(__file__).resolve().parent
ROOT = ICI.parents[1]
UPDATES = "usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates"
_S = ROOT / "system" / UPDATES / "smoky-zzzzzz-zone-v4.js"
SCRIPT = os.environ.get("SMOKY_BARRE_SCRIPT") or (str(_S) if _S.exists() else "/" + UPDATES + "/smoky-zzzzzz-zone-v4.js")
DOSSIER = os.environ.get("SMOKY_UPDATES_DIR") or (str(ROOT / "system" / UPDATES) if _S.exists() else "/" + UPDATES)
ANCIENS = [str(ICI / "anciens" / n) for n in ("smoky-zz-maquette.js", "smoky-zzz-barre-chrome.js",
                                              "smoky-zzzz-barre-maquette-v2.js", "smoky-zzzzzz-zone-v4.js")]

LANCEURS_DISPOSITION = ["applications:smoky-fichiers.desktop", "applications:org.mozilla.firefox.desktop",
                        "applications:smoky-notes.desktop", "applications:smoky-planner.desktop",
                        "applications:smoky-campus.desktop", "applications:smoky-budget.desktop",
                        "applications:smoky-helper.desktop", "applications:org.kde.konsole.desktop",
                        "applications:systemsettings.desktop"]


def nouveau_compte(zone_dans_la_barre):
    """Bureau laissé par smoky-disposition.js (et les scripts d'avant) sur un compte neuf."""
    return {"zoneDansLaBarre": zone_dans_la_barre, "panels": [
        {"location": "top", "height": 26, "widgets": [
            {"type": "org.kde.plasma.kickoff", "id": 1, "conf": {"General": {"icon": "smoky-helper"}}},
            {"type": "org.kde.plasma.appmenu", "id": 2}, {"type": "org.kde.plasma.panelspacer", "id": 3},
            {"type": "org.smoky.mode", "id": 4}, {"type": "org.kde.plasma.systemtray", "id": 5},
            {"type": "org.kde.plasma.digitalclock", "id": 6,
             "conf": {"Appearance": {"showDate": True, "dateFormat": "shortDate"}}}]},
        {"location": "bottom", "height": 51, "widgets": [
            {"type": "org.kde.plasma.icontasks", "id": 7,
             "conf": {"General": {"launchers": ",".join(LANCEURS_DISPOSITION), "maxStripes": 1}}}]}]}


def capture_du_17():
    return {"panels": [
        {"location": "top", "height": 44, "widgets": [
            {"type": "org.kde.plasma.kickoff", "id": 1}, {"type": "org.kde.plasma.panelspacer", "id": 2},
            {"type": "org.kde.plasma.systemtray", "id": 3}, {"type": "org.kde.plasma.digitalclock", "id": 4},
            {"type": "org.smoky.centre", "id": 5}, {"type": "org.kde.plasma.pager", "id": 6}]},
        {"location": "bottom", "widgets": [
            {"type": "org.kde.plasma.kickoff", "id": 8},
            {"type": "org.kde.plasma.icontasks", "id": 9, "conf": {"General": {"launchers":
                "applications:org.kde.dolphin.desktop,applications:steam.desktop,applications:smoky-notes.desktop"}}}]}]}


def sans_dock():
    return {"zoneDansLaBarre": True, "panels": [{"location": "top", "widgets": [
        {"type": "org.smoky.logo", "id": 1}, {"type": "org.kde.plasma.systemtray", "id": 2}]}]}


def normaliser(out):
    """Ce que l'utilisateur voit : types dans l'ordre, réglages ; sans les numéros internes de Plasma."""
    res = []
    for p in out:
        par_id = {w["id"]: w for w in p["widgets"]}
        ordre = [par_id[int(i)]["type"] for i in p["order"].split(";")] if p.get("order") else None
        widgets = []
        for w in p["widgets"]:
            conf = json.loads(json.dumps(w["conf"]))
            conf.get("General", {}).pop("SystrayContainmentId", None)
            conf = {g: v for g, v in conf.items() if v}
            widgets.append({"type": w["type"], "conf": conf, "zone": w.get("tray") and
                            {g: v for g, v in w["tray"].items() if g == "General" and "shownItems" in v}})
        res.append({"location": p["location"], "height": p["height"], "ordre": ordre,
                    "widgets": sorted(widgets, key=lambda x: x["type"])})
    return res


@unittest.skipUnless(shutil.which("node"), "node absent")
class Fusion(unittest.TestCase):
    def lancer(self, etat, scripts):
        f = Path(tempfile.mkdtemp()) / "etat.json"
        f.write_text(json.dumps(etat))
        r = subprocess.run(["node", str(ICI / "faux_plasma.js"), str(f)] + scripts,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout), r.stderr

    def identique(self, etat):
        avant, _ = self.lancer(etat, ANCIENS)
        apres, log = self.lancer(etat, [SCRIPT])
        self.assertEqual(normaliser(apres), normaliser(avant))
        return apres, log

    def test_compte_neuf_plasma_recent(self):
        out, log = self.identique(nouveau_compte(True))
        self.assertIn("dans la barre", log)

    def test_compte_neuf_ancien_plasma(self):
        out, log = self.identique(nouveau_compte(False))
        self.assertIn("conteneur", log)

    def test_bureau_du_17_dec(self):
        self.identique(capture_du_17())

    def test_sans_dock(self):
        out, log = self.identique(sans_dock())
        self.assertIn("dock introuvable", log)

    def test_resultat_attendu_compte_neuf(self):
        out, _ = self.lancer(nouveau_compte(True), [SCRIPT])
        haut, dock = normaliser(out)
        self.assertEqual(haut["ordre"], ["org.smoky.logo", "org.kde.plasma.appmenu", "org.kde.plasma.panelspacer",
                                         "org.smoky.mode", "org.kde.plasma.systemtray", "org.kde.plasma.digitalclock",
                                         "org.smoky.centre"])
        self.assertEqual(haut["height"], 38)
        self.assertEqual(dock["ordre"], ["org.kde.plasma.kickoff", "org.kde.plasma.icontasks"])
        taches = next(w for w in dock["widgets"] if w["type"] == "org.kde.plasma.icontasks")
        self.assertEqual(taches["conf"]["General"]["launchers"][:5],
                         ["applications:smoky-notes.desktop", "applications:smoky-planner.desktop",
                          "applications:smoky-budget.desktop", "applications:smoky-campus.desktop",
                          "applications:smoky-fichiers.desktop"])
        self.assertIn("applications:smoky-helper.desktop", taches["conf"]["General"]["launchers"])

    def test_relance_ne_duplique_rien(self):
        out, _ = self.lancer(nouveau_compte(True), [SCRIPT, SCRIPT])
        for p in out:
            types = [w["type"] for w in p["widgets"]]
            self.assertEqual(len(types), len(set(types)), types)

    def test_plus_aucun_script_empile(self):
        noms = sorted(n for n in os.listdir(DOSSIER) if n.startswith("smoky-z"))
        self.assertEqual(noms, ["smoky-zzzzzz-zone-v4.js"])


if __name__ == "__main__":
    unittest.main()
