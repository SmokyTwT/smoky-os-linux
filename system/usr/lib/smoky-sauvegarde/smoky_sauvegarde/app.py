"""SMOKY Sauvegarde : copie locale, datée et vérifiée, des données des applis SMOKY.

    smoky-sauvegarde faire                     sauvegarde maintenant dans le dossier choisi
    smoky-sauvegarde liste                     les sauvegardes, la plus récente en tête
    smoky-sauvegarde verifier <archive>        relit toute l'archive et ses sommes SHA-256
    smoky-sauvegarde restaurer <archive>       montre ce qui changerait, puis demande (« --oui » : sans demander ;
                                               « --appli notes » : seulement cette appli, répétable)
    smoky-sauvegarde annuler                   remet l'état d'avant la dernière restauration
    smoky-sauvegarde dossier [chemin|defaut]   montre ou choisit le dossier (clé USB, microSD, disque externe…)
    smoky-sauvegarde auto oui|non              sauvegarde quotidienne (désactivée par défaut)
    smoky-sauvegarde etat                      résumé (celui de la carte de SMOKY Helper)

Documents, Images et Bureau, sur une clé ou un autre disque seulement (copie en clair, dossier « Mes dossiers ») :
    smoky-sauvegarde documents                 taille de chaque dossier, ce qui reste à copier, place libre (lecture seule)
    smoky-sauvegarde documents choisir <documents images bureau | aucun>    pris ensuite à chaque « faire »
    smoky-sauvegarde documents chercher <mots>                   dans la copie et ses anciennes versions
    smoky-sauvegarde documents remettre <fichier trouvé>|--tout  jamais par-dessus un fichier du PC

<archive> : un nom de « liste », ou un chemin. L'archive n'est PAS chiffrée ; aucun mot de passe ni jeton n'y entre.
« --json » : réponse sur une ligne, pour SMOKY Helper.
"""
from __future__ import annotations

import contextlib
import html
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import archive, documents, restauration, sources
from .sources import NOMS, Erreur


def taille(octets: int) -> str:
    for unite, n in (("Go", 1 << 30), ("Mo", 1 << 20), ("ko", 1 << 10)):
        if octets >= n:
            return f"{octets / n:.1f} {unite}".replace(".", ",")
    return f"{octets} octets"


