"""PDF fabriqués à la main pour les tests (rien à installer) : table classique ou flux de références compressés, pages
tournées, recadrées, attributs hérités, liens, champs. Ce n'est pas un test."""
import zlib


def page_texte(texte, l, h, x=40, y=None):
    """Contenu d'une page : un cadre gris près du bord, un pavé en haut à gauche, une ligne de texte."""
    y = h - 60 if y is None else y
    return (f"0.6 G 2 w 10 10 {l - 20} {h - 20} re S 0.2 0.3 0.8 rg 20 {h - 45} 60 25 re f "
            f"0 g BT /F1 14 Tf {x} {y - 20} Td ({texte}) Tj ET").encode("latin-1")


def fabriquer(chemin, pages, moderne=False, extra_racine=b"", herite=b"", avant=b""):
    """pages : [(largeur, hauteur, attributs supplémentaires, contenu ou None)]. Objets : 1 catalogue, 2 arbre, 3 police,
    puis 4 + 2 n (page) et 5 + 2 n (contenu). `moderne` : flux d'objets et table compressés (PDF 1.5), prédicteur 12."""
    o = {1: b"<</Type /Catalog /Pages 2 0 R " + extra_racine + b">>", 3: b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"}
    kids = b" ".join(b"%d 0 R" % (4 + 2 * i) for i in range(len(pages)))
    o[2] = b"<</Type /Pages /Count %d /Kids [%s] /Resources <</Font <</F1 3 0 R>>>> %s>>" % (len(pages), kids, herite)
    flux = {}
    for i, (l, h, plus, contenu) in enumerate(pages):
        contenu = page_texte(f"Page {i + 1} du cours", l, h) if contenu is None else contenu
        boite = b"" if b"/MediaBox" in plus or b"/MediaBox" in herite else b"/MediaBox [0 0 %d %d]" % (l, h)
        o[4 + 2 * i] = b"<</Type /Page /Parent 2 0 R %s /Contents %d 0 R %s>>" % (boite, 5 + 2 * i, plus)
        flux[5 + 2 * i] = zlib.compress(contenu)
    b = bytearray(avant + b"%PDF-1.7\n%\xe2\xe3\n")
    ou = {}
    for n, d in flux.items():
        ou[n] = len(b)
        b += b"%d 0 obj\n<</Filter/FlateDecode/Length %d>>\nstream\n" % (n, len(d)) + d + b"\nendstream\nendobj\n"
    fin = max([*o, *flux]) + 1
    if not moderne:
        for n, d in o.items():
            ou[n] = len(b)
            b += b"%d 0 obj\n" % n + d + b"\nendobj\n"
        k = len(b)
        b += b"xref\n0 %d\n0000000000 65535 f \n" % fin + b"".join(b"%010d 00000 n \n" % ou[n] for n in range(1, fin))
        b += b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (fin, k)
    else:
        tete, corps = b"", b""
        for n, d in o.items():
            tete += b"%d %d " % (n, len(corps))
            corps += d + b"\n"
        paquet = zlib.compress(tete + corps)
        ou[fin] = len(b)
        b += b"%d 0 obj\n<</Type/ObjStm/N %d/First %d/Filter/FlateDecode/Length %d>>\nstream\n" % (
            fin, len(o), len(tete), len(paquet)) + paquet + b"\nendstream\nendobj\n"
        ou[fin + 1] = k = len(b)
        rangs = {n: i for i, n in enumerate(o)}
        lignes = [b"\0\0\0\0\0\0"] + [b"\2" + fin.to_bytes(4, "big") + bytes([rangs[n]]) if n in rangs else
                                       b"\1" + ou[n].to_bytes(4, "big") + b"\0" for n in range(1, fin + 2)]
        avant_, d = bytes(6), b""
        for ligne in lignes:
            d += b"\2" + bytes((x - y) & 255 for x, y in zip(ligne, avant_))
            avant_ = ligne
        d = zlib.compress(d)
        b += (b"%d 0 obj\n<</Type/XRef/Size %d/W[1 4 1]/Root 1 0 R/Filter/FlateDecode/DecodeParms<</Predictor 12/Columns 6>>"
              b"/Length %d>>\nstream\n" % (fin + 1, fin + 2, len(d))) + d + b"\nendstream\nendobj\nstartxref\n%d\n%%%%EOF\n" % k
    chemin.write_bytes(bytes(b))
    return chemin


# le même petit PDF (300 × 200) chiffré : mot de passe d'ouverture « secret », puis sans (restrictions seulement)
CHIFFRE = (
    "JVBERi0xLjMKJeLjz9MKMSAwIG9iago8PAovVHlwZSAvQ2F0YWxvZwovUGFnZXMgMiAwIFIKPj4KZW5kb2JqCjIgMCBvYmoKPDwKL1R5cGUgL1"
    "BhZ2VzCi9Db3VudCAxCi9LaWRzIFsgMyAwIFIgXQovUmVzb3VyY2VzIDw8Ci9Gb250IDw8Ci9GMSA1IDAgUgo+Pgo+Pgo+PgplbmRvYmoKMyAw"
    "IG9iago8PAovVHlwZSAvUGFnZQovUGFyZW50IDIgMCBSCi9NZWRpYUJveCBbIDAgMCAzMDAgMjAwIF0KL0NvbnRlbnRzIDQgMCBSCi9SZXNvdX"
    "JjZXMgPDwKL0ZvbnQgPDwKL0YxIDUgMCBSCj4+Cj4+Cj4+CmVuZG9iago0IDAgb2JqCjw8Ci9GaWx0ZXIgL0ZsYXRlRGVjb2RlCi9MZW5ndGgg"
    "OTcKPj4Kc3RyZWFtChESJT3+QnyDTu6jz+WPuIpbHKcrbdH5nhn/1zd3MZgeroREs/thObCV8bMmh72qF5HBg3k3NcH9OTtKalJbcfqP4wyBpX"
    "ZEfnpALscSlrg7wDWCf9f8Czo97vjSfFKAsScKZW5kc3RyZWFtCmVuZG9iago1IDAgb2JqCjw8Ci9UeXBlIC9Gb250Ci9TdWJ0eXBlIC9UeXBl"
    "MQovQmFzZUZvbnQgL0hlbHZldGljYQo+PgplbmRvYmoKNiAwIG9iago8PAovViAyCi9SIDMKL0xlbmd0aCAxMjgKL1AgNDI5NDk2NzI5MgovRm"
    "lsdGVyIC9TdGFuZGFyZAovTyA8MzgwYWQyZmI0MDg5NTg3ZTJlZTQyYTlhZWViYjI4MjA2ODlkMzhiMTNkZmQ4OTk2ZjQzYTFkYzQwMjZhOTlk"
    "YT4KL1UgPDhhNWU0NzdlMTcxNTA2ZjUyODEyZTAzZjQ0YWJkODc1MjhiZjRlNWU0ZTc1OGE0MTY0MDA0ZTU2ZmZmYTAxMDg+Cj4+CmVuZG9iag"
    "p4cmVmCjAgNwowMDAwMDAwMDAwIDY1NTM1IGYgCjAwMDAwMDAwMTUgMDAwMDAgbiAKMDAwMDAwMDA2NCAwMDAwMCBuIAowMDAwMDAwMTYyIDAw"
    "MDAwIG4gCjAwMDAwMDAyOTAgMDAwMDAgbiAKMDAwMDAwMDQ1OCAwMDAwMCBuIAowMDAwMDAwNTI4IDAwMDAwIG4gCnRyYWlsZXIKPDwKL1Npem"
    "UgNwovUm9vdCAxIDAgUgovSUQgWyA8MzAzNTMxNjQzMzYxMzg2NTM3NjEzMTY1MzYzMTMzMzczODM2NjE2MzMwNjEzOTY0MzEzMTYzMzkzNTM2"
    "MzAzMD4gPDMwMzUzMTY0MzM2MTM4NjUzNzYxMzE2NTM2MzEzMzM3MzgzNjYxNjMzMDYxMzk2NDMxMzE2MzM5MzUzNjMwMzA+IF0KL0VuY3J5cH"
    "QgNiAwIFIKPj4Kc3RhcnR4cmVmCjc0MwolJUVPRgo=")
RESTREINT = (
    "JVBERi0xLjMKJeLjz9MKMSAwIG9iago8PAovVHlwZSAvQ2F0YWxvZwovUGFnZXMgMiAwIFIKPj4KZW5kb2JqCjIgMCBvYmoKPDwKL1R5cGUgL1"
    "BhZ2VzCi9Db3VudCAxCi9LaWRzIFsgMyAwIFIgXQovUmVzb3VyY2VzIDw8Ci9Gb250IDw8Ci9GMSA1IDAgUgo+Pgo+Pgo+PgplbmRvYmoKMyAw"
    "IG9iago8PAovVHlwZSAvUGFnZQovUGFyZW50IDIgMCBSCi9NZWRpYUJveCBbIDAgMCAzMDAgMjAwIF0KL0NvbnRlbnRzIDQgMCBSCi9SZXNvdX"
    "JjZXMgPDwKL0ZvbnQgPDwKL0YxIDUgMCBSCj4+Cj4+Cj4+CmVuZG9iago0IDAgb2JqCjw8Ci9GaWx0ZXIgL0ZsYXRlRGVjb2RlCi9MZW5ndGgg"
    "OTcKPj4Kc3RyZWFtCoylfZ1YBQfSXPU00Aixf5fiv+Oew3l8kVb7JXFKgf+YGkpeS3i9VYdFr0nUKmkfEJ807kzPTlX9r4WGl0rELN2kl9jXRG"
    "zNg4j9+uJfN46pqVoX28VWTiUKBv69R8/FLJEKZW5kc3RyZWFtCmVuZG9iago1IDAgb2JqCjw8Ci9UeXBlIC9Gb250Ci9TdWJ0eXBlIC9UeXBl"
    "MQovQmFzZUZvbnQgL0hlbHZldGljYQo+PgplbmRvYmoKNiAwIG9iago8PAovViAyCi9SIDMKL0xlbmd0aCAxMjgKL1AgNDI5NDk2NzI5MgovRm"
    "lsdGVyIC9TdGFuZGFyZAovTyA8NjNkMGZmZDc2Yjg4ZmE4MDA0YmEyYWI5OWIwMDRkMjgwOGU1YzdmZGVjOWQ5OTM4ZGI4MDY0NTI1OGI5ZGZh"
    "Yz4KL1UgPDJkODFkMTIxMTk2NThkYTgwMWY0YWU3MDBiZjZjMDE2MjhiZjRlNWU0ZTc1OGE0MTY0MDA0ZTU2ZmZmYTAxMDg+Cj4+CmVuZG9iag"
    "p4cmVmCjAgNwowMDAwMDAwMDAwIDY1NTM1IGYgCjAwMDAwMDAwMTUgMDAwMDAgbiAKMDAwMDAwMDA2NCAwMDAwMCBuIAowMDAwMDAwMTYyIDAw"
    "MDAwIG4gCjAwMDAwMDAyOTAgMDAwMDAgbiAKMDAwMDAwMDQ1OCAwMDAwMCBuIAowMDAwMDAwNTI4IDAwMDAwIG4gCnRyYWlsZXIKPDwKL1Npem"
    "UgNwovUm9vdCAxIDAgUgovSUQgWyA8MzAzNTMxNjQzMzYxMzg2NTM3NjEzMTY1MzYzMTMzMzczODM2NjE2MzMwNjEzOTY0MzEzMTYzMzkzNTM2"
    "MzAzMD4gPDMwMzUzMTY0MzM2MTM4NjUzNzYxMzE2NTM2MzEzMzM3MzgzNjYxNjMzMDYxMzk2NDMxMzE2MzM5MzUzNjMwMzA+IF0KL0VuY3J5cH"
    "QgNiAwIFIKPj4Kc3RhcnR4cmVmCjc0MwolJUVPRgo=")
