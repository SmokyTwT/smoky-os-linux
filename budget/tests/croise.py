"""L'ancien modèle de Budget (smoky_budget.model), piloté ligne par ligne par tests/croise.rs : une demande JSON, une réponse JSON."""
import json
import os
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from smoky_budget import model as m  # noqa: E402

NOMS = ["Leclerc", "", "=SOMME(A1)", "+33 6", "café \"été\"; suite", "ligne\r\ndeux", "\tx", "<b>gras</b>", "é\u202f€ 🎓", "l'ordi\\", "\x01\x7f"]


def fichiers(d):
    return {p.name: p.read_bytes().decode() for p in Path(d).iterdir() if ".json" in p.name and ".abime" not in p.name}


def creer(d, graine):
    """Des données au hasard, écrites par l'ancien modèle ; parfois une très ancienne version, ou un fichier manquant."""
    r = random.Random(graine)
    b = m.Budget.load(Path(d, "budget.json"))
    for i in range(r.choice((0, 1, 3))):
        b.add_account(f"Compte {i} {r.choice(NOMS)}", r.randint(-50000, 90000))
    if r.random() < .3:
        b.update_account("principal", "Courant ß", r.randint(-900, 900))
    comptes = [a.id for a in b.accounts]
    genres = [(m.EXPENSE, [c for c, _ in m.EXPENSE_CATEGORIES] + ["Inconnue", "Zzz"]), (m.INCOME, [c for c, _ in m.INCOME_CATEGORIES])]
    for _ in range(r.randint(0, 5)):
        g, cats = r.choice(genres)
        f = b.add_recurring(r.choice(NOMS), r.randint(1, 90000), g, r.choice(cats), r.randint(-3, 40),
                            f"2026-{r.randint(1, 12):02d}", r.choice(comptes))
        if r.random() < .3:
            f.end = f"2026-{r.randint(1, 12):02d}"
    b.apply_recurring()
    for _ in range(r.randint(0, 60)):
        g, cats = r.choice(genres)
        jour = f"{r.choice((2025, 2026, 2026, 2027))}-{r.randint(1, 12):02d}-{r.randint(1, 28):02d}"
        b.add(g, r.choice((r.randint(1, 9999), r.randint(1, 10**9))), r.choice(cats), r.choice(NOMS), jour, account=r.choice(comptes))
    for o in r.sample(b.operations, min(len(b.operations), r.randint(0, 4))):
        b.remove(o.id)
    if len(comptes) > 1:
        for _ in range(r.randint(0, 8)):
            de, vers = r.sample(comptes, 2)
            b.transfer(de, vers, r.randint(1, 50000), f"2026-{r.randint(1, 12):02d}-{r.randint(1, 28):02d}", r.choice(NOMS))
    for _ in range(r.randint(0, 5)):
        g = b.add_goal("But " + r.choice(NOMS), r.randint(1, 200000), r.choice(("", "2026-12", "2027-6", "03/2026")), r.choice((0, 5000)))
        for _ in range(r.randint(0, 4)):
            b.deposit(g.id, r.randint(1, 50000))
            if r.random() < .4:
                b.withdraw(g.id, r.randint(1, g.saved))
    for c, _ in m.EXPENSE_CATEGORIES:
        if r.random() < .3:
            b.budgets[c] = r.randint(1, 50000)
    b.last_account = r.choice(comptes)
    b.save()
    if r.random() < .5:
        b.save()                                    # copies .bak
    if r.random() < .15:                            # avant epargne.json : les objectifs dans budget.json
        p = Path(d, "budget.json")
        brut = json.loads(p.read_text())
        brut["goals"] = json.loads(Path(d, "epargne.json").read_text())["goals"]
        p.write_text(json.dumps(brut))
        for f in Path(d).glob("epargne.json*"):
            f.unlink()
    if r.random() < .15:                            # une ancienne version a ajouté une opération, sans le compte
        p = Path(d, "budget.json")
        brut = json.loads(p.read_text())
        brut["operations"].append({"id": "vieille", "date": "2026-12-02", "amount": 500, "kind": "depense", "category": "Autre",
                                   "recurring": r.choice([""] + [f["id"] for f in brut["recurring"]])})
        p.write_text(json.dumps(brut))
    if r.random() < .1:
        Path(d, "comptes.json").write_text("{abîmé")
    return {}


