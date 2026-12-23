"""Script de mise à jour (/usr/libexec/smoky/maj) avec un faux bootc : prête, à jour, erreur, batterie, jeu en cours,
connexion limitée, pause et reprise, version mise de côté, place libre (v1.20)."""
import json, os, re, signal, subprocess, tempfile, textwrap, time, unittest
from datetime import datetime, timedelta
from pathlib import Path
MAJ = os.environ.get("SMOKY_MAJ", str(Path(__file__).resolve().parents[2] / "system/usr/libexec/smoky/maj"))


class Maj(unittest.TestCase):
    def run_maj(self, staged, rc=0, ac="1", auto=False, sante_rc=0, etat=None, pendant=None, check="", panne="", nm="4 0",
                lent=False, avant=None, sante_etat=None, env=None, pannes_etat=0):
        """pendant(dossier) : appelé une fois « maj » en attente (partie en cours) ou, avec lent=True, pendant que le faux
        bootc télécharge. check : sortie de « bootc upgrade --check ». nm : Connectivity et Metered de NetworkManager.
        avant : update.json déjà là. sante_etat : /var/lib/smoky/sante.json."""
        d = Path(tempfile.mkdtemp())
        (d / "bin").mkdir()
        sante = d / "bin/sante"
        sante.write_text(f"#!/bin/sh\necho \"$@\" >> {d}/sante-appels\nexit {sante_rc}\n")
        sante.chmod(0o755)
        (d / "bin/rpm-ostree").write_text(f"#!/bin/sh\necho \"$@\" >> {d}/rpm-ostree-appels\n")
        (d / "bin/rpm-ostree").chmod(0o755)
        st = {"status": {"booted": {"image": {"imageDigest": "sha256:old", "timestamp": "2026-12-01T10:00:00Z"}},
                         "staged": {"image": {"imageDigest": staged}} if staged else None}}
        (d / "status.json").write_text(json.dumps(st))
        fake = d / "bin/bootc"
        fake.write_text(textwrap.dedent(f"""\
            #!/bin/sh
            echo "$@" >> {d}/appels
            if [ "$2" = --check ]; then cat {d}/check; exit 0; fi
            if [ "$1" = upgrade ] && [ -e {d}/lent ]; then echo $$ > {d}/telecharge; sleep 60; exit 0; fi
            if [ "$1" = upgrade ]; then [ {rc} -eq 0 ] || {{ cat {d}/panne >&2; exit {rc}; }}; exit 0; fi
            n=$(cat {d}/pannes-etat); echo $((n-1)) > {d}/pannes-etat
            if [ "$n" -gt 0 ]; then echo "error: occupé" >&2; exit 1; fi
            cat {d}/status.json
            """))
        (d / "pannes-etat").write_text(f"{pannes_etat}\n")
        fake.chmod(0o755)
        (d / "check").write_text(check)
        (d / "panne").write_text((panne or "error: réseau injoignable") + "\n")
        (d / "nm").write_text("".join(f"u {n}\n" for n in nm.split()))
        (d / "bin/busctl").write_text(f"#!/bin/sh\ncat {d}/nm\n")
        (d / "bin/busctl").chmod(0o755)
        if lent:
            (d / "lent").touch()
        if sante_etat:
            (d / "sante.json").write_text(json.dumps(sante_etat))
        ps = d / "sys/class/power_supply/ADP0"; ps.mkdir(parents=True)
        (ps / "type").write_text("Mains\n"); (ps / "online").write_text(ac + "\n")
        env = {**os.environ, "PATH": f"{d}/bin:{os.environ['PATH']}", "SMOKY_RUN_DIR": str(d / "run"), "SMOKY_SYSFS_ROOT": str(d),
               "SMOKY_SANTE": str(sante), "SMOKY_MAJ_PAS_JEU": "0.05",
               "SMOKY_MAJ_PAS_SUIVI": "0.05", "SMOKY_MAJ_PAS_ESSAI": "0", "SMOKY_SANTE_STATE": str(d / "sante.json"), **(env or {})}
        (d / "run").mkdir()
        if etat is not None:
            (d / "run/state.json").write_text(etat)
        if avant:
            (d / "run/update.json").write_text(json.dumps(avant))
        p = subprocess.Popen(["python3", MAJ] + (["--auto"] if auto else []), env=env, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(p.kill)
        debut = p.stdout.readline() if pendant and not lent else ""
        if lent:
            for _ in range(200):
                if (d / "telecharge").exists() and (d / "telecharge").read_text().strip():
                    break
                time.sleep(0.05)
            pendant(d) if pendant else None
        elif pendant:
            self.assertIn("partie en cours", debut)
            self.assertFalse((d / "appels").exists(), "bootc lancé pendant la partie")
            pendant(d)
        out, err = p.communicate(timeout=30)
        r = subprocess.CompletedProcess(p.args, p.returncode, debut + out, err)
        up = d / "run/update.json"
        return r, (json.loads(up.read_text()) if up.exists() else None), d

    def test_prete(self):
        r, up, d = self.run_maj("sha256:new")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(up["state"], "ready")
        self.assertEqual(up["staged"]["digest"], "sha256:new")
        self.assertEqual(oct((d / "run/update.json").stat().st_mode & 0o777), "0o644")
        self.assertNotIn("--apply", (d / "appels").read_text())   # jamais de redémarrage automatique

    def test_prete_arme_le_demarrage_surveille(self):
        _, up, d = self.run_maj("sha256:new")
        self.assertEqual((d / "sante-appels").read_text().split(), ["arme", "sha256:new", "sha256:old"])
        self.assertTrue(up["watched"])

    def test_version_prete_toujours_armee(self):
        """bootc occupé juste après avoir préparé la version : elle restait prête mais sans surveillance, donc sans retour
        automatique si elle ne démarre pas."""
        r, up, d = self.run_maj("sha256:new", pannes_etat=2)
        self.assertEqual((r.returncode, up["state"], up.get("watched")), (0, "ready", True), r.stderr)
        self.assertEqual((d / "sante-appels").read_text().split(), ["arme", "sha256:new", "sha256:old"])
        r, up, _ = self.run_maj("sha256:new", pannes_etat=9)
        self.assertEqual((r.returncode, up["state"]), (1, "error"))
        self.assertNotIn("Expecting value", up["message"])

    def test_version_ratee_ignoree(self):
        _, up, d = self.run_maj("sha256:new", sante_rc=3)
        self.assertEqual(up["state"], "ignored")
        self.assertIn("cleanup", (d / "rpm-ostree-appels").read_text())

    def test_decision_en_attente(self):
        _, up, _ = self.run_maj("sha256:new", sante_rc=4)
        self.assertEqual(up["state"], "waiting")

    def test_a_jour(self):
        _, up, _ = self.run_maj(None)
        self.assertEqual(up["state"], "up-to-date")

    def test_erreur(self):
        r, up, _ = self.run_maj(None, rc=1)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(up["state"], "error")
        self.assertIn("réseau", up["message"])

    def test_batterie_auto(self):
        r, up, d = self.run_maj("sha256:new", ac="0", auto=True)
        self.assertEqual(r.returncode, 0)
        self.assertIsNone(up)
        self.assertFalse((d / "appels").exists())

    def test_batterie_manuel(self):
        _, up, _ = self.run_maj("sha256:new", ac="0")
        self.assertEqual(up["state"], "ready")

    JEU = '{"mode": "SECTEUR", "game": {"active": true, "name": "Hades II"}}'
    FINI = '{"mode": "SECTEUR", "game": {"active": false, "name": null}}'

    def test_jeu_en_cours_attend_la_fin(self):
        r, up, _ = self.run_maj("sha256:new", auto=True, etat=self.JEU,
                                pendant=lambda d: (d / "run/state.json").write_text(self.FINI))
        self.assertEqual((r.returncode, up["state"]), (0, "ready"), r.stderr)

    def test_jeu_fini_debranche_reporte(self):
        def fin(d):
            (d / "sys/class/power_supply/ADP0/online").write_text("0\n")
            (d / "run/state.json").write_text(self.FINI)
        r, up, d = self.run_maj("sha256:new", auto=True, etat=self.JEU, pendant=fin)
        self.assertEqual((r.returncode, up), (0, None))
        self.assertFalse((d / "appels").exists())

    def test_jeu_en_cours_demande_a_la_main(self):
        _, up, _ = self.run_maj("sha256:new", etat=self.JEU)          # demandée par Smoky : jamais retenue
        self.assertEqual(up["state"], "ready")

    def test_etat_illisible_ou_ancien_smokyd(self):
        for etat in ("", "[]", '{"mode": "SECTEUR"}', '{"game": null}', '{"game": {"active": "oui"}}'):
            _, up, _ = self.run_maj("sha256:new", auto=True, etat=etat)
            self.assertEqual(up["state"], "ready", etat)

    # ---------------------------------------------------------------- v1.20 : parcours complet
    # sortie de bootc 1.17.6 (cli.rs, ManifestDiff::print) ; GLib met une espace insécable avant l'unité
    NOUVELLE = ("Update available for: ostree-unverified-registry:ghcr.io/smokytwt/smoky-os-linux:latest\n  Digest: sha256:new\n"
                "Total new layers: 201   Size: 4.3\u00a0GB\nRemoved layers:   99    Size: 5.1\u00a0GB\n"
                "Added layers:     180   Size: 4.2\u00a0GB\n")
    PRETE = {"state": "ready", "staged": {"digest": "sha256:new"}, "since": "2026-12-20T08:00:00+01:00", "size": "4,2 Go"}

    @staticmethod
    def il_y_a(heures):
        return (datetime.now().astimezone() - timedelta(hours=heures)).isoformat(timespec="seconds")

    def telechargements(self, d):
        f = d / "appels"
        return [a for a in f.read_text().splitlines() if a.startswith("upgrade") and "--check" not in a] if f.exists() else []

    def test_taille_connue_avant_de_telecharger(self):
        r, up, d = self.run_maj("sha256:new", check=self.NOUVELLE)
        self.assertIn("4,2 Go à télécharger", r.stdout)
        self.assertEqual((up["state"], up["size"]), ("ready", "4,2 Go"))
        self.assertEqual((d / "appels").read_text().splitlines()[0], "upgrade --check")

    def test_version_mise_de_cote_pas_retelechargee(self):
        """« Garder » retire la version ratée : sans ce contrôle, ses Go revenaient toutes les 6 h."""
        _, up, d = self.run_maj("sha256:new", check=self.NOUVELLE, sante_rc=3, sante_etat={"ignorees": ["sha256:new"]})
        self.assertEqual(up["state"], "ignored")
        self.assertEqual(self.telechargements(d), [])

    def test_decision_en_attente_ne_prepare_rien(self):
        """Une version préparée ici ferait disparaître la question, puis démarrerait sans surveillance."""
        _, up, d = self.run_maj("sha256:new", check=self.NOUVELLE, sante_rc=4, sante_etat={"retour": {"rate": "sha256:x"}})
        self.assertEqual(up["state"], "waiting")
        self.assertFalse((d / "appels").exists())

    def test_partage_du_telephone(self):
        for nm in ("4 1", "4 3"):
            r, up, d = self.run_maj("sha256:new", auto=True, nm=nm)
            self.assertEqual((r.returncode, up), (0, None))
            self.assertFalse((d / "appels").exists())
        self.assertEqual(self.run_maj("sha256:new", nm="4 3")[1]["state"], "ready")      # demandée par Smoky : elle va au bout
        self.assertEqual(self.run_maj("sha256:new", auto=True, nm="4 4")[1]["state"], "ready")

    def pause(self, action, avant=None):
        r, up, d = self.run_maj("sha256:new", auto=True, lent=True, pendant=action, avant=avant, check=self.NOUVELLE,
                                etat=self.FINI)
        self.assertEqual(r.returncode, 0, r.stderr)
        groupe = (d / "telecharge").read_text().strip()                 # bootc et ce qu'il a lancé : tout est arrêté
        for _ in range(100):
            if not (reste := self.vivants(groupe)):
                break
            time.sleep(0.05)
        self.assertEqual(reste, [])
        return up

    @staticmethod
    def vivants(groupe):
        """Processus du groupe, sans ceux déjà morts que leur parent n'a pas encore relevés (état Z)."""
        r = []
        for f in Path("/proc").glob("[0-9]*/stat"):
            try:
                etat, _, g = f.read_text().rsplit(")", 1)[1].split()[:3]
            except OSError:
                continue
            if g == groupe and etat != "Z":
                r.append(f.parent.name)
        return r

    def test_debranche_en_plein_telechargement(self):
        up = self.pause(lambda d: (d / "sys/class/power_supply/ADP0/online").write_text("0\n"))
        self.assertEqual(up["state"], "waiting")
        self.assertIn("sur batterie", up["message"])

    def test_telephone_ou_jeu_en_plein_telechargement(self):
        self.assertIn("connexion limitée", self.pause(lambda d: (d / "nm").write_text("u 4\nu 1\n"))["message"])
        self.assertIn("partie en cours", self.pause(lambda d: (d / "run/state.json").write_text(self.JEU))["message"])

    def test_pause_garde_la_version_deja_prete(self):
        avant = {**self.PRETE, "checked": self.il_y_a(8)}
        up = self.pause(lambda d: (d / "sys/class/power_supply/ADP0/online").write_text("0\n"), avant)
        self.assertEqual(up, avant)                                     # « Redémarrer pour installer » reste proposé

    def test_connexion_trop_lente(self):
        r, up, _ = self.run_maj("sha256:new", lent=True, check=self.NOUVELLE, env={"SMOKY_MAJ_DUREE_MAX": "1"})
        self.assertEqual((r.returncode, up["state"]), (0, "waiting"), r.stderr)

    def test_service_arrete(self):
        """systemctl stop, extinction : l'état ne reste pas à « checking » (bouton de Helper bloqué)."""
        def tuer(d):
            pid = int(re.search(r"PPid:\s+(\d+)", Path(f"/proc/{(d / 'telecharge').read_text().strip()}/status").read_text())[1])
            os.kill(pid, signal.SIGTERM)
        self.assertEqual(self.pause(tuer)["state"], "waiting")

    def test_une_verification_aboutie_suffit_pour_6_h(self):
        for etat, heures, passe in (("up-to-date", 1, False), ("ready", 3, False), ("up-to-date", 7, True), ("error", 1, True),
                                    ("waiting", 1, True), ("checking", 1, True), ("up-to-date", -5, True)):
            _, _, d = self.run_maj(None, auto=True, avant={"state": etat, "checked": self.il_y_a(heures)})
            self.assertEqual((d / "appels").exists(), passe, (etat, heures))
        _, _, d = self.run_maj(None, avant={"state": "up-to-date", "checked": self.il_y_a(1)})
        self.assertTrue((d / "appels").exists())                        # demandée par Smoky : toujours

    COUPE = "error: Upgrading: Pulling: pinging container registry ghcr.io: dial tcp: lookup ghcr.io: no such host"

    def test_panne_de_reseau(self):
        avant = {"state": "up-to-date", "checked": self.il_y_a(8)}
        r, up, _ = self.run_maj(None, rc=1, panne=self.COUPE, auto=True, avant=avant)
        self.assertEqual((r.returncode, up), (0, avant))                # rien d'inquiétant à montrer : on réessaie
        r, up, _ = self.run_maj(None, rc=1, panne=self.COUPE)
        self.assertEqual((r.returncode, up["state"]), (1, "error"))
        self.assertIn("injoignable", up["message"])

    def test_page_de_connexion(self):
        _, up, _ = self.run_maj(None, rc=1, nm="2 0", panne="error: tls: failed to verify certificate: x509")
        self.assertIn("ouvre Firefox", up["message"])

    def test_pas_assez_de_place(self):
        texte = ("error: Upgrading: Insufficient free space for ghcr.io/smokytwt/smoky-os-linux:latest "
                 "(available: 2.1\u00a0GB required: 4.3\u00a0GB)")
        _, up, _ = self.run_maj(None, rc=1, panne=texte, auto=True)
        self.assertEqual(up["state"], "error")
        self.assertIn("4,3 Go à télécharger, 2,1 Go libres", up["message"])

    def test_echec_garde_la_version_deja_prete(self):
        avant = {**self.PRETE, "checked": self.il_y_a(8)}
        r, up, _ = self.run_maj(None, rc=1, avant=avant)
        self.assertEqual((r.returncode, up), (1, avant))

    def test_prete_depuis(self):
        """Mise à jour prête mais jamais installée : on sait depuis quand."""
        _, up, _ = self.run_maj("sha256:new", avant={**self.PRETE, "checked": self.il_y_a(8)})
        self.assertEqual((up["since"], up["size"]), (self.PRETE["since"], "4,2 Go"))
        _, up, _ = self.run_maj("sha256:new")
        self.assertLess(abs((datetime.now().astimezone() - datetime.fromisoformat(up["since"])).total_seconds()), 60)

    UNITES = Path(os.environ.get("SMOKY_UNITES", "/usr/lib/systemd/system" if "SMOKY_MAJ" in os.environ
                                 else Path(MAJ).parents[2] / "lib/systemd/system"))

    def test_minuteur(self):
        """Sur batterie, systemd ne lance même pas Python ; une vérification empêchée est rattrapée en moins d'une heure."""
        self.assertIn("ConditionACPower=true", (self.UNITES / "smoky-maj-auto.service").read_text().splitlines())
        self.assertNotIn("ConditionACPower=true", (self.UNITES / "smoky-maj.service").read_text())
        self.assertIn("OnUnitActiveSec=30min", (self.UNITES / "smoky-maj-auto.timer").read_text().splitlines())


if __name__ == "__main__":
    unittest.main()
