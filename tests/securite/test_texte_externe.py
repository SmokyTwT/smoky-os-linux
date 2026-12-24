"""Texte venu de l'extérieur (emploi du temps importé, Moodle, nom de fichier, de clé USB, de Wi-Fi, de programme…) :
toujours montré tel quel, jamais lu comme du HTML.

Un `Text` QML laissé à son format automatique interprète les balises : `<img src="http://…">` dans l'intitulé d'un
cours ICS faisait télécharger l'image (adresse IP et heure d'ouverture de l'appli données à un inconnu), un lien ou une
taille de police trompaient le lecteur. Trois familles de tests :
  - Dynamique : chaque appli est lancée hors écran avec des données piégées ; un petit serveur local note ce qui lui est
    demandé (un témoin vérifie d'abord que le piège marche) ;
  - Statique : tout `text:` qui n'est pas écrit par nous doit porter `textFormat: Text.PlainText` ;
  - Notifications, Notes, ouvertures de Campus.
    python3 -m unittest discover -s tests/securite
"""
import html, http.server, json, os, re, subprocess, sys, tempfile, threading, time, unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ICI = Path(__file__).resolve().parent
DEPOT = ICI.parents[1] / "system"
SYSTEME = DEPOT if (DEPOT / "usr/lib/smoky-ui").is_dir() else Path("/")      # dépôt, ou fichiers installés (image)
LIBS = SYSTEME / "usr/lib"
APPLIS = ("budget", "campus", "fichiers", "moniteur", "nas", "planner", "visionneuse")
sys.path.insert(0, str(ICI))
from lecture_qml import blocs, expression, feuilles  # noqa: E402

_FONTS = SYSTEME / "usr/share/fonts/smoky"
_PLASMOIDES = SYSTEME / "usr/share/plasma/plasmoids"
PIXEL = bytes.fromhex("47494638396101000100800000ffffff00000021f90401000000002c00000000010001000002024401003b")


# Liste blanche : ce qu'un `Text` peut montrer sans PlainText parce que NOUS l'écrivons (jamais une donnée reçue).
# Dans le doute, on ne l'allonge pas : on met `textFormat: Text.PlainText`.
ECRIT_PAR_NOUS = {
    "nombres calculés ou mis en forme dans le QML":
        r"Math\.round\(.*\)|chiffre\(.*\)|go\(.*\)|.*\.length( - 1)?|modelData\.(degres|trmin|charge|mhz|retard|max|percent)"
        r"|files\.count|win\.selCount|ev\.caches|win\.partiel\.count|pages\.current|viewer\.(pageCount|index|total)|d\.batterie\.sante",
    "dates, heures et durées écrites par nos applis":
        r"(\w+\.)*(when|quand|due|day|date|last|time|year|month(Short|Label.*)|weekYear|range|long)|colonne\.modelData\.label"
        r"|planner\.(hm|dueLabel|untilFor|dateLabel)\(.*\)",
    "montants et tailles écrits par nos applis":
        r"(win\.bilan|budget\.repartition)\.\w+|modelData\.(amount|size|spentText|budgetText)"
        r"|(compte|carte)\.modelData\.(balance|progress|percent|advice|info)|viewer\.info|files\.undoText",
    "étiquettes fixes passées par le même fichier":
        r"(ap|af|ts|mi|dlg)\.(label|text|heading)|value|t\.unite|modelData\.(t|kind|sens)|ech\.modelData\.etatTexte|details\.ev\.kind",
    "mode et mesures publiés par smokyd": r"root\.(mode|stat|battery|avis|bigValue)|d\.mode|t\.valeur|d\.smokyd\.avis_titre",
}
NOUS = re.compile("|".join(f"(?:{r})" for r in ECRIT_PAR_NOUS.values()))
# Fichiers sans donnée extérieure : Helper (smokyd, nouveautes.json, bootc), connexion (comptes et sessions du système).
SANS_EXTERNE = ("smoky-helper/", "sddm/themes/", "look-and-feel/")


def externes(expression):
    return [f for f in feuilles(expression) if not NOUS.fullmatch(f)]


