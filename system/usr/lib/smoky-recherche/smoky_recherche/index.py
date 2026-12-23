"""Recherche SMOKY — ce qu'on peut trouver : cahiers et formules (Notes), cours et devoirs (Planner), cours et
échéances (Campus, copie hors ligne), réglages (Helper).

Lecture seule stricte : aucun fichier créé ni verrouillé, aucun accès au réseau, Budget n'est jamais lu. L'index vit
en mémoire ; un fichier n'est relu que si sa date, sa taille ou son numéro a changé. Un fichier absent ou abîmé est
remplacé par sa copie « .bak », sinon ignoré.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import unicodedata
from datetime import date, datetime, time, timedelta
from functools import lru_cache

from smoky_ui.ouvrir import etiquette

from .reglages import MOTS_VIDES, REGLAGES

LETTRES_MINI = 3
REQUETE_MAXI = 200                  # au-delà, ce n'est plus une recherche
PAR_SORTE = 5                       # résultats au plus par sorte (cahiers, formules, cours…)
TAILLE_MAXI = 64 << 20              # un JSON plus gros n'est pas un fichier d'une appli SMOKY
FORMULE_MAXI = 2000                 # caractères lus d'une formule
JOUR = 86400
# mêmes règles que smoky_campus.echeances (un test compare les deux listes)
GARDE_RETARD, GARDE_MODIFIABLE = 7 * JOUR, 60 * JOUR
ETATS = {"brouillon": "brouillon non envoyé", "a_rendre": "à rendre", "sans_depot": "dépôt hors Moodle"}

JOURS = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")
MOIS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")


# ---------------------------------------------------------------- texte

_LIGATURES = str.maketrans({"œ": "oe", "æ": "ae", "ß": "ss", "’": "'", "‘": "'", "–": "-", "—": "-", "−": "-"})


def normaliser(texte: str) -> str:
    """Sans accents ni casse. Copie de smoky_notes.recherche.normaliser (un test vérifie qu'elles sont d'accord) :
    l'importer chargerait tout le moteur de formules, même sans aucune formule."""
    if texte.isascii():
        return " ".join(texte.lower().split())
    plat = unicodedata.normalize("NFKD", texte.casefold().translate(_LIGATURES))
    return " ".join("".join(c for c in plat if not unicodedata.combining(c)).casefold().split())


@lru_cache(maxsize=4096)                # les mêmes titres, salles et enseignants reviennent toute l'année
def mots_de(texte: str) -> str:
    """« Analyse-2 (TD) » → « analyse 2 td » précédé d'une espace : « " " + mot in … » trouve un début de mot."""
    return " " + " ".join(re.findall(r"[^\W_]+", normaliser(texte)))


def propre(texte, longueur=160) -> str:
    """Texte venu d'ailleurs (Moodle, agenda, nom de cahier), prêt à afficher : une ligne, sans caractère invisible ni
    de sens de lecture. KRunner et le menu l'affichent en texte brut ; un début de balise est quand même désarmé."""
    t = "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c for c in str(texte)
                if unicodedata.category(c) not in ("Cf", "Cs", "Cn"))
    t = re.sub(r"<(?=\s*[A-Za-z/!?])", "‹", " ".join(t.split()))
    return t if len(t) <= longueur else t[:longueur - 1].rstrip() + "…"


def sans_html(texte) -> str:
    """Noms de Moodle : balises multilingues retirées, entités usuelles décodées."""
    t = re.sub(r"<[^<>]*>", "", str(texte or ""))
    for a, b in (("&nbsp;", " "), ("&lt;", "<"), ("&gt;", ">"), ("&#39;", "'"), ("&#039;", "'"), ("&quot;", '"'), ("&amp;", "&")):
        t = t.replace(a, b)
    return t


def note(mots, nom: str, tout: str) -> float:
    """Pertinence de 0 à 1. `nom` et `tout` viennent de mots_de()."""
    q = " " + " ".join(mots)
    if nom == q:
        return 1.0
    if nom.startswith(q):
        return 0.95
    if all(" " + m in nom for m in mots):
        return 0.85
    if all(" " + m in tout for m in mots):
        return 0.7
    if all(" " + m in tout or (len(m) >= 3 and m in tout) for m in mots):
        return 0.5
    return 0.0


