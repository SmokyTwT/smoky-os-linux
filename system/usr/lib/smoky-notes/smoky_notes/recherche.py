"""SMOKY NOTES — recherche : noms des cahiers et des dossiers, texte des formules tapées. Aucune dépendance graphique.

Insensible aux accents et à la casse. L'écriture au stylet n'est PAS lue : seules les formules tapées ont du texte.

Une formule se retrouve par son code (« \\alpha », « frac »), par ce qu'on voit (« x² », « α », « ∫ »), par un mot
de \\text{…}, ou par le nom français de l'opération (« intégrale », « racine », « matrice »…).
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from . import formule as fm
from . import model as m

NOMS_FRANCAIS = {
    "int": "intégrale", "iint": "intégrale double", "iiint": "intégrale triple", "oint": "intégrale",
    "sum": "somme", "prod": "produit", "sqrt": "racine", "frac": "fraction", "dfrac": "fraction", "tfrac": "fraction",
    "lim": "limite", "vec": "vecteur", "overrightarrow": "vecteur", "infty": "infini", "partial": "dérivée partielle",
    "binom": "coefficient binomial", "matrix": "matrice", "pmatrix": "matrice", "bmatrix": "matrice",
    "vmatrix": "déterminant", "det": "déterminant", "cases": "système",
}
_LIGATURES = str.maketrans({"œ": "oe", "æ": "ae", "ß": "ss", "’": "'", "‘": "'", "–": "-", "—": "-", "−": "-"})


def normaliser(texte: str) -> str:
    """Sans accents, sans casse, espaces simples ; « x² » devient « x2 », « ϕ » devient « φ »."""
    plat = unicodedata.normalize("NFKD", texte.casefold().translate(_LIGATURES))
    return " ".join("".join(c for c in plat if not unicodedata.combining(c)).casefold().split())


def tous_les_mots(requete: str, texte: str) -> bool:
    """Chaque mot de la requête (déjà normalisée) est quelque part dans le texte (déjà normalisé)."""
    return all(mot in texte for mot in requete.split())


# ---------------------------------------------------------------- formules

def _clair(e) -> str:
    """Un élément de formule en une ligne de texte lisible."""
    if e is None:
        return ""
    if isinstance(e, list):
        return "".join(_clair(x) for x in e)
    if isinstance(e, fm.Groupe):
        return _clair(e.elements)
    if isinstance(e, (fm.Sym, fm.Texte)):
        t = e.texte
        return f" {t} " if isinstance(e, fm.Sym) and e.classe in ("rel", "bin") else t
    if isinstance(e, fm.Espace):
        return " "
    if isinstance(e, fm.Scripts):
        bas, haut = _clair(e.sub).strip(), _clair(e.sup).strip()
        t = _clair(e.base).rstrip() + ("_" + _groupe(bas) if bas else "") + ("^" + _groupe(haut) if haut else "")
        return t + " " if isinstance(e.base, fm.Op) else t
    if isinstance(e, fm.Frac):
        haut, bas = _clair(e.num).strip(), _clair(e.den).strip()
        return f"C({haut}, {bas})" if "binom" in e.sorte else f"{_groupe(haut)}/{_groupe(bas)}"
    if isinstance(e, fm.Racine):
        return "√" + _groupe(_clair(e.corps).strip())
    if isinstance(e, fm.Op):
        return e.texte + " "
    if isinstance(e, fm.Accent):
        return _clair(e.corps)
    if isinstance(e, fm.Delims):
        return e.gauche + _clair(e.elements) + e.droite
    if isinstance(e, fm.Matrice):
        return "(" + " ; ".join(", ".join(_clair(c).strip() for c in ligne) for ligne in e.lignes) + ")"
    return ""


def _groupe(t: str) -> str:
    return t if len(t) <= 1 or re.fullmatch(r"\w+(\^\w+)?", t) else f"({t})"


def texte_clair(source: str) -> str:
    """La formule en une ligne lisible, pour la liste des résultats : « ∫_0^1 x^2 dx = 1/3 »."""
    try:
        t = " ".join(_clair(fm.analyser(source)[0]).split())
        t = re.sub(r"(^|[(,;=→] ?)([−+±]) ", r"\1\2", t)          # signe devant un nombre : « −∞ », pas « − ∞ »
    except Exception:              # une formule étrange ne doit jamais empêcher de chercher : on montre son code
        t = ""
    return t or source


def _compact(t: str) -> str:
    return re.sub(r"[\s{}^_\\()]+", "", t)


def cle_formule(source: str) -> tuple[str, str]:
    """(mots, texte compact) de la formule, normalisés une fois pour toutes."""
    commandes = re.findall(r"\\([a-zA-Z]+)", source) + re.findall(r"\\begin\s*\{([a-zA-Z]+)\*?\}", source)
    noms = " ".join(NOMS_FRANCAIS[c] for c in commandes if c in NOMS_FRANCAIS)
    clair = normaliser(texte_clair(source))
    mots = normaliser(re.sub(r"[\\{}]", " ", source) + " " + noms) + " " + clair
    return mots, _compact(normaliser(source)) + " " + _compact(clair)


def formule_correspond(requete: str, cle: tuple[str, str]) -> bool:
    """`requete` normalisée. Les mots sont cherchés en début de mot (« in » ne trouve pas « sin ») ; ce qui contient
    un signe, un chiffre, une lettre grecque, ou au moins trois lettres, l'est aussi dans le texte sans espaces."""
    mots, compact = cle
    if all(re.search(r"(?<!\w)" + re.escape(q), mots) for q in requete.split()):
        return True
    q = _compact(requete)
    return bool(q) and (len(q) >= 3 or not (q.isascii() and q.isalpha())) and q in compact


