"""SMOKY NOTES — export d'un PDF annoté sans toucher à son fond : les pages d'origine sont recopiées telles quelles
(texte net et sélectionnable, images d'origine, liens, sommaire) et l'écriture est posée par-dessus, en vectoriel.

Qt sait lire un PDF et en écrire un, pas recopier une page de l'un dans l'autre : chaque fond devenait une image de
4 millions de pixels (mesuré le 23 déc. 2026 : cours de 200 pages, 0,6 Mo → 301 Mo en 68 s). Ce module fait seulement
cette recopie : il lit la structure du PDF (tables et flux de références, flux d'objets), recopie les objets
utilisés par les pages gardées, et ajoute le « calque » dessiné par Qt à chacune.

Tout ce qu'il ne comprend pas avec certitude (fichier chiffré, abîmé, inattendu) lève `NonPris` : l'appelant refait alors
l'export avec un fond en image. Un PDF reçu est une donnée étrangère : profondeur, boucles et tailles sont bornées, et
rien n'est jamais exécuté ni ouvert d'après son contenu.
"""
from __future__ import annotations

import mmap
import re
import time
import zlib
from collections import deque
from pathlib import Path

# Un PDF de 16 Ko suffisait à prendre 2 Go de mémoire (mesuré) : tout ce qui coûte est compté, par document.
FLUX_MAX = 16 << 20              # octets d'une table de références ou d'un flux d'objets, une fois décompressé
ENTREES_MAX = 1_000_000          # objets annoncés par les tables de références
TRAVAIL_MAX = 256 << 20          # octets décompressés (× 1), analysés (× 8) ou passés au prédicteur (× 2 ou × 16)
STRUCTURE_MAX = 64 << 20         # octets écrits hors images, polices et contenus : ressources répétées à chaque page
PROFONDEUR = 60


class NonPris(Exception):
    """Ce PDF ne peut pas être recopié tel quel ; la raison, en clair."""


class Brut(bytes):
    """Nombre, chaîne, true / false / null : recopié octet pour octet."""


class Nom(bytes):
    """/Nom, sans la barre."""


class Ref(tuple):
    """« 12 0 R »."""


class Flux:
    def __init__(self, dico, donnees):
        self.dico, self.donnees = dico, donnees


NUL = Brut(b"null")
_BLANC = re.compile(rb"(?:[\x00\t\n\x0c\r ]++|%[^\r\n]*+)*+")     # sans retour : 160 octets de mémoire par ligne sinon
_NOM = re.compile(rb"/([^\x00\t\n\x0c\r ()<>\[\]{}/%]*)")
_REF = re.compile(rb"(\d{1,10})[\x00\t\n\x0c\r ]+(\d{1,5})[\x00\t\n\x0c\r ]+R(?![^\x00\t\n\x0c\r ()<>\[\]{}/%])")
_ATOME = re.compile(rb"[^\x00\t\n\x0c\r ()<>\[\]{}/%]+")
_HEXA = re.compile(rb"<[0-9A-Fa-f\x00\t\n\x0c\r ]*>")
_PAREN = re.compile(rb"[()\\]")
_OBJ = re.compile(rb"[\x00\t\n\x0c\r ]*(\d{1,10})[\x00\t\n\x0c\r ]+(\d{1,5})[\x00\t\n\x0c\r ]+obj")
_FLUX = re.compile(rb"stream(?:\r\n|\n)")
_FIN = re.compile(rb"[\x00\t\n\x0c\r ]*endstream")


