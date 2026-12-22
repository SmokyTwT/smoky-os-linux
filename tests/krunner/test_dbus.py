"""Recherche SMOKY par D-Bus : bus privé, service lancé à la demande par son vrai fichier .service, vrais appels
Match et Run, faux lanceurs. Sauté (avec la raison) sans dbus-run-session ou sans PyGObject."""
import configparser
import os
import shutil
import signal
import sys
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import commun as c  # noqa: E402

PYTHON = c.python_gi()
RAISON = ("dbus-run-session absent" if not shutil.which("dbus-run-session")
          else "PyGObject (python3-gobject-base) absent" if not PYTHON else "")


def attendre(condition, delai=20):
    """Vrai dès que la condition l'est : une machine lente attend plus longtemps, sans rien changer au résultat."""
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(0.05)
    return False


class Fichiers(unittest.TestCase):
    def lire(self, chemin):
        p = configparser.ConfigParser(interpolation=None)
        p.optionxform = str
        p.read(c.RACINE / chemin)
        return p

    def test_les_deux_fichiers_vont_ensemble(self):
        greffon = self.lire("share/krunner/dbusplugins/smoky-recherche.desktop")["Desktop Entry"]
        service = self.lire("share/dbus-1/services/org.smoky.recherche.service")["D-BUS Service"]
        self.assertEqual(greffon["X-Plasma-DBusRunner-Service"], service["Name"])
        self.assertEqual(greffon["X-Plasma-DBusRunner-Path"], "/runner")
        self.assertEqual(greffon["X-Plasma-API"], "DBus")      # « DBus2 » appellerait Config au chargement de KRunner
        self.assertEqual(greffon["X-Plasma-Runner-Min-Letter-Count"], "3")
        self.assertEqual(greffon["X-KDE-PluginInfo-EnabledByDefault"], "true")
        exe = c.RACINE / service["Exec"].removeprefix("/usr/")
        self.assertTrue(os.access(exe, os.X_OK), exe)
        self.assertEqual(exe.read_text().splitlines()[0], "#!/usr/bin/python3 -IB")

    def test_jamais_lance_au_demarrage(self):
        for d in ("lib/systemd/user", "share/autostart"):
            for f in (c.RACINE / d).glob("*") if (c.RACINE / d).is_dir() else ():
                if f.is_file() and "smoky" in f.name:
                    self.assertNotIn("smoky/recherche", f.read_text(errors="replace"), f)


