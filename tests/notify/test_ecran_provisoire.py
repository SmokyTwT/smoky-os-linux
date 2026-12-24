"""Tuile Écran : 60 ou 120 Hz jusqu'au prochain branchement ou débranchement, puis l'automatique revient seul.
Vrai « smokyctl centre » et vrai smoky_notify, faux kscreen-doctor ; un choix fait dans Helper reste permanent.
    python3 -m unittest discover -s tests/notify
"""
import importlib.util, json, os, shutil, subprocess, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
NOTIFY = os.environ.get("SMOKY_NOTIFY", str(ROOT / "system/usr/libexec/smoky-helper/smoky_notify.py"))
_construits = [ROOT / "smokyd/target" / p / "smokyctl" for p in ("debug", "release")]
SMOKYCTL = os.environ.get("SMOKY_CTL") or max((str(p) for p in _construits if p.is_file()), default=None,
                                              key=os.path.getmtime) or shutil.which("smokyctl")

KSCREEN = '''#!/bin/sh
cd {d}
if [ "$1" = -j ]; then echo "{{\\"outputs\\":[{{\\"name\\":\\"eDP-1\\",\\"connected\\":true,\\"enabled\\":true,\\"currentModeId\\":\\"$(cat mode)\\",\\"modes\\":[
{{\\"id\\":\\"1\\",\\"refreshRate\\":120.0,\\"size\\":{{\\"width\\":1920}}}},{{\\"id\\":\\"2\\",\\"refreshRate\\":60.0,\\"size\\":{{\\"width\\":1920}}}}]}}]}}"
else [ -e refus ] && exit 9; echo "${{1##*.}}" > mode; fi
'''