# ---------------------------------------------------------------- dates

def quand(d: datetime, now: datetime, heure=True) -> str:
    jours = (d.date() - now.date()).days
    jour = {0: "aujourd'hui", 1: "demain", -1: "hier"}.get(jours)
    if jour is None:
        jour = f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}" + (f" {d.year}" if abs(jours) > 300 else "")
    return f"{jour} à {d:%H:%M}" if heure else jour


def lire_date(texte) -> datetime:
    """Heure locale sans fuseau, comme dans planner.json. ValueError ou TypeError si ce n'est pas une date."""
    d = datetime.fromisoformat(texte)
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d


def rang(d: datetime) -> float:
    """Ordre dans le temps. Pas timestamp() : il lève une erreur aux dates extrêmes d'un fichier abîmé."""
    return (d - datetime(1970, 1, 1)).total_seconds()


def maintenant() -> datetime:
    faux = os.environ.get("SMOKY_RECHERCHE_NOW")        # tests
    return datetime.fromisoformat(faux) if faux else datetime.now()


# ---------------------------------------------------------------- fichiers (lecture seule)

def marque(chemin):
    """Ce qui change quand le fichier change ; None s'il n'y a pas de fichier ordinaire (jamais un tube ni un lien
    vers un périphérique, dont la lecture bloquerait)."""
    try:
        s = os.stat(chemin)
    except (OSError, ValueError):
        return None
    return (s.st_mtime_ns, s.st_size, s.st_ino) if stat.S_ISREG(s.st_mode) and s.st_size <= TAILLE_MAXI else None


def marques(chemin):
    return marque(chemin), marque(chemin + ".bak")


def lire_json(chemin, valide=lambda d: True) -> dict | None:
    for f in (chemin, chemin + ".bak"):
        if marque(f) is None:
            continue
        try:
            with open(f, "rb") as flux:
                d = json.loads(flux.read())
            if isinstance(d, dict) and valide(d):
                return d
        except (OSError, ValueError, RecursionError):
            continue
    return None


def dicts(d: dict | None, cle: str) -> list:
    """Les objets de la liste d[cle] ; ce qui n'en est pas est ignoré."""
    v = (d or {}).get(cle)
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def dico(d: dict | None, cle: str) -> dict:
    v = (d or {}).get(cle)
    return v if isinstance(v, dict) else {}


def entier(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def dossier_donnees(variable: str, nom: str) -> str:
    return os.environ.get(variable) or os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), nom)


# ---------------------------------------------------------------- résultats

class Resultat:
    """Identifiant : « sorte:étiquette », en caractères sûrs (smoky_ui.ouvrir.etiquette), qui sert à ouvrir l'élément."""
    __slots__ = ("ident", "texte", "detail", "icone", "categorie", "note", "tri")

    def __init__(self, ident, texte, detail, appli, note, tri=0):
        self.ident, self.texte, self.detail, self.note, self.tri = ident, texte, detail, note, tri
        self.icone, self.categorie = f"smoky-{appli.lower()}", f"SMOKY {appli}"

    def pret(self):
        """Textes nettoyés, seulement pour les résultats gardés. Un identifiant démesuré est coupé : il n'a plus la
        forme attendue, l'appli s'ouvrira sans élément."""
        self.ident, self.texte = self.ident[:1000], propre(self.texte) or "Sans titre"
        self.detail = " · ".join(filter(None, map(propre, self.detail)))
        return self


def meilleurs(resultats):
    return [r.pret() for r in sorted(resultats, key=lambda r: (-r.note, r.tri, r.texte))[:PAR_SORTE]]


# ---------------------------------------------------------------- Notes

