"""Rapport de diagnostic (/usr/libexec/smoky/diag) : toutes les rubriques, rien de privé, jamais bloqué.
    python3 -m unittest discover -s tests/diag
"""
import re, json, os, stat, subprocess, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = os.environ.get("SMOKY_DIAG_SCRIPT", str(ROOT / "system/usr/libexec/smoky/diag"))


class Diag(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="diagtest"))
        b = self.home / "bin"; b.mkdir()
        # faux outils : l'un affiche des données privées ; ceux qui ne répondent jamais sont dans DiagBloque
        f = b / "free"
        f.write_text(f"#!/bin/sh\necho 'Mem: 15Gi  ip 192.168.1.42 mac aa:bb:cc:dd:ee:ff dossier {self.home}/secret steam-1.0.0.87-4'\n")
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
        g = b / "flatpak"; g.write_text("#!/bin/sh\nexit 0\n"); g.chmod(0o755)
        # extension systemd-sysext d'Easy Anti-Cheat, comme sur le Z13 (installateur officiel d'Epic)
        (self.home / "sysext/easyanticheat_eos").mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.home), PATH=f"{b}:/usr/bin:/bin", XDG_DOCUMENTS_DIR=str(self.home / "Documents"),
                        SMOKY_SYSEXT=str(self.home / "sysext"))

    def test_rubriques_et_vie_privee(self):
        etat = self.home / ".local/state/smoky"; etat.mkdir(parents=True)
        for appli in ("notes", "visionneuse"):                    # noms de cahiers et de PDF lus : jamais dans le rapport
            (etat / f"{appli}-positions.json").write_text('{"positions": {"/home/moi/ORDONNANCE.pdf": {"page": 3}}}')
        self.env.pop("XDG_STATE_HOME", None)
        r = subprocess.run(["bash", SCRIPT, "-"], env=self.env, capture_output=True, text=True, timeout=120)
        out = r.stdout
        for titre in ("Système", "Démarrage", "Services SMOKY", "Matériel ASUS", "Cartes graphiques", "Bluetooth",
                      "Énergie", "Thermique", "Écran", "Écran de verrouillage", "Mémoire et disque", "Apparence et applis", "Erreurs"):
            self.assertIn(f"== {titre}", out)
        self.assertIn("Mem: 15Gi", out)
        self.assertNotIn("ORDONNANCE", out); self.assertNotIn("-positions.json", out)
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

    def test_poids_du_systeme(self):
        # Chiffres pour alléger : mémoire et calcul par service, plus gros paquets, mémoire mise en zram ; sans rien changer
        b = self.home / "bin"
        (b / "systemctl").write_text("""#!/bin/sh
case "$*" in
  "--system show "*) printf 'MemoryCurrent=5000000\\nCPUUsageNSec=1500000000\\nId=petit.service\\n\\nId=gros.service\\nMemoryCurrent=90000000\\nCPUUsageNSec=[not set]\\nControlGroup=/system.slice/gros.service\\n' ;;
  "--user show "*) printf 'Id=app-x@autostart.service\\nMemoryCurrent=[not set]\\nCPUUsageNSec=2000000000\\n' ;;
esac
""")
        (b / "rpm").write_text("#!/bin/sh\n[ \"$1\" = -qa ] && printf '2000000 petit.noarch\\n491000000 cuda.x86_64\\n'\n")
        for n in ("systemctl", "rpm"):
            (b / n).chmod(0o755)
        (b / "journalctl").write_text("#!/bin/sh\ncase \"$*\" in *systemd-oomd*) echo 'Killed /user.slice/app-x@1.service due to memory pressure';; "
                                      "*'Out of memory'*) echo '-- No entries --';; esac\n"); (b / "journalctl").chmod(0o755)
        zr = self.home / "block/zram0"; zr.mkdir(parents=True); (zr / "disksize").write_text("8589934592\n")
        (zr / "mm_stat").write_text("4000000000 1200000000 1300000000 0 2500000000 10 0 0 0\n")
        (self.home / "tuned").mkdir(); (self.home / "tuned/tuned-main.conf").write_text("sleep_interval = 60\n")
        proc = self.home / "proc"; (proc / "pressure").mkdir(parents=True); (proc / "sys/vm").mkdir(parents=True)
        (proc / "vmstat").write_text("nr_free_pages 9\npswpin 3\npswpout 42\noom_kill 0\n"
                                     "workingset_refault_anon 1000\nworkingset_refault_file 500000\n"
                                     "allocstall_dma32 2\nallocstall_normal 5\npgscan_kswapd 750\npgscan_direct 250\nkswapd_low_wmark_hit_quickly 9\n")
        cg = self.home / "cg/system.slice/gros.service"; cg.mkdir(parents=True)
        (cg / "memory.stat").write_text("anon 12500000\nfile 77000000\nanon_thp 0\n")
        tu = self.home / "tuned"; (tu / "profiles/rapide").mkdir(parents=True); (tu / "profiles/base-rapide").mkdir()
        (tu / "active_profile").write_text("rapide\n")
        (tu / "profiles/rapide/tuned.conf").write_text("[main]\ninclude=base-rapide\n")
        (tu / "profiles/base-rapide/tuned.conf").write_text("[sysctl]\nvm.swappiness=10\n")
        (proc / "pressure/memory").write_text("some avg10=0.10 avg60=0.00 avg300=0.00 total=7\nfull avg10=0\n")
        (proc / "sys/vm/swappiness").write_text("60\n"); (proc / "sys/vm/page-cluster").write_text("3\n")
        out = subprocess.run(["bash", SCRIPT, "-"], env=dict(self.env, SMOKY_PROC=str(proc), SMOKY_CGROUP=str(self.home / 'cg'), SMOKY_TUNED=str(tu), SMOKY_BLOCK=str(self.home / 'block')), capture_output=True, text=True,
                             timeout=120).stdout
        p = out.split("== Poids du système", 1)[1].split("\n== ", 1)[0]
        self.assertIn("pswpin=3 pswpout=42 oom_kill=0", p)
        self.assertIn("relu trop tôt : fichiers 2048 Mo, applis (zram) 4 Mo", p)
        self.assertIn("total=7 full avg10=0 (µs", p)
        self.assertIn("zram : 4000 Mo rangés sur 8590 possibles, tenant dans 1300 Mo de mémoire (au plus 2500 Mo)\n", p)
        self.assertIn("récupération directe : 7 fois, 25.0 % des pages examinées · kswapd rendormi trop tôt : 9 fois\n", p)
        self.assertIn("applis fermées faute de mémoire (7 jours) : systemd-oomd 1, noyau 0\n", p)
        self.assertIn("tuned, boucle toutes les 60 s", out)
        self.assertIn("swappiness=60 page-cluster=3 · profil tuned : rapide, qui pose swappiness=10\n", p)
        self.assertRegex(p, r"(?s)90\.0 Mo +12\.5 Mo +0\.0 s  gros\.service\n +5\.0 Mo +\? Mo +1\.5 s  petit\.service")
        self.assertRegex(p, r"\? Mo +2\.0 s  app-x@autostart\.service")
        self.assertRegex(p, r"2 paquets, 493 Mo\n +491 Mo  cuda\.x86_64\n +2 Mo  petit\.noarch")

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
  *"--user -b -u app-truc@1.service -t systemd"*) echo '[ 9.1] z13 systemd[1]: app-truc@1.service: Failed with result signal.' ;;
  *"--user -b -u app-truc"*) echo '[ 9.0] z13 truc[2]: page PRIVEE exited' ;;
  *--since=@*) echo 'Dec 19 10:00:00.1 z13 kwin_wayland[900]: Xwayland a quitté' ; echo 'Dec 19 10:00:00.2 z13 sans[1]: rien' ;;
  *--user*--since=-2d*) echo 'Dec 19 10:00:01.0 z13 plasmashell[800]: epic: refresh_token=SECRETJOURNAL ok' ;;
