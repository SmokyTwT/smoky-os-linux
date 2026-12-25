"""Ancienne fenêtre (v1.27, PySide6, figée dans anciens/v1_27) et nouvelle (Rust), côte à côte, devant le même faux PC :
mêmes textes, mêmes boutons (nom, actif, coché), et pour CHAQUE bouton touché dans CHAQUE état, exactement les mêmes ordres à smokyd,
les mêmes programmes lancés avec les mêmes arguments, le même message et les mêmes fichiers écrits.
    python3 tests/lancer.py discover -s tests/helper -p test_commandes.py
"""
import copy, importlib.util, json, unittest
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

from pont import BEAST, SILENT, Banc, Fenetre

NOUVEAUX = {"Demander à Claude"}                       # panneau Claude : hors de la page dans l'ancienne, chargé au premier appui
ESSAIS = [{"id": "a", "titre": "Veille", "comment": "Ferme le capot : regarde.", "depuis": "1.0"},
          {"id": "b", "titre": "Stylet", "comment": "", "depuis": "1.0"}]


# v1.29, fenêtre allégée : ces phrases de l'ancienne sont raccourcies ou retirées ; tout le reste se compare mot à mot.
RETIREES = ("Rétroéclairage du clavier ASUS.", "Puissance : sur secteur", "Auto : discrets sur batterie", "Fenêtres, bureau et applis.",
            "Pour les jeux Windows de Steam", "Menus, fenêtres, barre et applis.", "Tes réponses vont dans", "Notifications en silence",
            "Pendant les CM, TD, TP", "Coupé une fois, au début", "Seulement si un fichier a changé", "L'archive n'est pas chiffrée",
            "En jeu : ", "En cours : ", "Couper le son en cours : ", "Sur un vidéoprojecteur : ")
ECOURTEES = {"S'applique au prochain lancement d'un jeu Steam ou Epic.", "Reconnecte-toi pour tout redessiner.", "Une seconde touche efface la réponse.",
             "Notifications coupées, sauvegarde et synchro en pause", "Notifications coupées, sauf le prochain cours", "Il revient à la fin du cours",
             "Notifications coupées sur l'écran externe", "En jeu", "En cours", "Couper le son en cours", "Sur un vidéoprojecteur",
             "Les 10 dernières sont gardées.", "Pas chiffrée : garde-la chez toi. Aucun mot de passe n'y entre."}


def comparables(textes, gestes):
    """L'explication d'un choix n'est plus écrite que pour le choix actif : elle se compare par le nom dit de chaque bouton."""
    dits = {m for n in gestes for m in (n.partition(" : ")[2].partition(", ")[2],) if m}
    return sorted(t for t in textes if not t.startswith(RETIREES) and t not in ECOURTEES and t not in dits)


def etat(base, **plus):
    e = copy.deepcopy(base)
    aide = plus.pop("helper", {})
    e.update(plus); e["helper"].update(aide)
    return e


SECTEUR = etat(SILENT, mode="SECTEUR", on_ac=True, cpu_watts=23.25, helper={
    "gpu_current": "standard", "gpu_supported": ["eco", "standard", "ultimate", "xg"], "charge_limit": 60})