class Notes:
    def __init__(self):
        self.racine = os.environ.get("SMOKY_NOTES_DIR") or os.path.expanduser("~/Documents/SMOKY Notes")
        self.cahiers = {}           # nom du répertoire -> (marque, titre, mots, nombre de pages, [(page, fichier)])
        self.fichiers = {}          # fichier de formules -> (marques, [source])
        self.dossiers, self._m_dossiers = {}, ()
        self.cles = {}              # source -> [clé rapide, clé complète ou None]
        self._attente = []

    def rafraichir(self):
        m = marques(os.path.join(self.racine, "dossiers.json"))
        if m != self._m_dossiers:
            self._m_dossiers, self.dossiers = m, self._lire_dossiers()
        try:
            with os.scandir(self.racine) as it:
                noms = [e.name for e in it if e.is_dir()]
        except OSError:
            noms = []
        cahiers = {}
        change = False
        for nom in noms:
            rep = os.path.join(self.racine, nom)
            try:
                s = os.stat(rep)
            except OSError:
                continue
            # Notes écrit toujours à côté puis renomme : la date du répertoire change à chaque enregistrement
            m = (s.st_mtime_ns, s.st_ino, *marques(os.path.join(rep, "notebook.json")))
            ancien = self.cahiers.get(nom)
            if ancien and ancien[0] == m:
                cahiers[nom] = ancien
                continue
            change = True
            meta = lire_json(os.path.join(rep, "notebook.json"))
            if meta is not None:
                titre = str(meta.get("name") or nom)
                pages = dicts(meta, "pages")
                cahiers[nom] = (m, titre, mots_de(titre), len(pages), self._formules(rep, pages))
        change = change or cahiers.keys() != self.cahiers.keys()        # nouveau, modifié ou supprimé
        self.cahiers = cahiers
        if change:
            self._oublier()

    def _lire_dossiers(self) -> dict:
        """nom du répertoire du cahier -> nom de son dossier"""
        d = lire_json(os.path.join(self.racine, "dossiers.json"))
        noms = {str(x.get("id")): str(x.get("nom") or "Dossier") for x in dicts(d, "dossiers")}
        return {k: noms[str(v)] for k, v in dico(d, "rangement").items() if str(v) in noms}

    def _formules(self, rep, pages):
        """Formules des pages que le cahier liste encore : celles d'une page retirée ne sont pas proposées."""
        try:
            presents = {f.removesuffix(".bak") for f in os.listdir(rep) if f.startswith("formules-")}
        except OSError:
            return []
        out = []
        for i, p in enumerate(pages, 1):
            nom = f"formules-{p.get('id')}.json"
            if nom not in presents:
                continue
            f = os.path.join(rep, nom)
            m = marques(f)
            if self.fichiers.get(f, (None,))[0] != m:
                self.fichiers[f] = (m, [x["src"][:FORMULE_MAXI] for x in dicts(lire_json(f), "formules")
                                        if isinstance(x.get("src"), str) and x["src"].strip()])
            out.append((i, f))
        return out

    def _oublier(self):
        """Retire ce qui n'existe plus et note les formules dont la clé complète reste à faire."""
        gardes = {f for c in self.cahiers.values() for _p, f in c[4]}
        self.fichiers = {f: v for f, v in self.fichiers.items() if f in gardes}
        sources = {s for _m, liste in self.fichiers.values() for s in liste}
        self.cles = {s: v for s, v in self.cles.items() if s in sources}
        nouvelles = [s for s in sources if s not in self.cles]
        if nouvelles:
            moteur = _moteur_formules()
            if moteur is None:
                self.cles = {s: (("", ""), ("", "")) for s in sources}
            else:
                for s in nouvelles:
                    self.cles[s] = (_cle_rapide(moteur, s), None)
        self._attente = [s for s, c in self.cles.items() if c[1] is None]

    def completer(self, combien=None) -> bool:
        """Analyse des formules restantes (0,1 à 0,2 ms chacune). Vrai s'il en reste."""
        while self._attente and combien != 0:
            s = self._attente.pop()
            if s in self.cles:
                self.cles[s] = (self.cles[s][0], _moteur_formules().cle_formule(s))
            if combien:
                combien -= 1
        return bool(self._attente)

    def chercher(self, q, mots, now):
        cahiers, formules = [], []
        if mots:
            for nom, (_m, titre, cle, _n, _f) in self.cahiers.items():
                dossier = self.dossiers.get(nom, "")
                v = note(mots, cle, cle + mots_de(dossier) if dossier else cle)
                if v:
                    cahiers.append(Resultat("cahier:" + etiquette(nom), titre, ("Cahier", dossier), "Notes", v))
        if self.cles:
            moteur = _moteur_formules()
            if moteur and not re.fullmatch(r"[a-z ]+", q):
                self.completer()        # signe, chiffre ou lettre grecque : seule la clé complète sait répondre
            ok = {s for s, (vite, plein) in self.cles.items() if moteur and moteur.formule_correspond(q, plein or vite)}
            if ok:
                for nom, (_m, titre, _c, _n, fichiers) in self.cahiers.items():
                    for page, f in fichiers:
                        for i, s in enumerate(self.fichiers[f][1]):
                            if s in ok:
                                formules.append((titre, page, i, nom, s))
        formules = [Resultat(f"formule:{etiquette(nom)}:{page}:{i}", moteur.texte_clair(s), (titre, f"page {page}"), "Notes", 0.6, n)
                    for n, (titre, page, i, nom, s) in enumerate(sorted(formules)[:PAR_SORTE])]
        return meilleurs(cahiers) + meilleurs(formules)


