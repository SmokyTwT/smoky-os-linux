#!/usr/bin/env python3
"""Contrôles et mesures du redécoupage de l'image (lancé par build/decouper.sh sur la machine de CI, bibliothèque
standard seulement).

  empreinte RACINE SORTIE        chaque chemin de l'image : type, droits, propriétaire, attributs, SHA-256
  comparer AVANT APRES           deux empreintes : code 1 à la moindre différence, noyau et Secure Boot affichés
  oci DOSSIER ETIQUETTE SORTIE   relit l'image produite : manifeste (copié dans SORTIE), couches, empreintes
  config AVANT DOSSIER ETIQUETTE les étiquettes et réglages de l'image d'avant sont-ils tous là ?
  etiquettes AVANT               « clé=valeur » à redonner à l'outil (une par ligne)
  reperes MANIFESTE              code 0 si ce manifeste peut servir de référence de découpage
  mesure AVANT APRES             taille totale, plus grosse couche, octets à télécharger d'une version à l'autre
"""
import fnmatch
import hashlib
import json
import os
import stat
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

COMPOSANTS = "ostree.components"
# Refaites par l'outil : elles décrivent le commit ostree, qui est neuf.
REFAITES = {"ostree.commit", "ostree.final-diffid"}
# Redonnées explicitement : sans ça elles restent dans la configuration, mais disparaissent du manifeste.
REDONNEES = ("ostree.linux", "ostree.bootable", "org.opencontainers.image.")
# Attributs du stockage de podman ou recalculés à partir de la politique SELinux de l'image : pas du contenu.
HORS_CONTENU = ("trusted.", "security.selinux", "user.overlay.")
# Ce que le démarrage sécurisé vérifie : affiché, et noyau + initramfs exigés.
DEMARRAGE = ("usr/lib/modules/*/vmlinuz", "usr/lib/modules/*/initramfs.img", "*/shimx64.efi", "*/grubx64.efi")


def attributs(chemin):
    noms = [n for n in os.listxattr(chemin, follow_symlinks=False) if not n.startswith(HORS_CONTENU)]
    return {n: os.getxattr(chemin, n, follow_symlinks=False).hex() for n in sorted(noms)}


def sha(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        while bloc := f.read(1 << 20):
            h.update(bloc)
    return h.hexdigest()


def decrire(racine, relatif):
    chemin = os.path.join(racine, relatif)
    st = os.lstat(chemin)
    d = {"type": stat.filemode(st.st_mode)[0], "droits": f"{stat.S_IMODE(st.st_mode):04o}",
         "proprio": f"{st.st_uid}:{st.st_gid}"}
    if x := attributs(chemin):
        d["attributs"] = x
    if stat.S_ISLNK(st.st_mode):
        d["lien"] = os.readlink(chemin)
        del d["droits"]                                # sans effet sur un lien
    elif stat.S_ISREG(st.st_mode):
        d["taille"], d["sha256"] = st.st_size, sha(chemin)
    return relatif, d


def erreur_de_lecture(e):
    raise e                                            # os.walk les avale par défaut : l'empreinte serait incomplète


def empreinte(racine):
    """Tout l'arbre sauf le contenu de /sysroot (le dépôt ostree, refait par le redécoupage)."""
    racine = os.fspath(racine)
    chemins = []
    for dossier, sous, fichiers in os.walk(racine, onerror=erreur_de_lecture):
        rel = os.path.relpath(dossier, racine)
        rel = "" if rel == "." else rel + "/"
        chemins += [rel + n for n in sous + fichiers]
        if rel == "sysroot/":
            chemins = [c for c in chemins if not c.startswith("sysroot/")]
            sous[:] = []
    with ThreadPoolExecutor(4) as ouvriers:
        return dict(ouvriers.map(lambda c: decrire(racine, c), sorted(chemins), chunksize=64))


def differences(avant, apres):
    lignes = []
    for c in sorted(avant.keys() | apres.keys()):
        a, b = avant.get(c), apres.get(c)
        if a == b or (a is None and c == "var/tmp" and b["type"] == "d"):   # ostree-ext crée /var/tmp s'il manque
            continue
        if a is None or b is None:
            lignes.append(f"{'AJOUTÉ' if a is None else 'PERDU'}  /{c}")
        else:
            lignes.append(f"CHANGÉ  /{c} : " + ", ".join(f"{k} {a.get(k)} → {b.get(k)}"
                                                         for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)))
    return lignes


