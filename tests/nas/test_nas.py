"""SMOKY NAS : connexion, trousseau (jamais de mot de passe en clair), partages, synchros, fenêtre.
rclone et secret-tool sont remplacés par de faux outils qui notent leurs appels.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/nas
"""
import json, os, stat, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = os.environ.get("SMOKY_NAS_LIB", str(ROOT / "system/usr/lib/smoky-nas"))
sys.path.insert(0, LIB)

FAKE_RCLONE = r'''#!/usr/bin/env python3
import json, os, sys
log = os.environ["FAKE_LOG"]
args = sys.argv[1:]
entry = {"args": args, "pass_env": os.environ.get("RCLONE_SMB_PASS"), "config": os.environ.get("RCLONE_CONFIG")}
if args[:1] == ["obscure"]:
    pw = sys.stdin.read()
    entry["stdin_len"] = len(pw)
    print("OBS" + str(len(pw)))
elif args[:1] == ["lsd"]:
    if os.environ.get("FAKE_DENY"):
        print("NT_STATUS_LOGON_FAILURE", file=sys.stderr); sys.exit(1)
    print("          -1 2026-01-01 00:00:00        -1 Photos")
    print("          -1 2026-01-01 00:00:00        -1 Cours et projets")
elif args[:1] in (["copy"], ["bisync"]):
    if os.environ.get("FAKE_FAIL"):
        print("ERROR : connexion perdue", file=sys.stderr); sys.exit(3)
with open(log, "a") as f:
    f.write(json.dumps(entry) + "\n")
'''
FAKE_SECRET = r'''#!/usr/bin/env python3
import json, os, sys
store = os.environ["FAKE_SECRETS"]
data = json.load(open(store)) if os.path.exists(store) else {}
a = sys.argv[1:]
if a[0] == "store":
    i = a.index("service"); key = " ".join(a[i:])
    data[key] = sys.stdin.read(); json.dump(data, open(store, "w"))
elif a[0] == "lookup":
    key = " ".join(a[1:])
    if key not in data: sys.exit(1)
    sys.stdout.write(data[key])
elif a[0] == "clear":
    data.pop(" ".join(a[1:]), None); json.dump(data, open(store, "w"))
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        b = self.d / "bin"; b.mkdir()
        for name, code in (("rclone", FAKE_RCLONE), ("secret-tool", FAKE_SECRET)):
            f = b / name; f.write_text(code); f.chmod(f.stat().st_mode | stat.S_IEXEC)
        self.log = self.d / "rclone.log"
        os.environ.update(FAKE_LOG=str(self.log), FAKE_SECRETS=str(self.d / "trousseau.json"),
                          XDG_CONFIG_HOME=str(self.d / "cfg"), XDG_STATE_HOME=str(self.d / "state"),
                          SMOKY_RCLONE=str(b / "rclone"), SMOKY_SECRET_TOOL=str(b / "secret-tool"))
        for k in ("FAKE_DENY", "FAKE_FAIL"):
            os.environ.pop(k, None)
        import importlib
        import smoky_nas.core as core
        self.core = importlib.reload(core)
        self.local = self.d / "Cours"; self.local.mkdir()

    def calls(self):
        return [json.loads(l) for l in self.log.read_text().splitlines()] if self.log.exists() else []

    def connect(self):
        c = self.core.load_config()
        c.update(adresse="192.168.1.50", utilisateur="smoky")
        shares = self.core.list_shares(c, "S3cret-pass")
        self.core.secret_set("smoky", "192.168.1.50", "S3cret-pass")
        self.core.save_config(c)
        return c, shares


class Connexion(Base):
    def test_partages_et_mot_de_passe_jamais_en_clair(self):
        c, shares = self.connect()
        self.assertEqual(shares, ["Photos", "Cours et projets"])
        cfg = (self.d / "cfg/smoky/nas.json").read_text()
        self.assertNotIn("S3cret-pass", cfg)
        self.assertNotIn("mot_de_passe", cfg)
        for call in self.calls():
            self.assertNotIn("S3cret-pass", json.dumps(call["args"]))          # jamais en argument (visible dans ps)
            if call["args"][0] != "obscure":
                self.assertEqual(call["pass_env"], "OBS11")                   # obscurci, en mémoire seulement
                self.assertEqual(call["config"], "/dev/null")
        lsd = [x for x in self.calls() if x["args"][0] == "lsd"][0]
        self.assertTrue(lsd["args"][1].startswith(":smb,host=192.168.1.50,user=smoky:"))
        self.assertEqual(self.core.secret_get("smoky", "192.168.1.50"), "S3cret-pass")

    def test_mauvais_mot_de_passe(self):
        os.environ["FAKE_DENY"] = "1"
        c = dict(self.core.load_config(), adresse="nas.local", utilisateur="smoky")
        with self.assertRaises(self.core.NasError) as e:
            self.core.list_shares(c, "faux")
        self.assertIn("refusé", str(e.exception))

    def test_ancien_fichier_avec_mot_de_passe_nettoye(self):
        p = self.d / "cfg/smoky/nas.json"; p.parent.mkdir(parents=True)
        p.write_text(json.dumps({"adresse": "x", "utilisateur": "y", "mot_de_passe": "oups"}))
        self.core.save_config(self.core.load_config())
        self.assertNotIn("oups", p.read_text())


class Synchros(Base):
    def test_sauvegarde_ne_supprime_jamais_sur_le_nas(self):
        c, _ = self.connect()
        p = self.core.new_pair(str(self.local), "Cours et projets", "S3", "sauvegarde")
        cmd = self.core.pair_command(c, p, {})
        self.assertEqual(cmd[0], "copy")
        self.assertNotIn("sync", cmd[:1]); self.assertNotIn("--delete-excluded", cmd)
        self.assertEqual(cmd[2], ":smb,host=192.168.1.50,user=smoky:Cours et projets/S3")

    def test_deux_sens_resync_seulement_la_premiere_fois(self):
        c, _ = self.connect()
        p = self.core.new_pair(str(self.local), "Photos", "", "deux sens")
        c["paires"] = [p]; self.core.save_config(c)
        st = self.core.sync_all(c)
        self.assertTrue(st[p["id"]]["ok"])
        self.core.sync_all(c)
        bis = [x["args"] for x in self.calls() if x["args"][0] == "bisync"]
        self.assertIn("--resync", bis[0]); self.assertNotIn("--resync", bis[1])

    def test_echec_note_dans_l_etat(self):
        c, _ = self.connect()
        p = self.core.new_pair(str(self.local), "Photos", "pc", "sauvegarde")
        c["paires"] = [p]
        os.environ["FAKE_FAIL"] = "1"
        st = self.core.sync_all(c)
        self.assertFalse(st[p["id"]]["ok"])
        self.assertIn("connexion perdue", st[p["id"]]["message"])

    def test_dossier_inexistant_refuse(self):
        with self.assertRaises(self.core.NasError):
            self.core.new_pair(str(self.d / "nope"), "Photos", "", "sauvegarde")


class Alerte(Base):
    """Alerte « pas de sauvegarde depuis 7 jours », une fois par jour au plus."""
    JOUR = 86400

    def paire(self):
        c, _ = self.connect()
        p = self.core.new_pair(str(self.local), "Photos", "pc", "sauvegarde")
        c["paires"] = [p]; self.core.save_config(c)
        return c, p

    def test_rien_si_synchro_recente(self):
        c, p = self.paire()
        st = self.core.sync_all(c)
        self.assertIsNone(self.core.alerte(c, st, st[p["id"]]["reussi"] + 6 * self.JOUR))

    def test_alerte_apres_7_jours_d_echecs_une_fois_par_jour(self):
        c, p = self.paire()
        st = self.core.sync_all(c)
        t0 = st[p["id"]]["reussi"]
        os.environ["FAKE_FAIL"] = "1"
        st = self.core.sync_all(c)                       # échec : « reussi » ne bouge pas
        self.assertEqual(st[p["id"]]["reussi"], t0)
        envoyes = []
        noter = lambda *a: envoyes.append(a)
        self.assertTrue(self.core.prevenir(c, st, t0 + 8 * self.JOUR, noter))
        self.assertFalse(self.core.prevenir(c, st, t0 + 8 * self.JOUR + 1, noter))      # même jour (1 s après : jamais à cheval sur minuit)
        self.assertTrue(self.core.prevenir(c, st, t0 + 9 * self.JOUR, noter))           # lendemain
        titre, texte = envoyes[0]
        self.assertEqual(titre, "Pas de sauvegarde sur le NAS depuis 8 jours")
        self.assertIn("Cours → Photos : ERROR : connexion perdue", texte)

    def test_paire_jamais_reussie_compte_depuis_sa_creation(self):
        c, p = self.paire()
        self.assertIsNone(self.core.alerte(c, {}, p["cree"] + 2 * self.JOUR))
        self.assertIsNotNone(self.core.alerte(c, {}, p["cree"] + 7 * self.JOUR))

    def test_ancien_etat_sans_reussi(self):
        c, p = self.paire()
        st = {p["id"]: {"ok": True, "quand": 1_000_000}}
        self.assertEqual(self.core.jours_sans_synchro(p, st, 1_000_000 + 10 * self.JOUR), 10)

    def test_commande_sync_previent(self):
        c, p = self.paire()
        b = self.d / "bin" / "notify-send"
        b.write_text(f'#!/bin/sh\necho "$@" >> {self.d}/notifs\n'); b.chmod(0o755)
        c["paires"][0]["cree"] -= 10 * self.JOUR; self.core.save_config(c)
        os.environ["FAKE_FAIL"] = "1"
        env = dict(os.environ, PATH=f"{self.d / 'bin'}:{os.environ['PATH']}", PYTHONPATH=LIB, QT_QPA_PLATFORM="offscreen")
        r = subprocess.run([sys.executable, "-m", "smoky_nas.app", "sync"], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("Pas de sauvegarde sur le NAS depuis 10 jours", (self.d / "notifs").read_text())


class SauvegardeDonnees(Base):
    def test_proposition_puis_ajout(self):
        c, _ = self.connect()
        maison = self.d / "maison"
        (maison / "Documents/SMOKY Notes").mkdir(parents=True)
        (maison / ".local/share/smoky-planner").mkdir(parents=True)
        ancien = os.environ.get("HOME")
        os.environ["HOME"] = str(maison); os.environ["XDG_DATA_HOME"] = str(maison / ".local/share")
        try:
            prop = self.core.proposition_sauvegarde(c)
            self.assertEqual([x["nom"] for x in prop], ["Documents", "Planner"])     # pas de Budget : absent
            nouvelles = self.core.ajouter_sauvegarde(c, "Photos")
            self.assertEqual({p["sens"] for p in nouvelles}, {"sauvegarde"})
            self.assertTrue(all(p["dossier"].startswith("SMOKY OS/") for p in nouvelles))
            self.assertTrue(nouvelles[1]["dossier"].endswith("/Planner"))
            self.assertEqual(self.core.proposition_sauvegarde(c), [])              # plus rien à proposer
        finally:
            os.environ.pop("XDG_DATA_HOME", None)
            if ancien: os.environ["HOME"] = ancien


class Batterie(Base):
    def alim(self, online):
        d = self.d / "ps"
        (d / "AC0").mkdir(parents=True, exist_ok=True)
        (d / "AC0/type").write_text("Mains\n"); (d / "AC0/online").write_text(f"{online}\n")
        (d / "BAT0").mkdir(exist_ok=True); (d / "BAT0/type").write_text("Battery\n")
        os.environ["SMOKY_POWER_SUPPLY"] = str(d)

    def tearDown(self):
        os.environ.pop("SMOKY_POWER_SUPPLY", None)

    def test_secteur_toujours(self):
        self.alim(1)
        self.assertFalse(self.core.attendre_sur_batterie({"p": {"quand": 1000}}, 1001))

    def test_batterie_toutes_les_2_h(self):
        self.alim(0)
        self.assertTrue(self.core.attendre_sur_batterie({"p": {"quand": 1000}}, 1000 + 3600))
        self.assertFalse(self.core.attendre_sur_batterie({"p": {"quand": 1000}}, 1000 + 2 * 3600 + 1))
        self.assertFalse(self.core.attendre_sur_batterie({}, 5000))                 # jamais synchronisé

    def test_pc_sans_batterie(self):
        os.environ["SMOKY_POWER_SUPPLY"] = str(self.d / "rien")
        self.assertTrue(self.core.sur_secteur())


# Dans l'image construite, les tests sont lancés sans system/ à côté : prendre les unités installées.
UNITES = next((d for d in (ROOT / "system/usr/lib/systemd/user", Path("/usr/lib/systemd/user"))
               if (d / "smoky-nas-sync.service").is_file()), ROOT / "system/usr/lib/systemd/user")


def cles(fichier: Path) -> dict:
    """Unité systemd → {(section, clé): [valeurs]} (commentaires ignorés)."""
    out, sec = {}, None
    for ln in fichier.read_text().splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        if ln.startswith("["):
            sec = ln.strip("[]")
        elif "=" in ln:
            k, v = ln.split("=", 1)
            out.setdefault((sec, k.strip()), []).append(v.strip())
    return out


class Minuteur(Base):
    """Autonomie : NAS en pause (pas configuré) → systemd saute la synchro sans lancer Python."""
    def test_synchro_sautee_sans_configuration(self):
        u = cles(UNITES / "smoky-nas-sync.service")
        self.assertEqual(u[("Unit", "ConditionPathExists")], ["%E/smoky/nas.json"])
        self.assertEqual(u[("Service", "ExecStart")], ["/usr/bin/smoky-nas sync"])
        self.assertEqual(u[("Service", "Type")], ["oneshot"])

    def test_meme_fichier_que_l_appli(self):
        """%E = $XDG_CONFIG_HOME du compte : la condition regarde le fichier que l'appli écrit à la connexion."""
        self.assertEqual(self.core.config_path(), Path(os.environ["XDG_CONFIG_HOME"]) / "smoky/nas.json")
        self.connect()
        self.assertTrue((Path(os.environ["XDG_CONFIG_HOME"]) / "smoky/nas.json").is_file())

    def test_minuteur_groupe_ses_reveils(self):
        t = cles(UNITES / "smoky-nas-sync.timer")
        self.assertEqual(t[("Timer", "OnUnitActiveSec")], ["15min"])
        self.assertEqual(t[("Timer", "AccuracySec")], ["5min"])
        self.assertEqual(t[("Install", "WantedBy")], ["timers.target"])

    def test_condition_avec_systemd(self):
        """Évaluée par systemd lui-même (gestionnaire utilisateur) quand systemd-analyze est là."""
        import shutil
        if not shutil.which("systemd-analyze"):
            self.skipTest("systemd-analyze absent")
        run = self.d / "run"; run.mkdir(mode=0o700)
        env = dict(os.environ, XDG_RUNTIME_DIR=str(run))
        cond = "ConditionPathExists=%E/smoky/nas.json"

        def evalue():
            return subprocess.run(["systemd-analyze", "--user", "condition", cond], env=env,
                                  capture_output=True, text=True, timeout=30)
        r = evalue()
        if "Conditions" not in r.stdout + r.stderr:
            self.skipTest("gestionnaire utilisateur indisponible ici : " + (r.stderr.strip()[-200:]))
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)          # pas configuré : sautée
        self.assertIn(str(self.d / "cfg/smoky/nas.json"), r.stdout + r.stderr)
        self.connect()
        r = evalue()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)             # configuré : la synchro tourne


class Fenetre(Base):
    def test_commande_sync_sans_synchro_ne_fait_rien(self):
        env = dict(os.environ, PYTHONPATH=LIB)
        r = subprocess.run([sys.executable, "-m", "smoky_nas.app", "sync"], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_fenetre_s_ouvre(self):
        c, _ = self.connect()
        c["paires"] = [self.core.new_pair(str(self.local), "Photos", "pc", "sauvegarde")]
        self.core.save_config(c)
        shot = Path(os.environ.get("SMOKY_NAS_CAPTURE") or self.d / "nas.png")
        env = dict(os.environ, PYTHONPATH=LIB, QT_QPA_PLATFORM="offscreen", SMOKY_NAS_SCREENSHOT=str(shot))
        r = subprocess.run([sys.executable, "-m", "smoky_nas.app"], env=env, capture_output=True, text=True, timeout=90)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertTrue(shot.exists() and shot.stat().st_size > 10000, r.stderr[-2000:])
        self.assertNotIn("ReferenceError", r.stderr)
        self.assertNotIn("TypeError", r.stderr)


if __name__ == "__main__":
    unittest.main()