@unittest.skipUnless(SMOKYCTL, "smokyctl pas construit (cd smokyd && cargo build)")
class EcranProvisoire(unittest.TestCase):
    def setUp(self):
        d = self.d = Path(tempfile.mkdtemp())
        for n in ("bin", "cfg/smoky", "session"):
            (d / n).mkdir(parents=True)
        k = d / "bin/kscreen-doctor"
        k.write_text(KSCREEN.format(d=d)); k.chmod(0o755)
        (d / "mode").write_text("1")
        self.env = dict(PATH=f"{d}/bin:/usr/bin:/bin", XDG_CONFIG_HOME=str(d / "cfg"), XDG_RUNTIME_DIR=str(d / "session"),
                        SMOKY_RUN_DIR=str(d), SMOKY_KSCREEN_CMD=str(k), LANG="C.UTF-8")
        avant = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(avant)))
        os.environ.update(self.env)
        self.demarrer()

    def demarrer(self):
        spec = importlib.util.spec_from_file_location("smoky_notify", NOTIFY)
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)

    def alimentation(self, secteur, mode=None):
        """smokyd publie le nouvel état, smoky-notify accorde l'écran."""
        self.secteur = secteur
        mode = mode or ("SECTEUR" if secteur else "SILENT")
        (self.d / "state.json").write_text(json.dumps({"mode": mode, "on_ac": secteur}))
        self.m.sync_refresh(mode, secteur)

    def hz(self):
        return {"1": 120, "2": 60}[(self.d / "mode").read_text().strip()]

    def tuile(self, hz):
        r = subprocess.run([SMOKYCTL, "centre", "hz", str(hz)], env=self.env, capture_output=True, text=True, timeout=30)
        return r.stdout.strip()

    def etat(self):
        r = subprocess.run([SMOKYCTL, "centre", "etat"], env=self.env, capture_output=True, text=True, timeout=30)
        return json.loads(r.stdout)["screen"]

    def helper(self, auto):
        (self.d / "cfg/smoky/hz-auto").write_text("oui\n" if auto else "non\n")

    def test_choix_tenu_puis_automatique(self):
        self.alimentation(True)
        self.assertEqual(self.hz(), 120)
        self.assertEqual(self.tuile(60), "ok")
        self.assertEqual(self.hz(), 60)
        self.assertFalse((self.d / "cfg/smoky/hz-auto").exists())      # réglage permanent jamais touché
        self.alimentation(True, "BEAST")                               # changer de mode n'y met pas fin
        self.assertEqual(self.hz(), 60)
        self.alimentation(False); self.assertEqual(self.hz(), 60)
        self.alimentation(True); self.assertEqual(self.hz(), 120)      # l'automatique est revenu

    def test_120_sur_batterie_ne_reste_pas(self):
        """Le défaut signalé : 120 Hz choisi depuis la tuile restait pour toujours, batterie comprise."""
        self.alimentation(False)
        self.assertEqual(self.hz(), 60)
        self.tuile(120)
        self.assertEqual(self.hz(), 120)
        for _ in range(2):
            self.alimentation(True); self.assertEqual(self.hz(), 120)
            self.alimentation(False); self.assertEqual(self.hz(), 60)

    def test_etat_dit_que_c_est_provisoire(self):
        self.alimentation(True)
        self.assertEqual((self.etat()["provisoire"], self.etat()["auto"]), (False, True))
        self.tuile(60)
        self.assertEqual((self.etat()["provisoire"], self.etat()["secteur"]), (True, True))
        self.tuile(120)                                                 # retour au choix de l'automatique : plus rien à dire
        self.assertFalse(self.etat()["provisoire"])
        self.assertEqual(list((self.d / "session").rglob("hz")), [])

    def test_smoky_notify_relance_garde_le_choix(self):
        self.alimentation(True); self.tuile(60)
        self.demarrer(); self.alimentation(True)
        self.assertEqual(self.hz(), 60)

    def test_nouvelle_session_ramene_l_automatique(self):
        """systemd efface le dossier du service à la fin de la session, pas quand il le relance après une panne."""
        unite = Path(NOTIFY).parents[2] / "lib/systemd/user/smoky-notify.service"
        lignes = unite.read_text().splitlines()
        self.assertIn("RuntimeDirectory=smoky-notify", lignes)
        self.assertIn("RuntimeDirectoryPreserve=restart", lignes)
        self.alimentation(True); self.tuile(60)
        f = self.d / "session/smoky-notify/hz"
        self.assertTrue(f.is_file())
        f.unlink(); f.parent.rmdir()                                    # ce que fait systemd
        self.demarrer(); self.alimentation(True)
        self.assertEqual(self.hz(), 120)

    def test_choix_permanent_de_helper_rendu(self):
        """60 Hz choisi dans Helper, 120 depuis la tuile : au débranchement, c'est le choix de Helper qui revient."""
        self.alimentation(True); self.helper(False); (self.d / "mode").write_text("2")
        self.tuile(120); self.tuile(60); self.tuile(120)
        self.assertEqual(self.hz(), 120)
        self.assertFalse(self.etat()["auto"])
        self.alimentation(False); self.assertEqual(self.hz(), 60)
        self.alimentation(True); self.assertEqual(self.hz(), 60)

    def test_choix_dans_helper_remplace_celui_de_la_tuile(self):
        self.alimentation(True); self.tuile(60)
        self.helper(False); (self.d / "mode").write_text("1")           # puis 120 Hz choisi dans Helper
        self.assertFalse(self.etat()["provisoire"])
        self.alimentation(False); self.assertEqual(self.hz(), 120)

    def test_refus_de_l_ecran_rien_de_retenu(self):
        self.alimentation(True)
        (self.d / "refus").touch()
        self.assertEqual(self.tuile(60), "err Écran : le système a refusé")
        self.assertFalse(self.etat()["provisoire"])

    def test_ecran_muet_n_arrete_pas_le_service(self):
        """kscreen-doctor lit l'écran puis ne répond plus au réglage : smoky-notify plantait, avec ses questions en cours."""
        vrai = self.m.subprocess.run

        def run(cmd, **k):
            if cmd[-1].startswith("output."):
                raise subprocess.TimeoutExpired(cmd, k["timeout"])
            return vrai(cmd, **k)
        with mock.patch.object(self.m.subprocess, "run", run):
            self.alimentation(False)
        self.assertEqual(self.hz(), 120)
        self.alimentation(False)
        self.assertEqual(self.hz(), 60)

    def test_ecran_externe_seul_choix_pas_annonce_comme_provisoire(self):
        """Seul l'écran du Z13 est remis à l'automatique : sur un écran externe, le choix reste, et la tuile le dit ainsi."""
        k = self.d / "bin/kscreen-doctor"
        k.write_text(k.read_text().replace("eDP-1", "DP-1"))
        self.alimentation(True)
        self.assertEqual(self.tuile(60), "ok")
        self.assertEqual((self.hz(), self.etat()["provisoire"]), (60, False))

    def test_fichier_abime_ignore(self):
        self.alimentation(True)
        f = self.d / "session/smoky-notify/hz"
        f.parent.mkdir()
        for contenu in ("{", "[]", "60", "null"):
            f.write_text(contenu)
            self.assertFalse(self.etat()["provisoire"])
            self.alimentation(False); self.alimentation(True)
            self.assertEqual(self.hz(), 120)


if __name__ == "__main__":
    unittest.main()
