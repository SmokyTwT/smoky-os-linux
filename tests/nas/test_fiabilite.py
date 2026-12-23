"""SMOKY NAS, fiabilité (audit v1.18) : trousseau muet, disque plein, synchro coupée, deux synchros à la fois, heure
fausse, état perdu.
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/nas
"""
import json, os, subprocess, sys, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_nas as tn  # noqa: E402


class Synchro(tn.Base):
    def paires(self, *noms, sens="deux sens"):
        c, _ = self.connect()
        for n in noms:
            (self.local / n).mkdir()
            c["paires"].append(self.core.new_pair(str(self.local / n), "Photos", n, sens))
        self.core.save_config(c)
        return c

    def test_reglages_lisibles_par_soi_seul(self):
        ancien = os.umask(0o022)
        self.addCleanup(os.umask, ancien)
        self.paires("Un")
        self.assertEqual(oct(self.core.config_path().stat().st_mode & 0o777), "0o600")

    def test_trousseau_muet(self):
        """secret-tool attend le mot de passe de KWallet : erreur non prévue, l'appli restait « occupée » pour toujours."""
        lent = subprocess.TimeoutExpired("secret-tool", 20)
        for erreur in (lent, FileNotFoundError(2, "secret-tool")):
            with mock.patch.object(self.core.subprocess, "run", side_effect=erreur):
                with self.assertRaises(self.core.NasError):
                    self.core.secret_get("smoky", "192.168.1.50")
                with self.assertRaises(self.core.NasError):
                    self.core.secret_set("smoky", "192.168.1.50", "x")
                self.core.secret_clear("smoky", "192.168.1.50")

    def test_une_paire_qui_ne_repond_pas_n_efface_pas_les_autres(self):
        """La 1re paire venait de finir sa synchro initiale ; la 2e dépasse le délai : tout l'état était perdu, et la
        1re repartait en « --resync » (le PC gagne sur les versions plus récentes du NAS)."""
        c = self.paires("Un", "Deux", "Trois")
        vrai = self.core._rclone

        def rclone(args, *a, **k):
            if args[1].endswith("Deux"):
                raise self.core.NasError("le NAS ne répond pas")
            return vrai(args, *a, **k)
        with mock.patch.object(self.core, "_rclone", rclone):
            state = self.core.sync_all(c)
        un, deux, trois = (self.core.load_state()[p["id"]] for p in c["paires"])
        self.assertTrue(un["initialise"])
        self.assertEqual((deux["ok"], deux["message"]), (False, "le NAS ne répond pas"))
        self.assertTrue(trois["ok"])
        self.assertEqual(state, self.core.load_state())

    def test_resync_garde_la_version_la_plus_recente(self):
        c = self.paires("Un")
        self.core.sync_all(c)
        bis = [x["args"] for x in self.calls() if x["args"][0] == "bisync"][0]
        self.assertEqual(bis[bis.index("--resync-mode") + 1], "newer")

    def test_synchro_coupee_reprise_toute_seule(self):
        """PC éteint pendant une synchro : rclone laissait son verrou, toutes les suivantes échouaient."""
        c = self.paires("Un")
        self.core.sync_all(c)
        bis = [x["args"] for x in self.calls() if x["args"][0] == "bisync"][0]
        self.assertIn("--recover", bis)
        self.assertIn("--max-lock", bis)

    def test_listes_perdues_resync_tout_de_suite(self):
        """rclone exige --resync (listes perdues) : la synchro restait en échec pour toujours."""
        c, vus = self.paires("Un"), []

        def rclone(args, *a, **k):
            vus.append("--resync" in args)
            return subprocess.CompletedProcess(args, 7 if len(vus) in (2, 4) else 0, "", {
                2: "Bisync critical error: cannot find prior Path1 or Path2 listings, likely due to critical error",
                4: "Bisync critical error: connection reset"}.get(len(vus), ""))
        with mock.patch.object(self.core, "_rclone", rclone):
            self.core.sync_all(c, "x")
            st = self.core.sync_all(c, "x")[c["paires"][0]["id"]]
            self.assertEqual((st["ok"], st["initialise"]), (True, True))
            st = self.core.sync_all(c, "x")[c["paires"][0]["id"]]       # réseau coupé : pas de --resync, on réessaiera
        self.assertEqual(vus, [True, False, True, False])
        self.assertEqual((st["ok"], st["initialise"]), (False, True))

    def test_deux_synchros_en_meme_temps(self):
        c = self.paires("Un")
        dedans = []

        def rclone(args, *a, **k):
            with self.assertRaises(self.core.NasError):
                self.core.sync_all(c, "x")                      # le minuteur passe pendant « Synchroniser »
            dedans.append(1)
            return subprocess.CompletedProcess(args, 0, "", "")
        with mock.patch.object(self.core, "_rclone", rclone):
            self.core.sync_all(c, "x")
        self.assertEqual(dedans, [1])

    def test_heure_fausse(self):
        """Synchro faite avec une horloge en 2031 : sur batterie, plus aucune synchro automatique jusqu'en 2031."""
        with mock.patch.object(self.core, "sur_secteur", return_value=False):
            n = time.time()
            self.assertFalse(self.core.attendre_sur_batterie({"a": {"quand": n + 1e8}}, n))
            self.assertTrue(self.core.attendre_sur_batterie({"a": {"quand": n - 60}}, n))

    def test_reglages_abimes(self):
        for f, lire in ((self.core.config_path(), self.core.load_config), (self.core.state_path(), self.core.load_state)):
            f.parent.mkdir(parents=True, exist_ok=True)
            for contenu in ("[]", "null", "3", '{"paires": 3}', '{"a": 1}'):
                f.write_text(contenu)
                d = lire()
                self.assertIsInstance(d, dict)
                if "paires" in d:
                    self.assertIsInstance(d["paires"], list)
        self.assertFalse(self.core.alerte({"paires": []}, self.core.load_state()))

    def test_reglages_sur_le_disque_avant_le_renommage(self):
        ordre, vrai = [], os.fsync
        with mock.patch("os.fsync", lambda fd: (ordre.append(1), vrai(fd))[1]):
            self.core.save_config({"adresse": "a", "paires": []})
        self.assertTrue(ordre)