_moteur = ()


def _moteur_formules():
    """smoky_notes.recherche, chargé à la première formule rencontrée ; None s'il manque ou ne se charge pas."""
    global _moteur
    if _moteur == ():
        ici = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        sys.path.append(os.path.join(ici, "smoky-notes"))
        try:
            from smoky_notes import recherche as _moteur
        except Exception as e:
            print(f"recherche : formules ignorées ({type(e).__name__})", file=sys.stderr)
            _moteur = None
    return _moteur


def _cle_rapide(moteur, source):
    """Le code de la formule et les noms français de ses opérations, sans l'analyser : assez pour une recherche en
    toutes lettres (« intégrale », « alpha »). La clé complète (« x² », « α ») suit juste après la réponse."""
    commandes = re.findall(r"\\([a-zA-Z]+)", source) + re.findall(r"\\begin\s*\{([a-zA-Z]+)", source)
    noms = " ".join(moteur.NOMS_FRANCAIS.get(c, "") for c in commandes)
    return (normaliser(re.sub(r"[\\{}]", " ", source) + " " + noms),
            re.sub(r"[\s{}^_\\()]+", "", normaliser(source)))


# ---------------------------------------------------------------- Planner

class Seance:
    __slots__ = ("ident", "titre", "genre", "salle", "prof", "debut", "fin", "jusque", "sauf", "mots", "tout")

    def __init__(self, d):
        self.ident, self.titre = str(d.get("id")), str(d.get("title") or "")
        self.genre, self.salle, self.prof = (str(d.get(k) or "") for k in ("kind", "room", "teacher"))
        self.debut, self.fin = lire_date(d["start"]), lire_date(d["end"])
        self.jusque = date.fromisoformat(d["weekly_until"]) if d.get("weekly_until") else None
        self.sauf = frozenset(x for x in d.get("exdates") or () if isinstance(x, str))
        self.mots = mots_de(self.titre)
        self.tout = self.mots + mots_de(self.genre) + mots_de(self.salle) + mots_de(self.prof)

    def prochaine(self, now):
        """(début, fin) de la première séance pas encore finie, ou None."""
        semaine = timedelta(weeks=1)
        n = max(0, -((self.fin - now) // semaine)) if self.jusque else 0     # semaines pour que la fin dépasse now
        try:
            b, e = self.debut + n * semaine, self.fin + n * semaine
            while self.jusque and b.date() <= self.jusque and (e <= now or b.date().isoformat() in self.sauf):
                b, e = b + semaine, e + semaine
        except OverflowError:
            return None
        if e <= now or b.date().isoformat() in self.sauf or (self.jusque and b.date() > self.jusque):
            return None
        return b, e


class Planner:
    def __init__(self):
        self.fichier = os.path.join(dossier_donnees("SMOKY_PLANNER_DIR", "smoky-planner"), "planner.json")
        self._m, self.seances, self.devoirs = (), [], []
        self.deja = set()               # devoirs reportés de la Moodle, que Campus vient de proposer (Index.chercher)

    def rafraichir(self):
        m = marques(self.fichier)
        if m == self._m:
            return
        self._m, self.seances, self.devoirs = m, [], []
        d = lire_json(self.fichier)
        for x in dicts(d, "sessions"):
            try:
                self.seances.append(Seance(x))
            except (KeyError, TypeError, ValueError, OverflowError):
                continue                # une séance abîmée n'emporte pas les autres
        for x in dicts(d, "homework"):
            if x.get("done"):
                continue
            titre, cours, due = str(x.get("title") or ""), str(x.get("course") or ""), x.get("due") or ""
            try:
                precise = "T" in due
                limite = (lire_date(due) if precise else datetime.combine(date.fromisoformat(due), time(23, 59))) if due else None
            except (TypeError, ValueError, OverflowError):
                precise, limite = False, None
            cle = mots_de(titre)
            self.devoirs.append((str(x.get("id")), titre, cours, limite, precise, cle, cle + mots_de(cours)))

    def chercher(self, q, mots, now):
        if not mots:
            return []
        cours = {}                      # un cours = un titre et un genre : seule sa prochaine séance est proposée
        for s in self.seances:
            v = note(mots, s.mots, s.tout)
            p = v and s.prochaine(now)
            if p:
                cle = (s.mots, s.genre)
                if cle not in cours or (-v, p[0]) < (-cours[cle][0], cours[cle][1][0]):
                    cours[cle] = (v, p, s)
        out = meilleurs(
            Resultat("cours:" + etiquette(s.ident), s.titre,
                     ("" if s.genre == "Autre" else s.genre,
                      f"en cours jusqu'à {e:%H:%M}" if b <= now else quand(b, now), s.salle),
                     "Planner", v, rang(b))
            for v, (b, e), s in cours.values())
        devoirs = []
        for ident, titre, matiere, limite, precise, cle, tout in self.devoirs:
            v = ident not in self.deja and note(mots, cle, tout)
            if v:
                echeance = ("sans date" if limite is None
                            else ("en retard, " if limite < now else "pour ") + quand(limite, now, precise))
                devoirs.append(Resultat("devoir:" + etiquette(ident), titre, (matiere or "Devoir", echeance), "Planner", v,
                                        rang(limite) if limite else 1 << 40))
        return out + meilleurs(devoirs)


# ---------------------------------------------------------------- Campus (copie hors ligne)

class Campus:
    def __init__(self):
        rep = dossier_donnees("SMOKY_CAMPUS_DIR", "smoky-campus")
        self.cache, self.etats = os.path.join(rep, "cache.json"), os.path.join(rep, "echeances.json")
        self.reports = os.path.join(rep, "liens-planner.json")
        self._m, self.cours, self.echeances, self.liens = (), [], [], {}

    def rafraichir(self):
        m = marques(self.cache), marques(self.etats), marques(self.reports)
        if m == self._m:
            return
        self._m, self.cours, self.echeances, self.liens = m, [], [], {}
        d = lire_json(self.cache)
        if d is None:
            return
        e = lire_json(self.etats, lambda x: isinstance(x.get("etats", {}), dict) and isinstance(x.get("autres", []), list))
        if e is None or e.get("site") != d.get("site", ""):
            e = {}                      # états d'une autre Moodle
        for c in dicts(d, "courses"):
            nom, court = sans_html(c.get("fullname") or c.get("shortname")), sans_html(c.get("shortname"))
            cle = mots_de(nom)
            self.cours.append((str(c.get("id")), nom, court if court != nom else "", cle, cle + mots_de(court)))
        etats = dico(e, "etats")
        for a in dicts(d, "assignments"):
            etat = dico(etats, str(a.get("id")))
            limite = max(entier(a.get("due")), entier(etat.get("prolongation")))
            sorte = etat.get("etat") if etat.get("etat") in ("rendu", *ETATS) else ""
            if sorte != "rendu":
                garde = GARDE_MODIFIABLE if sorte in ("a_rendre", "brouillon") and etat.get("modifiable") else GARDE_RETARD
                self._ajouter("echeance", a.get("id"), a.get("name"), a.get("course"), limite, ETATS.get(sorte, ""),
                              0 if sorte == "sans_depot" else garde)
        for a in dicts(e, "autres"):
            self._ajouter("activite", a.get("id"), a.get("nom"), a.get("cours"), entier(a.get("date")), "à faire", GARDE_RETARD)

        # échéance reportée dans Planner (smoky_campus/versplanner.py) : « devoir-501 » → identifiant du devoir
        p = lire_json(self.reports)
        for cle, lien in dico(p, "liens").items() if p and p.get("site") == d.get("site", "") else ():
            genre, _, ident = cle.partition("-")
            if isinstance(lien, dict) and genre in ("devoir", "activite"):
                self.liens[f"{'echeance' if genre == 'devoir' else genre}:{etiquette(ident)}"] = str(lien.get("id"))

    def _ajouter(self, genre, ident, nom, cours, limite, etat, garde):
        nom, cours = sans_html(nom), sans_html(cours)
        cle = mots_de(nom)
        self.echeances.append((f"{genre}:{etiquette(ident)}", nom, cours, limite, etat, garde, cle, cle + mots_de(cours)))

    def visibles(self, now: float):
        """Mêmes échéances que la colonne « À rendre » de Campus, sans les devoirs rendus."""
        return [x for x in self.echeances if not x[3] or x[3] >= now - x[5]]

    def chercher(self, q, mots, now):
        if not mots:
            return []
        cours = [Resultat("moodle:" + etiquette(i), nom, ("Cours Moodle", court), "Campus", v)
                 for i, nom, court, cle, tout in self.cours if (v := note(mots, cle, tout))]
        echeances = []
        for ident, nom, matiere, limite, etat, _g, cle, tout in self.visibles(now.timestamp()):
            v = note(mots, cle, tout)
            if v:
                try:
                    d = datetime.fromtimestamp(limite) if limite else None
                except (OverflowError, OSError, ValueError):
                    d = None
                date_ = "sans date limite" if d is None else ("en retard, " if d < now else "") + quand(d, now)
                echeances.append(Resultat(ident, nom, (matiere or "Moodle", date_, etat), "Campus", v, limite or 1 << 40))
        return meilleurs(cours) + meilleurs(echeances)


# ---------------------------------------------------------------- Helper

class Helper:
    def __init__(self):
        self.reglages = [(cle, titre, mots_de(titre), mots_de(titre + " " + autres)) for cle, titre, autres in REGLAGES]

    def rafraichir(self):
        pass                            # liste fixe

    def chercher(self, q, mots, now):
        mots = [m for m in mots if m not in MOTS_VIDES]
        return meilleurs(Resultat("reglage:" + cle, titre, ("Réglage",), "Helper", v)
                         for cle, titre, nom, tout in self.reglages
                         if mots and all(" " + m in tout for m in mots) and (v := note(mots, nom, tout)))


# ---------------------------------------------------------------- tout ensemble

class Index:
    def __init__(self):
        self.notes, self.planner, self.campus = Notes(), Planner(), Campus()
        self.sources = (self.notes, self.planner, self.campus, Helper())

    def chercher(self, requete: str):
        """Résultats de toutes les applis. Une source en panne n'empêche pas les autres de répondre."""
        q = normaliser(requete[:REQUETE_MAXI])
        if len(q) < LETTRES_MINI:
            return []
        mots, now, out = mots_de(q).split(), maintenant(), {}
        self.planner.deja = set()
        # Campus avant Planner : une échéance reportée dans Planner n'est proposée qu'une fois, celle de Campus (état du
        # dépôt, bouton pour rendre). Si Campus ne la propose pas (titre changé à la main, copie absente), Planner la garde.
        for s in sorted(self.sources, key=lambda s: s is not self.campus):
            try:
                s.rafraichir()
                out[s] = s.chercher(q, mots, now)
                if s is self.campus:
                    self.planner.deja = {s.liens[r.ident] for r in out[s] if r.ident in s.liens}
            except Exception as e:      # jamais le texte cherché dans le journal : seulement la source et le type d'erreur
                print(f"recherche : {type(s).__name__} ignoré ({type(e).__name__})", file=sys.stderr)
        return [r for s in self.sources for r in out.get(s, ())]
