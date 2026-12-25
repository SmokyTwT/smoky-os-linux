"""Avis de smoky-notify : chacun une fois, même quand le matériel hésite (câble, chargeur, batterie, smokyd ou
smoky-notify redémarrés, réveil de veille) ; « Ne pas déranger » de Plasma respecté.
Le vrai smoky-session tourne contre un faux smokyd (fichiers de /run/smoky) et de fausses commandes qui notent leurs appels.
    python3 -m unittest discover -s tests/notify
"""
import json, os, subprocess, sys, tempfile, time, unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
from pont import SESSION, UNITES  # noqa: E402

FAUX = ("notify-send", "kscreen-doctor", "qdbus6", "balooctl6", "plasma-apply-desktoptheme",
        "plasma-apply-wallpaperimage", "kwriteconfig6", "systemctl", "smoky-helper")


class Scene:
    """Faux smokyd et fausse session : écrit l'état comme smokyd (fichier à côté, puis renommé) et relit les appels."""

    COMMANDE = (SESSION, "--service")

    def __init__(self, ne_pas_deranger="false", **env):
        self.d = Path(tempfile.mkdtemp())
        for n in ("bin", "run", "cfg", "session"):
            (self.d / n).mkdir()
        for n in FAUX:
            self.faux(n, "exit 0")
        self.faux("busctl", f'echo "b {ne_pas_deranger}"')
        fen = self.d / "fenetre.py"
        fen.write_text(f"#!/usr/bin/python3\nopen({str(self.d / 'log')!r}, 'a').write(' '.join(['fenetre', *__import__('sys').argv[1:]]) + '\\n')\n"); fen.chmod(0o755)
        self.env = dict(os.environ, PATH=f"{self.d}/bin:/usr/bin:/bin", SMOKY_RUN_DIR=str(self.d / "run"),
                        XDG_CONFIG_HOME=str(self.d / "cfg"), XDG_RUNTIME_DIR=str(self.d / "session"),
                        HOME=str(self.d), XDG_STATE_HOME=str(self.d / "etat"), SMOKY_PLANNER_DIR=str(self.d / "planner"),
                        SMOKY_XG_FENETRE=str(fen), SMOKY_NOTIFY_POLL="0.05", SMOKY_SYSFS_ROOT=str(self.d),
                        PYTHONDONTWRITEBYTECODE="1")
        for k in ("SMOKY_QDBUS_CMD", "SMOKY_KSCREEN_CMD", "SMOKY_BALOOCTL", "SMOKY_APPLY_THEME", "SMOKY_KWRITECONFIG",
                  "SMOKY_NOTIFY_ONCE", "PYTHONPATH", "DBUS_SESSION_BUS_ADDRESS"):
            self.env.pop(k, None)
        self.env.update(env)
        self.p = None
        self.n = 0

    def faux(self, nom, suite):
        f = self.d / "bin" / nom
        f.write_text(f'#!/bin/sh\necho "{nom} $*" >> {self.d}/log\n{suite}\n')
        f.chmod(0o755)

    def ecrire(self, nom, donnees):
        t = self.d / "run" / (nom + ".tmp")
        t.write_text(json.dumps(donnees))
        os.replace(t, self.d / "run" / nom)

    def etat(self, mode="SECTEUR", attente=0.15, **k):
        self.n += 1
        self.ecrire("state.json", {"time": self.n, "mode": mode, "on_ac": True, "egpu_connected": False,
                                   "egpu_enabled": False, "hint": "none", "hint_message": "",
                                   "battery": {"percent": 60, "status": "Full"}, **k})
        time.sleep(attente)

    def attendre(self, condition, delai=10):
        """Attend un effet (machine d'essai chargée) ; le contrôle qui suit dit ce qui manque."""
        fin = time.time() + delai
        while not condition() and time.time() < fin:
            time.sleep(0.02)

    def calme(self):
        """Attend que plus aucune commande ne parte pendant 0,5 s."""
        vu, depuis = None, time.time()
        while time.time() - depuis < 0.5:
            a = len(self.appels())
            if a != vu:
                vu, depuis = a, time.time()
            time.sleep(0.05)

    def demarrer(self):
        self.p = subprocess.Popen([*self.COMMANDE], env=self.env, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE, text=True)
        self.attendre(lambda: self.appels("kscreen-doctor"))      # premier état traité
        self.calme()

    def arreter(self):
        if self.p:
            self.p.terminate()
            self.p.communicate(timeout=10)
            self.p = None

    def appels(self, debut=""):
        f = self.d / "log"
        return [l for l in f.read_text().splitlines() if l.startswith(debut)] if f.exists() else []

    def avis(self, titre=""):
        return [l for l in self.appels("notify-send") if titre in l]


