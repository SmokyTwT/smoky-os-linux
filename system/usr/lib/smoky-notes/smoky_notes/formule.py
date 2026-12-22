"""SMOKY NOTES — formules mathématiques tapées en LaTeX simple, rendues sans TeX.

Sous-ensemble reconnu (ce dont un étudiant a besoin en cours) :
    x^2  x_i  x_{i,j}^{n+1}  f'(x)          exposants, indices, primes
    \\frac{a}{b}  \\dfrac  \\tfrac  \\binom{n}{k}   fractions, coefficients binomiaux
    \\sqrt{x}  \\sqrt[3]{x}                    racines
    \\alpha … \\omega, \\Gamma … \\Omega         lettres grecques
    \\sum  \\prod  \\int  \\iint  \\oint  \\lim  \\max   grands opérateurs (bornes dessous/dessus ou à droite)
    \\sin  \\cos  \\ln  \\log  \\exp  \\det …       fonctions en romain
    \\to  \\Rightarrow  \\iff  \\leq  \\neq  \\approx  \\in  \\infty  \\partial …   flèches et symboles
    \\vec{u}  \\overline{z}  \\hat{x}  \\tilde{x}  \\dot{x}  \\underline{x}        accents
    \\left( … \\right)                           délimiteurs à la hauteur du contenu
    \\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}   matrices (pmatrix, bmatrix, vmatrix, matrix, cases)
    \\mathbb{R}  \\mathbf{v}  \\text{si }  \\operatorname{rg}   alphabets et texte
    \\,  \\;  \\quad  \\qquad                      espaces

Deux étapes : `analyser` (texte → arbre, sans Qt, testable seule) puis `mise_en_page` (arbre → boîtes
mesurées avec QFontMetricsF). `dessiner` peint au QPainter : la même chose à l'écran et dans l'export PDF
(texte et traits vectoriels). Une commande inconnue est affichée telle quelle et signalée, jamais d'erreur.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

# ---------------------------------------------------------------- tailles proposées (unités page)

TAILLES = ((20.0, "Petit"), (28.0, "Moyen"), (40.0, "Grand"))
TAILLE_DEFAUT = 28.0

# ---------------------------------------------------------------- symboles

GREC = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ϵ", "varepsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν",
    "xi": "ξ", "pi": "π", "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ", "sigma": "σ", "varsigma": "ς", "tau": "τ",
    "upsilon": "υ", "phi": "ϕ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
}
GREC_MAJ = {
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ",
    "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}
BINAIRES = {
    "times": "×", "cdot": "·", "div": "÷", "pm": "±", "mp": "∓", "ast": "∗", "star": "⋆", "circ": "∘",
    "bullet": "∙", "cup": "∪", "cap": "∩", "setminus": "∖", "oplus": "⊕", "otimes": "⊗", "wedge": "∧",
    "land": "∧", "vee": "∨", "lor": "∨",
}
RELATIONS = {
    "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "neq": "≠", "ne": "≠", "approx": "≈", "equiv": "≡",
    "sim": "∼", "simeq": "≃", "cong": "≅", "propto": "∝", "ll": "≪", "gg": "≫", "in": "∈", "notin": "∉",
    "ni": "∋", "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇", "perp": "⊥",
    "parallel": "∥", "mid": "∣", "to": "→", "rightarrow": "→", "longrightarrow": "⟶", "leftarrow": "←",
    "gets": "←", "longleftarrow": "⟵", "leftrightarrow": "↔", "Rightarrow": "⇒", "Leftarrow": "⇐",
    "Leftrightarrow": "⇔", "implies": "⟹", "impliedby": "⟸", "iff": "⟺", "mapsto": "↦",
    "longmapsto": "⟼", "uparrow": "↑", "downarrow": "↓", "nearrow": "↗", "searrow": "↘",
    "rightleftharpoons": "⇌", "coloneqq": "≔", "colon": ":",
}
ORDINAIRES = {
    "infty": "∞", "partial": "∂", "nabla": "∇", "forall": "∀", "exists": "∃", "nexists": "∄",
    "emptyset": "∅", "varnothing": "∅", "neg": "¬", "lnot": "¬", "ell": "ℓ", "hbar": "ℏ", "Re": "ℜ",
    "Im": "ℑ", "aleph": "ℵ", "prime": "′", "angle": "∠", "degree": "°", "ldots": "…", "dots": "…",
    "cdots": "⋯", "vdots": "⋮", "ddots": "⋱", "triangle": "△", "square": "□", "checkmark": "✓",
    "dagger": "†", "%": "%", "#": "#", "$": "$", "&": "&", "_": "_", "|": "‖",
}
OUVRANTS = {"{": "{", "langle": "⟨", "lfloor": "⌊", "lceil": "⌈", "lbrace": "{", "lvert": "|", "lVert": "‖"}
FERMANTS = {"}": "}", "rangle": "⟩", "rfloor": "⌋", "rceil": "⌉", "rbrace": "}", "rvert": "|", "rVert": "‖"}
ESPACES = {",": 3 / 18, ":": 4 / 18, ">": 4 / 18, ";": 5 / 18, "!": -3 / 18, " ": 0.28, "quad": 1.0,
           "qquad": 2.0, "enspace": 0.5, "thinspace": 3 / 18}
FONCTIONS = ("sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
             "coth", "ln", "log", "lg", "exp", "det", "dim", "ker", "deg", "gcd", "arg", "hom", "Pr", "ch", "sh",
             "th", "tr", "rg", "Vect", "Card", "pgcd", "ppcm")
LIMITES = ("lim", "limsup", "liminf", "max", "min", "sup", "inf", "argmax", "argmin")
GRANDS = {"sum": "∑", "prod": "∏", "coprod": "∐", "bigcup": "⋃", "bigcap": "⋂", "bigoplus": "⨁",
          "bigotimes": "⨂", "bigvee": "⋁", "bigwedge": "⋀"}
INTEGRALES = {"int": "∫", "iint": "∬", "iiint": "∭", "oint": "∮"}
ACCENTS = ("vec", "overrightarrow", "bar", "overline", "hat", "widehat", "tilde", "widetilde", "dot", "ddot",
           "underline", "check")
FRACTIONS = ("frac", "dfrac", "tfrac", "cfrac", "binom", "dbinom", "tbinom")
ALPHABETS = ("mathbb", "mathbf", "mathrm", "mathit", "mathcal", "mathsf", "boldsymbol", "bm",
             "text", "textrm", "textbf", "textit", "mbox", "operatorname")
MATRICES = {"matrix": ("", ""), "pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "Bmatrix": ("{", "}"),
            "vmatrix": ("|", "|"), "Vmatrix": ("‖", "‖"), "smallmatrix": ("", ""), "cases": ("{", ""),
            "array": ("", ""), "aligned": ("", ""), "align": ("", ""), "align*": ("", "")}
DELIMITEURS = {"(": "(", ")": ")", "[": "[", "]": "]", "|": "|", ".": "", "/": "/",
               "\\{": "{", "\\}": "}", "\\|": "‖", "\\lbrace": "{", "\\rbrace": "}", "\\langle": "⟨",
               "\\rangle": "⟩", "\\lfloor": "⌊", "\\rfloor": "⌋", "\\lceil": "⌈", "\\rceil": "⌉",
               "\\vert": "|", "\\Vert": "‖", "\\lvert": "|", "\\rvert": "|", "\\lVert": "‖", "\\rVert": "‖"}
TAPES_BIN = set("+−∗×·÷±∓∘∪∩⊕⊗∧∨")
TAPES_REL = set("=<>≤≥≠≈≡∼≃≅∝∈∉⊂⊆⊃⊇→←↔⇒⇐⇔↦:")
DOUBLE_BARRE = {"C": "ℂ", "H": "ℍ", "N": "ℕ", "P": "ℙ", "Q": "ℚ", "R": "ℝ", "Z": "ℤ"}
CALLIGRAPHIE = {"B": "ℬ", "E": "ℰ", "F": "ℱ", "H": "ℋ", "I": "ℐ", "L": "ℒ", "M": "ℳ", "R": "ℛ"}


def double_barre(c: str) -> str:
    if c in DOUBLE_BARRE:
        return DOUBLE_BARRE[c]
    if "A" <= c <= "Z":
        return chr(0x1D538 + ord(c) - ord("A"))
    if "a" <= c <= "z":
        return chr(0x1D552 + ord(c) - ord("a"))
    if "0" <= c <= "9":
        return chr(0x1D7D8 + ord(c) - ord("0"))
    return c


def calligraphie(c: str) -> str:
    if c in CALLIGRAPHIE:
        return CALLIGRAPHIE[c]
    if "A" <= c <= "Z":
        return chr(0x1D49C + ord(c) - ord("A"))
    return c


# ---------------------------------------------------------------- arbre

@dataclass
class Sym:
    """Un caractère (ou une suite de caractères en romain) : classe TeX ord, bin, rel, open, close, punct."""
    texte: str
    classe: str = "ord"
    style: str = "it"        # it (italique), rm (romain), bf (gras)


@dataclass
class Groupe:
    elements: list = field(default_factory=list)


@dataclass
class Scripts:
    base: object
    sup: object = None
    sub: object = None


@dataclass
class Frac:
    num: object
    den: object
    sorte: str = "frac"      # frac, dfrac, tfrac, binom


@dataclass
class Racine:
    corps: object
    indice: object = None


@dataclass
class Op:
    texte: str
    bornes: bool = False     # bornes dessous / dessus (somme, limite) en style « display »
    en_texte: bool = False   # sin, lim… en romain
    integrale: bool = False


@dataclass
class Accent:
    sorte: str
    corps: object


@dataclass
class Delims:
    gauche: str
    elements: list
    droite: str


@dataclass
class Matrice:
    sorte: str
    lignes: list             # [[Groupe, …], …]


@dataclass
class Espace:
    em: float


@dataclass
class Texte:
    texte: str
    style: str = "rm"


_JETON = re.compile(r"\\([a-zA-Z]+\*?)|\\(.)|(\s+)|(.)", re.S)


def jetons(source: str) -> list[str]:
    out = []
    for m in _JETON.finditer(source):
        if m.group(1):
            out.append("\\" + m.group(1))
        elif m.group(2) is not None:
            out.append("\\" + m.group(2))
        elif m.group(3):
            out.append(" ")
        else:
            out.append(m.group(4))
    return out


class _Analyseur:
    def __init__(self, source):
        self.j = jetons(source)
        self.i = 0
        self.avert: list[str] = []

    def voir(self):
        return self.j[self.i] if self.i < len(self.j) else None

    def prendre(self):
        t = self.voir()
        if t is not None:
            self.i += 1
        return t

    def sauter_espaces(self):
        while self.voir() == " ":
            self.i += 1

    def dire(self, message):
        if message not in self.avert:
            self.avert.append(message)

    # -- listes
    def liste(self, arrets=frozenset()):
        elements = []
        while True:
            t = self.voir()
            if t is None or t in arrets:
                return elements
            if t == "}":
                self.prendre()
                self.dire("accolade fermante « } » en trop")
                continue
            if t == "'":
                # le signe ′ des polices est déjà dessiné en hauteur : il suit la lettre, à taille normale
                self.prendre()
                elements.append(Sym("′", "ord", "rm"))
                continue
            if t in ("^", "_"):
                self.prendre()
                base = elements.pop() if elements else Sym("", "ord")
                if not isinstance(base, Scripts) or (t == "^" and base.sup is not None) \
                        or (t == "_" and base.sub is not None):
                    base = Scripts(base)
                if t == "^":
                    base.sup = self.argument()
                else:
                    base.sub = self.argument()
                elements.append(base)
                continue
            a = self.atome()
            if a is not None:
                elements.append(a)

    def accolades(self):
        """Contenu d'un { … } dont l'accolade ouvrante vient d'être lue."""
        contenu = self.liste(frozenset({"}"}))
        if self.prendre() != "}":
            self.dire("accolade « { » non fermée")
        return Groupe(contenu)

    def argument(self):
        self.sauter_espaces()
        t = self.voir()
        if t is None:
            self.dire("argument manquant en fin de formule")
            return Groupe([])
        if t == "{":
            self.prendre()
            return self.accolades()
        if t in ("}", "^", "_", "&"):
            self.dire(f"argument manquant avant « {t} »")
            return Groupe([])
        a = self.atome()
        return a if a is not None else Groupe([])

    def texte_brut(self):
        """{texte} lu tel quel, espaces compris (\\text, \\operatorname, noms d'environnement)."""
        self.sauter_espaces()
        if self.voir() != "{":
            t = self.prendre()
            return "" if t is None else t.lstrip("\\")
        self.prendre()
        morceaux, niveau = [], 0
        while True:
            t = self.prendre()
            if t is None:
                self.dire("accolade « { » non fermée")
                break
            if t == "{":
                niveau += 1
            elif t == "}":
                if niveau == 0:
                    break
                niveau -= 1
            morceaux.append(t[1:] if t.startswith("\\") and len(t) == 2 else t)
        return "".join(morceaux)

    # -- atomes
    def atome(self):
        t = self.prendre()
        if t == " ":
            return None
        if t == "{":
            return self.accolades()
        if t in ("&", "\\\\"):
            self.dire(f"« {t} » hors d'une matrice")
            return None
        if t.startswith("\\") and len(t) > 1:
            return self.commande(t[1:])
        return self.caractere(t)

    @staticmethod
    def caractere(c):
        if c == "-":
            return Sym("−", "bin", "rm")
        if c == "*":
            return Sym("∗", "bin", "rm")
        if c in TAPES_BIN:
            return Sym(c, "bin", "rm")
        if c in TAPES_REL:
            return Sym(c, "rel", "rm")
        if c in "([":
            return Sym(c, "open", "rm")
        if c in ")]":
            return Sym(c, "close", "rm")
        if c in ",;":
            return Sym(c, "punct", "rm")
        if c.isalpha() and c.isascii():
            return Sym(c, "ord", "it")
        if c in GREC.values():
            return Sym(c, "ord", "it")
        return Sym(c, "ord", "rm")

    def commande(self, nom):
        if nom in GREC:
            return Sym(GREC[nom], "ord", "it")
        if nom in GREC_MAJ:
            return Sym(GREC_MAJ[nom], "ord", "rm")
        if nom in BINAIRES:
            return Sym(BINAIRES[nom], "bin", "rm")
        if nom in RELATIONS:
            return Sym(RELATIONS[nom], "rel", "rm")
        if nom in OUVRANTS:
            return Sym(OUVRANTS[nom], "open", "rm")
        if nom in FERMANTS:
            return Sym(FERMANTS[nom], "close", "rm")
        if nom in ORDINAIRES:
            return Sym(ORDINAIRES[nom], "ord", "rm")
        if nom in ESPACES:
            return Espace(ESPACES[nom])
        if nom in FONCTIONS:
            return Op(nom, en_texte=True)
        if nom in LIMITES:
            return Op(nom, bornes=True, en_texte=True)
        if nom in GRANDS:
            return Op(GRANDS[nom], bornes=True)
        if nom in INTEGRALES:
            return Op(INTEGRALES[nom], integrale=True)
        if nom in ("limits", "nolimits", "displaystyle", "textstyle", "big", "Big", "bigg", "Bigg",
                   "bigl", "bigr", "Bigl", "Bigr"):
            return None          # sans effet ici : bornes et tailles sont choisies automatiquement
        if nom in FRACTIONS:
            num = self.argument()
            den = self.argument()
            sorte = "binom" if nom.endswith("binom") else ("tfrac" if nom == "tfrac" else
                                                         ("dfrac" if nom in ("dfrac", "cfrac") else "frac"))
            return Frac(num, den, sorte)
        if nom == "sqrt":
            self.sauter_espaces()
            indice = None
            if self.voir() == "[":
                self.prendre()
                indice = Groupe(self.liste(frozenset({"]"})))
                if self.prendre() != "]":
                    self.dire("crochet « [ » de la racine non fermé")
            return Racine(self.argument(), indice)
        if nom in ACCENTS:
            return Accent(nom, self.argument())
        if nom in ALPHABETS:
            if nom in ("text", "textrm", "textbf", "textit", "mbox"):
                return Texte(self.texte_brut(), {"textbf": "bf", "textit": "it"}.get(nom, "rm"))
            if nom == "operatorname":
                return Op(self.texte_brut(), en_texte=True)
            contenu = self.texte_brut().replace(" ", "")
            if nom == "mathbb":
                return Texte("".join(double_barre(c) for c in contenu), "rm")
            if nom == "mathcal":
                return Texte("".join(calligraphie(c) for c in contenu), "rm")
            return Texte(contenu, {"mathbf": "bf", "boldsymbol": "bf", "bm": "bf", "mathit": "it"}.get(nom, "rm"))
        if nom == "left":
            gauche = self.delimiteur()
            contenu = self.liste(frozenset({"\\right"}))
            if self.prendre() != "\\right":
                self.dire("« \\left » sans « \\right »")
                return Delims(gauche, contenu, "")
            return Delims(gauche, contenu, self.delimiteur())
        if nom == "right":
            self.delimiteur()
            self.dire("« \\right » sans « \\left »")
            return None
        if nom == "begin":
            return self.environnement(self.texte_brut().strip())
        if nom == "end":
            self.texte_brut()
            self.dire("« \\end » sans « \\begin »")
            return None
        self.dire(f"commande inconnue : \\{nom}")
        return Texte("\\" + nom, "rm")

    def delimiteur(self):
        self.sauter_espaces()
        t = self.prendre()
        if t in DELIMITEURS:
            return DELIMITEURS[t]
        self.dire("délimiteur attendu après \\left / \\right")
        if t is not None:
            self.i -= 1
        return ""

    def environnement(self, nom):
        if nom not in MATRICES:
            self.dire(f"environnement inconnu : {nom}")
        if nom == "array":
            self.texte_brut()                         # {cc} : colonnes, toutes centrées ici
        lignes, cellules = [], []
        while True:
            contenu = self.liste(frozenset({"&", "\\\\", "\\end"}))
            cellules.append(Groupe(contenu))
            t = self.prendre()
            if t == "&":
                continue
            lignes.append(cellules)
            cellules = []
            if t == "\\\\":
                continue
            if t == "\\end":
                fin = self.texte_brut().strip()
                if fin != nom:
                    self.dire(f"« \\end{{{fin}}} » ne ferme pas « \\begin{{{nom}}} »")
            else:
                self.dire(f"« \\begin{{{nom}}} » sans « \\end »")
            break
        # une dernière ligne vide (\\ final) n'est pas une ligne
        if len(lignes) > 1 and all(not c.elements for c in lignes[-1]):
            lignes.pop()
        return Matrice(nom if nom in MATRICES else "matrix", lignes)