esac
exit 0""")
        self._outil(b, "flatpak", "exit 0")
        self._outil(b, "systemctl", """case "$*" in
  --user*--failed*) echo 'drkonqi-coredump-pickup.service loaded failed failed Consume pending crashes using DrKonqi'
            echo 'app-truc@1.service loaded failed failed Truc' ; exit ;;
esac
case "$1" in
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
        self.assertIn("Consume pending crashes using DrKonqi   ← connu, sans effet : KDE relit", o)       # session (v1.21)
        self.assertIn("app-truc@1.service loaded failed failed Truc\n", o)
        self.assertIn("app-truc@1.service: Failed with result signal.", o)
        self.assertNotIn("PRIVEE", o)                                # ce que l'appli écrit n'est jamais repris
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


class DiagPrive(unittest.TestCase):
    """Un rapport s'envoie tel quel : rien de privé, d'où que ça vienne. Et il ne réveille pas la RTX."""
    PRIVE = {   # ligne du journal : ce qui ne doit pas en sortir
        "NetworkManager[9]: <warn> Activation: failed for connection 'Livebox-7F3A' (ssid=\"Chez Machin\") puis SSID=Mobile_12, adresse 2a01:cb00:8f2:4a00:1c2d:3e4f:5a6b:7c8d":
            ("Livebox-7F3A", "Chez Machin", "Mobile_12", "2a01:cb00"),
        "avahi: fe80::a4b1:c2ff:fed3:e4f5%wlo1 et 10.0.0.12 10.0.0.13, passerelle 10.0.0.14.": ("fe80::a4b1", "10.0.0."),
        "bluetoothd: /org/bluez/hci0/dev_A1_B2_C3_D4_E5_F6 perdu, interface enxa1b2c3d4e5f7, A1-B2-C3-D4-E5-F8":
            ("A1_B2_C3", "a1b2c3d4e5f7", "A1-B2-C3"),
        "kioworker: file:///HOME/Documents/Lettre au médecin (2).pdf: Permission denied": ("Lettre", "médecin"),
        "baloo: '/HOME/Mes cours/partiel raté.odt' illisible, /HOME/CV.pdf aussi": ("Mes cours", "partiel", "raté", "CV.pdf"),
        "udisks: /run/media/COMPTE/CLE DE PAUL/notes.txt: I/O error": ("PAUL", "notes.txt"),
        "claude: Authorization: Bearer sk-ant-SECRET123456 ; access_token=SECRETJETON ; écrire à prenom.nom@univ-ville.fr":
            ("SECRET123456", "SECRETJETON", "prenom.nom", "univ-ville"),
        "kernel: usb 1-2: SerialNumber: S4NX0R123456 ; vu par PC-DE-TEST.local": ("S4NX0R123456",),
        "Le Wi-Fi du voisin.": ("du voisin",),
        "supplicant: du voisin du voisin perdu": ("du voisin",),
        'epic: {"access_token": "JSONSECRET1", "Password":"JSON SECRET 2", \'refresh_token\': \'JSON SECRET 3\'}':
            ("JSONSECRET1", "JSON SECRET 2", "JSON SECRET 3", "SECRET 2", "SECRET 3"),
        "mount: smb://paul:MOTSMB1@10.0.0.12/part https://MOTHTTP2@10.0.0.13:5000/x sftp://paul:MOTFTP3@nas/y":
            ("MOTSMB1", "MOTHTTP2", "MOTFTP3"),
        "sudo: COMMAND=/usr/bin/outil --password MOTARG1 --api-key=MOTARG2 --token 'MOT ARG3' -v": ("MOTARG1", "MOTARG2", "MOT ARG3"),
        "claude: clé sk-ant-api03-CLESECRETE1 ghp_CLESECRETE2abcdefghijklmnop github_pat_CLESECRETE3_abcdefghij":
            ("CLESECRETE1", "CLESECRETE2", "CLESECRETE3"),
        "campus: https://moodle.fr/tokenpluginfile.php/JETONCHEMIN123/9/cours": ("JETONCHEMIN123",),
    }
    GARDE = ("Permission denied", "app-org.kde.xembedsniproxy@autostart.service: Failed", "illisible", "steam-1.0.0.87-4",
             "0000:01:00.0: AER", "asus::kbd_backlight: -5", "[   12.500000] kernel: ", "smb://<masqué>@<ip>/part", "secret-tool absent",
             "password-flags: 1", "keyring: no password set")

    @classmethod
    def setUpClass(cls):
        cls.home = h = Path(tempfile.mkdtemp(prefix="diagtest"))
        (h / "bin").mkdir()
        lignes = list(cls.PRIVE) + ["systemd: app-org.kde.xembedsniproxy@autostart.service: Failed", "x steam-1.0.0.87-4",
                                    "pcieport 0000:01:00.0: AER", "leds asus::kbd_backlight: -5", "secret-tool absent", "password-flags: 1",
                                    "keyring: no password set"]
        moi = subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
        pc = os.uname().nodename.split(".")[0]
        (h / "journal").write_text("".join(f"[   12.500000] {pc} kernel: {l}\n" for l in lignes)
                                   .replace("/HOME", str(h)).replace("COMPTE", moi))
        cls.ligne_pc = f"] {pc} kernel"
        outil = DiagPlantagesEpic._outil
        outil(h / "bin", "journalctl", f"""case "$*" in *"-p err"*) cat '{h}/journal' ;; *"-u smokyd"*"puissance limit"*)
  echo 'déc. 23 16:50:01 {pc} smokyd[812]: processeur à 94 °C : puissance limitée à 45 W pour tenir 90 °C' ;; esac""")
        outil(h / "bin", "smoky-jeu", "printf 'equilibre\\t120 images/s\\n'")
        vdf = h / ".local/share/Steam/userdata/7/config/localconfig.vdf"
        vdf.parent.mkdir(parents=True)
        vdf.write_text('"LaunchOptions" "$(command -v smoky-jeu) %command%"\n' * 2)
        outil(h / "bin", "nmcli", """case "$*" in *NAME,TYPE*) printf '%s\\n' 'du voisin:802-11-wireless' 'eduroam:802-11-wireless' 'lo:loopback' ;; esac""")
        for nom in ("lspci", "nvidia-smi"):                          # chacun sortirait la carte de D3cold
            outil(h / "bin", nom, f"echo {nom} >> '{h}/reveillee'")
        outil(h / "bin", "udevadm", "printf 'ID_VENDOR_FROM_DATABASE=NVIDIA Corporation\\nID_MODEL_FROM_DATABASE=GA107M\\n'")
        outil(h / "bin", "flatpak", "exit 0")
        outil(h / "bin", "coredumpctl", "echo '[]'")
        outil(h / "bin", "rpm-ostree", """echo '{"deployments": [1, 2]}'""")
        # dossier courant piégé : lancé avec sudo depuis là, le rapport exécuterait ces modules en administrateur
        (h / "piege").mkdir()
        for m in ("json", "collections", "re", "subprocess", "glob"):
            (h / f"piege/{m}.py").write_text(f"open({str(h / 'piege/execute')!r}, 'a').write('{m} ')\nraise SystemExit\n")
        carte = h / "pci/0000:01:00.0"
        (carte / "power").mkdir(parents=True)
        for f, v in {"class": "0x030000", "vendor": "0x10de", "device": "0x25a0", "power_state": "D3cold",
                     "power/runtime_status": "suspended", "power/control": "auto"}.items():
            (carte / f).write_text(v + "\n")
        (carte / "driver").symlink_to("/sys/bus/pci/drivers/nvidia")
        cls.out = subprocess.run(["bash", SCRIPT, "-"], capture_output=True, text=True, timeout=150, cwd=h / "piege", env=dict(
            os.environ, HOME=str(h), PATH=f"{h}/bin:/usr/bin:/bin", SMOKY_PCI=str(h / "pci"))).stdout
        cls.erreurs = cls.out.split("== Erreurs depuis", 1)[1]

    def test_rien_de_prive(self):
        for ligne, prives in self.PRIVE.items():
            for p in prives:
                self.assertNotIn(p, self.out, ligne)
        self.assertNotIn(self.ligne_pc, self.out)
        self.assertNotIn(str(self.home), self.out)

    def test_le_reste_reste_lisible(self):
        for utile in self.GARDE:
            self.assertIn(utile, self.erreurs)

    def test_rtx_jamais_reveillee(self):
        carte = self.out.split("== Cartes graphiques", 1)[1].split("\n== ", 1)[0]
        self.assertIn("0000:01:00.0  NVIDIA Corporation GA107M [0x10de:0x25a0]  pilote=nvidia\n", carte)
        self.assertIn("runtime=suspended  état=D3cold", carte)
        self.assertFalse((self.home / "reveillee").exists())

    def test_dossier_courant_jamais_execute(self):
        self.assertFalse((self.home / "piege/execute").exists())
        self.assertIn("versions gardées sur le disque : 2", self.out)          # les petits programmes ont bien tourné
        self.assertIn("-- kaccess : aucun plantage", self.out)

    def test_jeux(self):
        jeux = self.out.split("== Jeux", 1)[1].split("\n== ", 1)[0]
        self.assertIn("vm.max_map_count", jeux)
        self.assertIn("aucune mesure gardée", jeux)
        self.assertIn("equilibre\t120", jeux)
        self.assertIn("jeux Steam préparés : 2\n", jeux)

    def test_regulateur_thermique(self):
        th = self.out.split("== Thermique", 1)[1].split("\n== ", 1)[0]
        self.assertRegex(th, r"temp_max[^\n]* · (aucune limite|limité à \d+ W) en ce moment\n")
        self.assertIn("processeur à 94 °C : puissance limitée à 45 W pour tenir 90 °C", th)