def lire_objet(b, i, prof=0):
    """(objet, position après lui) dans les octets `b`."""
    if prof > PROFONDEUR:
        raise NonPris("structure trop profonde")
    i = _BLANC.match(b, i).end()
    c = b[i:i + 1]
    if c == b"/":
        f = _NOM.match(b, i)
        return Nom(f[1]), f.end()
    if c == b"(":
        n, k = 0, i
        while True:
            f = _PAREN.search(b, k)
            if f is None:
                raise NonPris("chaîne non fermée")
            k = f.end()
            if f[0] == b"\\":
                k += 1
                continue
            n += 1 if f[0] == b"(" else -1
            if n == 0:
                return Brut(b[i:k]), k
    if c == b"[":
        out, i = [], i + 1
        while True:
            i = _BLANC.match(b, i).end()
            if b[i:i + 1] == b"]":
                return out, i + 1
            o, i = lire_objet(b, i, prof + 1)
            out.append(o)
    if b[i:i + 2] == b"<<":
        out, i = {}, i + 2
        while True:
            i = _BLANC.match(b, i).end()
            if b[i:i + 2] == b">>":
                return out, i + 2
            f = _NOM.match(b, i)
            if f is None:
                raise NonPris("dictionnaire illisible")
            o, i = lire_objet(b, f.end(), prof + 1)
            out.setdefault(f[1], o)
    if c == b"<":
        f = _HEXA.match(b, i)
        if f is None:
            raise NonPris("chaîne illisible")
        return Brut(f[0]), f.end()
    f = _REF.match(b, i)
    if f:
        return Ref((int(f[1]), int(f[2]))), f.end()
    f = _ATOME.match(b, i)
    if f is None or not re.fullmatch(rb"[+-]*[\d.]+(?:-\d*)?|true|false|null", f[0]):
        raise NonPris("objet illisible")
    return Brut(f[0]), f.end()


def nombre(o, defaut=None):
    try:
        return float(o) if type(o) is Brut else defaut
    except ValueError:
        return defaut


def entier(o, defaut=None):
    n = nombre(o)
    return defaut if n is None or n != int(n) else int(n)


def decompresser(donnees):
    d = zlib.decompressobj()
    out = d.decompress(donnees, FLUX_MAX)
    if d.unconsumed_tail:
        raise NonPris("flux démesuré")
    return out