CAS = {
    "silent": dict(etat=SILENT),
    "beast, redémarrage en attente": dict(etat=BEAST),
    "secteur": dict(etat=SECTEUR),
    "secteur, smokyd refuse": dict(etat=SECTEUR, reponse="err Standard vers Éco à chaud : refusé, redémarre"),
    "secteur, smokyd raccroche": dict(etat=SECTEUR, reponse=""),
    "secteur, smokyd absent": dict(etat=SECTEUR, smokyd=False),
    "relâché": dict(etat=etat(SILENT, hint="beast_released")),
    "beast sur batterie": dict(etat=etat(SILENT, mode="BEAST", helper={"profile": "beast", "gpu_current": "standard"})),
    "xg actif": dict(etat=etat(BEAST, hint="none", helper={"gpu_pending_reboot": False})),
    "xg à débrancher": dict(etat=etat(BEAST, hint="none", helper={"gpu_target": "standard"})),
    "xg détecté": dict(etat=etat(SECTEUR, hint="xg_detected", egpu_connected=True)),
    "ultimate en attente": dict(etat=etat(SECTEUR, helper={"gpu_target": "ultimate", "gpu_pending_reboot": True})),
    "sans courbes, led simple": dict(etat=etat(SECTEUR, helper={"fan_curves": False, "fans": "usine", "kbd_backlight": {"level": 1, "max": 1}})),
    "led à deux niveaux": dict(etat=etat(SECTEUR, helper={"kbd_backlight": {"level": 0, "max": 2}, "charge_limit": 100})),
    "presque vide": dict(etat={"mode": "SECTEUR", "helper": {}}),
    "mesures nulles": dict(etat=etat(SILENT, cpu_temp_c=None, cpu_mhz=None, battery={"percent": None, "watts": None, "minutes_left": None})),
    "en jeu, mise à jour prête": dict(etat=etat(SECTEUR, game={"active": True, "name": "Path of Exile 2"}), maj={"state": "ready", "watched": True}),
    "recherche en cours": dict(etat=SECTEUR, maj={"state": "checking", "size": "412 Mo"}),
    "à jour": dict(etat=SECTEUR, maj={"state": "up-to-date", "checked": "2026-12-24T17:33:53+01:00"}, sante={"state": "douteux", "message": "smokyd a démarré tard"}),
    "échec de mise à jour": dict(etat=SECTEUR, maj={"state": "error", "message": "pas de réseau"}, sante={"state": "retour"}),
    "sans smokyd": dict(etat=None, smokyd=False),
}

# tout ce que la fenêtre sait envoyer, hors sauvegarde (tests/sauvegarde/test_carte.py)
TOUT = {f"smokyd {o}" for o in (
    "profil auto", "profil silent", "profil secteur", "profil beast", "gpu eco", "gpu standard", "gpu ultimate", "gpu xg",
    "charge 60", "charge 80", "charge 100", "clavier 0", "clavier 1", "clavier 2", "clavier 3", "ventilos auto", "ventilos silencieux",
    "ventilos perf", "ventilos usine", "maj", "sante garder", "sante reessayer")} | {
    "smoky-jeu regler jeu", "smoky-jeu regler qualite", "smoky-jeu regler equilibre", "smoky-jeu regler perf",
    "police classique", "animations reduites", "systemctl reboot", "diag "}


def fichiers(b):
    r = {}
    for f in sorted((b.d / "home").rglob("*")):
        if f.is_file() and ".cache" not in f.parts:
            t = f.read_text(errors="replace")
            r[str(f.relative_to(b.d))] = "réponses" if f.name == "essais.json" else json.loads(t) if f.suffix == ".json" else t  # (l'heure de la réponse)
    return r


def derouler(ancienne, cas):
    """Touche chaque bouton une fois ; ce qu'un appui fait apparaître (confirmation, suite) est touché à son tour."""
    b = Banc(**cas)
    (b.d / "essais.json").write_text(json.dumps(ESSAIS))
    journal = []
    with Fenetre(b, ancienne, SMOKY_ESSAIS=str(b.d / "essais.json")) as f:
        def note(quoi, resultat=None):
            f.calme()
            g = {n: v for n, v in f.gestes().items() if n not in NOUVEAUX}
            textes = sorted({l for t in f("textes") for l in t.split("\n")})
            journal.append((quoi, resultat, b.faits(), fichiers(b), sorted(g.items()), comparables(textes, g)))
            return set(g)
        f.ouverte()
        depart = note("ouverture")
        for n in sorted(depart):
            avant = set(f.gestes())
            for m in sorted(note(n, f.toucher(n)) - avant):
                note("puis " + m, f.toucher(m))
            f("relire")
    b.fermer()
    return journal


IL_Y_A = lambda j, h=3: (datetime.now().astimezone() - timedelta(days=j, hours=h)).isoformat(timespec="seconds")
ARCHIVES = [{"nom": f"smoky-202612{20 - k}-080200.zip", "quand": f"2026-12-{20 - k}T08:02:00+01:00", "taille": 3400000 + k, "applis": ["Notes", "Budget"],
             "bonne": k != 2, "erreur": "archive coupée"} for k in range(5)]