class DiagBloque(unittest.TestCase):
    def test_tout_bloque_le_rapport_finit(self):
        """Aucun outil ne répond ni ne s'arrête quand on le demande : le rapport finit dans son délai et le dit."""
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            for nom in ("bluetoothctl", "systemctl", "journalctl", "kreadconfig6", "firewall-cmd", "mokutil", "lsblk", "upower",
                        "rfkill", "rpm", "nmcli", "flatpak", "busctl", "udevadm", "coredumpctl", "kscreen-doctor", "claude"):
                DiagPlantagesEpic._outil(t, nom, "trap '' TERM\nwhile :; do sleep 1; done")
            debut = time.monotonic()
            r = subprocess.run(["bash", SCRIPT, "-"], capture_output=True, text=True, timeout=170, env=dict(
                os.environ, HOME=str(t), PATH=f"{t}:/usr/bin:/bin", SMOKY_DIAG_DELAI="8"))
            self.assertLess(time.monotonic() - debut, 40)
        self.assertEqual(r.stdout.count("\n== Erreurs depuis"), 1)
        self.assertIn("des rubriques ont été écourtées", r.stdout.splitlines()[-1])

    def test_disque_plein(self):
        """Pas de chemin annoncé pour un rapport vide ou coupé."""
        with tempfile.TemporaryDirectory() as t:
            env = dict(os.environ, HOME=t, XDG_DOCUMENTS_DIR=f"{t}/Documents", SMOKY_DIAG_DELAI="1")
            r = subprocess.run(["bash", "-c", 'ulimit -f 1; exec bash "$0"', SCRIPT], env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual((r.returncode != 0, r.stdout), (True, ""))
            self.assertIn("rapport impossible à écrire", r.stderr)
            self.assertEqual(list(Path(t, "Documents").iterdir()), [])


def une_rubrique(home, titre, **env):
    """Exécute une seule rubrique du rapport (entier : ≈ 20 s) : outils communs du script, puis son texte exact.
    Les faux outils sont dans home/bin."""
    texte = Path(SCRIPT).read_text(); debut = texte.index(f'  rubrique "{titre}')
    mini = home / "mini.sh"
    mini.write_text(texte[:texte.index("\nrapport() {")].replace('$(readlink -f "${BASH_SOURCE[0]}")', str(Path(SCRIPT).resolve()))
                    + "\n" + texte[debut:texte.index("\n  rubrique ", debut)] + "\n")
    r = subprocess.run(["bash", str(mini), "-"], capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HOME=str(home), PATH=f"{home / 'bin'}:/usr/bin:/bin", **env))
    return r.stdout, r.stderr


