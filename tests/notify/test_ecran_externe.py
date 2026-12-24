"""Vidéoprojecteur : silence seulement quand les notifications iraient sur l'écran externe, choix de Smoky retenu,
retour à la normale au débranchement (même en veille ou après un plantage), écran du PC à la bonne fréquence ensuite.
Le vrai smoky-session tourne contre un faux /sys/class/drm, un faux KWin (kscreen-doctor et kwinoutputconfig.json) et un
vrai bus D-Bus privé avec un faux Plasma.
    python3 -m unittest discover -s tests/notify
"""
import json, os, shutil, signal, subprocess, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import test_session_auto as base
from test_session_auto import AUTO, BUS, PY_GI

SILENCE = "plasma-silence smoky-helper Écran externe"


def sortie(nom, priorite=1, actif=True, copie=0):
    return {"name": nom, "connected": True, "enabled": actif, "priority": priorite if actif else 0, "replicationSource": copie,
            "currentModeId": "1", "modes": [{"id": "1", "refreshRate": 120.0, "size": 1}, {"id": "2", "refreshRate": 60.0, "size": 1}]}


SEUL = [sortie("eDP-1", actif=False), sortie("HDMI-A-1")]
ETENDU = [sortie("eDP-1"), sortie("HDMI-A-1", 2)]
PRINCIPAL = [sortie("eDP-1", 2), sortie("HDMI-A-1")]
COPIE = [sortie("eDP-1", 2, copie=2), sortie("HDMI-A-1")]
PC = [sortie("eDP-1")]


