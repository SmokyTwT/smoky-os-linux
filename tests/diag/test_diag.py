"""Rapport de diagnostic (/usr/libexec/smoky/diag) : toutes les rubriques, rien de privé, jamais bloqué.
    python3 -m unittest discover -s tests/diag
"""
import json, os, stat, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = os.environ.get("SMOKY_DIAG_SCRIPT", str(ROOT / "system/usr/libexec/smoky/diag"))


class Diag(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="diagtest"))
        b = self.home / "bin"; b.mkdir()
        # faux outils : l'un affiche des données privées, l'autre ne répond jamais
        f = b / "free"
        f.write_text(f"#!/bin/sh\necho 'Mem: 15Gi  ip 192.168.1.42 mac aa:bb:cc:dd:ee:ff dossier {self.home}/secret steam-1.0.0.87-4'\n")
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
        g = b / "flatpak"; g.write_text("#!/bin/sh\nsleep 60\n"); g.chmod(0o755)
        # extension systemd-sysext d'Easy Anti-Cheat, comme sur le Z13 (installateur officiel d'Epic)
        (self.home / "sysext/easyanticheat_eos").mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.home), PATH=f"{b}:/usr/bin:/bin", XDG_DOCUMENTS_DIR=str(self.home / "Documents"),
                        SMOKY_SYSEXT=str(self.home / "sysext"))

    def test_rubriques_et_vie_privee(self):
        r = subprocess.run(["bash", SCRIPT, "-"], env=self.env, capture_output=True, text=True, timeout=120)
        out = r.stdout
        for titre in ("Système", "Démarrage", "Services SMOKY", "Matériel ASUS", "Cartes graphiques", "Bluetooth",
                      "Énergie", "Thermique", "Écran", "Mémoire et disque", "Apparence et applis", "Erreurs"):
            self.assertIn(f"== {titre}", out)
        self.assertIn("Mem: 15Gi", out)
        self.assertNotIn("192.168.1.42", out); self.assertIn("<ip>", out)
        self.assertNotIn("aa:bb:cc:dd:ee:ff", out); self.assertIn("<mac>", out)
        self.assertNotIn(str(self.home), out); self.assertIn("~/secret", out)
        self.assertIn("steam-1.0.0.87-4", out)                    # un numéro de version n'est pas une IP
        self.assertIn("veille des cartes NVIDIA", out)
        # hygiène ostree : état des unités connues, lu par le script voisin (unites-connues)
        self.assertIn("== Unités connues, sans effet", out)
        self.assertIn("-- bootloader-update.service (bootupd) --", out)
        self.assertIn("condition SMOKY :", out)
        self.assertNotIn("(absent :", out.split("== Unités connues", 1)[1].split("\n== ", 1)[0])
        # /usr/local recouvert par l'extension EAC : expliqué, pas présenté comme une panne
        self.assertIn("-- extensions systemd-sysext (elles recouvrent /usr) --", out)
        self.assertIn("(connu : l'extension Easy Anti-Cheat d'Epic apporte son propre /usr/local/bin", out)

    def test_retroeclairage_du_clavier(self):
        # v1.15 : la rubrique « Matériel ASUS » montre les LED (niveau / maximum), sans rien écrire
        leds = self.home / "leds"
        for nom, n, m in (("asus::kbd_backlight", "2", "3"), ("input3::capslock", "0", "1")):
            (leds / nom).mkdir(parents=True)
            (leds / nom / "brightness").write_text(n + "\n"); (leds / nom / "max_brightness").write_text(m + "\n")
        env = dict(self.env, SMOKY_LEDS=str(leds))
        out = subprocess.run(["bash", SCRIPT, "-"], env=env, capture_output=True, text=True, timeout=120).stdout
        asus = out.split("== Matériel ASUS", 1)[1].split("\n== ", 1)[0]
        self.assertIn("asus::kbd_backlight 2/3", asus)
        self.assertIn("input3::capslock 0/1", asus)
        self.assertEqual((leds / "asus::kbd_backlight/brightness").read_text(), "2\n")
        # LED absente (noyau sans asus-nb-wmi)
        env["SMOKY_LEDS"] = str(self.home / "rien")
        out = subprocess.run(["bash", SCRIPT, "-"], env=env, capture_output=True, text=True, timeout=120).stdout
        self.assertIn("asus::kbd_backlight absent : le noyau ne donne pas ce réglage", out)

    def test_ecrit_dans_documents(self):
        r = subprocess.run(["bash", SCRIPT], env=self.env, capture_output=True, text=True, timeout=120)
        p = Path(r.stdout.strip())
        self.assertEqual(p.parent, self.home / "Documents")
        self.assertTrue(p.name.startswith("smoky-diag-") and p.read_text().startswith("SMOKY OS"))

