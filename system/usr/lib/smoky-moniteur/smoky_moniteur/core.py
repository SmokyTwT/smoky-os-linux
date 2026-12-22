"""SMOKY Moniteur : relevés du système, en lecture seule.

Tout vient de /proc et /sys : aucun droit administrateur. Seule exception : nvidia-smi, pour une carte NVIDIA
déjà éveillée. La carte n'est jamais réveillée : on lit son état d'alimentation (runtime_status, ce qui ne réveille
rien) et on n'interroge nvidia-smi que si elle vaut « active ».

Mesuré sur le Z13 (v1.10) : la RTX s'endort ≈ 15 s après la dernière question de nvidia-smi. L'interroger à chaque
relevé (1 s) la gardait éveillée tant que le Moniteur était ouvert (D0 au repos : 4,4 W, mesuré en v1.03). Comme la
barre depuis la v1.10 : 30 s entre deux questions quand la dernière la montre au repos (utilisation < 1 %), 2,5 s en
jeu ; entre deux questions, on garde les dernières valeurs.

SMOKY_RACINE remplace « / » (tests : faux /proc et /sys) ; SMOKY_NVIDIA_SMI remplace nvidia-smi (tests : faux
programme qui note ses appels). Avec une fausse racine et sans SMOKY_NVIDIA_SMI, nvidia-smi n'est jamais lancé.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from collections import deque
from pathlib import Path

RACINE = Path(os.environ.get("SMOKY_RACINE", "/"))
NVIDIA_SMI = os.environ.get("SMOKY_NVIDIA_SMI") or (shutil.which("nvidia-smi") if RACINE == Path("/") else None)
RTX_REPOS_S = 30.0     # carte au repos : assez long pour qu'elle se rendorme (≈ 15 s après la dernière question)
RTX_JEU_S = 2.5        # carte qui travaille : elle reste éveillée de toute façon


def _p(chemin: str) -> Path:
    return RACINE / chemin.lstrip("/")


def _lire(chemin, defaut=None):
    try:
        return Path(chemin).read_text().strip()
    except (OSError, UnicodeDecodeError):
        return defaut


def _entier(chemin, defaut=None):
    v = _lire(chemin)
    try:
        return int(v) if v is not None else defaut
    except ValueError:
        return defaut


# ------------------------------------------------------------------ processeur
def _cpu_temps() -> list[tuple[int, int]]:
    """(occupé, total) par ligne cpu de /proc/stat ; indice 0 = total."""
    out = []
    for ligne in (_lire(_p("/proc/stat"), "") or "").splitlines():
        if not ligne.startswith("cpu"):
            break
        v = [int(x) for x in ligne.split()[1:]]
        repos = v[3] + (v[4] if len(v) > 4 else 0)            # idle + iowait
        total = sum(v[:8])                                     # sans guest (déjà dans user)
        out.append((total - repos, total))
    return out


def _cpu_freq_mhz() -> int | None:
    fs = [_entier(f) for f in sorted(_p("/sys/devices/system/cpu").glob("cpu[0-9]*/cpufreq/scaling_cur_freq"))]
    fs = [f for f in fs if f]
    return round(sum(fs) / len(fs) / 1000) if fs else None


# ------------------------------------------------------------------ mémoire
def memoire() -> dict:
    info = {}
    for ligne in (_lire(_p("/proc/meminfo"), "") or "").splitlines():
        k, _, v = ligne.partition(":")
        try:
            info[k] = int(v.split()[0]) * 1024
        except (ValueError, IndexError):
            pass
    total = info.get("MemTotal", 0)
    dispo = info.get("MemAvailable", info.get("MemFree", 0))
    swap = info.get("SwapTotal", 0) - info.get("SwapFree", 0)
    return {"total": total, "utilise": max(0, total - dispo), "swap": max(0, swap),
            "pourcent": round(100 * (total - dispo) / total) if total else 0}


# ------------------------------------------------------------------ énergie
def _batterie_dir() -> Path | None:
    for d in sorted(_p("/sys/class/power_supply").glob("*")):
        if _lire(d / "type") == "Battery" and _lire(d / "present", "1") != "0":
            return d
    return None


def secteur() -> bool:
    for d in sorted(_p("/sys/class/power_supply").glob("*")):
        if _lire(d / "type") in ("Mains", "USB") and _lire(d / "online") == "1":
            return True
    return False


def batterie() -> dict | None:
    d = _batterie_dir()
    if d is None:
        return None
    watts = None
    pw = _entier(d / "power_now")
    if pw is not None:
        watts = pw / 1e6
    else:
        i, u = _entier(d / "current_now"), _entier(d / "voltage_now")
        if i is not None and u is not None:
            watts = i * u / 1e12
    plein = _entier(d / "energy_full") or 0
    neuf = _entier(d / "energy_full_design") or 0
    return {
        "pourcent": _entier(d / "capacity"),
        "etat": _lire(d / "status", "Unknown"),
        "watts": abs(watts) if watts is not None else None,
        "energie": (_entier(d / "energy_now") or 0) / 1e6,     # Wh restants
        "plein": plein / 1e6,
        "sante": round(100 * plein / neuf) if plein and neuf else None,
        "limite": _entier(d / "charge_control_end_threshold"),
    }


# ------------------------------------------------------------------ capteurs
NOMS_CAPTEURS = {
    "coretemp": "Processeur", "k10temp": "Processeur", "zenpower": "Processeur",
    "acpitz": "Carte mère", "nvme": "SSD", "iwlwifi_1": "Wi-Fi", "asus": "ASUS",
    "nvidia": "RTX", "pch_cannonlake": "Chipset", "pch_tigerlake": "Chipset", "pch_alderlake": "Chipset",
    "spd5118": "Mémoire", "BAT0": "Batterie", "BAT1": "Batterie",
}


NOMS_VENTILOS = {"cpu_fan": "Ventilateur processeur", "gpu_fan": "Ventilateur graphique", "mid_fan": "Ventilateur central"}


def capteurs() -> dict:
    """Températures (°C, la plus chaude par puce) et ventilateurs (tr/min)."""
    temps, fans = {}, []
    for h in sorted(_p("/sys/class/hwmon").glob("hwmon*")):
        nom = _lire(h / "name", h.name)
        vals = [t / 1000 for t in (_entier(f) for f in sorted(h.glob("temp*_input"))) if t is not None and 0 < t < 150000]
        if vals:
            lib = NOMS_CAPTEURS.get(nom, nom)
            temps[lib] = max(temps.get(lib, 0), max(vals))
        for f in sorted(h.glob("fan*_input")):
            v = _entier(f)
            if v is not None:
                etiquette = _lire(f.with_name(f.name.replace("_input", "_label")))
                fans.append({"nom": NOMS_VENTILOS.get(etiquette, etiquette) if etiquette else f"Ventilateur {len(fans) + 1}",
                             "trmin": v})
    return {"temperatures": [{"nom": k, "degres": round(v)} for k, v in sorted(temps.items(), key=lambda kv: -kv[1])],
            "ventilateurs": fans}


# ------------------------------------------------------------------ graphique
def _interroger_nvidia(pci: str) -> dict:
    """Utilisation, température et watts d'UNE carte NVIDIA éveillée ({} si nvidia-smi échoue)."""
    try:
        r = subprocess.run([NVIDIA_SMI, "-i", "0000" + pci,          # cette carte seule : pas l'autre
                            "--query-gpu=utilization.gpu,temperature.gpu,power.draw",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3)
        u, t, w = (x.strip() for x in r.stdout.strip().splitlines()[0].split(","))
        return {"charge": int(float(u)), "degres": int(float(t)), "watts": float(w)}
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return {}


def cartes_graphiques(rtx: dict | None = None, maintenant: float | None = None) -> list[dict]:
    """Cartes graphiques. rtx : mémoire {adresse PCI : (prochaine question, valeurs)} gardée d'un relevé à
    l'autre par Moniteur, pour espacer les questions à nvidia-smi (voir l'en-tête)."""
    rtx = {} if rtx is None else rtx
    maintenant = time.monotonic() if maintenant is None else maintenant
    out = []
    for d in sorted(_p("/sys/bus/pci/devices").glob("*")):
        classe = _lire(d / "class", "")
        if not classe.startswith("0x03"):
            continue
        vendeur = _lire(d / "vendor", "")
        if vendeur == "0x10de":
            etat = _lire(d / "power/runtime_status", "inconnu")
            carte = {"nom": "RTX (NVIDIA)", "eveillee": etat == "active", "etat": etat,
                     "pilote": Path(os.readlink(d / "driver")).name if (d / "driver").is_symlink() else None}
            if not carte["eveillee"]:
                rtx.pop(d.name, None)            # endormie : aucune question, et rien de périmé au réveil
            elif NVIDIA_SMI:
                prochaine, valeurs = rtx.get(d.name, (maintenant, {}))
                if maintenant >= prochaine:      # déjà réveillée : la question ne la réveille pas
                    valeurs = _interroger_nvidia(d.name)
                    au_repos = valeurs.get("charge", 0) < 1
                    rtx[d.name] = (maintenant + (RTX_REPOS_S if au_repos else RTX_JEU_S), valeurs)
                carte.update(valeurs)
                carte["repos"] = valeurs.get("charge", 0) < 1
            out.append(carte)
        elif vendeur == "0x8086":
            carte = {"nom": "Intel Iris Xe", "eveillee": True, "etat": "active"}
            for drm in d.glob("drm/card*"):
                f = _entier(drm / "gt_act_freq_mhz") or _entier(drm / "gt_cur_freq_mhz")
                if f is not None:
                    carte["mhz"] = f
            out.append(carte)
        elif vendeur == "0x1002":
            out.append({"nom": "AMD Radeon", "eveillee": True, "etat": "active",
                        "charge": _entier(d / "gpu_busy_percent")})
    return out


# ------------------------------------------------------------------ disque, mode
def disque() -> dict:
    for chemin in (_p("/var/home"), _p("/home"), RACINE):
        if chemin.is_dir():
            try:
                u = shutil.disk_usage(chemin)
            except OSError:
                continue
            return {"total": u.total, "utilise": u.used, "pourcent": round(100 * u.used / u.total) if u.total else 0}
    return {"total": 0, "utilise": 0, "pourcent": 0}


# Avis de smokyd (clé « hint » de state.json, smokyd/src/lib.rs) → titre court ; le détail est « hint_message ».
AVIS = {
    "beast_released": "BEAST arrêté sur batterie",
    "xg_detected": "XG Mobile détecté",
    "xg_enabled_but_absent": "XG Mobile absent",
}
AVIS_ALERTE = {"xg_enabled_but_absent"}          # à corriger (braise) ; les autres informent (glacier)


def smokyd() -> dict:
    """Ce que smokyd publie dans /run/smoky/state.json (fichier déjà écrit par lui : aucune mesure en plus).
    Clés absentes, null ou mal formées → None ; fichier absent ou illisible → present False."""
    try:
        etat = json.loads(_lire(_p("/run/smoky/state.json"), "") or "null")
    except ValueError:
        etat = None
    if not isinstance(etat, dict):
        etat = {}

    def nombre(v):
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None

    bat = etat.get("battery") if isinstance(etat.get("battery"), dict) else {}
    minutes = nombre(bat.get("minutes_left"))
    pl1 = nombre(etat.get("cpu_pl1_w"))
    avis = etat.get("hint") if isinstance(etat.get("hint"), str) and etat.get("hint") != "none" else ""
    message = etat.get("hint_message") if isinstance(etat.get("hint_message"), str) else ""
    return {
        "present": bool(etat),
        "mode": str(etat.get("mode") or "").upper(),
        "choisi": etat["forced"] if isinstance(etat.get("forced"), bool) else None,   # profil choisi dans Helper
        "cpu_watts": nombre(etat.get("cpu_watts")),                                  # RAPL, lu par smokyd
        "cpu_pl1_w": round(pl1) if pl1 is not None else None,                        # limite longue en vigueur
        "minutes_left": round(minutes) if minutes is not None else None,
        "avis": avis,
        "avis_titre": AVIS.get(avis, "Avis de smokyd") if (avis or message) else "",
        "avis_message": message,
        "avis_alerte": avis in AVIS_ALERTE,
    }


def mode() -> str:
    return smokyd()["mode"]


# ------------------------------------------------------------------ processus
def _processus() -> dict[int, tuple[str, int, int]]:
    """pid → (nom, temps CPU en ticks, mémoire résidente en octets).
    os.scandir et open() directs (v1.16) : Path.glob et Path.read_text coûtaient ≈ 13 ms par relevé avec 400
    processus, le plus gros du processeur pris par la fenêtre ouverte."""
    page = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
    proc = str(_p("/proc"))
    out = {}
    try:
        pids = [e.name for e in os.scandir(proc) if e.name.isdigit()]
    except OSError:
        return out
    for pid in pids:
        try:
            with open(f"{proc}/{pid}/stat", "rb") as f:
                stat = f.read().decode("utf-8", "replace")
            fin = stat.rindex(")")
            nom = stat[stat.index("(") + 1:fin]
            champs = stat[fin + 2:].split()
            ticks = int(champs[11]) + int(champs[12])           # utime + stime
            rss = int(champs[21]) * page
        except (OSError, ValueError, IndexError):           # processus fini entre-temps, ligne inattendue
            continue
        out[int(pid)] = (nom, ticks, rss)
    return out


def _duree(s: float) -> str:
    h, m = divmod(int(round(s / 60)), 60)
    return f"{h} h {m:02d}" if h else f"{m} min"


class Moniteur:
    """Garde l'historique (2 min) et calcule les écarts entre deux relevés."""

    HISTO = 120

    def __init__(self, horloge=time.monotonic):
        self.horloge = horloge
        self.histo = {k: deque(maxlen=self.HISTO) for k in ("cpu", "memoire", "watts", "chaleur")}
        self._watts = deque(maxlen=10)                             # moyenne glissante : power_now saute beaucoup
        self._rtx = {}                                             # questions à nvidia-smi espacées (en-tête)
        self.hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
        self.repartir()
        self.ncpu = max(1, len(self._cpu_avant) - 1)

    def repartir(self):
        """Nouveau départ après une pause (fenêtre cachée) : les écarts et les courbes ne mélangent pas avant et
        après la pause (sinon le premier relevé serait une moyenne sur toute la pause, et la courbe « 2 min »
        relierait des points vieux de plusieurs minutes)."""
        for h in self.histo.values():
            h.clear()
        self._watts.clear()
        self._cpu_avant = _cpu_temps()
        self._proc_avant = _processus()
        self._t_avant = self.horloge()
        self._top = None

    def releve(self, processus: bool = True) -> dict:
        """processus=False : liste des programmes du relevé précédent gardée, /proc/<pid> pas relu (la fenêtre ne
        la montre pas) ; le relevé suivant qui la relit calcule leurs écarts sur tout l'intervalle."""
        maintenant = self.horloge()
        cpu = _cpu_temps()
        coeurs = []
        for (o1, t1), (o0, t0) in zip(cpu, self._cpu_avant):
            coeurs.append(round(100 * (o1 - o0) / (t1 - t0)) if t1 > t0 else 0)
        self._cpu_avant = cpu
        total_cpu = coeurs[0] if coeurs else 0

        if processus or self._top is None:
            dt = max(1e-3, maintenant - self._t_avant)
            procs = _processus()
            top = []
            for pid, (nom, ticks, rss) in procs.items():
                avant = self._proc_avant.get(pid)
                if avant and avant[0] == nom:
                    pc = 100 * (ticks - avant[1]) / self.hz / dt / self.ncpu
                    top.append({"nom": nom, "pid": pid, "cpu": round(pc, 1), "memoire": rss})
            top.sort(key=lambda p: (-p["cpu"], -p["memoire"]))
            self._proc_avant, self._t_avant = procs, maintenant
            self._top = top[:8]

        mem = memoire()
        sd = smokyd()
        bat = batterie()
        sur_secteur = secteur()
        if bat and bat["watts"] is not None:
            self._watts.append(bat["watts"])
        watts = round(sum(self._watts) / len(self._watts), 1) if self._watts else None
        if bat is not None:
            bat["watts"] = watts
            if bat["etat"] == "Discharging" and sd["minutes_left"] is not None:
                bat["reste"] = _duree(sd["minutes_left"] * 60)   # même chiffre que la barre et le widget Énergie
            elif watts and watts > 0.5 and bat["etat"] == "Discharging" and bat["energie"]:
                bat["reste"] = _duree(bat["energie"] / watts * 3600)
            elif watts and watts > 0.5 and bat["etat"] == "Charging" and bat["plein"]:
                cible = bat["plein"] * (bat["limite"] or 100) / 100
                if cible > bat["energie"]:
                    bat["reste"] = _duree((cible - bat["energie"]) / watts * 3600)
        cap = capteurs()
        chaud = cap["temperatures"][0]["degres"] if cap["temperatures"] else None

        self.histo["cpu"].append(total_cpu)
        self.histo["memoire"].append(mem["pourcent"])
        self.histo["watts"].append(watts or 0)
        self.histo["chaleur"].append(chaud or 0)
        return {
            "cpu": {"total": total_cpu, "coeurs": coeurs[1:], "mhz": _cpu_freq_mhz()},
            "memoire": mem, "batterie": bat, "secteur": sur_secteur,
            "capteurs": cap, "chaleur": chaud, "cartes": cartes_graphiques(self._rtx, maintenant),
            "disque": disque(), "mode": sd["mode"], "smokyd": sd, "processus": self._top,
            "histo": {k: list(v) for k, v in self.histo.items()},
        }


def octets(n: float) -> str:
    for unite in ("o", "Ko", "Mo", "Go", "To"):
        if n < 1024 or unite == "To":
            return f"{n:.0f} {unite}" if unite in ("o", "Ko") else f"{n:.1f} {unite}".replace(".", ",")
        n /= 1024
    return ""


def texte(r: dict) -> str:
    """Résumé lisible (smoky-moniteur --texte, utile dans un terminal ou un rapport)."""
    lignes = [f"Mode : {r['mode'] or 'inconnu'} · {'secteur' if r['secteur'] else 'batterie'}",
              f"Processeur : {r['cpu']['total']} %" + (f" · {r['cpu']['mhz']} MHz" if r['cpu']['mhz'] else ""),
              f"Mémoire : {octets(r['memoire']['utilise'])} / {octets(r['memoire']['total'])} ({r['memoire']['pourcent']} %)"]
    b = r["batterie"]
    if b:
        l = f"Batterie : {b['pourcent']} % · {b['etat']}"
        if b["watts"] is not None:
            l += f" · {b['watts']:.1f} W".replace(".", ",")
        if b.get("reste"):
            l += f" · {b['reste']}"
        lignes.append(l)
    sd = r.get("smokyd") or {}
    if sd.get("present"):
        l = "smokyd : " + (sd["mode"] or "mode inconnu")
        if sd["choisi"] is not None:
            l += " · " + ("choisi dans Helper" if sd["choisi"] else "automatique")
        if sd["cpu_watts"] is not None:
            l += f" · processeur {sd['cpu_watts']:.1f} W".replace(".", ",")
        if sd["cpu_pl1_w"] is not None:
            l += f" · PL1 {sd['cpu_pl1_w']} W"
        lignes.append(l)
        if sd["avis_titre"]:
            lignes.append(f"Avis : {sd['avis_titre']}" + (f" ({sd['avis_message']})" if sd["avis_message"] else ""))
    else:
        lignes.append("smokyd : ne répond pas (/run/smoky/state.json absent)")
    for t in r["capteurs"]["temperatures"]:
        lignes.append(f"Température {t['nom']} : {t['degres']} °C")
    for f in r["capteurs"]["ventilateurs"]:
        lignes.append(f"{f['nom']} : {f['trmin']} tr/min")
    for c in r["cartes"]:
        l = f"{c['nom']} : {'réveillée' if c['eveillee'] else 'endormie'}"
        if c.get("charge") is not None:
            l += f" · {c['charge']} %" + (f" · {c['degres']} °C" if c.get("degres") is not None else "")
        lignes.append(l)
    lignes.append(f"Disque : {octets(r['disque']['utilise'])} / {octets(r['disque']['total'])}")
    lignes.append("Programmes les plus actifs : " + ", ".join(f"{p['nom']} {p['cpu']:.0f} %" for p in r["processus"][:5]))
    return "\n".join(lignes)
