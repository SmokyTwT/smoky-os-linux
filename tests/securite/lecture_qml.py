"""Petite lecture des QML pour test_texte_externe.py : les blocs `Text { … }` d'un fichier et, pour chacun, les
« feuilles » de son `text:` — ce qui peut finir à l'écran. `cond ? "a" : x.nom + " · "` → [`x.nom`]."""
import re


def _fin(s, i):
    """Position de la parenthèse, du crochet ou de l'accolade qui ferme celle de s[i] (chaînes et // sautés)."""
    n, guillemet = 0, None
    while i < len(s):
        c = s[i]
        if guillemet:
            if c == "\\":
                i += 1
            elif c == guillemet:
                guillemet = None
        elif c in "\"'`":
            guillemet = c
        elif s.startswith("//", i):
            i = s.find("\n", i)
            if i < 0:
                break
        elif c in "([{":
            n += 1
        elif c in ")]}":
            n -= 1
            if n == 0:
                return i
        i += 1
    return len(s)


def expression(s, d):
    """Expression QML qui commence en d : jusqu'au « ; », à l'accolade fermante ou à une fin de ligne sans suite."""
    n, guillemet, i = 0, None, d
    while i < len(s):
        c = s[i]
        if guillemet:
            if c == "\\":
                i += 1
            elif c == guillemet:
                guillemet = None
        elif c in "\"'`":
            guillemet = c
        elif s.startswith("//", i):
            i = max(i, s.find("\n", i) - 1)
        elif c in "([{":
            n += 1
        elif c in ")]}":
            if n == 0:
                break
            n -= 1
        elif c == ";" and n == 0:
            break
        elif (c == "\n" and n == 0 and not re.match(r"\s*(//[^\n]*\n\s*)*[?:+|&]", s[i + 1:])
              and not re.search(r"[?:+|&]\s*$", s[d:i])):
            break
        i += 1
    return re.sub(r"//[^\n\"]*(?=\n|$)", "", s[d:i]).strip()


def blocs(source, noms=r"(?:component\s+\w+\s*:\s*)?(?:[A-Z]\w*\.)?(?:Text|Label|Heading)"):
    """(ligne, position, propriétés sans celles des enfants, expression de `text:` ou None) de chaque bloc."""
    for m in re.finditer(r"(?<![\w.])(?:" + noms + r")\s*\{", source):
        corps = source[m.end():_fin(source, m.end() - 1)]
        a_plat, i = "", 0
        while enfant := re.compile(r"(?<![\w.])[A-Z][\w.]*(?:\s+on\s+[\w.]+)?\s*\{").search(corps, i):
            a_plat += corps[i:enfant.start()] + ";"
            i = _fin(corps, enfant.end() - 1) + 1
        a_plat += corps[i:]
        t = re.search(r"(?<![\w.])text\s*:\s*", a_plat)
        yield source.count("\n", 0, m.start()) + 1, m.start(), a_plat, expression(a_plat, t.end()) if t else None


def _couper(e, separateurs):
    """Coupe l'expression aux séparateurs du premier niveau (hors chaînes et parenthèses), séparateurs gardés."""
    morceaux, n, guillemet, d, i = [], 0, None, 0, 0
    while i < len(e):
        c = e[i]
        if guillemet:
            if c == "\\":
                i += 1
            elif c == guillemet:
                guillemet = None
        elif c in "\"'`":
            guillemet = c
        elif c in "([{":
            n += 1
        elif c in ")]}":
            n -= 1
        elif n == 0:
            for s in separateurs:
                if e.startswith(s, i):
                    morceaux += [e[d:i], s]
                    i += len(s) - 1
                    d = i + 1
                    break
        i += 1
    return morceaux + [e[d:]]


def feuilles(e):
    """Tout ce qui peut s'afficher, sauf les textes écrits dans le QML et les nombres."""
    e = e.strip()
    if e.startswith("(") and _fin(e, 0) == len(e) - 1:
        return feuilles(e[1:-1])
    p = _couper(e, ("?", ":"))
    if "?" in p:
        k, n = p.index("?"), 0
        for j in range(k, len(p)):
            n += (p[j] == "?") - (p[j] == ":")
            if n == 0:
                return feuilles("".join(p[k + 1:j])) + feuilles("".join(p[j + 1:]))
    for s in ("||", "+"):
        p = _couper(e, (s,))
        if s in p:
            return [f for x in p if x != s for f in feuilles(x)]
    return [] if re.fullmatch(r'"(?:[^"\\]|\\.)*"|[\d.]+', e) else [re.sub(r"\s+", " ", e)]