def analyser(source: str):
    """Texte LaTeX → (liste d'éléments, avertissements en français)."""
    a = _Analyseur(source or "")
    elements = a.liste()
    return elements, a.avert


# ---------------------------------------------------------------- mise en page (Qt)

K = 4.0              # la mise en page se fait à 4 × la taille page (précision des métriques), puis réduite
SERIF = ["Noto Serif", "DejaVu Serif", "Liberation Serif", "FreeSerif", "Times New Roman", "serif"]
FACTEUR = (1.0, 1.0, 0.7, 0.5)     # styles TeX : display, text, script, scriptscript


def _style_script(st):
    return 2 if st < 2 else 3


def _style_frac(st):
    return min(3, st + 1)


_polices = {}


def police(px, italique=False, gras=False):
    from PySide6.QtGui import QFont
    cle = (round(px), italique, gras)
    if cle not in _polices:
        f = QFont()
        f.setFamilies(SERIF)
        f.setPixelSize(max(1, round(px)))
        f.setItalic(italique)
        f.setBold(gras)
        f.setHintingPreference(QFont.PreferNoHinting)
        f.setKerning(True)
        _polices[cle] = f
    return _polices[cle]


@lru_cache(maxsize=64)
def _axe(px):
    """Hauteur de l'axe mathématique (milieu du signe moins) au-dessus de la ligne de base."""
    from PySide6.QtGui import QFontMetricsF
    r = QFontMetricsF(police(px)).tightBoundingRect("−")
    a = -(r.top() + r.bottom()) / 2
    return a if 0.1 * px < a < 0.45 * px else 0.25 * px