class Repetitions(unittest.TestCase):
    def scene(self, **k):
        s = Scene(**k)
        self.addCleanup(s.arreter)
        return s

    def test_cable_xg_qui_bouge_une_seule_fenetre(self):
        """Câble du XG Mobile mal enfoncé, ou réveil de veille : l'avis de smokyd va et vient, la question reste unique."""
        s = self.scene()
        s.etat(); s.demarrer()
        for _ in range(8):
            s.etat(hint="xg_detected", egpu_connected=True)
            s.etat()
        s.calme()
        self.assertEqual(s.appels("fenetre"), ["fenetre --xg"])

    def test_xg_rebranche_plus_tard_redemande(self):
        """Un vrai débranchement (plus long que le temps de repos) puis un nouveau branchement : la question revient."""
        s = self.scene(SMOKY_NOTIFY_REPOS="0.3")
        s.etat(); s.demarrer()
        s.etat(hint="xg_detected", egpu_connected=True)
        s.attendre(lambda: s.appels("fenetre")); s.calme()
        for _ in range(6):
            s.etat()
        s.etat(hint="xg_detected", egpu_connected=True)
        s.attendre(lambda: len(s.appels("fenetre")) > 1); s.calme()
        self.assertEqual(s.appels("fenetre"), ["fenetre --xg"] * 2)

    def test_beast_relache_une_fois_meme_si_l_xg_masque_l_avis(self):
        """smokyd montre « XG Mobile détecté » à la place de « BEAST relâché », puis remontre ce dernier : déjà dit."""
        s = self.scene(SMOKY_NOTIFY_REPOS="0.1")
        s.etat("BEAST", forced=True); s.demarrer()
        relache = dict(mode="SILENT", on_ac=False, hint="beast_released", hint_message="BEAST arrêté.")
        for _ in range(3):
            s.etat(**relache)
            s.etat(**dict(relache, hint="xg_detected", egpu_connected=True), attente=0.3)
        s.etat(**relache)
        self.assertEqual(len(s.avis("Mode automatique sur batterie")), 1)

    def test_beast_rechoisi_puis_relache_est_redit(self):
        s = self.scene()
        s.etat("BEAST", forced=True); s.demarrer()
        for i in range(2):
            s.etat("SILENT", on_ac=False, hint="beast_released", hint_message="BEAST arrêté.")
            s.attendre(lambda: len(s.avis("Mode automatique")) > i); s.calme()
            s.etat("BEAST", forced=True); s.calme()
        self.assertEqual(len(s.avis("Mode automatique sur batterie")), 2)

    def test_xg_actif_qui_hesite_une_confirmation_beast(self):
        s = self.scene()
        s.etat(); s.demarrer()
        for _ in range(6):
            s.etat("BEAST", egpu_connected=True, egpu_enabled=True)
            s.etat()
        self.assertEqual(len(s.avis("Mode BEAST")), 1)

    def test_beast_sans_xg_ne_parle_pas_de_la_rtx_3080(self):
        """BEAST choisi à la main, XG Mobile absent : l'avis disait « XG Mobile RTX 3080 actif »."""
        s = self.scene()
        s.etat(); s.demarrer()
        s.etat("BEAST", forced=True)
        s.attendre(lambda: s.avis("Mode BEAST"))
        self.assertEqual(len(s.avis("Mode BEAST")), 1)
        self.assertNotIn("3080 actif", s.avis("Mode BEAST")[0])

    def test_chargeur_branche_et_debranche_dix_fois_aucun_avis(self):
        s = self.scene()
        s.etat(); s.demarrer()
        for _ in range(10):
            s.etat("SILENT", on_ac=False)
            s.etat()
        self.assertEqual(s.avis(), [])

    def test_batterie_qui_oscille_aucun_avis_ni_commande(self):
        """Les avis de batterie basse sont ceux de Plasma (PowerDevil) : SMOKY n'en ajoute pas."""
        s = self.scene()
        s.etat("SILENT", on_ac=False); s.demarrer()
        avant = s.appels()
        for i in range(12):
            s.etat("SILENT", on_ac=False, battery={"percent": 9 + i % 3, "status": "Discharging"}, attente=0.1)
        self.assertEqual(s.appels(), avant)

    def test_smokyd_redemarre_rien_de_redit(self):
        """smokyd arrêté (fichier absent, illisible) puis revenu avec le même état."""
        s = self.scene()
        xg = dict(mode="BEAST", egpu_connected=True, egpu_enabled=True)
        s.etat(); s.demarrer(); s.etat(**xg)
        s.attendre(lambda: s.avis("Mode BEAST"))
        for _ in range(3):
            (s.d / "run/state.json").unlink(); time.sleep(0.15)
            (s.d / "run/state.json").write_text("{"); time.sleep(0.15)
            s.etat(**xg)
        self.assertEqual(len(s.avis("Mode BEAST")), 1)

    def test_smoky_notify_redemarre_rien_de_redit(self):
        """systemd relance le service (Restart=on-failure) : ni la mise à jour, ni le retour arrière, ni BEAST en double."""
        s = self.scene()
        s.ecrire("update.json", {"state": "ready", "staged": {"digest": "sha256:abc"}})
        s.ecrire("sante.json", {"state": "retour", "rate": "sha256:raté"})
        s.etat("BEAST", egpu_connected=True, egpu_enabled=True)
        for _ in range(3):
            s.demarrer(); s.arreter()
        self.assertEqual(len(s.avis("Mise à jour")), 1)
        self.assertEqual(len(s.avis("Retour à la version")), 1)
        self.assertEqual(len(s.avis("Mode BEAST")), 1)

    def test_avis_important_redit_si_plasma_n_a_rien_affiche(self):
        """Ouverture de session : le service des notifications n'est pas encore là. Retour arrière et mise à jour ne se
        disent qu'une fois : un envoi raté ne compte pas comme dit."""
        s = self.scene(SMOKY_NOTIFY_ENCORE="0.1")
        s.faux("notify-send", f'n=$(grep -c "^notify-send" {s.d}/log); [ "$n" -gt 2 ] && echo "vu $*" >> {s.d}/log || exit 1')
        s.ecrire("sante.json", {"state": "retour", "rate": "sha256:raté"})
        s.etat(); s.demarrer()
        s.attendre(lambda: s.appels("vu"), 3); s.calme()
        self.assertEqual(len([l for l in s.appels("vu") if "Retour à la version" in l]), 1)

    def test_nouvelle_mise_a_jour_annoncee(self):
        s = self.scene()
        s.etat(); s.demarrer()
        for e in ("a", "a", "b"):
            s.ecrire("update.json", {"state": "ready", "staged": {"digest": e}})
            s.etat(); s.calme()
        self.assertEqual(len(s.avis("Mise à jour")), 2)

    def test_mise_a_jour_oubliee_rappelee_tous_les_3_jours(self):
        """Le PC se met en veille au lieu de redémarrer : la mise à jour prête est redite, mais pas à chaque lecture."""
        s = self.scene()
        s.etat(); s.demarrer()
        for jours in (0, 1, 4, 5, 7):
            depuis = (datetime.now().astimezone() - timedelta(days=jours)).isoformat(timespec="seconds")
            s.ecrire("update.json", {"state": "ready", "staged": {"digest": "a"}, "since": depuis})
            s.etat(); s.calme()
        self.assertEqual(len(s.avis("Mise à jour")), 3)         # prête, puis après 3 et 6 jours
        s.ecrire("update.json", {"state": "ready", "staged": {"digest": "a"}, "since": "n'importe quoi"})
        s.etat(); s.calme()
        self.assertTrue(s.p.poll() is None)