def comparer(avant, apres):
    lignes = differences(avant, apres)
    print(f"{len(avant)} chemins avant, {len(apres)} après, {len(lignes)} différence(s)")
    for ligne in lignes[:60]:
        print("  " + ligne)
    manque = []
    for motif in DEMARRAGE:
        trouves = [c for c in sorted(apres) if fnmatch.fnmatch(c, motif) and "sha256" in apres[c]]
        for c in trouves:
            etat = "identique" if avant.get(c) == apres[c] else "DIFFÉRENT"
            print(f"  {etat}  {apres[c]['sha256'][:16]}  /{c}")
        if not trouves and motif.startswith("usr/lib/modules"):
            manque.append(motif)
            print(f"  ABSENT  /{motif}")
    capacites = [c for c, d in apres.items() if "security.capability" in d.get("attributs", {})]
    print(f"  {len(capacites)} fichier(s) avec des capacités (newuidmap…), {len(lignes)} différence(s) en tout")
    return 1 if lignes or manque else 0


def lire_oci(dossier, etiquette):
    """(manifeste brut, manifeste, configuration, SHA-256 de la configuration) ; refuse une image incomplète."""
    dossier = Path(dossier)
    index = json.loads((dossier / "index.json").read_text())
    refs = [m for m in index["manifests"]
            if (m.get("annotations") or {}).get("org.opencontainers.image.ref.name") == etiquette]
    if len(refs) != 1:
        raise SystemExit(f"ERREUR : {len(refs)} image(s) « {etiquette} » dans {dossier}, une seule attendue")

    def blob(d):
        algo, _, somme = d["digest"].partition(":")
        chemin = dossier / "blobs" / algo / somme
        if not chemin.is_file() or chemin.stat().st_size != d["size"]:
            raise SystemExit(f"ERREUR : morceau absent ou incomplet : {d['digest']}")
        return chemin

    brut = blob(refs[0]).read_bytes()
    if "sha256:" + hashlib.sha256(brut).hexdigest() != refs[0]["digest"]:
        raise SystemExit("ERREUR : le manifeste ne correspond pas à son empreinte")
    manifeste = json.loads(brut)
    for couche in manifeste["layers"]:
        blob(couche)
    config = json.loads(blob(manifeste["config"]).read_bytes())
    return brut, manifeste, config, manifeste["config"]["digest"]


def etiquettes_de(inspection):
    return (inspection.get("Config") or inspection.get("config") or {}).get("Labels") or {}


def a_redonner(etiquettes):
    return [f"{k}={v}" for k, v in sorted(etiquettes.items()) if k.startswith(REDONNEES)]


def ecarts_config(avant, config, manifeste):
    """Étiquettes et réglages (Env, Cmd…) perdus ou changés entre « podman image inspect » et l'image produite."""
    av, ap = avant.get("Config") or {}, config.get("config") or {}
    ea, eb, annotations = av.get("Labels") or {}, ap.get("Labels") or {}, manifeste.get("annotations") or {}
    ecarts = [f"étiquette {k} : {v!r} → {eb.get(k)!r}" for k, v in sorted(ea.items())
              if k not in REFAITES and eb.get(k) != v]
    ecarts += [f"annotation du manifeste {k} : {annotations.get(k)!r}, attendu {v!r}" for k, v in sorted(ea.items())
               if k.startswith(REDONNEES) and annotations.get(k) != v]
    ecarts += [f"étiquette {k} absente" for k in (*sorted(REFAITES), "ostree.linux") if not eb.get(k)]
    if eb.get("containers.bootc") != "1":
        ecarts.append("étiquette containers.bootc absente")
    ecarts += [f"{k} : {av.get(k)!r} → {ap.get(k)!r}" for k in ("Env", "Cmd", "Entrypoint", "WorkingDir", "User", "StopSignal")
               if (av.get(k) or None) != (ap.get(k) or None)]
    if (avant.get("Architecture"), avant.get("Os")) != (config.get("architecture"), config.get("os")):
        ecarts.append("architecture ou système différents")
    return ecarts