@lru_cache(maxsize=64)
def _hauteur_x(px):
    from PySide6.QtGui import QFontMetricsF
    return QFontMetricsF(police(px)).xHeight()


class Boite:
    """Boîte mesurée : largeur w, hauteur h au-dessus de la ligne de base, profondeur d dessous."""
    w = h = d = 0.0
    correction = depasse = 0.0
    classe = "ord"
    italique_seule = False

    def dessiner(self, p, x, y):          # y : ligne de base (axe Qt vers le bas)
        pass


class Vide(Boite):
    def __init__(self, w, h=0.0, d=0.0):
        self.w, self.h, self.d = w, h, d


class Glyphe(Boite):
    def __init__(self, texte, px, italique=False, gras=False):
        from PySide6.QtGui import QFontMetricsF
        self.texte, self.font = texte, police(px, italique, gras)
        fm = QFontMetricsF(self.font)
        avance = fm.horizontalAdvance(texte)
        r = fm.tightBoundingRect(texte) if texte.strip() else None
        # une italique déborde à droite de son avance : « correction d'italique », ajoutée seulement avant
        # un exposant (sinon les lettres d'un produit « 4ac » s'écartent)
        self.dx = max(0.0, -r.left() - 0.04 * px) if r is not None else 0.0
        # (le débord mesuré est large quand l'italique est penché par Qt faute de fichier italique : on le borne)
        self.depasse = max(0.0, r.right() - avance) if (r is not None and italique) else 0.0
        self.correction = min(0.1 * px, 0.35 * self.depasse)
        self.w = self.dx + avance
        self.h = max(-r.top(), 0.0) if r is not None else 0.0
        self.d = max(r.bottom(), 0.0) if r is not None else 0.0
        self.italique_seule = italique and len(texte) == 1

    def dessiner(self, p, x, y):
        from PySide6.QtCore import QPointF
        p.setFont(self.font)
        p.drawText(QPointF(x + self.dx, y), self.texte)


