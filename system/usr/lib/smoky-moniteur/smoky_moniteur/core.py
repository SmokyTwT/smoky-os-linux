"""SMOKY Moniteur : relevés du système, en lecture seule.

Tout vient de /proc et /sys : aucun programme externe, aucun droit administrateur.
La carte NVIDIA n'est jamais réveillée : on lit son état d'alimentation (runtime_status)
et on n'interroge nvidia-smi que si elle est déjà active.

SMOKY_RACINE remplace « / » (tests : faux /proc et /sys).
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
def cartes_graphiques() -> list[dict]:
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
            if carte["eveillee"] and shutil.which("nvidia-smi") and RACINE == Path("/"):
                try:   # déjà réveillée : la question ne coûte rien
                    r = subprocess.run(["nvidia-smi", "-i", "0000" + d.name,   # cette carte seule : pas l'autre
                                        "--query-gpu=utilization.gpu,temperature.gpu,power.draw",
                                        "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3)
                    u, t, w = (x.strip() for x in r.stdout.split(","))
                    carte.update(charge=int(float(u)), degres=int(float(t)), watts=float(w))
                except (OSError, ValueError, subprocess.SubprocessError):
                    pass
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


def mode() -> str:
    try:
        return str(json.loads(_lire(_p("/run/smoky/state.json"), "{}")).get("mode", "")).upper()
    except (ValueError, AttributeError):
        return ""


# ------------------------------------------------------------------ processus
def _processus() -> dict[int, tuple[str, int, int]]:
    """pid → (nom, temps CPU en ticks, mémoire résidente en octets)."""
    page = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
    out = {}
    for d in _p("/proc").glob("[0-9]*"):
        stat = _lire(d / "stat")
        if not stat:
            continue
        try:
            nom = stat[stat.index("(") + 1:stat.rindex(")")]
            champs = stat[stat.rindex(")") + 2:].split()
            ticks = int(champs[11]) + int(champs[12])           # utime + stime
            rss = int(champs[21]) * page
        except (ValueError, IndexError):
            continue
        out[int(d.name)] = (nom, ticks, rss)
    return out


def _duree(s: float) -> str:
    h, m = divmod(int(round(s / 60)), 60)
    return f"{h} h {m:02d}" if h else f"{m} min"


class Moniteur:
    """Garde l'historique (2 min) et calcule les écarts entre deux relevés."""

    HISTO = 120

    def __init__(self):
        self.histo = {k: deque(maxlen=self.HISTO) for k in ("cpu", "memoire", "watts", "chaleur")}
        self._cpu_avant = _cpu_temps()
        self._proc_avant = _processus()
        self._t_avant = time.monotonic()
        self._watts = deque(maxlen=10)                             # moyenne glissante : power_now saute beaucoup
        self.hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
        self.ncpu = max(1, len(self._cpu_avant) - 1)

    def releve(self) -> dict:
        maintenant = time.monotonic()
        dt = max(1e-3, maintenant - self._t_avant)
        cpu = _cpu_temps()
        coeurs = []
        for (o1, t1), (o0, t0) in zip(cpu, self._cpu_avant):
            coeurs.append(round(100 * (o1 - o0) / (t1 - t0)) if t1 > t0 else 0)
        self._cpu_avant = cpu
        total_cpu = coeurs[0] if coeurs else 0

        procs = _processus()
        top = []
        for pid, (nom, ticks, rss) in procs.items():
            avant = self._proc_avant.get(pid)
            if avant and avant[0] == nom:
                pc = 100 * (ticks - avant[1]) / self.hz / dt / self.ncpu
                top.append({"nom": nom, "pid": pid, "cpu": round(pc, 1), "memoire": rss})
        top.sort(key=lambda p: (-p["cpu"], -p["memoire"]))
        self._proc_avant, self._t_avant = procs, maintenant

        mem = memoire()
        bat = batterie()
        sur_secteur = secteur()
        if bat and bat["watts"] is not None:
            self._watts.append(bat["watts"])
        watts = round(sum(self._watts) / len(self._watts), 1) if self._watts else None
        if bat is not None:
            bat["watts"] = watts
            if watts and watts > 0.5 and bat["etat"] == "Discharging" and bat["energie"]:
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
            "capteurs": cap, "chaleur": chaud, "cartes": cartes_graphiques(),
            "disque": disque(), "mode": mode(), "processus": top[:8],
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
    for t in r["capteurs"]["temperatures"]:
        lignes.append(f"Température {t['nom']} : {t['degres']} °C")
    for f in r["capteurs"]["ventilateurs"]:
        lignes.append(f"{f['nom']} : {f['trmin']} tr/min")
    for c in r["cartes"]:
        lignes.append(f"{c['nom']} : {'réveillée' if c['eveillee'] else 'endormie'}")
    lignes.append(f"Disque : {octets(r['disque']['utilise'])} / {octets(r['disque']['total'])}")
    lignes.append("Programmes les plus actifs : " + ", ".join(f"{p['nom']} {p['cpu']:.0f} %" for p in r["processus"][:5]))
    return "\n".join(lignes)
