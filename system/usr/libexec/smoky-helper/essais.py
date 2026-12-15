"""Parcours guidé « À essayer » : liste d'essais (/usr/share/smoky/essais.json) que l'on marque
OK ou problème dans Helper. Les réponses vont dans ~/.config/smoky/essais.json et le rapport de
diagnostic les reprend : le rapport dit ce qui a marché sans qu'il faille l'écrire à la main.
Un essai marqué avant une nouvelle version de la fonction (champ « depuis ») redevient à essayer."""
import json
import os
import re
import time
from pathlib import Path

CATALOGUE = Path(os.environ.get("SMOKY_ESSAIS", "/usr/share/smoky/essais.json"))
ETATS = ("ok", "probleme")


def _numero(v):
    m = re.search(r"(\d+(?:\.\d+)+)", v or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def chemin_reponses() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky/essais.json"


def _reponses() -> dict:
    try:
        d = json.loads(chemin_reponses().read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def liste(version_os: str = "") -> list:
    """[{id, titre, comment, etat ('' | 'ok' | 'probleme'), quand}] — le pas-encore-essayé d'abord."""
    try:
        cat = json.loads(CATALOGUE.read_text())
    except (OSError, ValueError):
        return []
    rep = _reponses()
    out = []
    for e in cat:
        r = rep.get(e["id"], {})
        etat = r.get("etat", "")
        # réponse donnée sur une version plus ancienne que la fonction actuelle → à refaire
        if etat and _numero(r.get("version")) < _numero(e.get("depuis")):
            etat = ""
        out.append({"id": e["id"], "titre": e["titre"], "comment": e.get("comment", ""),
                    "etat": etat, "quand": r.get("quand", "") if etat else ""})
    out.sort(key=lambda x: x["etat"] != "")          # stable : l'ordre du catalogue est gardé
    return out


def marquer(ident: str, etat: str, version_os: str = "") -> bool:
    """etat : 'ok', 'probleme' ou '' (effacer). Écrit en remplaçant le fichier d'un coup."""
    if etat not in ETATS + ("",):
        return False
    rep = _reponses()
    if etat:
        n = _numero(version_os)
        rep[ident] = {"etat": etat, "quand": time.strftime("%Y-%m-%d %H:%M"),
                      "version": ".".join(map(str, n)) if n else ""}
    else:
        rep.pop(ident, None)
    p = chemin_reponses()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rep, ensure_ascii=False, indent=1))
    tmp.replace(p)
    return True


def resume(version_os: str = "") -> str:
    """Texte pour le rapport de diagnostic."""
    l = liste(version_os)
    if not l:
        return "(liste d'essais absente)"
    faits = sum(1 for e in l if e["etat"])
    lignes = [f"{faits} essai(s) sur {len(l)}"]
    for e in sorted(l, key=lambda x: {"probleme": 0, "ok": 1, "": 2}[x["etat"]]):
        marque = {"ok": "OK      ", "probleme": "PROBLÈME", "": "à faire "}[e["etat"]]
        lignes.append(f"  {marque} {e['titre']}" + (f" ({e['quand']})" if e["quand"] else ""))
    return "\n".join(lignes)


if __name__ == "__main__":      # appelé par le rapport de diagnostic
    import sys
    v = ""
    try:
        v = next(l.split("=", 1)[1].strip('"\n') for l in open(os.environ.get("SMOKY_OS_RELEASE", "/etc/os-release"))
                 if l.startswith("PRETTY_NAME="))
    except (OSError, StopIteration):
        pass
    print(resume(v))
