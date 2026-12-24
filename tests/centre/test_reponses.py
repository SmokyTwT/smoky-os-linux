"""Réponses du centre de contrôle quand une commande est lente, absente ou en erreur : une phrase à montrer, jamais
d'attente sans fin, et la raison quand un appareil n'existe pas.
    python3 -m unittest discover -s tests/centre
"""
import json, os, shutil, subprocess, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_construits = [ROOT / "smokyd/target" / p / "smokyctl" for p in ("debug", "release")]
SMOKYCTL = os.environ.get("SMOKY_CTL") or max((str(p) for p in _construits if p.is_file()), default=None,
                                              key=os.path.getmtime) or shutil.which("smokyctl")


@unittest.skipUnless(SMOKYCTL, "smokyctl pas construit (cd smokyd && cargo build)")
class Reponses(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def faux(self, **corps):
        """Seules ces commandes existent (smokyctl est appelé par son chemin complet)."""
        for nom, c in corps.items():
            f = self.d / nom.replace("_", "-")
            f.write_text(f'#!/bin/sh\necho "{nom} $*" >> {self.d}/log\n{c}\n')
            f.chmod(0o755)

    def lancer(self, *args, delai="0.5"):
        t = time.time()
        r = subprocess.run([SMOKYCTL, "centre", *args], capture_output=True, text=True, timeout=30,
                           env={"PATH": str(self.d), "SMOKY_CENTRE_DELAI": delai, "SMOKY_SYSFS_ROOT": str(self.d), "LANG": "C.UTF-8"})
        self.duree = time.time() - t
        return r.returncode, r.stdout.strip()

    ACTIONS = {("wifi", "off"): ("nmcli", "Wi-Fi"), ("bt", "off"): ("bluetoothctl", "Bluetooth"), ("son", "40"): ("wpctl", "Volume"),
               ("muet", "on"): ("wpctl", "Son"), ("hz", "60"): ("kscreen_doctor", "Écran")}

    def test_commande_absente(self):
        for action, (_, nom) in self.ACTIONS.items():
            self.assertEqual(self.lancer(*action), (1, f"err {nom} : programme introuvable"))

    def test_commande_refusee(self):
        for action, (commande, nom) in self.ACTIONS.items():
            self.faux(**{commande: "exit 4"})
            self.assertEqual(self.lancer(*action), (1, f"err {nom} : le système a refusé"))

    def test_commande_muette_coupee(self):
        for action, (commande, nom) in self.ACTIONS.items():
            self.faux(**{commande: "exec /bin/sleep 30"})
            self.assertEqual(self.lancer(*action), (1, f"err {nom} : pas de réponse, réessaie"))
            self.assertLess(self.duree, 5)

    def test_bluetooth_refuse_puis_accepte_apres_le_deblocage(self):
        self.faux(rfkill="", bluetoothctl=f'if [ -e {self.d}/vu ]; then echo ok; else : > {self.d}/vu; echo "Failed to set power: org.bluez.Error.Busy"; fi')
        self.assertEqual(self.lancer("bt", "on"), (0, "ok"))
        self.faux(bluetoothctl='echo "Failed to set power: org.bluez.Error.Blocked"')
        self.assertEqual(self.lancer("bt", "on"), (1, "err Bluetooth : le système a refusé"))

    def test_raison_de_chaque_absence(self):
        _, out = self.lancer("etat")
        e = json.loads(out)
        self.assertEqual({k: (e[k]["present"], e[k].get("raison")) for k in ("wifi", "bt", "screen", "sound")},
                         dict.fromkeys(("wifi", "bt", "screen", "sound"), (False, "non installé")))
        self.faux(nmcli="echo missing:enabled", bluetoothctl="echo 'No default controller available'; exit 1", wpctl="exit 1")
        e = json.loads(self.lancer("etat")[1])
        self.assertEqual([e[k]["raison"] for k in ("wifi", "bt", "sound")], ["aucune carte Wi-Fi", "aucun adaptateur", "aucune sortie son"])

    def test_etat_borne_meme_si_tout_est_muet(self):
        """Lectures en même temps : la plus lente décide (écran : 1,5 × le délai), pas la somme."""
        self.faux(**dict.fromkeys(("nmcli", "bluetoothctl", "wpctl", "kscreen_doctor"), "exec /bin/sleep 30"))
        e = json.loads(self.lancer("etat", delai="1")[1])
        self.assertEqual([e[k]["raison"] for k in ("wifi", "bt", "screen", "sound")], ["pas de réponse"] * 4)
        self.assertLess(self.duree, 3.5)

    def test_wifi_sans_nouvelle_recherche_de_reseaux(self):
        """nmcli relançait une recherche (et l'attendait) toutes les 30 s, panneau ouvert."""
        self.faux(nmcli='case "$*" in *general*) echo enabled:enabled ;; *) echo "no:Autre"; echo "yes:Chez\\\\:moi" ;; esac')
        e = json.loads(self.lancer("etat")[1])
        self.assertEqual(e["wifi"], {"present": True, "on": True, "ssid": "Chez:moi"})
        liste = [l for l in (self.d / "log").read_text().splitlines() if "device wifi" in l]
        self.assertEqual(len(liste), 1)
        self.assertIn("--rescan no", liste[0])

    def test_wifi_interrupteur_materiel(self):
        self.faux(nmcli="echo disabled:enabled")
        self.assertFalse(json.loads(self.lancer("etat")[1])["wifi"]["on"])

    def test_ouvrir_helper_rend_la_main(self):
        self.faux(smoky_helper="exec /bin/sleep 3")
        self.assertEqual(self.lancer("helper"), (0, "ok"))
        self.assertLess(self.duree, 2)
        (self.d / "smoky-helper").unlink()
        self.assertEqual(self.lancer("helper"), (1, "err SMOKY Helper : programme introuvable"))


if __name__ == "__main__":
    unittest.main()
