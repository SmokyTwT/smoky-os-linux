"""Le programme éprouvé, et de faux rclone, trousseau et notify-send qui notent ce qu'on leur demande.

`NAS` : SMOKY_NAS, sinon celui qui vient d'être construit, sinon /usr/bin/smoky-nas. Absent : une erreur, jamais un test sauté
(`cargo build -p smoky-nas`).
"""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ICI = Path(__file__).resolve().parent
ROOT = ICI.parents[1]
_construits = [ROOT / "target" / p / "smoky-nas" for p in ("debug", "release")]
NAS = os.environ.get("SMOKY_NAS") or max((str(p) for p in _construits if p.is_file()), default=None, key=os.path.getmtime) \
    or shutil.which("smoky-nas")
if not NAS:
    raise RuntimeError("smoky-nas pas construit : cargo build -p smoky-nas")
ANCIEN = [sys.executable, "-m", "smoky_nas.app"]
SECRET = "S3cret-pass é ' \" $x"

# chaque « copy » ou « bisync » suit le scénario de FAKE_SCENARIO : une liste [code, plainte], dans l'ordre des appels
RCLONE = r'''#!%s
import json, os, sys
a = sys.argv[1:]
d = {"args": a, "pass": os.environ.get("RCLONE_SMB_PASS"), "config": os.environ.get("RCLONE_CONFIG")}
code, plainte = 0, ""
if a[0] == "obscure":
    d["entree"] = sys.stdin.read()
    print("OBS" + str(len(d["entree"])))
elif a[0] in ("copy", "bisync"):
    n = sum(1 for l in open(os.environ["FAKE_LOG"]) if json.loads(l)["args"][0] in ("copy", "bisync")) if os.path.exists(os.environ["FAKE_LOG"]) else 0
    code, plainte = (json.loads(os.environ.get("FAKE_SCENARIO", "[]"))[n:] or [[0, ""]])[0]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(d) + "\n")
sys.stderr.write(plainte)
sys.exit(code)
''' % sys.executable
TROUSSEAU = r'''#!%s
import json, os, sys
with open(os.environ["FAKE_LOG"] + ".trousseau", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
if os.environ.get("FAKE_TROUSSEAU") == "vide":
    sys.exit(1)
sys.stdout.write(os.environ["FAKE_SECRET"])
''' % sys.executable
NOTIFS = '''#!%s
import json, os, sys
with open(os.environ["FAKE_LOG"] + ".notifs", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
''' % sys.executable


class Bac(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        (self.d / "bin").mkdir()
        for nom, code in (("rclone", RCLONE), ("secret-tool", TROUSSEAU), ("notify-send", NOTIFS)):
            f = self.d / "bin" / nom
            f.write_text(code); f.chmod(0o755)

    def env(self, cote, **plus):
        d = self.d / cote
        d.mkdir(exist_ok=True)
        return dict(os.environ, HOME=str(d), XDG_CONFIG_HOME=str(d / "cfg"), XDG_STATE_HOME=str(d / "etat"),
                    PYTHONPATH=str(ICI / "anciens/v1_27"), PYTHONDONTWRITEBYTECODE="1", FAKE_LOG=str(d / "log"), FAKE_SECRET=SECRET,
                    PATH=f"{self.d / 'bin'}:/usr/bin:/bin", SMOKY_POWER_SUPPLY=str(self.d / "alim"), **plus)

    def poser(self, cote, reglages, etat=None):
        for nom, d in (("cfg", reglages), ("etat", etat)):
            if d is not None:
                f = self.d / cote / nom / "smoky/nas.json"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(d if isinstance(d, str) else json.dumps(d, ensure_ascii=False))

    def lire(self, cote, nom="etat"):
        return json.loads((self.d / cote / nom / "smoky/nas.json").read_text())

    def noté(self, cote, suite=""):
        f = self.d / cote / f"log{suite}"
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []

    def synchro(self, cote="nouveau", commande=None, **plus):
        return subprocess.run([*(commande or [NAS]), "sync"], env=self.env(cote, **plus), capture_output=True, text=True, timeout=120)

    def paire(self, nom="Cours", sens="sauvegarde", id="p1", **plus):
        (self.d / "pc" / nom).mkdir(parents=True, exist_ok=True)
        return {"id": id, "local": str(self.d / "pc" / nom), "partage": "Photos", "dossier": nom, "sens": sens, **plus}

    def reglages(self, *paires):
        return {"adresse": "192.168.1.50", "utilisateur": "smoky", "web": "", "paires": list(paires)}