class DiagVeille(unittest.TestCase):
    """23 déc. 2026 : trois veilles, aucune ligne du crochet, et rien dans le rapport pour dire pourquoi."""

    def rubrique(self, crochet=True, refus=False):
        h = Path(tempfile.mkdtemp(prefix="diagveille")); (h / "bin").mkdir()
        t0 = int(time.time()) - 86400
        def l(t, qui, m, boot):
            return json.dumps({"__REALTIME_TIMESTAMP": str((t0 + t) * 10**6), "SYSLOG_IDENTIFIER": qui, "MESSAGE": m, "_BOOT_ID": boot})
        def veille(t, boot, ligne=None, qui="smoky-veille"):          # comme sur le Z13 : un essai refusé, repris aussitôt
            v = [l(t, "systemd-sleep", "Performing sleep operation 'suspend'...", boot)]
            v += [l(t, "kernel", "PM: suspend " + s, boot) for s in ("entry (s2idle)", "exit", "entry (s2idle)")]
            v += [l(t + 1800, "kernel", "PM: suspend exit", boot)]
            return v + ([l(t + 1801, qui, ligne, boot)] if ligne else [])
        (h / "veilles").write_text("\n".join(
            veille(0, "efface") + veille(4000, "ancien") + veille(8000, "actuel", "veille de 30 min (1800 s), mode SILENT")
            + veille(12000, "actuel")
            + veille(16000, "actuel", "/usr/lib/systemd/system-sleep/smoky-veille failed with exit status 126.", "systemd-sleep")) + "\n")
        for boot, n in (("efface", "a"), ("ancien", "b"), ("actuel", "c")):
            (h / f"boot-{boot}").write_text(l(-9, "kernel", f"Command line: x ostree=/ostree/boot.1/default/{n * 64}/0 rhgb", boot) + "\n")
        for n in "bc":
            d = h / f"sysroot/ostree/deploy/default/deploy/{n}.0"; (d / "usr/lib/systemd/system-sleep").mkdir(parents=True)
            if n == "c":
                (d / "usr/lib/systemd/system-sleep/smoky-veille").touch()
            b = h / f"sysroot/ostree/boot.1.1/default/{n * 64}"; b.mkdir(parents=True)
            (b / "0").symlink_to(d)
        (h / "avc").write_text(l(5, "audit", 'avc:  denied  { write } for comm="systemd-sleep"', "actuel") + "\n" if refus else "")
        j = h / "bin/journalctl"
        j.write_text(f"""#!/bin/bash
case "$*" in *"-b "*"Command line"*) cat "{h}/boot-$(sed 's/.*-b \\([a-z]*\\) .*/\\1/' <<<"$*")" ;; *avc*) cat "{h}/avc" ;; *'PM: suspend'*) cat "{h}/veilles" ;; esac
"""); j.chmod(0o755)
        c = h / "crochet"
        if crochet is not None:
            c.write_text("#!/bin/sh\n"); c.chmod(0o755 if crochet else 0o644)
        out, err = une_rubrique(h, "Veille (s2idle)", SMOKY_VEILLE_HOOK=str(c), SMOKY_SYSROOT=str(h / "sysroot"))
        self.assertEqual(err, "")
        return out

    def test_chaque_veille_expliquee(self):
        o = self.rubrique()
        self.assertIn("crochet dans la version en marche : présent, exécutable", o)
        v = [x for x in o.splitlines() if re.match(r"\d\d/\d\d \d\d:\d\d : ", x)]
        self.assertEqual(len(v), 5, o)                               # l'essai refusé puis repris ne compte pas double
        self.assertIn("n'est plus sur le disque", v[0])
        self.assertIn("ne l'avait pas encore", v[1])
        self.assertTrue(v[2].endswith(": mesurée"), v[2])
        self.assertIn("il était pourtant dans la version en marche   ← ATTENTION", v[3])
        self.assertIn("systemd dit : /usr/lib/systemd/system-sleep/smoky-veille failed with exit status 126", v[4])
        self.assertIn("refus SELinux pendant une veille : 0", o)

    def test_crochet_absent_pas_executable_ou_refuse(self):
        self.assertIn("PAS exécutable   ← ATTENTION", self.rubrique(crochet=False))
        self.assertIn("ABSENT   ← ATTENTION", self.rubrique(crochet=None, refus=True))
        self.assertIn("refus SELinux pendant une veille : 1 ; le dernier : avc:", self.rubrique(refus=True))