class DiagPlantagesEpic(unittest.TestCase):
    """Rubriques « Plantages suivis » et « Epic Games et Fortnite » : pile et moment, journaux bornés, rien de secret."""

    @classmethod
    def setUpClass(cls):                                            # un seul passage du rapport pour les deux tests
        self = cls
        self.home = Path(tempfile.mkdtemp(prefix="diagtest"))
        b = self.home / "bin"; b.mkdir()
        t = int(__import__("time").time() * 1e6) - 3_600_000_000      # plantage il y a une heure
        liste = json.dumps([{"time": t, "pid": 4242, "uid": 1000, "gid": 1000, "sig": 6, "corefile": "present",
                             "exe": "/usr/bin/gmenudbusmenuproxy", "size": 123}])
        entree = json.dumps({"COREDUMP_TIMESTAMP": str(t), "__REALTIME_TIMESTAMP": str(t + 500_000),
                             "__MONOTONIC_TIMESTAMP": "12500000", "_BOOT_ID": "autre"})
        fin = json.dumps({"__REALTIME_TIMESTAMP": str(t + 4_000_000)})
        self._outil(b, "coredumpctl", f"""case "$*" in
  *list*) echo '{liste}' ;;
  *info*4242*) printf '%s\\n' '           PID: 4242 (gmenudbusmenup)' '        Signal: 6 (ABRT)' \\
     '     User Unit: app-gmenudbusmenuproxy@autostart.service' '       Message: Process 4242 (gmenudbusmenup) dumped core.' \\
     '                Stack trace of thread 4242:' '                #0  0x00007f raise (libc.so.6 + 0x1)' \\
     '                #1  0x00007f abort (libc.so.6 + 0x2)' '                #2  0x00007f _ZN14QMessageLogger5fatalEv (libQt6Core.so.6 + 0x3)' \\
     '                Stack trace of thread 4243:' '                #0  0x00007f AUTRE_FIL (libc.so.6 + 0x9)' ;;
esac""")
        self._outil(b, "journalctl", f"""case "$*" in
  *MESSAGE_ID=fc2e22bc6ee647b6b90729ab34a250b1*) echo '{entree}' ;;
  *"-b autre"*) echo '{fin}' ;;
  *--since=@*) echo 'Dec 19 10:00:00.1 z13 kwin_wayland[900]: Xwayland a quitté' ; echo 'Dec 19 10:00:00.2 z13 sans[1]: rien' ;;
  *--user*--since=-2d*) echo 'Dec 19 10:00:01.0 z13 plasmashell[800]: epic: refresh_token=SECRETJOURNAL ok' ;;
esac
exit 0""")
        self._outil(b, "flatpak", "exit 0")
        self._outil(b, "systemctl", """case "$1" in
  --failed) echo 'bootloader-update.service loaded failed failed Update bootloader on boot'
            echo 'inconnu.service loaded failed failed Autre chose' ;;
esac
exit 0""")
        logs = self.home / ".config/Epic/EpicGamesLauncher/Saved/Logs"; logs.mkdir(parents=True)
        lignes = [f"LogHttp: Verbose: ligne banale {i}" for i in range(20000)] + [
            "LogInit: Error: Command Line: -AUTH_LOGIN=unused -AUTH_PASSWORD=MOTDEPASSE123 -epicusername=\"Smoky Pseudo\" "
            "-epicuserid=0123456789abcdef0123456789abcdef",
            "LogHttp: Error: Authorization: bearer eg1~JETONSECRETTRESLONG123",
            "LogHttp: Error: Cookie: EPIC_SESSION_AP=COOKIESECRET; EPIC_BEARER_TOKEN=AUTRESECRET",
            "LogHttp: Error: GET https://account.epicgames.com/x?code=CODESECRET&state=1 a échoué",
            "LogAuth: Error: compte smoky@exemple.fr refusé",
            "LogEOSAntiCheat: Error: Integrity violation détectée",
        ]
        (logs / "EpicGamesLauncher.log").write_text("\n".join(lignes) + "\n")
        fn = self.home / "Games/Fortnite/FortniteGame/Saved/Logs"; fn.mkdir(parents=True)
        (fn / "FortniteGame.log").write_text("LogIoStore: Error: UE::IoStore::SignatureError (Pak is invalid)\n")
        self.env = dict(os.environ, HOME=str(self.home), PATH=f"{b}:/usr/bin:/bin",
                        XDG_DOCUMENTS_DIR=str(self.home / "Documents"))
        self.out = subprocess.run(["bash", SCRIPT, "-"], env=self.env, capture_output=True, text=True, timeout=150).stdout

    @staticmethod
    def _outil(b, nom, corps):
        f = b / nom; f.write_text("#!/bin/bash\n" + corps + "\n"); f.chmod(0o755)

    def test_plantage_pile_et_moment(self):
        o = self.out
        self.assertIn("== Plantages suivis", o)
        self.assertIn("-- gmenudbusmenuproxy : 1 plantage(s), signaux {'6': 1}", o)
        self.assertIn("-- kaccess : aucun plantage", o)
        self.assertIn("moment : 12.0 s après le démarrage, 4.0 s avant la fin de ce démarrage", o)
        self.assertIn("User Unit: app-gmenudbusmenuproxy@autostart.service", o)
        self.assertIn("_ZN14QMessageLogger5fatalEv", o)             # pile du fil fautif…
        self.assertNotIn("AUTRE_FIL", o)                            # …et seulement lui
        self.assertIn("| Dec 19 10:00:00.1 kwin_wayland[900]: Xwayland a quitté", o)   # contexte, sans nom du PC
        self.assertNotIn("sans[1]: rien", o)                        # contexte filtré

    def test_unites_en_echec_annotees(self):
        o = self.out
        self.assertIn("bootloader-update.service loaded failed failed Update bootloader on boot   ← connu, sans effet", o)
        self.assertIn("inconnu.service loaded failed failed Autre chose\n", o)        # inconnue : pas d'étiquette
        self.assertIn("-- bootloader-update.service -- (connu, sans effet", o)
        self.assertIn("-- inconnu.service --\n", o)

    def test_epic_erreurs_bornees_et_masquees(self):
        o = self.out
        self.assertIn("== Epic Games et Fortnite", o)
        self.assertIn("~/.config/Epic/EpicGamesLauncher/Saved/Logs/EpicGamesLauncher.log", o)
        self.assertIn("Integrity violation", o)
        self.assertIn("UE::IoStore::SignatureError", o)
        self.assertNotIn("ligne banale", o)                         # seulement les erreurs
        for secret in ("MOTDEPASSE123", "Smoky Pseudo", "0123456789abcdef0123456789abcdef", "JETONSECRET",
                       "COOKIESECRET", "AUTRESECRET", "CODESECRET", "smoky@exemple.fr", "SECRETJOURNAL"):
            self.assertNotIn(secret, o)
        self.assertIn("<masqué>", o)
        section = o.split("== Epic Games et Fortnite", 1)[1].split("\n== ", 1)[0]
        self.assertLess(len(section.splitlines()), 120)             # borné, même avec un journal de 20 000 lignes


if __name__ == "__main__":
    unittest.main()