SAUVEGARDES = {
    "vide": dict(derniere=None, sauvegardes=[], cles=[]),
    "clé, automatique": dict(cle="CLÉ <b>", dossier="/media/x/SMOKY Sauvegardes", defaut=False, auto=True),
    "sur ce PC, retard": dict(derniere={"quand": "2026-11-02T10:00:00+01:00", "taille": 900}),
    "ailleurs, échec": dict(defaut=False, dossier="/mnt/ailleurs", echec={"quand": "2026-12-20T09:00:00+01:00", "message": "disque plein"}),
    "clé retirée": dict(absent="« MA CLÉ » n'est pas branché", defaut=False),
    "à annuler": dict(annulable={"quand": IL_Y_A(0), "rappels": ["Campus : reconnecte-toi", "Sauvegarde automatique : à remettre"]}),
    "interrompue": dict(annulable={"quand": IL_Y_A(0), "interrompue": True, "rappels": ["Campus : reconnecte-toi"]}),
}
DOCUMENTS = {"choix": ["images"], "derniere": {"quand": "2026-12-20T08:02:00+01:00", "fichiers": 1240, "taille": 2500000000}, "echec": None}
BONNES = {
    "faire": {"taille": 3400000, "documents": {"copies": 2}}, "dossier": {}, "auto": {"auto": True}, "annuler": {"rappels": []},
    "restaurer": {"nom": ARCHIVES[1]["nom"], "quand": ARCHIVES[1]["quand"], "change": 3, "lignes": ["Budget : 1 fichier remplacé"], "ouvertes": [],
                  "rappels": ["Campus : reconnecte-toi"]},
    "documents": {"dossiers": [
        {"cle": "documents", "nom": "Documents", "present": True, "texte": "1 120 fichiers", "taille": 1900000000, "a_copier": 52000000, "fichiers": 1120, "laisses": ["film.mkv"]},
        {"cle": "images", "nom": "Images", "present": True, "texte": "2 fichiers", "taille": 6000, "a_copier": 0, "fichiers": 2, "laisses": []},
        {"cle": "bureau", "nom": "Bureau", "present": False, "texte": "", "taille": 0, "a_copier": 0, "fichiers": 0, "laisses": []}],
        "libre": 21000000000, "raison": "", "exclus": ["Fichiers cachés"]},
    "chercher": {"trouves": [{"ref": "images/plage.jpg", "nom": "plage.jpg", "ou": "Images", "quand": "2026-12-20T08:02:00+01:00", "taille": 5000,
                              "copie": "2026-12-20", "ancienne": k == 1} for k in range(2)]},
    "remettre": {"resultat": "remis", "nom": "plage.jpg"}, "--tout": {"remis": 4, "gardes": 1, "rates": ["a", "b"]}, "choisir": {"choix": ["documents", "images"]}}


def moteur(b, plus, echoue=""):
    """Faux smoky-sauvegarde : note ses arguments, répond selon la commande ; `echoue` : ce qu'elle rend au lieu de réussir."""
    base = {"dossier": str(b.d / "home/Documents/SMOKY Sauvegardes"), "defaut": True, "cle": "", "cles": [{"nom": "CLÉ <b>", "chemin": "/media/x"}],
            "auto": False, "garder": 10, "exclus": ["Mots de passe : dans le trousseau"], "derniere": {"quand": IL_Y_A(3), "taille": 3400000}, "absent": "",
            "echec": None, "annulable": None, "sauvegardes": ARCHIVES, "documents": DOCUMENTS}
    r = b.d / "reponses"; r.mkdir()
    for nom, v in {**BONNES, "etat": base | plus}.items():
        (r / nom).write_text(json.dumps(v))
    b.programme("smoky-sauvegarde", f"""cd '{r}'
case "$1 $2" in etat*) cat etat;; "documents --json") cat documents;; "documents choisir") {echoue or 'cat choisir'};; "documents chercher") {echoue or 'cat chercher'};;
"documents remettre") if [ "$3" = --tout ]; then {echoue or 'cat ./--tout'}; else {echoue or 'cat remettre'}; fi;; *) {echoue or 'cat "$1"'};; esac""")


GESTES = ["Sauvegarder maintenant", "Sauvegarder sur : ce PC, dossier Documents", "Sauvegarder sur : CLÉ <b>", "Sauvegarde automatique chaque jour",
          "Voir ce qui n'est pas sauvegardé", "Restaurer une sauvegarde", "Toutes les sauvegardes (5)", "Voir la sauvegarde du 19 déc. 2026",
          "Restaurer cette sauvegarde", "Toucher encore", "Restaurer une sauvegarde", "Fermer la restauration",
          "Choisir les dossiers à sauvegarder", "Sauvegarder le dossier Documents", "Sauvegarder le dossier Images", "Sauvegarder le dossier Bureau",
          "Retrouver un fichier sauvegardé", ("écrire", "--tout plage -v été"), "Chercher dans la copie", "Remettre", "PC neuf", "Toucher encore",
          "Annuler", "Toucher encore"]