@unittest.skipUnless(BUS and PY_GI, "dbus-daemon ou PyGObject absent")
class Projecteur(unittest.TestCase):
    plasma, silences = base.VraiBus.plasma, base.VraiBus.silences
    vu, JEU = base.VraiBus.vu, base.VraiBus.JEU

    def setUp(self):
        s = base.VraiBus.scene(self)
        (s.d / "etat/smoky/auto-annonce-ecran").touch()
        s.env["SMOKY_AUTO_STABLE"] = "0.2"
        s.faux("kscreen-doctor", f'[ "$1" = -j ] && cat {s.d}/sorties.json')
        self.kwin(PC)
        self.brancher("eDP-1", b"dalle")
        s.etat(); s.demarrer()
        self.questions = len(s.appels("kscreen-doctor -j"))

    def brancher(self, nom, edid=b"salle 12", present=True):
        d = self.s.d / "sys/class/drm" / f"card1-{nom}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "edid").write_bytes(edid if present else b"")
        (d / "status").write_text("connected\n" if present else "disconnected\n")

    def kwin(self, sorties):
        """KWin applique une disposition, puis réécrit son fichier sur place (OutputConfigurationStore::save)."""
        (self.s.d / "sorties.json").write_text(json.dumps({"outputs": sorties}))
        (self.s.d / "cfg/kwinoutputconfig.json").write_text(json.dumps([{"name": "setups", "data": len(sorties)}]))

    def projeter(self, sorties, **k):
        self.brancher("HDMI-A-1", **k); self.kwin(sorties)

    def debrancher(self):
        self.brancher("HDMI-A-1", present=False); self.kwin(PC)

    def nombre(self, n, delai=5):
        self.s.attendre(lambda: len(self.silences()) >= n, delai); self.s.calme()
        self.assertEqual(self.silences(), ([SILENCE, "plasma-rendu"] * n)[:n])

    def rendre_dans_plasma(self):
        subprocess.run(["busctl", "--user", "call", "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                        "org.freedesktop.Notifications", "ToutRendre"], env=self.s.env, check=True)

    def test_projecteur_seul_puis_debranche(self):
        """smokyd n'écrit rien : c'est KWin qui réveille le service, aux deux bouts."""
        self.projeter(SEUL); self.nombre(1)
        self.debrancher(); self.nombre(2)

    def test_etendu_ou_en_copie_plasma_suffit(self):
        for disposition in (ETENDU, COPIE):
            self.projeter(disposition); self.s.calme(); base.time.sleep(0.4); self.s.calme()
            self.assertEqual(self.silences(), [])
        self.assertEqual(len(self.s.appels("kscreen-doctor -j")), self.questions + 2)     # une question par changement
        self.kwin(PRINCIPAL); self.nombre(1)                                              # Meta+P, sans rebrancher
        self.kwin(ETENDU); self.nombre(2)

    def test_mode_beast_et_xg_mobile(self):
        self.s.etat("BEAST"); self.projeter(SEUL); base.time.sleep(0.4); self.s.calme()
        self.assertEqual(self.silences(), [])
        self.s.etat(egpu_enabled=True); self.s.calme()
        self.assertEqual(self.silences(), [])
        self.s.etat(); self.nombre(1)

    def test_rien_sans_ecran_externe(self):
        """Luminosité, rotation : KWin réécrit son fichier. Aucune commande lancée, aucun réveil ensuite."""
        for _ in range(5):
            self.kwin(PC); base.time.sleep(0.05)
        self.s.calme()
        self.assertEqual(len(self.s.appels("kscreen-doctor -j")), self.questions)

    def test_aucun_reveil_pendant_la_projection(self):
        self.projeter(SEUL); self.nombre(1)
        reveils = lambda: int(Path(f"/proc/{self.s.p.pid}/status").read_text().split("\nvoluntary_ctxt_switches:")[1].split()[0])
        a, q = reveils(), len(self.s.appels()); base.time.sleep(2)
        self.assertEqual((reveils() - a, len(self.s.appels()) - q), (0, 0))

    def test_debranche_pendant_la_veille(self):
        """Service figé (veille), projecteur retiré, réveil : KWin écrit peut-être avant que le service ne reparte."""
        self.projeter(SEUL); self.nombre(1)
        self.s.p.send_signal(signal.SIGSTOP)
        self.debrancher(); base.time.sleep(0.3)
        self.s.p.send_signal(signal.SIGCONT)
        self.nombre(2)

    def test_debranche_en_veille_sans_nouvelle_de_kwin(self):
        self.projeter(SEUL); self.nombre(1)
        self.brancher("HDMI-A-1", present=False)
        self.s.etat(); self.nombre(2)                       # /sys suffit, au premier état de smokyd

    def test_plantage(self):
        self.projeter(SEUL); self.nombre(1)
        self.s.p.send_signal(signal.SIGKILL); self.s.arreter()
        self.nombre(2)                                      # Plasma rend tout seul
        self.debrancher(); self.s.demarrer(); self.nombre(2)

    def test_choix_de_smoky_retenu_pour_cet_ecran(self):
        self.projeter(SEUL); self.nombre(1)
        self.rendre_dans_plasma()
        self.s.etat(); self.s.calme(); self.assertEqual(len(self.silences()), 1)          # pas repris pendant ce temps
        self.debrancher()
        f = self.s.d / "etat/smoky/auto-ecrans.json"
        self.s.attendre(f.exists, 5)
        self.assertNotIn("salle", f.read_text())
        self.projeter(SEUL); base.time.sleep(0.4); self.s.calme()
        self.assertEqual(len(self.silences()), 1)                                          # même écran : laissé
        self.debrancher(); self.projeter(SEUL, edid=b"amphi")
        self.s.attendre(lambda: len(self.silences()) == 2, 5)
        self.assertEqual(self.silences(), [SILENCE] * 2)                                   # un autre : silence

    def test_interrupteur(self):
        (self.s.d / "cfg/smoky").mkdir(); self.s.etat()
        self.projeter(SEUL); self.nombre(1)
        subprocess.run([sys.executable, str(AUTO), "ecran", "non"], env=self.s.env, check=True, capture_output=True)
        self.nombre(2)
        self.assertFalse((self.s.d / "etat/smoky/auto-ecrans.json").exists())
        subprocess.run([sys.executable, str(AUTO), "ecran", "oui"], env=self.s.env, check=True, capture_output=True)
        self.nombre(3)

    def test_kwin_pas_pret(self):
        """Pas de réponse : on n'invente rien, et on redemande."""
        bon = (self.s.d / "bin/kscreen-doctor").read_text()
        self.s.faux("kscreen-doctor", "exit 1")
        self.projeter(SEUL); base.time.sleep(0.5)
        self.assertEqual(self.silences(), [])
        (self.s.d / "bin/kscreen-doctor").write_text(bon)
        self.nombre(1, 8)

    def test_chargeur_retire_pendant_la_projection(self):
        """Écran du PC éteint : 60 Hz impossible à poser. Il l'est au débranchement, sans attendre le chargeur suivant."""
        self.projeter(SEUL); self.nombre(1)
        self.s.etat("SILENT", on_ac=False); self.s.calme()
        self.assertEqual(self.s.appels("kscreen-doctor output"), [])
        self.debrancher()
        self.s.attendre(lambda: self.s.appels("kscreen-doctor output"), 5)
        self.assertEqual(self.s.appels("kscreen-doctor output"), ["kscreen-doctor output.eDP-1.mode.2"])

    def test_annonce_unique(self):
        (self.s.d / "etat/smoky/auto-annonce-ecran").unlink()
        self.projeter(SEUL)
        self.s.attendre(lambda: self.s.avis("Silence sur l'écran externe"), 5)
        self.assertEqual(self.silences(), [])
        self.s.attendre(self.silences, 12)
        self.debrancher(); self.s.attendre(lambda: len(self.silences()) == 2)
        self.projeter(SEUL); self.nombre(3)
        self.assertEqual(len(self.s.avis("Silence")), 1)


if __name__ == "__main__":
    unittest.main()
