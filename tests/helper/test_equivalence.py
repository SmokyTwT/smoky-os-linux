"""Ancienne fenêtre (v1.27, PySide6, figée dans anciens/v1_27) et nouvelle (Rust), côte à côte, devant le même faux PC :
mêmes textes, mêmes boutons (nom, actif, coché), et pour CHAQUE bouton touché dans CHAQUE état, exactement les mêmes ordres à smokyd,
les mêmes programmes lancés avec les mêmes arguments, le même message et les mêmes fichiers écrits.
    python3 tests/lancer.py discover -s tests/helper -p test_equivalence.py
"""
import copy, importlib.util, json, unittest
from concurrent.futures import ThreadPoolExecutor

from pont import BEAST, SILENT, Banc, Fenetre

NOUVEAUX = {"Demander à Claude"}                       # panneau Claude : hors de la page dans l'ancienne, chargé au premier appui
ESSAIS = [{"id": "a", "titre": "Veille", "comment": "Ferme le capot : regarde.", "depuis": "1.0"},
          {"id": "b", "titre": "Stylet", "comment": "", "depuis": "1.0"}]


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
            f("passer", ms=60)
            g = {n: v for n, v in f.gestes().items() if n not in NOUVEAUX}
            textes = sorted({l for t in f("textes") for l in t.split("\n")})
            journal.append((quoi, resultat, b.faits(), fichiers(b), sorted(g.items()), textes))
            return set(g)
        depart = note("ouverture")
        for n in sorted(depart):
            avant = set(f.gestes())
            for m in sorted(note(n, f.toucher(n)) - avant):
                note("puis " + m, f.toucher(m))
            f("relire")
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


if __name__ == "__main__":
    unittest.main()
