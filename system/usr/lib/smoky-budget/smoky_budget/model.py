"""SMOKY BUDGET — données : opérations, dépenses fixes (récurrentes), budgets par catégorie. Sans interface.

Fichier : ~/.local/share/smoky-budget/budget.json (écrit en entier puis remplacé, avec copie de secours).
Montants en centimes (entiers) : jamais d'erreur d'arrondi. Toujours positifs ; le sens est dans « kind ».
"""

from __future__ import annotations

import calendar
import csv
import io
import json
import os
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path

FORMAT = 1
EXPENSE, INCOME = "depense", "revenu"

# Catégories pensées pour un budget étudiant (nom, couleur)
EXPENSE_CATEGORIES = [
    ("Loyer", "#9FB8FF"), ("Courses", "#6FD3A0"), ("Resto & CROUS", "#F0B46E"), ("Transport", "#7FD6E0"),
    ("Sorties", "#FF8A6B"), ("Abonnements", "#C49BFF"), ("Études", "#E8E8EC"), ("Santé", "#FF9FB8"),
    ("Shopping", "#D8C07A"), ("Autre", "#8E8E96"),
]
INCOME_CATEGORIES = [
    ("Bourse", "#9FB8FF"), ("APL / CAF", "#6FD3A0"), ("Job", "#F0B46E"), ("Parents", "#C49BFF"), ("Autre revenu", "#8E8E96"),
]
COLORS = dict(EXPENSE_CATEGORIES + INCOME_CATEGORIES)
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]


def data_path() -> Path:
    base = os.environ.get("SMOKY_BUDGET_DIR")
    if base:
        return Path(base) / "budget.json"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    return Path(xdg) / "smoky-budget" / "budget.json"


def today() -> date:
    """Date du jour (remplaçable pour les tests : SMOKY_BUDGET_TODAY=2026-12-08)."""
    fake = os.environ.get("SMOKY_BUDGET_TODAY")
    return date.fromisoformat(fake) if fake else date.today()


def parse_amount(text: str) -> int | None:
    """« 12,50 € », « 12.5 », « 1 200 » → centimes. None si illisible ou nul."""
    t = re.sub(r"[\s  €]", "", str(text)).replace(",", ".")
    if not re.fullmatch(r"\d+(\.\d{1,2})?", t):
        return None
    euros, _, cents = t.partition(".")
    value = int(euros) * 100 + int((cents + "00")[:2])
    return value or None


def euros(cents: int, sign: bool = False) -> str:
    """1234567 → « 12 345,67 € » (espace fine insécable pour les milliers)."""
    neg = cents < 0
    e, c = divmod(abs(cents), 100)
    s = f"{e:,}".replace(",", " ") + f",{c:02d} €"
    if neg:
        return "−" + s
    return ("+" if sign and cents > 0 else "") + s


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def month_label(key: str) -> str:
    y, mth = map(int, key.split("-"))
    return f"{MOIS[mth - 1]} {y}"


def shift_month(key: str, n: int) -> str:
    y, mth = map(int, key.split("-"))
    i = y * 12 + (mth - 1) + n
    return f"{i // 12:04d}-{i % 12 + 1:02d}"


@dataclass
class Operation:
    id: str
    date: str                 # « 2026-12-08 »
    amount: int               # centimes, > 0
    kind: str                 # depense | revenu
    category: str
    label: str = ""
    recurring: str = ""       # id de la dépense fixe qui l'a créée


@dataclass
class Recurring:
    id: str
    label: str
    amount: int
    kind: str
    category: str
    day: int = 1              # jour du mois (1 à 28)
    start: str = ""           # premier mois « 2026-09 »
    end: str = ""             # dernier mois (vide = sans fin)