class IndexFormules:
    """Texte des formules de tous les cahiers, lu une fois puis gardé tant que le fichier ne change pas. La lecture
    se fait fichier par fichier (`avancer`) : la fenêtre en lit quelques-uns entre deux images, sans se figer."""

    def __init__(self):
        self._pages = {}         # cahier -> (date de notebook.json, [identifiants des pages])
        self._formules = {}      # fichier -> (date, [(source, clé)])
        self._attente = []

    def preparer(self, books):
        """Prend la liste de list_notebooks() et repère ce qui est nouveau ou modifié. Renvoie le nombre à lire."""
        self._attente = []
        vus = set()
        for path, _nom, _n, date in books:
            path = Path(path)
            if self._pages.get(path, (None,))[0] != date:
                try:
                    self._pages[path] = (date, [str(p["id"]) for p in m.lire_cahier(path).get("pages", [])])
                except (OSError, ValueError, KeyError, TypeError):
                    self._pages[path] = (date, [])
            for f in path.glob("formules-*.json"):
                vus.add(f)
                try:
                    st = f.stat()
                except OSError:
                    continue
                marque = (st.st_mtime_ns, st.st_size)
                if self._formules.get(f, (None,))[0] != marque:
                    self._attente.append((f, marque))
        for f in [f for f in self._formules if f not in vus]:
            del self._formules[f]
        return len(self._attente)

    def avancer(self) -> bool:
        """Lit un fichier de l'attente ; faux quand il n'y a plus rien à lire."""
        if not self._attente:
            return False
        f, marque = self._attente.pop()
        self._formules[f] = (marque, [(x.source, cle_formule(x.source)) for x in m.Notebook._read_formulas(f)])
        return bool(self._attente)

    def chercher(self, path: Path, requete: str):
        """[(rang de la page, source)] des formules du cahier qui correspondent, dans l'ordre des pages."""
        path = Path(path)
        out = []
        for i, pid in enumerate(self._pages.get(path, (None, []))[1]):
            for source, cle in self._formules.get(path / f"formules-{pid}.json", (None, []))[1]:
                if formule_correspond(requete, cle):
                    out.append((i, source))
        return out


def chercher(books, folders: m.Folders, index: IndexFormules, requete: str):
    """[(cahier, dossier ou None, [(rang de page, source)])] : les cahiers dont le nom (ou celui de leur dossier) ou
    une formule correspond. Les noms d'abord, puis ceux qui ne correspondent que par une formule."""
    q = normaliser(requete)
    if not q:
        return []
    noms, formules = [], []
    for b in books:
        d = folders.get(folders.folder_of(b[0]))
        trouvees = index.chercher(b[0], q)
        if tous_les_mots(q, normaliser(b[1] + " " + (d["nom"] if d else ""))):
            noms.append((b, d, trouvees))
        elif trouvees:
            formules.append((b, d, trouvees))
    return noms + formules
