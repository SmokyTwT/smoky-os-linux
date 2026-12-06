"""SMOKY PLANNER — rappels (service utilisateur smoky-planner-rappels).

- Avant chaque cours (15 min par défaut) : « Dans 15 min : TD Allemand · 10:15 · Salle B204 ».
- Chaque soir à partir de 18 h : les devoirs à rendre le lendemain, une seule fois par jour.
Les rappels déjà envoyés sont notés dans ~/.local/state/smoky-planner/rappels.json : pas de doublon,
même si le service redémarre.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import timedelta
from pathlib import Path

from . import model as m


def state_path() -> Path:
    base = os.environ.get("SMOKY_PLANNER_DIR")
    if base:
        return Path(base) / "rappels.json"
    xdg = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local/state")
    return Path(xdg) / "smoky-planner" / "rappels.json"


def notify(title, body, urgency="normal"):
    try:
        subprocess.run(["notify-send", "-a", "SMOKY PLANNER", "-i", "smoky-planner", "-u", urgency, title, body],
                       timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def check(planner: m.Planner, sent: dict) -> list:
    """Envoie les rappels dus ; renvoie la liste des clés envoyées (pour les tests)."""
    n = m.now()
    done = []
    lead = timedelta(minutes=planner.reminder_minutes)
    for b, e, s in planner.occurrences(n.date(), (n + lead).date()):
        key = f"cours:{s.id}:{b.isoformat()}"
        if key in sent or not (n < b <= n + lead):
            continue
        mins = max(1, round((b - n).total_seconds() / 60))
        details = " · ".join(x for x in (f"{b:%H:%M}", s.room, s.teacher) if x)
        notify(f"Dans {mins} min : {s.title}", details)
        sent[key] = n.isoformat()
        done.append(key)
    if n.hour >= 18:
        tomorrow = n.date() + timedelta(days=1)
        due = [h for h in planner.pending_homework() if h.due_dt and h.due_dt.date() == tomorrow]
        key = f"devoirs:{tomorrow.isoformat()}"
        if due and key not in sent:
            body = "\n".join(f"• {h.title}" + (f" ({h.course})" if h.course else "") for h in due[:6])
            notify(f"Pour demain : {len(due)} devoir{'s' if len(due) > 1 else ''}", body)
            sent[key] = n.isoformat()
            done.append(key)
    # Oubli des rappels de plus de 3 jours
    limit = (n - timedelta(days=3)).isoformat()
    for k in [k for k, v in sent.items() if v < limit]:
        del sent[k]
    return done


def load_sent(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def save_sent(path: Path, sent: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(sent))
    tmp.replace(path)


def main():
    path = state_path()
    sent = load_sent(path)
    planner, mtime = None, None
    while True:
        f = m.data_path()
        try:
            cur = f.stat().st_mtime
        except OSError:
            cur = None
        if planner is None or cur != mtime:
            planner, mtime = m.Planner(), cur
        if check(planner, sent):
            save_sent(path, sent)
        if os.environ.get("SMOKY_PLANNER_ONCE"):
            save_sent(path, sent)
            return
        time.sleep(30)


if __name__ == "__main__":
    main()