@unittest.skipUnless(os.environ.get("SMOKY_VRAI_RCLONE"), "SMOKY_VRAI_RCLONE=/chemin/rclone (1.66 ou plus)")
class VraiRclone(tn.Base):
    """Mêmes options, sur deux dossiers de cette machine."""

    def setUp(self):
        super().setUp()
        self.nas = self.d / "nas"
        self.nas.mkdir()
        p = mock.patch.dict(os.environ, XDG_CACHE_HOME=str(self.d / "cache"), RCLONE_CONFIG="/dev/null")
        p.start()
        self.addCleanup(p.stop)

    def synchro(self):
        c = {"paires": [{"id": "p", "local": str(self.local), "partage": "", "dossier": "", "sens": "deux sens"}]}
        with mock.patch.object(self.core, "_remote", lambda c, chemin="": str(self.nas)), \
             mock.patch.object(self.core, "RCLONE", os.environ["SMOKY_VRAI_RCLONE"]):
            return self.core.sync_all(c, "x")["p"]

    def test_etat_perdu_garde_le_plus_recent(self):
        (self.local / "cours.txt").write_text("ancien, sur le PC")
        os.utime(self.local / "cours.txt", (1e9, 1e9))
        (self.nas / "cours.txt").write_text("corrigé hier, sur le NAS")
        self.assertTrue(self.synchro()["ok"])
        self.assertEqual((self.local / "cours.txt").read_text(), "corrigé hier, sur le NAS")

    def test_verrou_d_une_synchro_coupee(self):
        (self.local / "a.txt").write_text("a")
        self.assertTrue(self.synchro()["ok"])
        base = next((self.d / "cache/rclone/bisync").glob("*.path1.lst"))
        verrou = base.with_name(base.name.removesuffix(".path1.lst") + ".lck")
        def coupee(expire):
            verrou.write_text(json.dumps({"Session": "x", "PID": "1", "TimeRenewed": "2020-12-01T10:00:00Z",
                                          "TimeExpires": expire}))
        (self.local / "b.txt").write_text("b")
        coupee("2099-01-01T00:00:00Z")
        self.assertEqual(self.synchro()["message"], "synchro précédente coupée, reprise au prochain passage")
        for nom in ("b.txt", "c.txt"):                       # sans avant-dernière liste (code 7), puis avec
            (self.local / nom).write_text(nom)
            coupee("2020-12-01T10:02:00Z")
            st = self.synchro()
            self.assertTrue(st["ok"], st)
            self.assertTrue((self.nas / nom).exists())
            self.assertTrue(st["initialise"])
        (self.local / "a.txt").unlink()                       # et une suppression passe de nouveau normalement
        self.assertTrue(self.synchro()["ok"])
        self.assertFalse((self.nas / "a.txt").exists())


if __name__ == "__main__":
    unittest.main()
