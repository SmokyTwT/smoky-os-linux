"""La synchro de fond en Rust fait-elle ce que faisait la v1.27 en Python (tests/nas/anciens/v1_27) ? Les deux programmes sur les mêmes
situations, tirées au hasard : mêmes commandes rclone, mêmes fichiers, mêmes messages, même code de sortie.
Un essai raté donne sa graine. GRAINE=$RANDOM : d'autres situations ; TIRAGES=<n> : plus de situations.
SMOKY_VRAI_RCLONE=/chemin/rclone (1.66 ou plus) : et les mêmes dossiers à la fin, avec le vrai rclone.
    python3 -m unittest discover -s tests/nas
"""
import json, os, random, shutil, subprocess, sys, time, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from outils import ANCIEN, NAS, SECRET, Bac  # noqa: E402

GRAINE = int(os.environ.get("GRAINE", "1228"))                   # fixe : la construction ne dépend jamais du hasard
TIRAGES = float(os.environ.get("TIRAGES", "1"))
JOUR = 86400
PLAINTES = ("ERROR : connexion perdue", "", "un\ndeux\n\n", "x" * 400, "é" * 200, "a\r\nfin\r\n", "NOTICE: rclone deletefile /x/y.lck", "<b>gras</b>",
            "Bisync critical error: cannot find prior Path1 or Path2 listings, likely due to critical error on prior run\nfin",
            "Must run --resync to recover.")


class Equivalence(Bac):
    def situation(self, h):
        maintenant = time.time()
        date = lambda: h.choice((0, None, int(maintenant - h.choice((60, 3600, 3 * JOUR, 6.9 * JOUR, 8 * JOUR, 40 * JOUR))),
                                 maintenant - 9.5 * JOUR, int(maintenant + 1e6)))
        paires, etat = [], {}
        for i in range(h.randint(0, 6)):
            nom = h.choice(("Cours", "Photos & vidéos", "a b", "<i>x</i>", "é,è", "Projets")) + str(i)
            p = self.paire(nom, h.choice(("sauvegarde", "deux sens")), f"p{i}")
            p["partage"] = h.choice(("Photos", "Cours et projets", "/Sauvegardes/"))
            p["dossier"] = h.choice(("", nom, "a/b/", "SMOKY OS/z13/Documents"))
            if h.random() < .7:
                p["cree"] = date()
            if h.random() < .15:
                p["local"] = h.choice((str(self.d / "absent"), "/dev/null"))
            if h.random() < .2:
                p["inconnu"] = {"garder": 1}
            paires.append(p)
            if h.random() < .7:
                e = {"ok": h.random() < .5, "quand": date(), "message": h.choice(("à jour", "ERROR <x> & co"))}
                if h.random() < .6:
                    e["reussi"] = date()
                if h.random() < .6:
                    e["initialise"] = h.random() < .8
                etat[f"p{i}"] = {k: v for k, v in e.items() if v is not None}
        if h.random() < .3:
            etat["_alerte"] = h.choice((time.strftime("%Y-%m-%d"), "2020-01-01"))
        if h.random() < .2:
            etat["vieille"] = h.choice(({"ok": True, "quand": 5}, 3, "x"))
        r = self.reglages(*paires)
        r["adresse"] = h.choice(("192.168.1.50", "smb://nas.local/x", "http://nas:9999", " nas ", "https://nas.fr/", "", "smb://"))
        r["utilisateur"] = h.choice(("smoky", "smoky", "smoky", ""))
        if h.random() < .2:
            r.update(mot_de_passe="oups", cle_future=[1])
        if h.random() < .05:
            r = h.choice(("{abîmé", "[]", "null", '{"paires": 3}'))
        scenario = [[h.choice((0, 0, 0, 1, 3, 7, 7)), h.choice(PLAINTES)] for _ in range(14)]
        plus = {"FAKE_SCENARIO": json.dumps(scenario)}
        if h.random() < .1:
            plus["FAKE_TROUSSEAU"] = "vide"
        return r, etat, plus

    def alimentation(self, h):
        shutil.rmtree(self.d / "alim", True)
        for nom, genre, en_ligne in h.choice(((), (("AC0", "Mains", 1), ("BAT0", "Battery", None)),
                                              (("AC0", "Mains", 0), ("BAT0", "Battery", None)), (("AC0", "Mains", 0), ("ucsi", "USB", 1)))):
            d = self.d / "alim" / nom
            d.mkdir(parents=True)
            (d / "type").write_text(genre + "\n")
            if en_ligne is not None:
                (d / "online").write_text(f"{en_ligne}\n")

    def test_meme_synchro_de_fond(self):
        faits = alertes = refus = 0
        for graine in range(GRAINE, GRAINE + int(90 * TIRAGES)):
            h = random.Random(graine)
            r, etat, plus = self.situation(h)
            self.alimentation(h)
            vus = []
            for cote, commande in (("ancien", ANCIEN), ("nouveau", None)):
                shutil.rmtree(self.d / cote, True)
                self.poser(cote, r, etat)
                p = self.synchro(cote, commande, **plus)
                fichier = self.d / cote / "etat/smoky/nas.json"
                e = json.loads(fichier.read_text())
                maintenant = time.time()
                for k, v in e.items():                       # à la seconde près
                    if isinstance(v, dict):
                        v.update({c: "maintenant" for c in ("quand", "reussi") if abs((v.get(c) or 0) - maintenant) < 20})
                mode = oct(fichier.stat().st_mode & 0o777)
                autres = sorted(x.name for x in fichier.parent.iterdir())
                vus.append({"code": p.returncode, "dit": p.stdout + p.stderr, "etat": e, "ordre": json.dumps(e), "mode": mode, "autres": autres,
                            "rclone": self.noté(cote), "trousseau": self.noté(cote, ".trousseau"), "notifs": self.noté(cote, ".notifs"),
                            "reglages": (self.d / cote / "cfg/smoky/nas.json").read_text()})
            with self.subTest(graine=graine):
                self.assertNotIn("Traceback", vus[0]["dit"])
                self.assertEqual(vus[0], vus[1])
                self.assertNotIn(SECRET, vus[1]["dit"] + vus[1]["ordre"] + json.dumps([x["args"] for x in vus[1]["rclone"]]))
            faits += len(vus[1]["rclone"]) > 0
            alertes += len(vus[1]["notifs"]) > 0
            refus += vus[1]["code"] != 0
        if TIRAGES >= 1:                                         # le hasard passe bien partout
            self.assertGreater(min(faits, alertes, refus), 8, (faits, alertes, refus))