def sauvegarder(ancienne, plus, echoue=""):
    b = Banc(SECTEUR)
    moteur(b, plus, echoue)
    journal = []
    with Fenetre(b, ancienne) as f:
        f.ouverte()
        f("passer", ms=400)
        def note(n, r):
            f.calme(80)
            textes = {l.replace(str(b.d), "…") for t in f("textes") for l in t.split("\n")}
            g = {k: v for k, v in f.gestes().items() if k not in NOUVEAUX}
            journal.append((n, r, b.faits(), sorted(g.items()), comparables(textes - {GESTES[17][1]}, g)))      # le mot tapé n'est pas un texte
        note("ouverture", None)
        for g in GESTES:
            if isinstance(g, tuple):
                f("ecrire", g[1]); f("passer", ms=50)
                continue
            noms = sorted(n for n in f.gestes() if n.startswith(g))         # la fin dépend de l'état et du fuseau
            for n in noms[:1] or [g]:
                note(n, f.toucher(n, ms=60))
    b.fermer()
    return journal


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "sans PySide6, plus d'ancienne fenêtre à comparer")
class Equivalence(unittest.TestCase):
    maxDiff = None

    def test_chaque_bouton_dans_chaque_etat(self):
        ecarts, touches, envoyes = {}, 0, set()
        with ThreadPoolExecutor(2) as e:
            for nom, cas in CAS.items():
                ancien, neuf = e.map(lambda a: derouler(a, cas), (True, False))
                touches += len(ancien) - 1
                envoyes |= {o for x in neuf for o in x[2]}
                if [x[0] for x in ancien] != [x[0] for x in neuf]:
                    ecarts.setdefault("boutons touchés : " + str(set(x[0] for x in ancien) ^ set(x[0] for x in neuf)), []).append(nom)
                for a, n in zip(ancien, neuf):
                    for quoi, x, y in zip(("résultat", "envoyé", "fichiers", "boutons", "textes"), a[1:], n[1:]):
                        if x != y:
                            d = lambda p, q: [v for v in p if v not in q] if isinstance(p, list) else p
                            ecarts.setdefault(f"« {a[0]} », {quoi} : ancienne {d(x, y)} ; nouvelle {d(y, x)}", []).append(nom)
        self.assertEqual("", "\n".join(f"ÉCART {k} — {len(v)} états, dont {v[0]}" for k, v in list(ecarts.items())[:80]))
        self.assertGreater(touches, 900)
        self.assertEqual(sorted(TOUT - envoyes), [], "jamais essayé")
        print(f"{touches} appuis comparés, {len(envoyes)} commandes différentes, {len(CAS)} états")

    def test_carte_sauvegarde(self):
        cas = [(n, p, "") for n, p in SAUVEGARDES.items()]
        cas += [("erreur dite", {}, """echo '{"erreur": "la clé est pleine"}'"""), ("arrêtée", {}, "exit 1"), ("bavarde", {}, "echo pas du json")]
        envoyes = set()
        with ThreadPoolExecutor(2) as e:
            for nom, plus, echoue in cas:
                ancien, neuf = e.map(lambda a: sauvegarder(a, plus, echoue), (True, False))
                envoyes |= {o for x in neuf for o in x[2]}
                for a, n in zip(ancien, neuf):
                    for quoi, x, y in zip(("résultat", "envoyé", "boutons", "textes"), a[1:], n[1:]):
                        with self.subTest(etat=nom, appui=a[0], quoi=quoi):
                            self.assertEqual(x, y)
        for c in ("faire", "dossier defaut", "dossier /media/x", "auto oui", "auto non", "annuler", "documents", "documents choisir aucun",
                  "documents chercher tout plage v été", "documents remettre images/plage.jpg --copie=2026-12-20", "documents remettre --tout",
                  f"restaurer {ARCHIVES[1]['nom']}", f"restaurer {ARCHIVES[1]['nom']} --oui"):
            self.assertIn(f"smoky-sauvegarde {c} --json", envoyes)


if __name__ == "__main__":
    unittest.main()