class NePasDeranger(unittest.TestCase):
    def test_xg_branche_ni_fenetre_ni_avis_critique(self):
        """Plasma montre quand même les avis « critiques » en « Ne pas déranger » : un avis normal va dans l'historique."""
        s = Scene(ne_pas_deranger="true")
        self.addCleanup(s.arreter)
        s.etat(); s.demarrer()
        s.etat(hint="xg_detected", egpu_connected=True)
        s.attendre(lambda: s.appels("fenetre") or s.avis("XG Mobile")); s.calme()
        self.assertEqual(s.appels("fenetre"), [])
        self.assertEqual(len(s.avis("XG Mobile")), 1)
        self.assertNotIn("critical", s.avis("XG Mobile")[0])
        self.assertIn("SMOKY Helper", s.avis("XG Mobile")[0])

    def test_sans_reponse_de_plasma_la_question_est_posee(self):
        s = Scene()
        self.addCleanup(s.arreter)
        s.faux("busctl", "exit 1")
        s.etat(); s.demarrer()
        s.etat(hint="xg_detected", egpu_connected=True)
        s.attendre(lambda: s.appels("fenetre") or s.avis("XG Mobile")); s.calme()
        self.assertEqual(s.appels("fenetre"), ["fenetre --xg"])


class Attente(unittest.TestCase):
    """smoky-notify dort jusqu'à ce que smokyd écrive : aucun réveil à lui, et l'avis part tout de suite."""

    def test_avis_immediat_et_aucun_reveil_entre_deux_ecritures(self):
        s = Scene(SMOKY_NOTIFY_POLL="30")
        self.addCleanup(s.arreter)
        s.etat(); s.demarrer()

        def reveils():
            t = Path(f"/proc/{s.p.pid}/status").read_text()
            return int(t.split("\nvoluntary_ctxt_switches:")[1].split()[0])
        avant = reveils(); time.sleep(2)
        self.assertEqual(reveils() - avant, 0)
        s.etat("BEAST", forced=True, attente=0)
        s.attendre(lambda: s.avis("Mode BEAST"), 5)
        self.assertEqual(len(s.avis("Mode BEAST")), 1)          # avec l'ancienne attente fixe : 30 s
        for i in range(3):                                      # la surveillance continue après chaque écriture
            s.etat()
        s.ecrire("update.json", {"state": "ready", "staged": {"digest": "x"}})
        s.etat()
        s.attendre(lambda: s.avis("Mise à jour"), 5)
        self.assertEqual(len(s.avis("Mise à jour")), 1)