def reperes(manifeste):
    """Même règle que rpm-ostree (check_existing_image) : chaque couche après la première dit quels paquets elle porte."""
    couches = manifeste.get("layers") or []
    return len(couches) > 1 and all(COMPOSANTS in (c.get("annotations") or {}) for c in couches[1:])


def mo(octets):
    return f"{octets / 1e6:.0f} Mo"


def mesure(avant, apres):
    connues = {c["digest"] for c in avant["layers"]}
    couches = {c["digest"]: c["size"] for c in apres["layers"]}
    nouvelles = {d: t for d, t in couches.items() if d not in connues}
    grosse = max(apres["layers"], key=lambda c: c["size"])
    contenu = [x for x in (grosse.get("annotations") or {}).get(COMPOSANTS, "").split(",") if x]
    quoi = f" ({', '.join(contenu[:4])}{'…' if len(contenu) > 4 else ''})" if contenu else ""
    return {
        "total": sum(couches.values()), "total_avant": sum({c["digest"]: c["size"] for c in avant["layers"]}.values()),
        "couches": len(apres["layers"]), "grosse": grosse["size"], "quoi": quoi,
        "a_telecharger": sum(nouvelles.values()), "nouvelles": len(nouvelles), "decoupee": reperes(apres),
        "detail": sorted(nouvelles.values(), reverse=True)[:5],
    }


def afficher_mesure(m):
    print(f"image redécoupée : {'oui' if m['decoupee'] else 'non'}")
    print(f"taille totale (compressée) : {mo(m['total'])} en {m['couches']} couches (version d'avant : {mo(m['total_avant'])})")
    print(f"plus grosse couche : {mo(m['grosse'])}{m['quoi']}")
    print(f"à télécharger depuis la version d'avant : {mo(m['a_telecharger'])} ({m['a_telecharger']} octets), "
          f"{m['nouvelles']} couche(s) nouvelle(s), les plus grosses : {', '.join(map(mo, m['detail'])) or 'aucune'}")


def charger(chemin):
    d = json.loads(Path(chemin).read_text())
    return d[0] if isinstance(d, list) else d          # « podman image inspect » rend une liste


def main(args):
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if args else 2
    commande, reste = args[0], args[1:]
    if commande == "empreinte":
        d = empreinte(reste[0])
        Path(reste[1]).write_text(json.dumps(d))
        print(f"{len(d)} chemins relevés")
        return 0
    if commande == "comparer":
        return comparer(charger(reste[0]), charger(reste[1]))
    if commande == "oci":
        brut, manifeste, _, config = lire_oci(reste[0], reste[1])
        sortie = Path(reste[2])
        (sortie / "apres.json").write_bytes(brut)
        (sortie / "empreinte-manifeste").write_text("sha256:" + hashlib.sha256(brut).hexdigest() + "\n")
        (sortie / "empreinte-config").write_text(config.removeprefix("sha256:") + "\n")
        if not reperes(manifeste):
            print("ERREUR : l'image produite n'est pas découpée par paquets")
            return 1
        print(f"image complète : {len(manifeste['layers'])} couches")
        return 0
    if commande == "config":
        _, manifeste, config, _ = lire_oci(reste[1], reste[2])
        ecarts = ecarts_config(charger(reste[0]), config, manifeste)
        print("\n".join(["étiquettes et réglages : " + (f"{len(ecarts)} écart(s)" if ecarts else "tous gardés"), *ecarts]))
        return 1 if ecarts else 0
    if commande == "etiquettes":
        print("\n".join(a_redonner(etiquettes_de(charger(reste[0])))))
        return 0
    if commande == "reperes":
        return 0 if reperes(charger(reste[0])) else 1
    if commande == "mesure":
        afficher_mesure(mesure(charger(reste[0]), charger(reste[1])))
        return 0
    print(f"commande inconnue : {commande}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