def calculs(b):
    mois = ["2025-11", "2026-02", "2026-12", "2027-01"]
    out = {"soldes": [[a.id, a.name, a.initial, b.balance(a.id), *b.account_usage(a.id)] for a in b.accounts],
           "total": b.total_balance(), "perdu": b.perdu, "dernier": b.last_account, "sautes": sorted(b.skipped),
           "actives": [[r.id, r.label, b.account_of_recurring(r)] for r in b.active_recurring()], "mois": {}, "graphiques": {},
           "objectifs": [], "csv": b.csv(None, True)}
    for k in mois:
        s = b.summary(k)
        out["mois"][k] = {
            "bilan": [s[x] for x in ("income", "expense", "upcoming", "budget", "remaining", "days_left", "per_day")],
            "categories": [[c["name"], int(c["color"][1:], 16), c["spent"], c["budget"]] for c in s["categories"]],
            "operations": [[o.id, b.account_of(o)] for o in b.month_ops(k)],
            "par_compte": [[o.id for o in b.month_ops(k, a.id)] + [t.id for t in b.month_transfers(k, a.id)] for a in b.accounts],
            "csv": b.csv(k, False)}
        for n in (6, 12):
            t = b.monthly_totals(k, n)
            out["graphiques"][f"{k} {n}"] = [[[x["key"], x["income"], x["expense"]] for x in t],
                                             list(m.nice_scale(max(max(x["income"], x["expense"]) for x in t))),
                                             [[c["name"], c["total"], c["percent"]] for c in b.category_breakdown(k, n)]]
    for g in b.sorted_goals():
        s = b.goal_status(g)
        out["objectifs"].append([g.id, g.name] + [s[x] for x in ("saved", "remaining", "percent", "reached", "overdue", "months_left", "per_month")])
    return out


def agir(b, actions):
    """Actions désignées par leur rang : les mêmes en Python et en Rust. Rend ce que chacune a donné."""
    rendu = []
    for a in actions:
        def pris(liste, i):
            return liste[i % len(liste)].id if liste else "absent"
        q, n = a["quoi"], a["n"]
        comptes = [x.id for x in b.accounts]
        c, c2 = comptes[n[0] % len(comptes)], comptes[n[1] % len(comptes)]
        try:
            if q == "ajouter":
                b.add(a["genre"], n[2], a["categorie"], a["texte"], a["jour"], account=c)
            elif q == "corriger":
                b.update_operation(pris(b.operations, n[3]), a["genre"], n[2], a["categorie"], a["texte"], a["jour"], c)
            elif q == "supprimer":
                b.remove(pris(b.operations, n[3]))
            elif q == "supprimer virement":
                b.remove(pris(b.transfers, n[3]))
            elif q == "virer":
                b.transfer(c, c2, n[2], "", a["texte"])
            elif q == "corriger virement":
                b.update_transfer(pris(b.transfers, n[3]), c, c2, n[2], a["texte"])
            elif q == "compte":
                b.add_account(a["texte"], n[2])
            elif q == "corriger compte":
                b.update_account(c, a["texte"], -n[2])
            elif q == "supprimer compte":
                b.remove_account(c)
            elif q == "fixe":
                b.add_recurring(a["texte"], n[2], a["genre"], a["categorie"], n[3], "", c)
            elif q == "arreter":
                b.stop_recurring(pris(b.recurring, n[3]))
            elif q == "appliquer":
                b.apply_recurring()
            elif q == "objectif":
                b.add_goal(a["texte"], n[2], a["limite"], n[3])
            elif q == "verser":
                b.deposit(pris(b.goals, n[3]), n[2])
            elif q == "retirer":
                b.withdraw(pris(b.goals, n[3]), n[2] % 9000)
            elif q == "supprimer objectif":
                b.remove_goal(pris(b.goals, n[3]))
            elif q == "budget":
                b.budgets[a["categorie"]] = n[2]
            elif q == "dernier":
                b.last_account = c
            else:
                raise RuntimeError(q)
            rendu.append(True)
        except ValueError:
            rendu.append(False)
    return rendu


def textes(liste):
    return [[m.parse_amount(t), m.parse_signed(t), m.parse_month(t), m.parse_day(t, 2026)] for t in liste]


def nombres(liste):
    return [[m.euros(n), m.euros(n, sign=True), m.euros_ronds(n), list(m.nice_scale(abs(n)))] for n in liste]


ouverts = {}
for ligne in sys.stdin:
    d = json.loads(ligne)
    q = d["faire"]
    os.environ["SMOKY_BUDGET_TODAY"] = "2026-12-08"
    if q == "creer":
        r = creer(d["dossier"], d["graine"])
    elif q == "ouvrir":
        ouverts[d["nom"]] = m.Budget.load(Path(d["dossier"], "budget.json"))
        r = {}
    elif q == "agir":
        r = agir(ouverts[d["nom"]], d["actions"])
    elif q == "enregistrer":
        ouverts[d["nom"]].save()
        r = {}
    elif q == "calculs":
        r = calculs(m.Budget.load(Path(d["dossier"], "budget.json")))
    elif q == "reecrire":                            # relu puis réécrit par l'ancien modèle
        m.Budget.load(Path(d["dossier"], "budget.json")).save()
        r = {}
    elif q == "textes":
        r = textes(d["liste"])
    elif q == "nombres":
        r = nombres(d["liste"])
    elif q == "parts":
        r = [m.percentages(v) for v in d["liste"]]
    print(json.dumps(r), flush=True)
