"""Mesure le service de session : mémoire, réveils sur 60 s, processeur au repos et par changement de mode.
    python3 tests/session/mesurer.py [secondes] -- <commande> [arguments] [::: <deuxième commande>]
Faux smokyd (un état par minute, comme le vrai au repos), faux Plasma ; un emploi du temps de 300 séances. Les commandes de
« ::: » en « ::: » sont les programmes à additionner (v1.26 : smoky-notify et les rappels de Planner).
Les réveils sont ceux du programme lui-même (voluntary_ctxt_switches, tous ses fils) ; le processeur compte ses enfants.
"""
import json, os, subprocess, sys, time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "notify"))
from test_avis_repetes import Scene  # noqa: E402


def memoire(pid):
    t = Path(f"/proc/{pid}/smaps_rollup").read_text()
    v = lambda c: int(t.split(f"\n{c}:")[1].split()[0])
    return v("Pss"), v("Private_Clean") + v("Private_Dirty"), v("Private_Dirty")


def reveils(pid):
    return sum(int((d / "status").read_text().split("\nvoluntary_ctxt_switches:")[1].split()[0])
               for d in Path(f"/proc/{pid}/task").iterdir())


def cpu(pid):
    """(lui seul, avec ses enfants) en ms ; schedstat est en nanosecondes, les ticks de stat ne voient rien sous 10 ms"""
    c = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    seul = sum(int((d / "schedstat").read_text().split()[0]) for d in Path(f"/proc/{pid}/task").iterdir()) / 1e6
    return seul, seul + (int(c[13]) + int(c[14])) * 1000 / os.sysconf("SC_CLK_TCK")


def main():
    i = sys.argv.index("--")
    duree = int(sys.argv[1]) if i > 1 else 60
    cmds, cmd = [], []
    for a in sys.argv[i + 1:]:
        if a == ":::":
            cmds.append(cmd); cmd = []
        else:
            cmd.append(a)
    cmds.append(cmd)
    s = Scene()
    for v in ("SMOKY_NOTIFY_POLL", "SMOKY_SYSFS_ROOT"):
        s.env.pop(v, None)
    s.env.update({k: v for k, v in os.environ.items() if k in ("PYTHONPATH", "SMOKY_PLANNER_LIB")})
    n = datetime.now()
    (s.d / "planner").mkdir()
    (s.d / "planner/planner.json").write_text(json.dumps({"format": 1, "reminder_minutes": 15, "homework": [], "sources": [], "sessions": [
        {"id": f"s{k}", "title": f"TD {k}", "kind": "TD", "room": "B204", "teacher": "M. Dupont", "source": "ics:a", "uid": f"u{k}",
         "start": (n + timedelta(days=k // 4 - 30, hours=3)).isoformat(timespec="minutes"),
         "end": (n + timedelta(days=k // 4 - 30, hours=4)).isoformat(timespec="minutes")} for k in range(300)]}))
    s.etat()
    ps = []
    for c in cmds:
        env = dict(s.env)
        d = None
        while c and "=" in c[0]:
            k, v = c[0].split("=", 1); c = c[1:]
            if k == "DOSSIER": d = v
            else: env[k] = v
        ps.append(subprocess.Popen(c, env=env, cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    time.sleep(4); s.calme()
    total = lambda f: [round(sum(x), 1) for x in zip(*(f(p.pid) for p in ps))]
    r0, c0, t0 = sum(reveils(p.pid) for p in ps), total(cpu), time.time()
    while time.time() - t0 < duree:
        time.sleep(min(30, duree / 2)); s.etat(attente=0); time.sleep(min(30, duree / 2))
    pss, prive, sale = total(memoire)
    r1, c1 = sum(reveils(p.pid) for p in ps), total(cpu)
    print(f"mémoire : PSS {pss} ko, privée {prive} ko, dont écrite {sale} ko")
    print(f"repos {duree} s (un état de smokyd par minute) : {r1 - r0} réveils, processeur {c1[0] - c0[0]:.1f} ms (enfants compris {c1[1] - c0[1]:.0f})")
    for k in range(20):
        s.etat("SILENT" if k % 2 == 0 else "SECTEUR", on_ac=k % 2 == 1, attente=0.4)
    s.calme()
    c2 = total(cpu)
    print(f"changement de mode : processeur {(c2[0] - c1[0]) / 20:.2f} ms, avec les commandes lancées {(c2[1] - c1[1]) / 20:.1f} ms")
    print("après : PSS %d ko, privée %d ko, écrite %d ko" % tuple(total(memoire)))
    for p in ps:
        p.terminate(); p.wait()


main()