@dataclass
class Budget:
    operations: list = field(default_factory=list)
    recurring: list = field(default_factory=list)
    budgets: dict = field(default_factory=dict)       # catégorie → centimes par mois
    path: Path = field(default_factory=data_path, repr=False)

    # ---------------------------------------------------------------- fichier
    @classmethod
    def load(cls, path: Path | None = None) -> "Budget":
        path = path or data_path()
        b = cls(path=path)
        for candidate in (path, path.with_suffix(".json.bak")):
            try:
                raw = json.loads(candidate.read_text())
                break
            except (OSError, ValueError):
                continue
        else:
            return b
        b.operations = [Operation(**o) for o in raw.get("operations", [])]
        b.recurring = [Recurring(**r) for r in raw.get("recurring", [])]
        b.budgets = {k: int(v) for k, v in raw.get("budgets", {}).items()}
        return b

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"format": FORMAT, "operations": [asdict(o) for o in self.operations],
                "recurring": [asdict(r) for r in self.recurring], "budgets": self.budgets}
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        if self.path.exists():
            os.replace(self.path, self.path.with_suffix(".json.bak"))
        os.replace(tmp, self.path)

    # ---------------------------------------------------------------- opérations
    def add(self, kind: str, amount: int, category: str, label: str = "", day: str = "", recurring: str = "") -> Operation:
        if kind not in (EXPENSE, INCOME) or amount <= 0:
            raise ValueError("opération invalide")
        op = Operation(uuid.uuid4().hex[:12], day or today().isoformat(), amount, kind, category, label.strip(), recurring)
        self.operations.append(op)
        return op

    def remove(self, op_id: str) -> bool:
        n = len(self.operations)
        self.operations = [o for o in self.operations if o.id != op_id]
        return len(self.operations) != n

    def month_ops(self, key: str) -> list:
        return sorted((o for o in self.operations if o.date.startswith(key)), key=lambda o: (o.date, o.id), reverse=True)

    # ---------------------------------------------------------------- dépenses fixes
    def add_recurring(self, label, amount, kind, category, day=1, start="") -> Recurring:
        r = Recurring(uuid.uuid4().hex[:12], label.strip() or category, amount, kind, category,
                      max(1, min(28, int(day))), start or month_key(today()))
        self.recurring.append(r)
        return r

    def stop_recurring(self, rec_id: str) -> bool:
        """Arrête une dépense fixe à partir du mois prochain (les opérations passées restent)."""
        for r in self.recurring:
            if r.id == rec_id:
                r.end = month_key(today())
                return True
        return False

    def apply_recurring(self, until: date | None = None) -> int:
        """Crée les opérations des dépenses fixes échues jusqu'à aujourd'hui (une par mois). Renvoie le nombre créé."""
        until = until or today()
        done = {(o.recurring, o.date[:7]) for o in self.operations if o.recurring}
        created = 0
        for r in self.recurring:
            key = r.start
            while key <= month_key(until) and (not r.end or key <= r.end):
                y, mth = map(int, key.split("-"))
                d = date(y, mth, r.day)
                if d <= until and (r.id, key) not in done:
                    self.add(r.kind, r.amount, r.category, r.label, d.isoformat(), r.id)
                    created += 1
                key = shift_month(key, 1)
        return created

    def active_recurring(self) -> list:
        k = month_key(today())
        return [r for r in self.recurring if not r.end or r.end >= k]

    # ---------------------------------------------------------------- bilan du mois
    def summary(self, key: str) -> dict:
        ops = self.month_ops(key)
        income = sum(o.amount for o in ops if o.kind == INCOME)
        expense = sum(o.amount for o in ops if o.kind == EXPENSE)
        spent = {}
        for o in ops:
            if o.kind == EXPENSE:
                spent[o.category] = spent.get(o.category, 0) + o.amount
        # dépenses fixes pas encore passées ce mois-ci : déjà « réservées »
        upcoming = 0
        if key == month_key(today()):
            done = {o.recurring for o in ops if o.recurring}
            upcoming = sum(r.amount for r in self.active_recurring()
                           if r.kind == EXPENSE and r.id not in done and r.start <= key)
        total_budget = sum(self.budgets.values())
        y, mth = map(int, key.split("-"))
        ndays = calendar.monthrange(y, mth)[1]
        t = today()
        if key == month_key(t):
            days_left = ndays - t.day + 1
        elif key > month_key(t):
            days_left = ndays
        else:
            days_left = 0
        # reste à dépenser : selon le budget s'il existe, sinon selon les revenus du mois
        base = total_budget if total_budget else income
        remaining = base - expense - upcoming
        cats = []
        for name, color in EXPENSE_CATEGORIES:
            s, b = spent.get(name, 0), self.budgets.get(name, 0)
            if s or b:
                cats.append({"name": name, "color": color, "spent": s, "budget": b,
                             "ratio": (s / b) if b else (1.0 if s else 0.0), "over": bool(b and s > b)})
        cats.sort(key=lambda c: -c["spent"])
        return {"income": income, "expense": expense, "balance": income - expense, "upcoming": upcoming,
                "budget": total_budget, "remaining": remaining, "days_left": days_left,
                "per_day": (remaining // days_left) if days_left and remaining > 0 else 0, "categories": cats}

    # ---------------------------------------------------------------- export
    def csv(self, key: str) -> str:
        """Export du mois pour un tableur français (séparateur ; et virgule décimale)."""
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        w.writerow(["Date", "Type", "Catégorie", "Libellé", "Montant (€)"])
        for o in sorted(self.month_ops(key), key=lambda o: o.date):
            value = o.amount if o.kind == INCOME else -o.amount
            w.writerow([o.date, "Revenu" if o.kind == INCOME else "Dépense", o.category, o.label,
                        f"{value / 100:.2f}".replace(".", ",")])
        return buf.getvalue()


def export_path(key: str) -> Path:
    docs = Path.home() / "Documents"
    try:
        out = __import__("subprocess").run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=3)
        if out.returncode == 0 and out.stdout.strip():
            docs = Path(out.stdout.strip())
    except (OSError, Exception):
        pass
    return docs / f"budget-{key}.csv"


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")