@unittest.skipUnless(os.environ.get("SMOKY_VRAI_RCLONE"), "SMOKY_VRAI_RCLONE=/chemin/rclone (1.66 ou plus)")
class VraiRclone(Bac):
    """Deux copies du même PC et du même NAS (un dossier d'ici) : l'une avec l'ancien programme, l'autre avec le nouveau."""

    def setUp(self):
        super().setUp()
        # « :smb,host=…,user=…:chemin » devient un dossier de cette machine ; tout le reste est le vrai rclone
        f = self.d / "bin/rclone"
        f.write_text(f'#!{sys.executable}\nimport os, sys\nv = {os.environ["SMOKY_VRAI_RCLONE"]!r}\n'
                     'os.execv(v, [v] + [os.environ["HOME"] + "/nas/" + a.split(":", 2)[2] if a.startswith(":smb,") else a for a in sys.argv[1:]])\n')

    def photo(self, cote):
        d = self.d / cote
        return {str(p.relative_to(d)): p.read_text() for r in ("pc", "nas") for p in sorted((d / r).rglob("*")) if p.is_file()}

    def passer(self, cote, commande):
        # chemins relatifs au bac : chaque côté a le sien
        env = dict(self.env(cote), XDG_CACHE_HOME=str(self.d / cote / "cache"))
        return subprocess.run([*commande, "sync"], env=env, capture_output=True, text=True, timeout=120)

    def test_memes_dossiers_a_la_fin(self):
        h = random.Random(GRAINE)
        cotes = (("ancien", ANCIEN), ("nouveau", [NAS]))
        for cote, _ in cotes:
            for x in ("pc/Sauve", "pc/Deux", "nas/P/Sauve", "nas/P/Deux"):
                (self.d / cote / x).mkdir(parents=True)
            self.poser(cote, self.reglages(*({"id": n, "local": str(self.d / cote / "pc" / n), "partage": "P", "dossier": n, "sens": s}
                                             for n, s in (("Sauve", "sauvegarde"), ("Deux", "deux sens")))))
        t0 = time.time() - 50 * JOUR
        sauves = set()
        for tour in range(int(14 * TIRAGES)):
            for _ in range(h.randint(1, 7)):
                x = f"{h.choice(('pc', 'nas/P'))}/{h.choice(('Sauve', 'Deux'))}/{h.choice(('a.txt', 'b.txt', 'é/c.txt', 'x.tmp', '.~lock.d#', 'd/e/f'))}"
                geste, contenu, quand = h.choice(("écrire", "écrire", "effacer")), f"tour {tour} {h.random()}" * h.randint(1, 3), t0 + tour * 3600 + h.randint(0, 3000)
                for cote, _ in cotes:
                    f = self.d / cote / x
                    if geste == "écrire":
                        f.parent.mkdir(parents=True, exist_ok=True)
                        f.write_text(contenu); os.utime(f, (quand, quand))
                    else:
                        f.unlink(missing_ok=True)
            if h.random() < .2:                               # listes de rclone perdues
                for cote, _ in cotes:
                    shutil.rmtree(self.d / cote / "cache", True)
            nas_avant = {k for k in self.photo("nouveau") if k.startswith("nas/P/Sauve")}
            codes = []
            for cote, commande in cotes:
                p = self.passer(cote, commande)
                codes.append(p.returncode)
            self.assertEqual(self.photo("ancien"), self.photo("nouveau"), f"tour {tour}")
            self.assertEqual(codes[0], codes[1])
            self.assertLessEqual(nas_avant, set(self.photo("nouveau")), "une sauvegarde n'efface jamais rien sur le NAS")
            sauves |= nas_avant
        self.assertTrue(sauves)
        self.assertEqual({k: v["ok"] for k, v in self.lire("nouveau").items()}, {k: v["ok"] for k, v in self.lire("ancien").items()})


if __name__ == "__main__":
    unittest.main()