@unittest.skipIf(RAISON, RAISON)
class Service(unittest.TestCase):
    def ouvrir(self, **options):
        self.d = c.Donnees().remplir()
        self.addCleanup(self.d.supprimer)
        self.avant = self.d.photo()
        self.bus = c.Bus(self.d, PYTHON, **options)
        self.addCleanup(lambda: self.bus.p.poll() is None and self.bus.fermer())
        return self.bus

    def lances(self):
        return self.bus.lances.read_text().splitlines() if self.bus.lances.exists() else []

    def test_signatures_et_reponse(self):
        b = self.ouvrir()
        self.assertIsNone(b.pid())                              # rien ne tourne avant la première question
        r = b.appel("Match", "(s)", "electro")
        self.assertEqual(r["type"], "(a(sssida{sv}))")
        ident, texte, icone, importance, pertinence, plus = r["valeur"][0][0]
        self.assertEqual((ident, texte, icone), ("cahier:=C3=89lectromagn=C3=A9tisme", "Électromagnétisme", "smoky-notes"))
        self.assertTrue(0 <= importance <= 100 and 0 < pertinence <= 1)
        self.assertEqual(plus, {"subtext": "Cahier", "category": "SMOKY Notes", "actions": []})
        self.assertIsNotNone(b.pid())
        self.assertEqual(b.appel("Actions")["type"], "(a(sss))")
        self.assertEqual(b.appel("Config"), {"type": "(a{sv})", "valeur": [{"MinLetterCount": 3}]})
        self.assertEqual(b.appel("Teardown")["type"], "()")
        self.assertEqual(b.match("él"), [])                     # KRunner ne filtre pas la longueur en mode « un seul greffon »
        xml = b.brut("org.smoky.recherche", "/runner", "org.freedesktop.DBus.Introspectable", "Introspect", "", [])["valeur"][0]
        i = next(x for x in ET.fromstring(xml).iter("interface") if x.get("name") == "org.kde.krunner1")
        signature = {m.get("name"): ("".join(a.get("type") for a in m if a.get("direction") == "in"),
                                     "".join(a.get("type") for a in m if a.get("direction") == "out")) for m in i.iter("method")}
        self.assertEqual(signature, {"Match": ("s", "a(sssida{sv})"), "Run": ("ss", ""), "Actions": ("", "a(sss)"),
                                     "Config": ("", "a{sv}"), "SetActivationToken": ("s", ""), "Teardown": ("", "")})

    def test_ouvrir_la_bonne_appli(self):
        b = self.ouvrir()
        electro = "cahier:=C3=89lectromagn=C3=A9tisme"
        for q, sorte, appli, element in (
                ("electro", "cahier", "smoky-notes", electro), ("integrale", "formule", "smoky-notes", electro + ":2"),
                ("mecanique", "cours", "smoky-planner", "seance:s4"), ("exercices", "devoir", "smoky-planner", "devoir:h1"),
                ("ondes", "moodle", "smoky-campus", "cours:7"), ("compte rendu", "echeance", "smoky-campus", "echeance:1"),
                ("test optique", "activite", "smoky-campus", "activite:5"), ("batterie 80 %", "reglage", "smoky-helper", "charge")):
            ident = next(m[0] for m in b.match(q) if m[0].startswith(sorte + ":"))
            n = len(self.lances())
            b.appel("SetActivationToken", "(s)", "jeton-" + sorte)
            b.appel("Run", "(ss)", ident, "")
            self.assertTrue(attendre(lambda: len(self.lances()) == n + 2), (q, self.lances()))
            unite, lancee = self.lances()[n:]
            self.assertTrue(unite.startswith("systemd-run [--user] ") and "--setenv=XDG_ACTIVATION_TOKEN]" in unite, unite)
            self.assertNotIn("jeton-", unite.rpartition(" jeton=")[0])       # pas sur la ligne de commande
            self.assertEqual(lancee, f"{appli} [--ouvrir] [{element}] jeton=jeton-{sorte}")
        b.appel("Run", "(ss)", ident, "")                       # le jeton ne sert qu'une fois
        self.assertTrue(attendre(lambda: self.lances()[-1] == "smoky-helper [--ouvrir] [charge] jeton="))

    def test_run_refuse_tout_le_reste(self):
        b = self.ouvrir()
        for ident, action in (("", ""), ("rm -rf", ""), ("budget:x", ""), ("../../bin/sh:x", ""), ("cahier", "supprimer"), ("reglage:mode", "beast")):
            b.appel("Run", "(ss)", ident, action)
        # un identifiant qui n'a pas exactement la forme attendue n'est jamais un argument : l'appli s'ouvre sans élément
        for n, ident in enumerate(("cahier:$(touch x); --help", "cahier:", "formule:a:0:1", "formule:a", "cahier:a\nb", "cahier:é",
                                   "cahier:%h", "cahier:" + "a" * 801, "cahier:a:1:2", "cahier:a:1\n"), 1):
            b.appel("Run", "(ss)", ident, "")
            self.assertTrue(attendre(lambda: len(self.lances()) == 2 * n), ident)
            self.assertEqual(self.lances()[-1], "smoky-notes jeton=", ident)

    def test_run_apres_teardown(self):
        """Les KRunner d'avant fin 2026 envoient Teardown avant Run."""
        b = self.ouvrir()
        ident = b.match("mecanique")[0][0]
        b.appel("Teardown")
        b.appel("Run", "(ss)", ident, "")
        self.assertTrue(attendre(lambda: self.lances()[-1:] == ["smoky-planner [--ouvrir] [seance:s4] jeton="]))

    def test_systemd_run_en_echec(self):
        b = self.ouvrir(systemd=1)
        b.appel("Run", "(ss)", "reglage:mode", "")
        self.assertTrue(attendre(lambda: self.lances()[-1:] == ["smoky-helper [--ouvrir] [mode] jeton="]))

    def test_arret_automatique_puis_relance(self):
        b = self.ouvrir(repos=1)
        self.assertTrue(b.match("electro"))
        pid = b.pid()
        self.assertTrue(attendre(lambda: b.pid() is None))
        self.assertTrue(attendre(lambda: not os.path.exists(f"/proc/{pid}/exe") or not os.path.realpath(f"/proc/{pid}/exe").startswith("/usr")))
        self.assertTrue(b.match("electro"))                     # relancé par la question suivante
        self.assertNotEqual(b.pid(), pid)

    def test_question_au_moment_de_l_arret(self):
        """Le service est figé, une question arrive, l'heure de l'arrêt passe, il repart : il doit répondre avant de
        s'arrêter (sinon KRunner recevrait « le service s'est arrêté sans répondre »)."""
        b = self.ouvrir(repos=2)
        for _ in range(3):
            b.match("electro")
            pid = b.pid()
            os.kill(pid, signal.SIGSTOP)
            try:
                b.envoyer("org.smoky.recherche", "/runner", "org.kde.krunner1", "Match", "(s)", ["electro"])
                time.sleep(2.5)
            finally:
                os.kill(pid, signal.SIGCONT)
            self.assertIn("valeur", b.reponse())
            self.assertTrue(attendre(lambda: b.pid() != pid))

    def test_rien_ecrit_ni_note(self):
        b = self.ouvrir()
        for q in ("thermodynamique", "x^2", "<b>zut", "phrase tres privee"):
            b.match(q)
        self.assertEqual(b.brut("org.smoky.recherche", "/runner", "org.kde.krunner1", "Match", "(i)", [4])["erreur"][:4], "GDBu")
        texte = b.fermer()
        for q in ("thermodyn", "x^2", "zut", "privee"):
            self.assertNotIn(q, texte)
        self.assertNotIn("Traceback", texte)
        apres = {k: v for k, v in self.d.photo().items() if "/bus" not in k}
        self.assertEqual(apres, self.avant)

    def test_donnees_abimees(self):
        b = self.ouvrir()
        for f in self.d.base.rglob("*.json"):
            f.write_bytes(b"\xff{[")
        self.assertEqual(b.match("thermodynamique"), [])
        self.assertEqual([m[1] for m in b.match("ventilateurs")], ["Ventilateurs"])

    def test_dort_vraiment(self):
        """Entre deux questions, le service ne se réveille pas (changements de contexte volontaires)."""
        b = self.ouvrir()
        b.match("electro")
        pid = b.pid()
        fils = lambda: sum(int(l.split()[1]) for t in Path(f"/proc/{pid}/task").iterdir()
                           for l in (t / "status").read_text().splitlines() if l.startswith("voluntary_ctxt"))
        time.sleep(1)                                           # clés complètes des formules
        avant = fils()
        time.sleep(3)
        self.assertLessEqual(fils() - avant, 2)


if __name__ == "__main__":
    unittest.main()