class Duree(unittest.TestCase):
    """Le service vit des jours : ni fuite, ni commandes en rafale, et un écran muet au réveil finit par être réglé."""

    def scene(self, **k):
        s = Scene(**k)
        self.addCleanup(s.arreter)
        return s

    def test_ecran_muet_au_reveil_retente_puis_abandonne(self):
        s = self.scene(SMOKY_NOTIFY_ECRAN="0.3")
        s.faux("kscreen-doctor", f"""[ -e {s.d}/muet ] && exit 1
[ "$1" = -j ] && echo '{{"outputs":[{{"name":"eDP-1","connected":true,"enabled":true,"currentModeId":"1",'\\
'"modes":[{{"id":"1","refreshRate":120.0,"size":1}},{{"id":"2","refreshRate":60.0,"size":1}}]}}]}}'
exit 0""")
        s.etat(); s.demarrer()
        (s.d / "muet").touch()                                  # veille, chargeur retiré, réveil : KWin ne répond pas encore
        s.etat("SILENT", on_ac=False); s.calme()
        self.assertEqual(s.appels("kscreen-doctor output"), [])
        (s.d / "muet").unlink()
        s.etat("SILENT", on_ac=False); s.calme()                # état suivant de smokyd, rien n'a changé
        self.assertEqual(s.appels("kscreen-doctor output"), ["kscreen-doctor output.eDP-1.mode.2"])
        (s.d / "muet").touch()                                  # jamais de réponse : cinq essais, pas un par état
        avant = len(s.appels("kscreen-doctor"))
        s.etat(); s.calme()
        for _ in range(12):
            s.etat(attente=0.4)
        s.calme()
        self.assertEqual(len(s.appels("kscreen-doctor")) - avant, 6)

    def test_mille_changements_sans_fuite(self):
        """smokyd et /run/smoky disparaissent et reviennent, l'état change mille fois : mémoire et descripteurs stables."""
        # le faux écran ne répond pas : le nouvel essai, toutes les 10 s (vérifié ci-dessus), tomberait au milieu sur une machine lente
        s = self.scene(SMOKY_NOTIFY_ECRAN="3600")
        for i in range(5):
            s.etat()
        s.demarrer()

        def mesure():
            p = Path(f"/proc/{s.p.pid}")
            return (int((p / "status").read_text().split("VmRSS:")[1].split()[0]), len(os.listdir(p / "fd")),
                    len(os.listdir(p / "task")))

        def etats(n):
            for i in range(n):
                s.etat("SECTEUR", attente=0.002, hint=("none", "xg_detected")[i % 2], cpu_temp_c=50 + i % 45)
                if i % 100 == 50:                               # smokyd relancé : le fichier disparaît un instant
                    (s.d / "run/state.json").unlink()
                    time.sleep(0.12)
            s.calme()
        etats(300)
        (rss, fd, _), avis = mesure(), len(s.appels())
        etats(1000)
        rss2, fd2, fils = mesure()
        self.assertEqual((fd2, fils), (fd, 1))
        self.assertLess(rss2 - rss, 1024, "ko de plus")
        self.assertEqual(len(s.appels()), avis)                 # et aucune commande de plus
        self.assertEqual(len(s.appels("fenetre")), 1)


class Service(unittest.TestCase):
    def test_commande_du_service_demarre(self):
        """La commande exacte de smoky-notify.service tourne et annonce BEAST."""
        unite = UNITES / "smoky-notify.service"
        lignes = dict(l.split("=", 1) for l in unite.read_text().splitlines() if "=" in l and not l.startswith("#"))
        programme, *args = lignes["ExecStart"].split()
        self.assertEqual(programme, "/usr/bin/smoky-session")
        s = Scene()
        self.addCleanup(s.arreter)
        s.etat()
        s.p = subprocess.Popen([SESSION, *args], env=s.env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        s.attendre(lambda: s.appels("kscreen-doctor")); s.calme()
        s.etat("BEAST", forced=True)
        s.attendre(lambda: s.avis("Mode BEAST"))
        self.assertEqual(len(s.avis("Mode BEAST")), 1)


if __name__ == "__main__":
    unittest.main()