class Rang(Boite):
    """Boîtes côte à côte : [(décalage x, élévation, boîte)]."""

    def __init__(self, enfants=None):
        self.enfants = []
        for dx, dy, b in enfants or []:
            self.ajouter(dx, dy, b)

    def ajouter(self, dx, dy, b):
        self.enfants.append((dx, dy, b))
        self.w = max(self.w, dx + b.w)
        self.h = max(self.h, dy + b.h)
        self.d = max(self.d, b.d - dy)

    def dessiner(self, p, x, y):
        for dx, dy, b in self.enfants:
            b.dessiner(p, x + dx, y - dy)


class Trace(Boite):
    """Traits dessinés (barre de fraction, racine, flèche, délimiteur) : fonction(p, x, y)."""

    def __init__(self, w, h, d, peindre):
        self.w, self.h, self.d, self.peindre = w, h, d, peindre

    def dessiner(self, p, x, y):
        p.save()
        self.peindre(p, x, y)
        p.restore()


def _plume(p, epaisseur):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPen
    return QPen(p.pen().color(), epaisseur, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def _ligne(p, epaisseur, *points):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QPainterPath
    chemin = QPainterPath(QPointF(*points[0]))
    for pt in points[1:]:
        chemin.lineTo(QPointF(*pt))
    p.setPen(_plume(p, epaisseur))
    p.setBrush(Qt.NoBrush)
    p.drawPath(chemin)


# -- délimiteurs extensibles

def _largeur_delim(c, em, hauteur):
    if not c:
        return 0.0
    base = {"(": 0.30, ")": 0.30, "[": 0.28, "]": 0.28, "{": 0.40, "}": 0.40, "|": 0.22, "‖": 0.34,
            "⟨": 0.34, "⟩": 0.34, "⌊": 0.30, "⌋": 0.30, "⌈": 0.30, "⌉": 0.30, "/": 0.45}.get(c, 0.3)
    return em * base + 0.04 * max(0.0, hauteur - em)


def delimiteur(c, haut, bas, em):
    """Délimiteur de `bas` à `haut` (élévations par rapport à la ligne de base)."""
    hauteur = haut - bas
    w = _largeur_delim(c, em, hauteur)
    t = 0.055 * em

    def peindre(p, x, y):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QPainterPath
        yh, yb = y - haut, y - bas
        ym = (yh + yb) / 2
        g, dr = x + 0.18 * w, x + 0.82 * w
        if c in "()":
            # croissant plein : fin aux extrémités, plus épais au milieu, comme une parenthèse de police
            sens = 1 if c == "(" else -1
            bout = dr if c == "(" else g
            ext = bout - sens * 0.80 * w
            inte = ext + sens * 1.6 * t
            chemin = QPainterPath(QPointF(bout, yh))
            chemin.cubicTo(QPointF(ext, yh + 0.28 * hauteur), QPointF(ext, yb - 0.28 * hauteur), QPointF(bout, yb))
            chemin.lineTo(QPointF(bout + sens * 0.35 * t, yb))
            chemin.cubicTo(QPointF(inte, yb - 0.30 * hauteur), QPointF(inte, yh + 0.30 * hauteur),
                           QPointF(bout + sens * 0.35 * t, yh))
            chemin.closeSubpath()
            p.setPen(_plume(p, 0.4 * t))
            p.setBrush(p.pen().color())
            p.drawPath(chemin)
        elif c in "[]":
            a, b = (dr, g) if c == "[" else (g, dr)
            _ligne(p, t, (a, yh), (b, yh), (b, yb), (a, yb))
        elif c in "⌊⌋":
            a, b = (dr, g) if c == "⌊" else (g, dr)
            _ligne(p, t, (b, yh), (b, yb), (a, yb))
        elif c in "⌈⌉":
            a, b = (dr, g) if c == "⌈" else (g, dr)
            _ligne(p, t, (b, yb), (b, yh), (a, yh))
        elif c in "{}":
            sens = 1 if c == "{" else -1
            bout, milieu = (dr, g) if c == "{" else (g, dr)
            centre = (bout + milieu) / 2
            q = hauteur * 0.25
            chemin = QPainterPath(QPointF(bout, yh))
            chemin.cubicTo(QPointF(centre, yh), QPointF(centre, yh + 0.2 * q), QPointF(centre, yh + q))
            chemin.lineTo(QPointF(centre, ym - 0.6 * q))
            chemin.cubicTo(QPointF(centre, ym - 0.1 * q), QPointF(centre - sens * 0.2 * w, ym), QPointF(milieu, ym))
            chemin.cubicTo(QPointF(centre - sens * 0.2 * w, ym), QPointF(centre, ym + 0.1 * q),
                           QPointF(centre, ym + 0.6 * q))
            chemin.lineTo(QPointF(centre, yb - q))
            chemin.cubicTo(QPointF(centre, yb - 0.2 * q), QPointF(centre, yb), QPointF(bout, yb))
            p.setPen(_plume(p, t))
            p.setBrush(Qt.NoBrush)
            p.drawPath(chemin)
        elif c == "|":
            _ligne(p, t, (x + w / 2, yh), (x + w / 2, yb))
        elif c == "‖":
            _ligne(p, t, (x + 0.32 * w, yh), (x + 0.32 * w, yb))
            _ligne(p, t, (x + 0.68 * w, yh), (x + 0.68 * w, yb))
        elif c in "⟨⟩":
            a, b = (dr, g) if c == "⟨" else (g, dr)
            _ligne(p, t, (a, yh), (b, ym), (a, yb))
        elif c == "/":
            _ligne(p, t, (dr, yh), (g, yb))

    return Trace(w, haut, -bas, peindre)


# -- espacement entre atomes (TeX simplifié, en 1/18 em)

_ESPACES = {("ord", "op"): 3, ("ord", "bin"): 4, ("ord", "rel"): 5, ("op", "ord"): 3, ("op", "op"): 3,
            ("op", "rel"): 5, ("bin", "ord"): 4, ("bin", "op"): 4, ("bin", "open"): 4, ("rel", "ord"): 5,
            ("rel", "op"): 5, ("rel", "open"): 5, ("close", "op"): 3, ("close", "bin"): 4,
            ("close", "rel"): 5, ("punct", "ord"): 3, ("punct", "op"): 3, ("punct", "rel"): 3,
            ("punct", "open"): 3, ("punct", "close"): 3, ("punct", "punct"): 3, ("ord", "inner"): 3,
            ("inner", "ord"): 3, ("inner", "op"): 3, ("inner", "bin"): 4, ("inner", "rel"): 5,
            ("op", "inner"): 3, ("bin", "inner"): 4, ("rel", "inner"): 5, ("close", "inner"): 3,
            ("inner", "inner"): 3, ("inner", "open"): 3, ("punct", "inner"): 3}
_FINES = {3}          # en indice / exposant, seules les espaces fines restent


class Mise:
    def __init__(self, base_px):
        self.base = base_px

    def px(self, st):
        return self.base * FACTEUR[st]

    # -- liste horizontale
    def rang(self, elements, st):
        boites = [self.boite(e, st) for e in elements]
        boites = [b for b in boites if b is not None]
        classes = [b.classe for b in boites]
        for i, c in enumerate(classes):            # un « − » en tête ou après une relation est unaire
            if c == "bin":
                avant = classes[i - 1] if i else None
                apres = classes[i + 1] if i + 1 < len(classes) else None
                if avant in (None, "bin", "op", "rel", "open", "punct") or apres in (None, "rel", "close", "punct"):
                    classes[i] = "ord"
        em = self.px(st)
        r = Rang()
        x = 0.0
        prec = precedente = None
        for b, c in zip(boites, classes):
            if c == "espace":
                x += b.w
                continue
            if prec is not None:
                n = _ESPACES.get((prec, c), 0)
                if st < 2 or n in _FINES:
                    x += n / 18 * em
            if getattr(b, "texte", "") == "′":
                x += 0.6 * getattr(precedente, "depasse", 0.0)  # f′ : le prime passe après le crochet du f
            r.ajouter(x, 0.0, b)
            x += b.w
            prec, precedente = c, b
        r.w = max(r.w, x)
        return r

    def boite(self, e, st):
        px = self.px(st)
        if isinstance(e, Sym):
            b = Glyphe(e.texte, px, italique=e.style == "it", gras=e.style == "bf")
            b.classe = e.classe
            return b
        if isinstance(e, Texte):
            b = Glyphe(e.texte, px, italique=e.style == "it", gras=e.style == "bf")
            if not e.texte.strip():
                b.w = 0.28 * px * len(e.texte)
            return b
        if isinstance(e, Espace):
            b = Vide(e.em * px)
            b.classe = "espace"
            return b
        if isinstance(e, Groupe):
            return self.rang(e.elements, st)
        if isinstance(e, Op):
            return self.operateur(e, st)
        if isinstance(e, Scripts):
            return self.scripts(e, st)
        if isinstance(e, Frac):
            return self.fraction(e, st)
        if isinstance(e, Racine):
            return self.racine(e, st)
        if isinstance(e, Accent):
            return self.accent(e, st)
        if isinstance(e, Delims):
            return self.delims(e.gauche, self.rang(e.elements, st), e.droite, st)
        if isinstance(e, Matrice):
            return self.matrice(e, st)
        return None

    # -- grands opérateurs
    def operateur(self, e, st):
        px = self.px(st)
        if e.en_texte:
            b = Glyphe(e.texte, px)
            b.classe = "op"
            return b
        if e.integrale:
            taille = px * (1.75 if st == 0 else 1.3)
        else:
            taille = px * (1.45 if st == 0 else 1.1)
        g = Glyphe(e.texte, taille, italique=False)
        # centré sur l'axe mathématique
        decal = _axe(px) - (g.h - g.d) / 2
        b = Rang([(0.0, decal, g)])
        b.classe = "op"
        b.op = e
        return b

    def scripts(self, e, st):
        base_e = e.base
        base = self.boite(base_e, st) or Vide(0)
        em = self.px(st)
        ss = _style_script(st)
        sup = self.boite(e.sup, ss) if e.sup is not None else None
        sub = self.boite(e.sub, ss) if e.sub is not None else None
        op = base_e if isinstance(base_e, Op) else None
        r = Rang()
        if op is not None and op.bornes and st == 0:
            # bornes centrées dessous / dessus (somme, produit, limite)
            w = max(base.w, sup.w if sup else 0, sub.w if sub else 0)
            r.ajouter((w - base.w) / 2, 0.0, base)
            ecart = 0.14 * em
            if sup is not None:
                r.ajouter((w - sup.w) / 2, base.h + ecart + sup.d, sup)
            if sub is not None:
                r.ajouter((w - sub.w) / 2, -(base.d + ecart + sub.h), sub)
            r.classe = "op"
            return r
        r.ajouter(0.0, 0.0, base)
        xh = _hauteur_x(em)
        integ = op is not None and op.integrale
        if integ:
            u = base.h - 0.55 * (sup.h if sup else 0) if sup else 0
            v = base.d - 0.35 * (sub.h if sub else 0) if sub else 0
        else:
            u = max(base.h - 0.28 * em, (0.42 if st == 0 else 0.36) * em) if sup else 0
            v = max(base.d + 0.05 * em, 0.17 * em) if sub else 0
            if sup is not None:
                u = max(u, sup.d + 0.25 * xh)
            if sub is not None:
                v = max(v, sub.h - 0.8 * xh)
            if sup is not None and sub is not None:
                v = max(v, 0.24 * em)
                ecart = (u - sup.d) - (sub.h - v)
                if ecart < 0.2 * em:
                    v += 0.2 * em - ecart
        x = base.w + 0.02 * em
        decal_sup = 0.12 * em if integ else getattr(base, "correction", 0.0)
        decal_sub = -0.08 * em if integ else (-0.04 * em if getattr(base, "italique_seule", False) else 0.0)
        fin = x
        if sup is not None:
            r.ajouter(x + decal_sup, u, sup)
            fin = max(fin, x + decal_sup + sup.w)
        if sub is not None:
            r.ajouter(x + decal_sub, -v, sub)
            fin = max(fin, x + decal_sub + sub.w)
        r.w = fin + 0.05 * em
        r.classe = base.classe if base.classe in ("op", "close", "open") else "ord"
        if r.classe == "open":
            r.classe = "ord"
        return r

    # -- fractions
    def fraction(self, e, st):
        em = self.px(st)
        if e.sorte == "dfrac":
            sf = 1
        elif e.sorte == "tfrac":
            sf = _style_script(st)
        else:
            sf = _style_frac(st)
        num = self.boite(e.num, sf) or Vide(0)
        den = self.boite(e.den, sf) or Vide(0)
        a = _axe(em)
        t = 0.05 * em
        ecart = (0.16 if st == 0 else 0.10) * em
        if e.sorte == "binom":
            ecart *= 1.6
        pad = 0.1 * em
        w = max(num.w, den.w) + 2 * pad
        u = a + t / 2 + ecart + num.d
        v = den.h + ecart + t / 2 - a
        r = Rang()
        r.ajouter((w - num.w) / 2, u, num)
        r.ajouter((w - den.w) / 2, -v, den)
        if e.sorte != "binom":
            def barre(p, x, y, w=w, a=a, t=t, pad=pad):
                _ligne(p, t, (x + pad * 0.5, y - a), (x + w - pad * 0.5, y - a))
            r.ajouter(0.0, 0.0, Trace(w, a + t / 2, 0.0, barre))
            r.classe = "inner"
            return r
        r.classe = "inner"
        return self.delims("(", r, ")", st)

    # -- racines
    def racine(self, e, st):
        em = self.px(st)
        corps = self.boite(e.corps, st) or Vide(0)
        t = 0.05 * em
        ecart = (0.16 if st == 0 else 0.11) * em
        haut = max(corps.h, _hauteur_x(em)) + ecart
        bas = -max(corps.d, 0.0) - 0.06 * em
        hauteur = haut - bas
        ax, ay = 0.04 * em, bas + 0.42 * hauteur
        bx, by = 0.17 * em, bas + 0.50 * hauteur
        cx, cy = 0.36 * em, bas
        dx = cx + 0.22 * hauteur
        indice = self.boite(e.indice, 3) if e.indice is not None else None
        decal = 0.0
        if indice is not None:
            decal = max(0.0, indice.w - bx - 0.06 * em)
        fin = dx + corps.w + 0.12 * em

        def peindre(p, x, y):
            x += decal
            _ligne(p, 0.8 * t, (x + ax, y - ay), (x + bx, y - by))
            _ligne(p, 1.9 * t, (x + bx, y - by), (x + cx, y - cy))
            _ligne(p, t, (x + cx, y - cy), (x + dx, y - haut), (x + fin, y - haut))

        r = Rang()
        r.ajouter(0.0, 0.0, Trace(decal + fin, haut + t, -bas + t / 2, peindre))
        r.ajouter(decal + dx + 0.04 * em, 0.0, corps)
        if indice is not None:
            r.ajouter(decal + bx + 0.04 * em - indice.w, by + 0.12 * hauteur + indice.d, indice)
        r.h = max(r.h, haut + t + 0.04 * em)
        return r

    # -- accents
    def accent(self, e, st):
        em = self.px(st)
        corps = self.boite(e.corps, st) or Vide(0)
        t = 0.045 * em
        seul = getattr(corps, "italique_seule", False) or (
            isinstance(corps, Rang) and len(corps.enfants) == 1 and getattr(corps.enfants[0][2], "italique_seule", False))
        incl = 0.07 * em if seul else 0.0        # les lettres italiques penchent : accent un peu à droite
        haut = max(corps.h, _hauteur_x(em))
        s = e.sorte
        r = Rang([(0.0, 0.0, corps)])
        w = max(corps.w, 0.42 * em)
        if s == "underline":
            y0 = corps.d + 0.10 * em
            r.ajouter(0.0, 0.0, Trace(w, 0.0, y0 + t, lambda p, x, y: _ligne(p, t, (x, y + y0), (x + w, y + y0))))
            return r
        y0 = haut + 0.12 * em
        large = s in ("overline", "overrightarrow", "widehat", "widetilde") or not seul
        lw = w if large else 0.42 * em
        x0 = (corps.w - lw) / 2 + incl

        if s in ("vec", "overrightarrow"):
            tete = 0.11 * em

            def peindre(p, x, y):
                a, b, yy = x + x0, x + x0 + lw, y - y0 - 0.06 * em
                _ligne(p, t, (a, yy), (b, yy))
                _ligne(p, t, (b - tete, yy - tete * 0.8), (b, yy), (b - tete, yy + tete * 0.8))
            hh = y0 + 0.06 * em + 0.11 * em + t
        elif s in ("bar", "overline"):
            def peindre(p, x, y):
                _ligne(p, t, (x + x0, y - y0), (x + x0 + lw, y - y0))
            hh = y0 + t
        elif s in ("hat", "widehat", "check"):
            hc = 0.16 * em
            sens = 1 if s != "check" else -1

            def peindre(p, x, y):
                yb = y - y0 + (0 if sens > 0 else -hc)
                _ligne(p, t, (x + x0, yb), (x + x0 + lw / 2, yb - sens * hc), (x + x0 + lw, yb))
            hh = y0 + hc + t
        elif s in ("tilde", "widetilde"):
            hc = 0.07 * em

            def peindre(p, x, y):
                from PySide6.QtCore import QPointF, Qt
                from PySide6.QtGui import QPainterPath
                yy = y - y0 - hc
                c = QPainterPath(QPointF(x + x0, yy + hc * 0.6))
                c.cubicTo(QPointF(x + x0 + lw * 0.3, yy - hc * 1.4), QPointF(x + x0 + lw * 0.7, yy + hc * 1.4),
                          QPointF(x + x0 + lw, yy - hc * 0.6))
                p.setPen(_plume(p, t))
                p.setBrush(Qt.NoBrush)
                p.drawPath(c)
            hh = y0 + 2 * hc + t
        else:   # dot, ddot
            rayon = 0.05 * em
            centres = [0.5] if s == "dot" else [0.3, 0.7]

            def peindre(p, x, y):
                from PySide6.QtCore import QPointF, Qt
                p.setBrush(p.pen().color())
                p.setPen(Qt.NoPen)
                for c in centres:
                    p.drawEllipse(QPointF(x + x0 + c * lw, y - y0 - rayon), rayon, rayon)
            hh = y0 + 2 * rayon
        r.ajouter(0.0, 0.0, Trace(max(corps.w, x0 + lw), hh, 0.0, peindre))
        r.classe = corps.classe if corps.classe != "espace" else "ord"
        return r

    # -- délimiteurs à la hauteur du contenu
    def delims(self, gauche, corps, droite, st):
        em = self.px(st)
        a = _axe(em)
        demi = max(corps.h - a, corps.d + a, 0.5 * em) + 0.08 * em
        haut, bas = a + demi, a - demi
        r = Rang()
        x = 0.0
        if gauche:
            dg = delimiteur(gauche, haut, bas, em)
            r.ajouter(0.0, 0.0, dg)
            x += dg.w + 0.03 * em
        r.ajouter(x, 0.0, corps)
        x += corps.w + 0.03 * em
        if droite:
            dd = delimiteur(droite, haut, bas, em)
            r.ajouter(x, 0.0, dd)
            x += dd.w
        r.w = max(r.w, x)
        r.classe = "inner"
        return r

    # -- matrices et systèmes (cases)
    def matrice(self, e, st):
        em = self.px(st)
        sc = 1 if st == 0 else st
        if e.sorte == "smallmatrix":
            sc = _style_script(st)
        cellules = [[self.boite(c, sc) or Vide(0) for c in ligne] for ligne in e.lignes]
        ncol = max((len(l) for l in cellules), default=0)
        larg = [max((l[j].w for l in cellules if j < len(l)), default=0.0) for j in range(ncol)]
        asc = [max([c.h for c in l] + [0.72 * em]) for l in cellules]
        desc = [max([c.d for c in l] + [0.28 * em]) for l in cellules]
        ecart_l = 0.35 * em
        ecart_c = (1.0 if e.sorte == "cases" else 0.8) * em
        total = sum(asc) + sum(desc) + ecart_l * max(0, len(cellules) - 1)
        a = _axe(em)
        haut = a + total / 2
        r = Rang()
        y = haut
        gauche_alignee = e.sorte in ("cases", "aligned", "align", "align*")
        for i, ligne in enumerate(cellules):
            y -= asc[i]
            x = 0.0
            for j, c in enumerate(ligne):
                dx = 0.0 if gauche_alignee else (larg[j] - c.w) / 2
                r.ajouter(x + dx, y, c)
                x += larg[j] + ecart_c
            y -= desc[i] + ecart_l
        r.w = sum(larg) + ecart_c * max(0, ncol - 1)
        g, d = MATRICES.get(e.sorte, ("", ""))
        if not g and not d:
            r.classe = "inner"
            return r
        return self.delims(g, r, d, st)


class Formule:
    """Formule mise en page à une taille donnée (unités page) : dimensions et dessin."""

    def __init__(self, source: str, taille: float):
        self.source, self.taille = source, taille
        self.elements, self.avertissements = analyser(source)
        self.racine = Mise(taille * K).rang(self.elements, 0)
        self.marge = 0.12 * taille
        self.largeur = self.racine.w / K + 2 * self.marge
        self.hauteur = (self.racine.h + self.racine.d) / K + 2 * self.marge

    @property
    def vide(self):
        return not self.elements

    def dessiner(self, p, x, y, echelle, couleur):
        """Dessine la formule avec son coin haut-gauche en (x, y) unités page, à l'échelle donnée."""
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QPen
        p.save()
        p.translate(QPointF((x + self.marge) * echelle, (y + self.marge) * echelle))
        p.scale(echelle / K, echelle / K)
        p.setPen(QPen(couleur))
        p.setBrush(couleur)
        self.racine.dessiner(p, 0.0, self.racine.h)
        p.restore()


@lru_cache(maxsize=256)
def formule(source: str, taille: float) -> Formule:
    return Formule(source, float(taille))


def dimensions(source: str, taille: float):
    f = formule(source, taille)
    return f.largeur, f.hauteur


def dessiner(p, source, x, y, taille, echelle, couleur):
    formule(source, taille).dessiner(p, x, y, echelle, couleur)