def fichiers_qml():
    for d in [LIBS / "smoky-ui", *(LIBS / f"smoky-{a}" for a in APPLIS), *sorted(_PLASMOIDES.glob("org.smoky.*"))]:
        yield from sorted(d.rglob("*.qml"))


class Serveur(http.server.ThreadingHTTPServer):
    """Serveur local : note chaque adresse demandée."""
    daemon_threads = True

    def __init__(self):
        self.demandes = []
        super().__init__(("127.0.0.1", 0), Reponse)
        self.adresse = f"http://127.0.0.1:{self.server_port}"
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def piege(self, nom):
        return f'<img src="{self.adresse}/{nom}">{nom}'


class Reponse(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.demandes.append(self.path.lstrip("/"))
        self.send_response(200)
        self.send_header("Content-Type", "image/gif")
        self.send_header("Content-Length", str(len(PIXEL)))
        self.end_headers()
        self.wfile.write(PIXEL)

    def log_message(self, *a):
        pass


class Statique(unittest.TestCase):
    def test_lecture_des_expressions(self):
        self.assertEqual(feuilles('a ? "x" : (b.nom || "?") + " · " + c'), ["b.nom", "c"])
        self.assertEqual(feuilles('n > 1 ? "s" : ""'), [])
        (l, _, p, e), (l2, _, p2, e2) = blocs('Item {\n Text { color: "red"; text: x.nom\n  + " }" }\n'
                                            ' Label { textFormat: Text.PlainText; text: y; MouseArea { onClicked: z() } } }')
        self.assertEqual((l, e.split(), l2, e2), (2, ["x.nom", "+", '"', '}"'], 4, "y"))
        self.assertIn("PlainText", p2)
        self.assertEqual(externes("win.prochain.title"), ["win.prochain.title"])

    def test_noms_courts_de_la_liste_blanche(self):
        """« win.bilan » et « win.partiel » sont dans la liste blanche : ils ne désignent que ces deux propriétés-là."""
        for appli, nom, source in (("budget", "bilan", "budget.summary"), ("planner", "partiel", "planner.nextExam")):
            s = (LIBS / f"smoky-{appli}/smoky_{appli}/main.qml").read_text()
            self.assertEqual(re.findall(rf"property \w+ {nom}\b(.*)", s), [": " + source])

    def test_tout_texte_externe_est_en_texte_brut(self):
        fautes, vus = [], 0
        for f in fichiers_qml():
            if f.name == "ChromeText.qml":           # test suivant
                continue
            for ligne, _, proprietes, texte in blocs(f.read_text()):
                vus += 1
                if texte and "textFormat: Text.PlainText" not in proprietes and externes(texte):
                    fautes.append(f"{f.relative_to(SYSTEME)}:{ligne} : {', '.join(externes(texte))}")
        self.assertGreater(vus, 200)                 # les QML ont bien été lus
        self.assertEqual(fautes, [], "\nAjoute « textFormat: Text.PlainText » (ou, si le texte est écrit par nous, "
                                     "ECRIT_PAR_NOUS) :\n" + "\n".join(fautes))

    def test_chrometext_seulement_nos_textes(self):
        """ChromeText (copie identique dans SDDM) reste au format automatique : seuls nos titres et nos chiffres y vont."""
        for f in fichiers_qml():
            for ligne, _, _, texte in blocs(f.read_text(), "ChromeText"):
                self.assertEqual(externes(texte or ""), [], f"{f}:{ligne}")

    def test_legende_en_texte_brut_et_aucun_format_riche(self):
        self.assertIn("textFormat: Text.PlainText", (LIBS / "smoky-ui/qml/Smoky/Caption.qml").read_text())
        for f in fichiers_qml():
            self.assertNotRegex(f.read_text(), r"\b(RichText|StyledText|MarkdownText)\b", str(f))

    def test_texte_d_exemple_des_champs(self):
        """Un champ de saisie n'a pas de textFormat pour son texte d'exemple, lui aussi interprété par Qt."""
        for f in fichiers_qml():
            s = f.read_text()
            for m in re.finditer(r"(?:placeholderText|ToolTip\.text)\s*:\s*", s):
                e = [x for x in externes(expression(s, m.end())) if '.replace(/</g, "‹")' not in x]
                self.assertEqual(e, [], f"{f}:{s.count(chr(10), 0, m.start()) + 1}")

    def test_aucun_fichier_oublie(self):
        """Une nouvelle appli ou un nouveau widget doit entrer dans la liste vérifiée ci-dessus."""
        connus = set(fichiers_qml())
        for d in (LIBS, SYSTEME / "usr/libexec", SYSTEME / "usr/share/plasma", SYSTEME / "usr/share/sddm"):
            for f in d.glob("**/*smoky*/**/*.qml") if d.is_dir() else ():
                if f not in connus and "QtQuick" in f.read_text():
                    self.assertTrue(any(x in f.as_posix() for x in SANS_EXTERNE), f"{f} : jamais vérifié")


class Dynamique(unittest.TestCase):
    def setUp(self):
        self.s = Serveur()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        self.d = Path(tempfile.mkdtemp())
        self.p = self.s.piege

    def env(self, **k):
        e = {c: v for c, v in os.environ.items() if not c.lower().endswith("_proxy")}
        e.update(QT_QPA_PLATFORM="offscreen", HOME=str(self.d), TMPDIR=str(self.d), XDG_CONFIG_HOME=str(self.d / "cfg"),
                 XDG_DATA_HOME=str(self.d / "data"), XDG_STATE_HOME=str(self.d / "state"), SMOKY_MULTI_INSTANCE="1",
                 SMOKY_QML_DIR=str(LIBS / "smoky-ui/qml"), SMOKY_FONTS_DIR=str(_FONTS), PYTHONDONTWRITEBYTECODE="1")
        e.update({c: str(v) for c, v in k.items()})
        return e

    def lancer(self, appli, *args, **k):
        """Ouvre l'appli en mode capture ; renvoie les adresses demandées au serveur."""
        shot = self.d / "capture.png"
        shot.unlink(missing_ok=True)
        maj = appli.upper()
        k = {f"SMOKY_{maj}_SCREENSHOT": shot, f"SMOKY_{maj}_WIDTH": 1180, "PYTHONPATH": LIBS / f"smoky-{appli}", **k}
        r = subprocess.run([sys.executable, "-m", f"smoky_{appli}.app", *map(str, args)], env=self.env(**k),
                           cwd=self.d, capture_output=True, text=True, timeout=90)
        self.assertTrue(shot.is_file(), r.stderr[-1500:])
        return sorted(set(self.s.demandes))

    def pilote(self, quoi, **k):
        r = subprocess.run([sys.executable, str(ICI / "pilote_texte.py"), quoi, self.s.adresse], env=self.env(**k),
                           cwd=self.d, capture_output=True, text=True, timeout=90)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertTrue(r.stdout.strip(), r.stderr[-1500:])
        return r.stdout

    def ecrire(self, chemin, donnees):
        f = self.d / chemin
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(donnees if isinstance(donnees, str) else json.dumps(donnees))
        return f

    def test_temoin_le_piege_marche(self):
        """Sans PlainText, Qt va bien chercher l'image : sinon les autres tests ne prouveraient rien."""
        self.pilote("temoin")
        self.assertEqual(self.s.demandes, ["temoin"])

    def test_composants_smoky(self):
        self.pilote("composants")
        self.assertEqual(self.s.demandes, [])

    @unittest.skipUnless((ICI.parent / "plasma/test_widgets.py").is_file() and _PLASMOIDES.is_dir(), "widgets absents")
    def test_widgets_plasma(self):
        self.pilote("widgets", SMOKY_PLASMOIDS=_PLASMOIDES)
        self.assertEqual(sorted(set(self.s.demandes)), [])

    def test_planner_emploi_du_temps_importe(self):
        """Un vrai fichier .ics piégé, lu par l'import de Planner."""
        p = self.p
        jour = datetime(2026, 12, 15)
        evs = ""
        for i, (h, titre) in enumerate(((9, "planner-titre"), (10, "planner-conflit"), (14, "planner-partiel"))):
            debut = jour.replace(hour=h) + timedelta(days=i // 2)
            evs += ("BEGIN:VEVENT\r\nUID:%d\r\nDTSTART:%s\r\nDTEND:%s\r\nSUMMARY:%s\r\nLOCATION:%s\r\nDESCRIPTION:%s\r\nEND:VEVENT\r\n" % (
                i, f"{debut:%Y%m%dT%H%M%S}", f"{debut + timedelta(hours=2):%Y%m%dT%H%M%S}",
                p(titre) + (" Examen" if i == 2 else ""), p("planner-salle"), p("planner-prof")))
        ics = self.ecrire("edt.ics", "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + evs + "END:VCALENDAR\r\n")
        code = ("import sys; from pathlib import Path; from smoky_planner import ics, model as m\n"
                "pl = m.Planner(Path(sys.argv[2])); n = pl.import_events(pl.new_source(sys.argv[3], 'https://exemple.fr/edt.ics'),"
                " ics.parse(Path(sys.argv[1]).read_text()))\n"
                "for s in pl.sessions: s.teacher = s.teacher or sys.argv[4]\n"
                "pl.add_homework(sys.argv[5], sys.argv[6], '2026-12-16'); pl.save(); print(n)")
        r = subprocess.run([sys.executable, "-c", code, ics, self.d / "planner.json", p("planner-source"), p("planner-enseignant"),
                            p("planner-devoir"), p("planner-matiere")], capture_output=True, text=True, timeout=60,
                           env=self.env(PYTHONPATH=LIBS / "smoky-planner", SMOKY_PLANNER_NOW="2026-12-15T08:00"))
        self.assertEqual(r.stdout.strip(), "3", r.stderr)
        base = dict(SMOKY_PLANNER_DIR=self.d, SMOKY_PLANNER_NO_SYNC="1", SMOKY_PLANNER_NOW="2026-12-15T08:00")
        for etat in ({}, {"SMOKY_PLANNER_FICHE": "1"}, {"SMOKY_PLANNER_OUVRIR": "modifierDevoir"},
                     {"SMOKY_PLANNER_COURS": p("planner-choix")}):
            with self.subTest(etat=sorted(etat)):
                self.s.demandes.clear()
                self.assertEqual(self.lancer("planner", **base, **etat), [])

    def test_campus_contenu_moodle(self):
        p, now, site = self.p, int(time.time()), "https://moodle.exemple.fr"
        mod = {"id": 1, "name": p("campus-module"), "modname": "resource", "url": site,
               "contents": [{"type": "file", "filename": p("campus-fichier"), "filesize": 9, "fileurl": site + "/f"}]}
        self.ecrire("campus/cache.json", {
            "site": site, "fetched": now, "user": p("campus-nom"), "userid": 7, "sitename": "Moodle",
            "courses": [{"id": 11, "fullname": p("campus-cours"), "shortname": p("campus-court")}],
            "contents": {"11": [{"name": p("campus-section"), "summary": "", "modules": [mod]}]},
            "grades": {"11": [{"gradeitems": [{"itemname": p("campus-note"), "gradeformatted": p("campus-valeur"),
                                               "grademax": 20, "itemtype": "mod"}]}]},
            "assignments": [{"id": 1, "course": p("campus-matiere"), "courseid": 11, "name": p("campus-devoir"),
                             "due": now + 90000, "cmid": 3}]})
        self.ecrire("campus/echeances.json", {
            "version": 1, "site": site, "fetched": now, "autres": [{"id": 9, "nom": p("campus-activite"), "module": "quiz",
                                                                    "cours": "", "coursid": 11, "date": now + 9000, "url": ""}],
            "etats": {"1": {"etat": "rendu", "note": p("campus-retour"), "prolongation": 0, "modifiable": False, "quand": now}}})
        self.assertEqual(self.lancer("campus", SMOKY_CAMPUS_NO_SYNC="1", SMOKY_SECRET_TOOL="/nonexistent",
                                     SMOKY_CAMPUS_FILES=self.d / "docs", SMOKY_CAMPUS_DIR=self.d / "campus",
                                     SMOKY_PLANNER_DIR=self.d / "pl"), [])

    def test_fichiers_noms_et_cles_usb(self):
        """Un nom de fichier ne peut pas contenir « / » (essai avec des entités HTML) ; une étiquette de disque, si."""
        doc = self.d / "Documents"
        noms = [f'<img src="{self.s.adresse.replace("/", c)}{c}fichiers-nom{i}">.txt' for i, c in enumerate(("&#47;", "%2F", "\\"))]
        (doc / noms[0]).mkdir(parents=True)
        for n in noms[1:]:
            (doc / n).write_text("x")
        lsblk = {"blockdevices": [{"name": "sdb", "path": "/dev/sdb", "type": "disk", "rm": True, "hotplug": True, "tran": "usb",
                                   "children": [{"name": "sdb1", "path": "/dev/sdb1", "label": self.p("fichiers-cle"), "fstype": "ntfs",
                                                 "mountpoints": [None], "size": 64_000_000_000, "type": "part",
                                                 "parttypename": "Microsoft basic data"}]}]}
        self.ecrire("bin/lsblk", "#!/bin/sh\ncat <<'FIN'\n" + json.dumps(lsblk) + "\nFIN\n").chmod(0o755)
        for vue in ("grille", "liste"):
            with self.subTest(vue=vue):
                self.s.demandes.clear()
                self.ecrire("cfg/smoky-fichiers.json", {"view": vue, "pins": [str(doc / noms[0])]})
                self.assertEqual(self.lancer("fichiers", doc, PATH=f"{self.d / 'bin'}:{os.environ.get('PATH', '/usr/bin')}"), [])

    def test_visionneuse_nom_de_photo(self):
        from PySide6.QtGui import QImage
        im = QImage(64, 64, QImage.Format_RGB32)
        im.fill(0)
        f = self.d / f'<img src="{self.s.adresse.replace("/", "&#47;")}&#47;photo">.png'
        self.assertTrue(im.save(str(f)))
        self.assertEqual(self.lancer("visionneuse", f), [])

    def test_nas_partages_et_messages(self):
        p, il_y_a = self.p, time.time() - 9 * 86400
        self.ecrire("cfg/smoky/nas.json", {"adresse": "nas.local", "utilisateur": "smoky", "web": "", "paires": [
            {"id": "a", "local": str(self.d), "partage": p("nas-partage"), "dossier": p("nas-dossier"), "sens": "sauvegarde",
             "cree": int(il_y_a)}]})
        self.ecrire("state/smoky/nas.json", {"a": {"ok": False, "quand": il_y_a, "message": p("nas-message")}})
        # faux trousseau et faux rclone : le NAS répond avec un partage au nom piégé
        self.ecrire("bin/secret", "#!/bin/sh\necho motdepasse\n").chmod(0o755)
        self.ecrire("bin/rclone", "#!/bin/sh\ncase \"$1\" in obscure) echo x;; lsd) cat <<'FIN'\n"
                    f"          -1 2026-01-01 00:00:00        -1 {p('nas-liste')}\nFIN\n;; *) exit 1;; esac\n").chmod(0o755)
        self.assertEqual(self.lancer("nas", SMOKY_RCLONE=self.d / "bin/rclone", SMOKY_SECRET_TOOL=self.d / "bin/secret"), [])

    def test_moniteur_noms_de_programmes(self):
        self.ecrire("proc/404/stat", f"404 ({self.p('moniteur-programme')}) S 1 1 1 0 -1 0 0 0 0 0 900 0 0 0 20 0 1 0 0 0 25000 0")
        self.ecrire("proc/stat", "cpu  100 0 100 800 0 0 0 0 0 0\n")
        self.ecrire("run/smoky/state.json", {"mode": "SILENT", "hint": "x", "hint_message": self.p("moniteur-avis")})
        self.assertEqual(self.lancer("moniteur", SMOKY_RACINE=self.d, SMOKY_MONITEUR_DELAY=1500), [])

    def test_budget_libelles(self):
        p = self.p
        code = ("import sys, json; from pathlib import Path; from smoky_budget import model as m; n = json.loads(sys.argv[2])\n"
                "b = m.Budget.load(Path(sys.argv[1])); l = b.add_account(n[0], 100); b.add(m.EXPENSE, 100, 'Courses', n[1], '2026-12-05')\n"
                "b.add_recurring(n[2], 100, m.EXPENSE, 'Loyer', 5, '2026-11'); b.add_goal(n[3], 9000)\n"
                "b.transfer(m.PRINCIPAL, l.id, 50, '2026-12-06', n[4]); b.save()")
        noms = json.dumps([p("budget-" + x) for x in ("compte", "libelle", "fixe", "objectif", "virement")])
        r = subprocess.run([sys.executable, "-c", code, self.d / "budget.json", noms], capture_output=True, text=True, timeout=60,
                           env=self.env(PYTHONPATH=LIBS / "smoky-budget", SMOKY_BUDGET_TODAY="2026-12-08"))
        self.assertEqual(r.returncode, 0, r.stderr)
        for page in ("mois", "comptes"):          # toutes les pages sont créées dès l'ouverture
            with self.subTest(page=page):
                self.s.demandes.clear()
                self.assertEqual(self.lancer("budget", SMOKY_BUDGET_DIR=self.d, SMOKY_BUDGET_TODAY="2026-12-08",
                                             SMOKY_BUDGET_PAGE=page), [])


class HorsQml(unittest.TestCase):
    """Notifications, Notes (Qt Widgets), liens et fichiers de Campus."""
    PIEGE = '<b>B204</b> <a href="http://exemple.fr">ici</a> & <img src="http://exemple.fr/x">'

    def python(self, code, *args, libs=(), **k):
        d = Path(tempfile.mkdtemp())
        env = dict(os.environ, HOME=str(d), XDG_CONFIG_HOME=str(d / "cfg"), XDG_DATA_HOME=str(d / "data"),
                   PYTHONPATH=os.pathsep.join(str(LIBS / l) for l in libs), PYTHONDONTWRITEBYTECODE="1", **k)
        r = subprocess.run([sys.executable, *([code] if code.endswith(".py") else ["-c", code]), *args], env=env, cwd=d,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        return json.loads(r.stdout)

    def test_corps_des_notifications(self):
        """Le corps d'une notification est balisé (norme freedesktop), le titre non : seul le corps est échappé."""
        for lib, appel in (("smoky-planner", "from smoky_planner.reminders import notify as f"),
                           ("smoky-nas", "from smoky_nas.core import _notify as f")):
            with self.subTest(lib=lib):
                cmd = self.python("import sys, json, subprocess\nvu = []\nsubprocess.run = lambda c, **k: vu.append(c)\n"
                                  + appel + "\nf('Titre & <b>', sys.argv[1]); print(json.dumps(vu[0]))", self.PIEGE, libs=[lib])
                self.assertEqual(cmd[-2], "Titre & <b>")
                self.assertNotRegex(cmd[-1], "[<>]")
                self.assertEqual(html.unescape(cmd[-1]), self.PIEGE)

    def test_corps_des_rappels_de_cours(self):
        """Les mêmes règles pour les rappels, envoyés par le service de session : le vrai programme, jusqu'à notify-send."""
        sys.path.insert(0, str(ICI.parent / "session"))
        from pont import Pont
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "planner.json").write_text(json.dumps({"sessions": [{"id": "1", "title": "TD & <b>", "kind": "TD", "room": self.PIEGE,
                                                                      "start": "2026-12-08T10:15", "end": "2026-12-08T12:15"}]}))
            f = d / "notify-send"
            f.write_text(f"#!{sys.executable}\nimport json, sys\nopen({str(d / 'vu')!r}, 'w').write(json.dumps(sys.argv))\n"); f.chmod(0o755)
            env = {"SMOKY_PLANNER_DIR": t, "SMOKY_PLANNER_NOW": "2026-12-08T10:05", "PATH": f"{t}:{os.environ['PATH']}"}
            with mock.patch.dict(os.environ, env):
                p = Pont(); p("rappels", {}, True); p.fermer()
            cmd = json.loads((d / "vu").read_text())
        self.assertEqual(cmd[-2], "Dans 10 min : TD & <b>")
        self.assertNotRegex(cmd[-1], "[<>]")
        self.assertEqual(html.unescape(cmd[-1]), f"10:15 · {self.PIEGE}")

    def test_notes_cahier_au_nom_balise(self):
        """Cahier créé depuis un PDF « <b>….pdf » : titre, dialogue des dossiers et infobulles montrent le nom exact."""
        r = self.python(str(ICI / "pilote_texte.py"), "notes", "-", libs=["smoky-notes"], QT_QPA_PLATFORM="offscreen")
        self.assertEqual(r["labels_riches"], [])
        self.assertGreaterEqual(r["avec_nom"], 2)
        self.assertEqual(r["bulles"], [r["nom"]] * 3)            # titre, dossier, cahier

    CAMPUS = """import sys, json, os
from pathlib import Path
from PySide6.QtCore import QCoreApplication
q = QCoreApplication([])
from smoky_campus import app, store
ouverts = []
class Faux:
    @staticmethod
    def openUrl(u): ouverts.append(u.toString()); return True
app.QDesktopServices = Faux
"""

    def test_campus_n_ouvre_que_des_pages_web(self):
        """Audit v1.15 : un « lien » de cours file:///… ou d'un autre type était ouvert par l'appli associée."""
        liens = ["file:///usr/share/applications/org.kde.konsole.desktop", "smb://exemple.fr/x", "javascript:alert(1)",
                 "/etc/passwd", "https://exemple.fr/cours", "HTTP://exemple.fr/"]
        r = self.python(self.CAMPUS + "b = app.Backend()\nfor l in json.loads(sys.argv[1]): b.openLink(l)\n"
                        "print(json.dumps(ouverts))", json.dumps(liens), libs=["smoky-campus"], SMOKY_SECRET_TOOL="/nonexistent")
        self.assertEqual(r, ["https://exemple.fr/cours", "http://exemple.fr/"])

    def test_campus_fichier_reste_dans_son_dossier(self):
        s = Serveur()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        noms = ["../../.bashrc", "/etc/passwd", "..", "a/../../b.pdf", "cours\u202efdp.desktop", "x\0.pdf", ""]
        r = self.python(self.CAMPUS + """
from smoky_campus import horsligne
from smoky_campus.moodle import Moodle
out = []
for n in json.loads(sys.argv[2]):
    url = sys.argv[1] + "/f"
    dest = horsligne.Emplacements().fichiers("../" + n, [{"type": "file", "filename": n, "fileurl": url}])[0]["dest"]
    f = Moodle(sys.argv[1], "jeton").download(url, dest)
    out.append([str(f.resolve().relative_to(store.files_dir().resolve())), f.stat().st_mode & 0o111])
print(json.dumps(out))""", s.adresse, json.dumps(noms), libs=["smoky-campus"])
        self.assertEqual([len(Path(chemin).parts) for chemin, _ in r], [2] * len(noms))       # dossier du cours / fichier
        self.assertEqual({x for _, x in r}, {0})                                              # jamais exécutable
        self.assertEqual(Path(r[4][0]).name, "coursfdp.desktop")          # l'extension se lit telle qu'elle est

    def test_campus_nom_affiche_et_note(self):
        """Nom sans retournement de lecture ; note de Moodle débarrassée de l'icône HTML qu'il y met parfois."""
        cache = {"site": "https://m.fr", "courses": [{"id": 1, "fullname": "C"}], "contents": {"1": [{"name": "S", "modules": [
            {"id": 1, "name": "M", "modname": "resource", "contents": [
                {"type": "file", "filename": "cours\u202efdp.desktop", "fileurl": "https://m.fr/f"}]}]}]},
            "grades": {"1": [{"gradeitems": [{"itemname": "DM", "gradeformatted": '<i class="icon fa fa-check"></i>15,50',
                                              "grademax": 20}]}]}}
        r = self.python(self.CAMPUS + "store.data_dir().mkdir(parents=True)\n(store.data_dir() / 'cache.json').write_text(sys.argv[1])\n"
                        "b = app.Backend(); print(json.dumps([b.sections[0]['items'][0]['files'][0]['name'], b.grades[0]['grade']]))",
                        json.dumps(cache), libs=["smoky-campus"], SMOKY_SECRET_TOOL="/nonexistent", SMOKY_CAMPUS_NO_SYNC="1")
        self.assertEqual(r, ["coursfdp.desktop", "15,50"])


if __name__ == "__main__":
    unittest.main()
