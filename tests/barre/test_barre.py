"""Script de barre du haut « maquette v2 » sur un faux Plasma (node).
Départ : la barre vue sur la capture du 17 déc. (pas de logo ni de pastille, zone de notification pleine).
    python3 -m unittest discover -s tests/barre
"""
import json, os, shutil, subprocess, tempfile, unittest
from pathlib import Path

ICI = Path(__file__).resolve().parent
ROOT = ICI.parents[1]
_S = ROOT / "system/usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-zzzz-barre-maquette-v2.js"
SCRIPT = os.environ.get("SMOKY_BARRE_SCRIPT") or (str(_S) if _S.exists() else
         "/usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-zzzz-barre-maquette-v2.js")


@unittest.skipUnless(shutil.which("node"), "node absent")
class Barre(unittest.TestCase):
    def lancer(self, etat):
        f = Path(tempfile.mkdtemp()) / "etat.json"
        f.write_text(json.dumps(etat))
        r = subprocess.run(["node", str(ICI / "faux_plasma.js"), str(f), SCRIPT], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout), r.stderr

    def capture_du_17(self):
        return {"panels": [
            {"location": "top", "height": 44, "widgets": [
                {"type": "org.kde.plasma.kickoff", "id": 1}, {"type": "org.kde.plasma.panelspacer", "id": 2},
                {"type": "org.kde.plasma.systemtray", "id": 3}, {"type": "org.kde.plasma.digitalclock", "id": 4},
                {"type": "org.smoky.centre", "id": 5}, {"type": "org.kde.plasma.pager", "id": 6}]},
            {"location": "bottom", "widgets": [{"type": "org.kde.plasma.icontasks", "id": 9}]}]}

    def test_barre_identique_a_la_maquette(self):
        out, log = self.lancer(self.capture_du_17())
        haut = out[0]
        par_id = {w["id"]: w for w in haut["widgets"]}
        ordre = [par_id[int(i)]["type"] for i in haut["order"].split(";")]
        self.assertEqual(ordre, ["org.smoky.logo", "org.kde.plasma.appmenu", "org.kde.plasma.panelspacer",
                                 "org.kde.plasma.pager",                       # ajout de l'utilisateur gardé
                                 "org.smoky.mode", "org.kde.plasma.systemtray", "org.kde.plasma.digitalclock",
                                 "org.smoky.centre"])
        self.assertNotIn("org.kde.plasma.kickoff", [w["type"] for w in haut["widgets"]])
        self.assertEqual(haut["height"], 38)
        h = next(w for w in haut["widgets"] if w["type"] == "org.kde.plasma.digitalclock")["conf"]["Appearance"]
        self.assertEqual((h["autoFontAndSize"], h["fontFamily"], h["fontWeight"], h["boldText"], h["customDateFormat"]),
                         (False, "Inter", 500, False, "ddd d MMM"))
        t = next(w for w in haut["widgets"] if w["type"] == "org.kde.plasma.systemtray")["tray"]["General"]
        self.assertEqual(t["shownItems"], ["org.kde.plasma.networkmanagement"])
        for cache in ("org.kde.plasma.volume", "org.kde.plasma.bluetooth", "org.kde.plasma.brightness", "org.kde.plasma.battery"):
            self.assertIn(cache, t["hiddenItems"])
        self.assertEqual(out[1]["widgets"][0]["type"], "org.kde.plasma.icontasks")   # dock pas touché
        self.assertIn("comme la maquette", log)

    def test_deja_conforme_ne_duplique_rien(self):
        out, _ = self.lancer(self.capture_du_17())
        etat = {"panels": [{"location": p["location"], "height": p["height"],
                            "widgets": [{"type": w["type"], "id": w["id"]} for w in p["widgets"]]} for p in out]}
        out2, _ = self.lancer(etat)
        types = [w["type"] for w in out2[0]["widgets"]]
        self.assertEqual(len(types), len(set(types)))

    def test_sans_barre_du_haut(self):
        out, log = self.lancer({"panels": [{"location": "bottom", "widgets": [{"type": "org.kde.plasma.icontasks", "id": 9}]}]})
        self.assertIn("barre du haut introuvable", log)


if __name__ == "__main__":
    unittest.main()