class Lecteur:
    """Un PDF ouvert en lecture seule. `pages` : dictionnaires des pages, attributs hérités compris."""

    def __init__(self, chemin):
        self.travail = self.entrees = self.copies = 0
        self.f = open(chemin, "rb")
        try:
            self.b = mmap.mmap(self.f.fileno(), 0, access=mmap.ACCESS_READ)
        except (OSError, ValueError) as e:
            self.f.close()
            raise NonPris("fichier vide ou illisible") from e
        try:
            self._ouvrir()
        except NonPris:
            self.fermer()
            raise
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError, OverflowError, MemoryError,
                zlib.error) as e:
            self.fermer()
            raise NonPris(f"structure inattendue ({type(e).__name__})") from e

    def fermer(self):
        self.b.close()
        self.f.close()

    def depenser(self, n):
        self.travail += n
        if self.travail > TRAVAIL_MAX:
            raise NonPris("document démesuré")

    def _annoncer(self, n):
        self.entrees += n
        if self.entrees > ENTREES_MAX:
            raise NonPris("trop d'objets")

    def _ouvrir(self):
        self.places = {}                      # numéro -> ("place", position) ou ("dans", flux d'objets, rang)
        self.objets, self.paquets = {}, {}
        k = self.b.rfind(b"startxref")
        if k < 0 or len(self.b) - k > 4096:
            raise NonPris("fin du fichier absente")
        depart = lire_objet(self.b, k + 9)[0]
        self.fin = {}
        a_lire, vues = [entier(depart, -1)], set()
        while a_lire:
            pos = a_lire.pop(0)
            if pos in vues or not 0 <= pos < len(self.b) or len(vues) > 5000:
                raise NonPris("table de références abîmée")
            vues.add(pos)
            fin = self._table(pos)
            for cle, v in fin.items():
                self.fin.setdefault(cle, v)
            for cle in (b"XRefStm", b"Prev"):
                if cle in fin:
                    a_lire.append(entier(fin[cle], -1))
        if b"Encrypt" in self.fin:
            raise NonPris("PDF chiffré")
        self.racine = self.voir(self.fin[b"Root"])
        self.pages, self.numeros, self.noeuds = [], [], set()       # numeros : objet de chaque page
        self._arbre(self.racine[b"Pages"], {}, 0)

    def _table(self, pos):
        i = _BLANC.match(self.b, pos).end()
        if self.b[i:i + 4] == b"xref":
            i += 4
            while True:
                i = _BLANC.match(self.b, i).end()
                if self.b[i:i + 7] == b"trailer":
                    return lire_objet(self.b, i + 7)[0]
                debut, i = lire_objet(self.b, i)
                n, i = lire_objet(self.b, i)
                debut, n = entier(debut), entier(n)
                if debut is None or n is None or n < 0 or n * 18 > len(self.b):
                    raise NonPris("table de références abîmée")
                self._annoncer(n)
                for num in range(debut, debut + n):
                    f = re.compile(rb"[\x00\t\n\x0c\r ]*(\d{1,20}) (\d{1,5}) ([nf])").match(self.b, i)
                    if f is None:
                        raise NonPris("table de références abîmée")
                    i = f.end()
                    self.places.setdefault(num, ("place", int(f[1])) if f[3] == b"n" else None)
        flux = self._objet_a(pos)
        if type(flux) is not Flux or flux.dico.get(b"Type") != b"XRef":
            raise NonPris("table de références absente")
        d = self.clair(flux)
        w = [entier(x) for x in flux.dico[b"W"]]
        pas = sum(w)
        if len(w) != 3 or min(w) < 0 or not 0 < pas <= 40:
            raise NonPris("table de références abîmée")
        plages = [entier(x) for x in flux.dico.get(b"Index", [Brut(b"0"), flux.dico[b"Size"]])]
        k = 0
        for debut, n in zip(plages[::2], plages[1::2]):
            n = min(n, (len(d) - k) // pas)
            self._annoncer(max(0, n))
            for num in range(debut, debut + n):
                t = int.from_bytes(d[k:k + w[0]], "big") if w[0] else 1
                a = int.from_bytes(d[k + w[0]:k + w[0] + w[1]], "big")
                c = int.from_bytes(d[k + w[0] + w[1]:k + pas], "big")
                k += pas
                self.places.setdefault(num, ("place", a) if t == 1 else ("dans", a, c) if t == 2 else None)
        return flux.dico

    def _objet_a(self, pos, num=None):
        f = _OBJ.match(self.b, pos)
        if f is None or num is not None and int(f[1]) != num:
            raise NonPris("objet introuvable à sa place")
        o, i = lire_objet(self.b, f.end())
        self.depenser(8 * (i - pos))
        if type(o) is dict:
            i = _BLANC.match(self.b, i).end()
            f = _FLUX.match(self.b, i)
            if f:
                n = entier(self.voir(o.get(b"Length")), -1)
                if n < 0 or not _FIN.match(self.b, f.end() + n):
                    raise NonPris("longueur de flux fausse")
                return Flux(o, (f.end(), f.end() + n))
            if self.b[i:i + 6] == b"stream":
                raise NonPris("flux illisible")
        return o

    def octets(self, flux):
        a = flux.donnees
        return self.b[a[0]:a[1]] if type(a) is tuple else a

    def clair(self, flux):
        """Contenu décompressé d'un flux de structure (jamais celui d'une image ou d'une police : il est recopié)."""
        filtre, parms = self.voir(flux.dico.get(b"Filter")), self.voir(flux.dico.get(b"DecodeParms"))
        if type(filtre) is list:
            if len(filtre) > 1:
                raise NonPris("compression inattendue")
            filtre = filtre[0] if filtre else None
            parms = self.voir(parms[0]) if type(parms) is list and parms else parms
        d = self.octets(flux)
        if filtre is None:
            self.depenser(len(d))
            return d
        if filtre != b"FlateDecode":
            raise NonPris("compression inattendue")
        d = decompresser(d)
        self.depenser(len(d))
        parms = parms if type(parms) is dict else {}
        pred = entier(parms.get(b"Predictor"), 1)
        if pred == 1:
            return d
        n = entier(parms.get(b"Columns"), 1)
        if pred < 10 or not 0 < n < 4096 or entier(parms.get(b"Colors"), 1) != 1 or entier(parms.get(b"BitsPerComponent"), 8) != 8:
            raise NonPris("compression inattendue")
        out, avant = bytearray(), bytes(n)
        for k in range(0, len(d) - n, n + 1):
            t, l = d[k], bytearray(d[k + 1:k + 1 + n])
            self.depenser(n * (2 if t in (0, 2) else 16))
            if t == 2:
                l = bytearray((x + y) & 255 for x, y in zip(l, avant))
            elif t:
                for x in range(n):
                    g, h, gh = l[x - 1] if x else 0, avant[x], avant[x - 1] if x else 0
                    if t == 1:
                        p = g
                    elif t == 3:
                        p = (g + h) // 2
                    elif t == 4:
                        e = g + h - gh
                        p = min((abs(e - g), 0, g), (abs(e - h), 1, h), (abs(e - gh), 2, gh))[2]
                    else:
                        raise NonPris("compression inattendue")
                    l[x] = (l[x] + p) & 255
            out += l
            avant = l
        return bytes(out)

    def objet(self, num):
        """Objet n° `num` (absent : null, comme le veut la norme)."""
        if num in self.objets:
            return self.objets[num]
        place = self.places.get(num)
        if place is None:
            return NUL
        if place[0] == "place":
            o = self._objet_a(place[1], num)
        else:
            if place[1] not in self.paquets:
                self.paquets[place[1]] = {}                     # un paquet qui se contient lui-même : objet absent
                src = self.places.get(place[1])
                flux = self._objet_a(src[1], place[1]) if src and src[0] == "place" else None
                if type(flux) is not Flux:
                    raise NonPris("flux d'objets absent")
                d = self.clair(flux)
                n, premier = entier(self.voir(flux.dico[b"N"])), entier(self.voir(flux.dico[b"First"]))
                tete = [int(x) for x in d[:premier].split()[:2 * n]]
                self.paquets[place[1]] = {a: premier + p for a, p in zip(tete[::2], tete[1::2])}, d
            paquet = self.paquets[place[1]]
            if not paquet or num not in paquet[0]:
                raise NonPris("objet introuvable à sa place")
            o, fin = lire_objet(paquet[1], paquet[0][num])
            self.depenser(8 * (fin - paquet[0][num]))
        self.objets[num] = o
        return o

    def voir(self, o):
        """L'objet lui-même, références suivies."""
        for _ in range(20):
            if type(o) is not Ref:
                return o
            o = self.objet(o[0])
        raise NonPris("références en boucle")

    def _arbre(self, ref, herite, prof):
        if type(ref) is not Ref or ref[0] in self.noeuds or prof > PROFONDEUR or len(self.noeuds) > 200_000:
            raise NonPris("arbre des pages abîmé")
        self.noeuds.add(ref[0])
        n = self.voir(ref)
        herite = {**herite, **{c: n[c] for c in (b"Resources", b"MediaBox", b"CropBox", b"Rotate") if c in n}}
        if b"Kids" in n:
            for e in self.voir(n[b"Kids"]):
                self._arbre(e, herite, prof + 1)
        else:
            self.pages.append({**herite, **n})
            self.numeros.append(ref[0])

    def cadre(self, page):
        """(x0, y0, x1, y1, rotation) de la partie visible de la page."""
        def boite(cle):
            b = [nombre(self.voir(x)) for x in self.voir(page.get(cle)) or ()] if cle in page else []
            if len(b) == 4 and None not in b and b[0] != b[2] and b[1] != b[3]:
                return min(b[0], b[2]), min(b[1], b[3]), max(b[0], b[2]), max(b[1], b[3])
        m = boite(b"MediaBox") or (0.0, 0.0, 612.0, 792.0)
        c = boite(b"CropBox") or m
        r = max(c[0], m[0]), max(c[1], m[1]), min(c[2], m[2]), min(c[3], m[3])
        if r[0] >= r[2] or r[1] >= r[3]:
            r = m
        return (*r, (entier(self.voir(page.get(b"Rotate")), 0) // 90 * 90) % 360)


def matrice(cadre, largeur, hauteur):
    """Place un calque largeur × hauteur (vu à l'endroit, origine en bas à gauche) sur la page, tournée ou non."""
    x0, y0, x1, y1, r = cadre
    l, h = (x1 - x0, y1 - y0) if r in (0, 180) else (y1 - y0, x1 - x0)
    a, b = l / largeur, h / hauteur
    return {0: (a, 0, 0, b, x0, y0), 90: (0, a, -b, 0, x1, y0), 180: (-a, 0, 0, -b, x1, y1), 270: (0, -a, b, 0, x0, y1)}[r]


IGNORES = {b"Parent", b"StructParents", b"StructParent", b"SE", b"B", b"AA", b"PieceInfo", b"Thumb", b"Metadata"}


class Ecrivain:
    def __init__(self, chemin):
        self.s = open(chemin, "wb")
        self.s.write(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        self.positions, self.structure = [0], 0
        self.connus, self.file = {}, deque()          # (lecteur, numéro d'origine) -> numéro ici ; à recopier

    def reserver(self):
        self.positions.append(None)
        return len(self.positions) - 1

    def suivre(self, src, ref):
        cle = (src, ref[0])
        if cle not in self.connus:
            if ref[0] in src.noeuds or src.places.get(ref[0]) is None:
                return b"null"                        # page non gardée, nœud de l'ancien arbre, objet absent
            self.connus[cle] = self.reserver()
            self.file.append(cle)
        return b"%d 0 R" % self.connus[cle]

    def texte(self, src, o, prof=0):
        if prof > PROFONDEUR:
            raise NonPris("structure trop profonde")
        t = type(o)
        if t is Ref:
            return self.suivre(src, o)
        if t is Nom:
            return b"/" + o
        if t is list:
            return b"[" + b" ".join(self.texte(src, x, prof + 1) for x in o) + b"]"
        if t is dict:
            return b"<<" + b" ".join(b"/" + c + b" " + self.texte(src, v, prof + 1) for c, v in o.items()) + b">>"
        if t is Flux:
            raise NonPris("flux mal placé")
        return bytes(o)

    def objet(self, num, corps, flux=None):
        self.structure += len(corps)
        if self.structure > STRUCTURE_MAX:
            raise NonPris("document démesuré")
        self.positions[num] = self.s.tell()
        self.s.write(b"%d 0 obj\n" % num + corps)
        if flux is not None:
            self.s.write(b"\nstream\n")
            self.s.write(flux)
            self.s.write(b"\nendstream")
        self.s.write(b"\nendobj\n")

    def recopier(self):
        """Écrit tout ce qui est appelé, de proche en proche, un objet à la fois (mémoire : un seul flux)."""
        while self.file:
            src, num = cle = self.file.popleft()
            o = src.objet(num)
            src.objets.pop(num, None)
            # un maillon de l'arbre logique (accessibilité) ramènerait tout le document : /Parent est gardé ailleurs
            if type(o) is Flux:
                d = {c: v for c, v in o.dico.items() if c not in (b"Length", b"StructParents", b"StructParent", b"PieceInfo")}
                donnees = src.octets(o)
                src.copies += len(donnees)
                if src.copies > len(src.b):          # des flux qui se recouvrent : le fichier serait recopié mille fois
                    raise NonPris("flux qui se recouvrent")
                d[b"Length"] = Brut(b"%d" % len(donnees))
                self.objet(self.connus[cle], self.texte(src, d), donnees)
            else:
                if type(o) is dict:
                    o = {c: v for c, v in o.items() if c not in (b"StructParent", b"SE", b"AA")}
                self.objet(self.connus[cle], self.texte(src, o))

    def finir(self, racine, info):
        k = self.s.tell()
        self.s.write(b"xref\n0 %d\n0000000000 65535 f \n" % len(self.positions))
        for p in self.positions[1:]:
            self.s.write(b"%010d 00000 n \n" % p if p is not None else b"0000000000 65535 f \n")
        self.s.write(b"trailer\n<</Size %d /Root %d 0 R /Info %d 0 R>>\nstartxref\n%d\n%%%%EOF\n"
                     % (len(self.positions), racine, info, k))
        self.s.close()


def assembler(calque: Path, plan, sortie: Path, titre: str, createur: str):
    """`calque` : PDF de Qt, une page par page à écrire. `plan` : pour chacune, None (page de Qt gardée telle quelle : cahier,
    page infinie) ou (lecteur, rang de la page, vrai si le calque porte de l'écriture)."""
    qt = Lecteur(calque)
    e = None
    try:
        if len(qt.pages) != len(plan):
            raise NonPris("calque incomplet")
        e = Ecrivain(sortie)
        sources = list(dict.fromkeys(p[0] for p in plan if p))
        racine, arbre, info = e.reserver(), e.reserver(), e.reserver()
        nums = [e.reserver() for _ in plan]
        for num, p in zip(nums, plan):               # d'abord toutes : un lien peut viser une page plus loin
            if p:
                e.connus.setdefault((p[0], p[0].numeros[p[1]]), num)
        for k, (num, p, dessin) in enumerate(zip(nums, plan, qt.pages)):
            src, page = (qt, dessin) if p is None else (p[0], p[0].pages[p[1]])
            page = {c: v for c, v in page.items() if c not in IGNORES}
            suite = b""
            if p and p[2]:
                suite = _poser(e, src, page, qt, dessin, k)
            e.objet(num, b"<<" + b" ".join([b"/" + c + b" " + e.texte(src, v) for c, v in page.items()]
                                           + [b"/Parent %d 0 R" % arbre]) + suite + b">>")
            e.recopier()
        cat = [b"/Type /Catalog /Pages %d 0 R" % arbre]
        if len(sources) == 1:                        # sommaire, liens internes, calques et champs du document d'origine
            src = sources[0]
            for cle in (b"Outlines", b"Dests", b"OCProperties", b"PageLabels" if _memes_pages(plan, src) else b""):
                if cle in src.racine:
                    cat.append(b"/" + cle + b" " + e.texte(src, src.racine[cle]))
            noms = src.voir(src.racine.get(b"Names"))
            if type(noms) is dict and b"Dests" in noms:
                cat.append(b"/Names <</Dests " + e.texte(src, noms[b"Dests"]) + b">>")
            champs = src.voir(src.racine.get(b"AcroForm"))
            if type(champs) is dict:
                champs = {c: v for c, v in champs.items() if c not in (b"XFA", b"SigFlags")}
                cat.append(b"/AcroForm " + e.texte(src, champs))
        elif any(b"OCProperties" in s.racine for s in sources):
            raise NonPris("plusieurs PDF à calques")
        e.recopier()
        e.objet(racine, b"<<" + b" ".join(cat) + b">>")
        e.objet(arbre, b"<</Type /Pages /Count %d /Kids [%s]>>" % (len(nums), b" ".join(b"%d 0 R" % n for n in nums)))
        date = time.strftime("D:%Y%m%d%H%M%SZ", time.gmtime()).encode()
        chaine = lambda t: b"<" + (b"\xfe\xff" + t.encode("utf-16-be", "replace")).hex().encode() + b">"
        e.objet(info, b"<</Title %s /Creator %s /CreationDate (%s)>>" % (chaine(titre), chaine(createur), date))
        e.finir(racine, info)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError, OverflowError, MemoryError,
            zlib.error) as x:
        raise NonPris(f"structure inattendue ({type(x).__name__})") from x
    finally:
        qt.fermer()
        if e is not None:
            e.s.close()


def _memes_pages(plan, src):
    return [p and p[1] for p in plan] == list(range(len(src.pages)))


def _poser(e, src, page, qt, dessin, k):
    """Met le dessin de Qt au-dessus de la page : renvoie ses entrées /Contents et /Resources, retirées de `page`."""
    x0, y0, x1, y1, _r = qt.cadre(dessin)
    contenu = qt.voir(dessin[b"Contents"])
    if type(contenu) is not Flux:
        raise NonPris("calque inattendu")
    donnees = qt.octets(contenu)
    d = {c: v for c, v in contenu.dico.items() if c in (b"Filter", b"DecodeParms")}
    d |= {b"Type": Nom(b"XObject"), b"Subtype": Nom(b"Form"), b"Resources": dessin[b"Resources"],
          b"BBox": [Brut(b"%.4f" % v) for v in (x0, y0, x1, y1)], b"Length": Brut(b"%d" % len(donnees))}
    forme = e.reserver()
    e.objet(forme, e.texte(qt, d), donnees)
    a, b, c, dd, x, y = matrice(src.cadre(page), x1 - x0, y1 - y0)
    x, y = x - a * x0 - c * y0, y - b * x0 - dd * y0
    avant, apres = e.reserver(), e.reserver()
    nom = b"SmokyNotes%d" % k
    e.objet(avant, b"<</Length 2>>", b"q\n")
    fin = b"\nQ q %.6f %.6f %.6f %.6f %.4f %.4f cm /%s Do Q\n" % (a, b, c, dd, x, y, nom)
    e.objet(apres, b"<</Length %d>>" % len(fin), fin)
    corps = page.pop(b"Contents", None)
    vu = src.voir(corps)
    if vu is not None and type(vu) not in (Flux, list) and vu != NUL:
        raise NonPris("contenu inattendu")
    corps = vu if type(vu) is list else [corps] if type(vu) is Flux else []
    ressources = dict(src.voir(page.pop(b"Resources", None)) or {})
    objets = dict(src.voir(ressources.pop(b"XObject", None)) or {})
    objets.pop(nom, None)
    return (b" /Contents [%d 0 R " % avant + b" ".join(e.texte(src, c) for c in corps) + b" %d 0 R]" % apres
            + b" /Resources <<" + b" ".join([b"/" + c + b" " + e.texte(src, v) for c, v in ressources.items()]
                                            + [b"/XObject <<" + b" ".join(b"/" + c + b" " + e.texte(src, v)
                                                                          for c, v in objets.items())
                                               + b" /%s %d 0 R>>" % (nom, forme)]) + b">>")