def date(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y à %H:%M")
    except ValueError:
        return "date inconnue"


def s(n: int) -> str:
    return "s" if n > 1 else ""


def resume_applis(applis: list[dict]) -> list[str]:
    """« Notes : 3 fichiers remplacés, 1 ajouté (Maths, Physique) »."""
    lignes = []
    for a in applis:
        bouts = [f"{a[c]} fichier{s(a[c])} {mot}{s(a[c])}" for c, mot in
                 (("remplaces", "remplacé"), ("ajoutes", "ajouté"), ("retires", "retiré")) if a[c]]
        if not bouts:
            lignes.append(f"{a['nom']} : déjà identique")
            continue
        cahiers = a["cahiers"][:4] + (["…"] if len(a["cahiers"]) > 4 else [])
        ligne = f"{a['nom']} : " + ", ".join(bouts)
        if cahiers:
            ligne += " (" + ", ".join(sources._lisible(c) for c in cahiers) + ")"
        if a["plus_recents"]:
            ligne += f" ; {a['plus_recents']} modifié{s(a['plus_recents'])} depuis cette sauvegarde"
        lignes.append(ligne)
    return lignes


def etat() -> dict:
    c = archive.reglages()
    e = archive.lire_json(archive.chemin_etat())
    d = Path(c["dossier"]) if c["dossier"] else archive.dossier_defaut()
    r = {"dossier": str(d), "defaut": not c["dossier"], "auto": c["auto"], "garder": c["garder"], "absent": "",
         "sauvegardes": [], "cles": archive.cles(), "exclus": list(sources.EXCLUS), "echec": e.get("echec"),
         "annulable": restauration.annulable(), "cle": Path(c["montage"]).name if c["montage"] else "",
         "documents": documents.etat()}
    # clé absente : sa dernière sauvegarde reste connue
    derniere = e.get("reussie") or {}
    r["derniere"] = {k: derniere.get(k) for k in ("nom", "quand", "taille")} if derniere.get("dossier") == str(d) else None
    try:
        if d.is_dir() or c["dossier"]:
            r["sauvegardes"] = archive.liste(archive.destination(c))
            bonnes = [a for a in r["sauvegardes"] if a["bonne"]]
            r["derniere"] = {k: bonnes[0][k] for k in ("nom", "quand", "taille")} if bonnes else None
    except Erreur as err:
        r["absent"] = str(err)
    return r


def _faire(args) -> tuple[dict, list[str]]:
    """Les applis, puis les dossiers choisis : l'un peut échouer sans empêcher l'autre."""
    if not documents.choix():
        return _faire_applis(args)
    try:
        (r, t), erreur = _faire_applis(args), None
    except Erreur as e:
        (r, t), erreur = ({}, []), e
    r["documents"], td = _faire_documents("--auto" in args)
    if erreur:
        raise Erreur(str(erreur) + ("" if "erreur" in r["documents"] or "saute" in r["documents"] else
                                    ". Tes documents, eux, sont copiés")) from erreur
    return r, t + td


def _faire_documents(auto: bool) -> tuple[dict, list[str]]:
    try:
        d = documents.faire(auto)
    except Erreur as e:
        with contextlib.suppress(OSError):
            documents.noter_echec(str(e))
        if auto:
            _prevenir("Copie de tes documents échouée", str(e))
        return {"erreur": str(e)}, [f"Tes documents : échec, {e}."]
    if "saute" in d:
        return d, [f"Tes documents : rien à faire, {d['saute']}."]
    t = [f"Tes documents : {d['copies']} fichier{s(d['copies'])} copié{s(d['copies'])} et relu{s(d['copies'])} ({taille(d['octets'])}), "
         f"{d['fichiers']} en tout dans {d['dossier']}. La copie n'est pas chiffrée."]
    if d["arret"]:
        t.append("Copie " + d["arret"])
    if d["laisses"]:
        t += ["Laissé de côté :"] + ["  - " + x for x in d["laisses"][:20]]
        if d["nb_laisses"] > 20:
            t.append(f"  - et {d['nb_laisses'] - 20} autres")
    return d, t


def _documents(args) -> tuple[dict, list[str]]:
    libres = [a for a in args if not a.startswith("--")]
    cmd, reste = (libres[0], libres[1:]) if libres else ("", [])
    if not cmd:
        r = documents.mesurer()
        t = []
        for x in r["dossiers"]:
            t.append(f"{'[x]' if x['choisi'] else '[ ]'} {x['nom']} : " + (f"{x['texte']}, {taille(x['a_copier'])} à copier"
                                                                          if x["present"] else "absent de ce PC"))
            t += ["      laissé de côté : " + y for y in x["laisses"][:10]]
        if r["libre"] is not None:
            t.append(f"Place libre sur la clé : {taille(r['libre'])}")
        if r["raison"]:
            t.append("Pour l'instant, rien ne peut être copié : " + r["raison"])
        return r, t + ["Jamais copiés :"] + ["  - " + x for x in r["exclus"]]
    if cmd == "choisir" and reste:
        c = documents.choisir([] if reste == ["aucun"] else reste)
        return {"choix": c}, ["Dossiers copiés à chaque sauvegarde : " + (", ".join(documents.DOSSIERS[k][0] for k in c) or "aucun")]
    if cmd == "chercher" and reste:
        l = documents.chercher(" ".join(reste))
        return {"trouves": l}, [f"{x['ref']}  ({taille(x['taille'])}, {date(x['quand'])})" for x in l] or ["Rien trouvé dans la copie."]
    copie = next((a.partition("=")[2] for a in args if a.startswith("--copie=")), "")
    if cmd == "remettre" and "--tout" in args and not reste:
        r = documents.tout_remettre(copie)
        t = [f"{r['remis']} fichier{s(r['remis'])} remis, {r['identiques']} déjà là."]
        if r["gardes"]:
            t.append(f"{r['gardes']} différent{s(r['gardes'])} : ta version est gardée (cherche-les pour les remettre à côté).")
        return r, t + ["Pas remis : " + x for x in r["rates"]]
    if cmd == "remettre" and len(reste) == 1:
        r = documents.remettre(reste[0], copie)
        return r, [{"remis": f"Remis : {r['chemin']}", "identique": f"Déjà identique : {r['chemin']}"}.get(
            r["resultat"], f"Ta version est gardée ; la copie est à côté : {r['chemin']}")]
    raise Erreur("commande inconnue : smoky-sauvegarde --aide")


def _faire_applis(args) -> tuple[dict, list[str]]:
    auto = "--auto" in args
    try:
        r = archive.faire(auto)
    except Erreur as e:
        if auto:                         # personne ne regarde : on le note pour Helper et on le dit
            with contextlib.suppress(OSError):               # disque plein : la note échoue aussi, l'avis doit partir
                archive.noter_echec(str(e))
            _prevenir("Sauvegarde automatique échouée", str(e))
        raise
    if m := r.get("mauvaise"):
        _prevenir("Une sauvegarde ne se relit plus", f"Celle du {date(m['quand'])} : {m['raison']}. "
                  + ("Tes données vont bien, les autres sauvegardes sont gardées." if "saute" in r else
                     "Tes données vont bien, une nouvelle sauvegarde vient d'être faite.")
                  + " Si ça se répète, change de clé ou de disque.")
    if "saute" in r:
        return r, [f"Rien à faire : {r['saute']}."]
    t = [f"Sauvegarde faite et relue : {r['dossier']}/{r['nom']}",
         f"{r['fichiers']} fichier{s(r['fichiers'])}, {taille(r['taille'])}. L'archive n'est pas chiffrée."]
    if r["adresses_retirees"]:
        t.append("Adresse avec clé personnelle retirée : " + ", ".join(map(sources._lisible, r["adresses_retirees"])))
    if r["abimes"]:
        t.append("ATTENTION, déjà abîmé avant la sauvegarde : " + ", ".join(map(sources._lisible, r["abimes"]))
                 + ". Les anciennes sauvegardes sont toutes gardées.")
    if r["laisses"]:
        t += ["Laissé de côté :"] + ["  - " + x for x in r["laisses"]]
    t += ["Jamais dans l'archive :"] + ["  - " + x for x in sources.EXCLUS]
    if r["effacees"]:
        t.append(f"Ancienne{s(len(r['effacees']))} sauvegarde{s(len(r['effacees']))} effacée{s(len(r['effacees']))} : "
                 + ", ".join(r["effacees"]))
    return r, t


def _a_faire(r: dict) -> list[str]:
    return ["À faire ensuite :"] + ["  - " + x for x in r["rappels"]] if r["rappels"] else []


def _prevenir(titre: str, texte: str):
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(["notify-send", "-a", "SMOKY OS", "-i", "smoky-helper", titre, html.escape(texte, quote=False)],
                       timeout=10, check=False)


def _restaurer(args) -> tuple[dict, list[str]]:
    applis, reste, i = [], [], 0
    while i < len(args):
        if args[i] == "--appli":
            i += 1
            if i >= len(args) or args[i] not in NOMS:
                raise Erreur("appli inconnue : " + ", ".join(NOMS))
            applis.append(args[i])
        elif not args[i].startswith("--"):
            reste.append(args[i])
        i += 1
    if len(reste) != 1:
        raise Erreur("donne une seule sauvegarde (voir « smoky-sauvegarde liste »)")
    chemin = archive.retrouver(reste[0])
    if "--oui" not in args:
        p = restauration.apercu(chemin, applis)
        t = [f"Sauvegarde du {date(p['quand'])}"] + ["  " + l for l in resume_applis(p["applis"])]
        p["lignes"] = resume_applis(p["applis"])
        t += _a_faire(p)
        if p["ouvertes"]:
            t.append("À fermer d'abord : " + ", ".join(p["ouvertes"]))
        if not p["change"]:
            return p, t + ["Rien ne changerait."]
        if "--json" in args or not sys.stdin.isatty():
            return p, t + ["Rien n'a changé. Pour restaurer : ajoute --oui"]
        print("\n".join(t))
        if input("Remplacer ? L'état actuel sera mis de côté. [o/N] ").strip().lower() not in ("o", "oui"):
            return p, ["Rien n'a changé."]
    r = restauration.restaurer(chemin, applis)
    r["lignes"] = resume_applis(r["applis"])
    if not r["change"]:
        return r, ["Tout était déjà identique : rien n'a changé."]
    t = [f"Restauré depuis la sauvegarde du {date(r['quand'])}."] + ["  " + l for l in r["lignes"]]
    t += _a_faire(r)
    return r, t + ["Pour revenir en arrière : smoky-sauvegarde annuler"]


def _liste() -> tuple[dict, list[str]]:
    c = archive.reglages()
    d = archive.destination(c)
    l = archive.liste(d) if d.is_dir() else []
    t = [f"{d} (les {c['garder']} dernières sont gardées)"]
    for a in l:
        t.append(f"  {a['nom']}  {date(a['quand'])}  {taille(a['taille'])}  {', '.join(a['applis'])}" if a["bonne"]
                 else f"  {a['nom']}  INUTILISABLE : {a['erreur']}")
    return {"dossier": str(d), "sauvegardes": l}, t + ([] if l else ["  aucune sauvegarde"])


def executer(args: list[str]) -> tuple[dict, list[str]]:
    cmd, reste = (args[0], args[1:]) if args else ("", [])
    libres = [a for a in reste if a != "--json"]
    if cmd == "faire":
        return _faire(reste)
    if cmd == "liste":
        return _liste()
    if cmd == "verifier" and len(libres) == 1:
        m = archive.verifier(archive.retrouver(libres[0]))
        archive.oublier_mauvaise(libres[0])
        return ({"nom": libres[0], "quand": m["quand"], "fichiers": len(m["fichiers"])},
                [f"Bonne sauvegarde du {date(m['quand'])} : {len(m['fichiers'])} fichiers, toutes les sommes sont justes."])
    if cmd == "restaurer":
        return _restaurer(reste)
    if cmd == "annuler":
        r = restauration.annuler()
        return r, [f"Restauration annulée : {r['change']} fichier{s(r['change'])} remis comme avant."]
    if cmd == "dossier" and len(libres) <= 1:
        c = archive.choisir("" if libres == ["defaut"] else libres[0]) if libres else archive.reglages()
        d = c["dossier"] or str(archive.dossier_defaut())
        return {"dossier": d}, [f"Dossier de sauvegarde : {d}"]
    if cmd == "documents":
        return _documents(libres)
    if cmd == "auto" and libres in (["oui"], ["non"]):
        c = archive.regler_auto(libres == ["oui"])
        return {"auto": c["auto"]}, ["Sauvegarde automatique : " + ("chaque jour" if c["auto"] else "désactivée")]
    if cmd == "etat":
        r = etat()
        t = [f"Dossier : {r['dossier']}" + (f" ({r['absent']})" if r["absent"] else ""),
             "Dernière sauvegarde : " + (date(r["derniere"]["quand"]) if r["derniere"] else "aucune"),
             "Automatique : " + ("chaque jour" if r["auto"] else "non")]
        if r["echec"]:
            t.append(f"Dernier essai automatique, échec : {r['echec'].get('message')}")
        if (dd := r["documents"])["choix"]:
            t.append("Mes dossiers : " + ", ".join(documents.DOSSIERS[k][0] for k in dd["choix"]) + ", "
                     + (f"copiés le {date(dd['derniere']['quand'])}" if dd["derniere"] else "pas encore copiés")
                     + (f" ; dernier essai, échec : {dd['echec']['message']}" if dd["echec"] else ""))
        if r["annulable"]:
            t.append(f"Restauration du {date(r['annulable']['quand'])} "
                     + ("INTERROMPUE : lance « smoky-sauvegarde annuler »" if r["annulable"]["interrompue"] else "annulable"))
        return r, t
    raise Erreur("commande inconnue : smoky-sauvegarde --aide")


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help", "--aide", "aide"):
        print(__doc__.strip())
        return 0 if args else 2
    try:
        r, texte = executer(args)
        code = 0
    except Erreur as e:
        r, texte, code = {"erreur": str(e)}, ["Erreur : " + str(e) + "."], 1
    except OSError as e:
        m = archive.en_clair(e, "le disque")
        r, texte, code = {"erreur": m}, ["Erreur : " + m + "."], 1
    try:
        print(json.dumps(r, ensure_ascii=False) if "--json" in args else "\n".join(texte),
              file=sys.stdout if "--json" in args or not code else sys.stderr, flush=True)
    except BrokenPipeError:              # Helper fermé pendant une restauration : elle est faite, c'est l'essentiel
        sys.stdout = None
    return code


if __name__ == "__main__":
    sys.exit(main())