class DiagVerrouillage(unittest.TestCase):
    """Rubrique « Écran de verrouillage » : réglages effectifs (compte, image, défaut de KDE), rien d'écrit, rien de privé."""

    TITRE = "== Écran de verrouillage (réglages effectifs, lecture seule) =="

    def _rubrique(self, reglages, coque=True, kwin=True, im_module="", journal=""):
        home = Path(tempfile.mkdtemp(prefix="diagverrou")); b = home / "bin"; b.mkdir()
        def outil(nom, corps):
            f = b / nom; f.write_text("#!/bin/bash\n" + corps + "\n"); f.chmod(0o755)
        # faux kreadconfig6 : « fichier|groupe/groupe|clé » → valeur, sinon le défaut demandé ; note la cascade reçue
        cas = "\n".join(f"  '{k}') echo '{v}'; exit ;;" for k, v in reglages.items())
        outil("kreadconfig6", f"""g=; while [ $# -gt 0 ]; do case "$1" in
  --file) f=$2 ;; --group) g="$g${{g:+/}}$2" ;; --key) k=$2 ;; --default) d=$2 ;; esac; shift 2; done
echo "$XDG_CONFIG_DIRS" >> "{home}/cascade"
case "$f|$g|$k" in
{cas}
esac
echo "$d\"""")
        outil("kwriteconfig6", f'touch "{home}/ECRIT"')
        outil("systemctl", f"""case "$*" in
  *"--user show-environment"*) echo 'XDG_CONFIG_DIRS=/etc/xdg:/usr/share/kde-settings/kde-profile/default/xdg'
     [ -n '{im_module}' ] && echo 'QT_IM_MODULE={im_module}' ;;
esac
exit 0""")
        outil("busctl", """case "$*" in *VirtualKeyboard*available) echo 'b true' ;; *VirtualKeyboard*mode) echo 'i 1' ;; esac"""
              if kwin else "exit 1")
        outil("journalctl", f"""case "$*" in *--user*"lockscreen QML"*) printf '{journal}' ;; esac
exit 0""")
        outil("flatpak", "exit 0")
        coques = home / "coques"
        if coque:
            q = coques / "org.kde.plasma.desktop/contents/lockscreen"; q.mkdir(parents=True); (q / "LockScreen.qml").write_text("Item {}")
        env = dict(os.environ, HOME=str(home), PATH=f"{b}:/usr/bin:/bin", SMOKY_COQUES=str(coques))
        env.pop("XDG_CONFIG_DIRS", None)
        # cette rubrique seule (le rapport entier dure ≈ 20 s) : outils communs du script, puis son texte exact
        texte = Path(SCRIPT).read_text(); debut = texte.index('  rubrique "Écran de verrouillage')
        mini = home / "mini.sh"
        mini.write_text(texte[:texte.index("\nrapport() {")] + "\n" + texte[debut:texte.index("\n  rubrique ", debut)] + "\n")
        r = subprocess.run(["bash", str(mini), "-"], env=env, capture_output=True, text=True, timeout=60)
        out = r.stdout; self.assertEqual(r.stderr, ""); self.assertIn(self.TITRE, out)
        self.assertFalse((home / "ECRIT").exists())                 # lecture seule
        self.assertEqual(set((home / "cascade").read_text().split()),   # même cascade que la session, défauts de Fedora compris
                         {"/etc/xdg:/usr/share/kde-settings/kde-profile/default/xdg"})
        return out.split(self.TITRE, 1)[1]

    def test_reglages_sains(self):
        clavier = Path(tempfile.mkdtemp()) / "org.kde.plasma.keyboard.desktop"; clavier.write_text("[Desktop Entry]\n")
        r = self._rubrique({"kwinrc|Wayland|InputMethod": clavier})
        self.assertIn("écran utilisé : org.kde.plasma.desktop (fichier présent)", r)
        self.assertIn("verrouillage automatique : true, après 5 min\n", r)
        self.assertIn("délai de grâce sans mot de passe : 5 s", r)
        self.assertIn("mot de passe exigé : true\n", r)
        self.assertIn("verrouillé avant la veille : true\n", r)
        self.assertIn("titre du média en cours affiché : true", r)
        self.assertIn("clavier tactile choisi : org.kde.plasma.keyboard.desktop\n", r)
        self.assertIn("disponible=true, s'ouvre : au doigt ou au stylet", r)
        self.assertIn("QT_IM_MODULE de la session : non défini (normal)\n", r)
        self.assertIn("en erreur (7 derniers jours) : 0 fois", r)
        self.assertNotIn("ATTENTION", r)

    def test_reglages_dangereux_signales(self):
        r = self._rubrique({"kscreenlockerrc|Daemon|Autolock": "false", "kscreenlockerrc|Daemon|RequirePassword": "false",
                            "kscreenlockerrc|Daemon|LockOnResume": "false", "kscreenlockerrc|Greeter/LnF/General|showMediaControls": "false",
                            "kwinrc|Wayland|InputMethod": "", "kscreenlockerrc|Greeter/Wallpaper/org.kde.image/General|Image": "/home/x/prive.jpg"},
                           coque=False, kwin=False, im_module="xim",
                           journal="Failed to load lockscreen QML, falling back\\nGreeter process exit unregular. Restarting lock.\\n")
        self.assertIn("fichier absent : écran de secours de KDE", r)
        self.assertEqual(r.count("ATTENTION"), 5, r)
        self.assertIn("le bureau est ouvert au réveil", r)
        self.assertIn("la session se rouvre sans mot de passe", r)
        self.assertIn("titre du média en cours affiché : false", r)
        self.assertIn("clavier tactile choisi : aucun   ← ATTENTION", r)
        self.assertIn("disponible=?, s'ouvre : ?", r)
        self.assertIn("xim   ← ATTENTION : peut empêcher le clavier tactile de s'ouvrir\n", r)
        self.assertIn("en erreur (7 derniers jours) : 2 fois", r)
        self.assertNotIn("prive.jpg", r)                            # aucun contenu personnel

    def test_clavier_choisi_mais_absent(self):
        r = self._rubrique({"kwinrc|Wayland|InputMethod": "/rien/clavier.desktop"})
        self.assertIn("clavier.desktop   ← ATTENTION : fichier absent, KWin ne lance aucun clavier", r)


if __name__ == "__main__":
    unittest.main()
