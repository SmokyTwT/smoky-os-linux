"""Zone de notification du script unique de la barre (ex « zone v3/v4 ») (zone de notification réduite au Wi-Fi) sur le faux Plasma (node).
Cas du Z13 le 18 déc. : la zone est rangée dans la barre, sans conteneur séparé.
    python3 -m unittest discover -s tests/barre
"""
import json, os, shutil, subprocess, tempfile, unittest
from pathlib import Path

ICI = Path(__file__).resolve().parent
_S = ICI.parents[1] / "system/usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-zzzzzz-zone-v4.js"
SCRIPT = os.environ.get("SMOKY_ZONE_SCRIPT") or (str(_S) if _S.exists() else
         "/usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/smoky-zzzzzz-zone-v4.js")


def barre(dans_la_barre):
    return {"zoneDansLaBarre": dans_la_barre, "panels": [
        {"location": "top", "widgets": [{"type": "org.smoky.logo", "id": 26}, {"type": "org.kde.plasma.appmenu", "id": 27},
                                        {"type": "org.smoky.mode", "id": 29}, {"type": "org.kde.plasma.systemtray", "id": 30},
                                        {"type": "org.kde.plasma.digitalclock", "id": 35}]},
        {"location": "bottom", "widgets": [{"type": "org.kde.plasma.systemtray", "id": 50}]}]}


@unittest.skipUnless(shutil.which("node"), "node absent")
class ZoneV3(unittest.TestCase):
    def lancer(self, etat):
        f = Path(tempfile.mkdtemp()) / "etat.json"
        f.write_text(json.dumps(etat))
        r = subprocess.run(["node", str(ICI / "faux_plasma.js"), str(f), SCRIPT], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout), r.stderr

    def zone(self, out, i=0):
        return next(w for w in out[i]["widgets"] if w["type"] == "org.kde.plasma.systemtray")["tray"]["General"]

    def verifier(self, g):
        self.assertEqual(g["shownItems"], ["org.kde.plasma.networkmanagement"])
        for cache in ("org.kde.plasma.volume", "org.kde.plasma.bluetooth", "org.kde.plasma.brightness",
                      "org.kde.plasma.battery", "org.kde.kdeconnect", "kdeconnectd", "org.kde.plasma.vault", "org.kde.plasma.cameraindicator"):
            self.assertIn(cache, g["hiddenItems"])
        self.assertIs(g["showAllItems"], False)

    def test_zone_rangee_dans_la_barre_comme_sur_le_z13(self):
        out, log = self.lancer(barre(True))
        self.verifier(self.zone(out))
        self.assertIn("dans la barre", log)
        self.assertNotIn("shownItems", json.dumps(self.zone(out, 1)) if "General" in out[1]["widgets"][0]["tray"] else "")

    def test_ancien_plasma_avec_conteneur_separe(self):
        out, log = self.lancer(barre(False))
        self.verifier(self.zone(out))
        self.assertIn("conteneur", log)

    def test_dock_jamais_touche(self):
        out, _ = self.lancer(barre(True))
        self.assertNotIn("General", out[1]["widgets"][0]["tray"])

    def test_sans_zone_elle_est_remise_et_reduite(self):
        # v0.92 (script unique) : comme l'ancien script v2, la zone manquante est remise dans la barre, puis réduite
        out, log = self.lancer({"zoneDansLaBarre": True,
                                "panels": [{"location": "top", "widgets": [{"type": "org.smoky.logo", "id": 1}]}]})
        self.verifier(self.zone(out))
        self.assertIn("dans la barre", log)


if __name__ == "__main__":
    unittest.main()
