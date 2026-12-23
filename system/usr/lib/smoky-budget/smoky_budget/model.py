"""SMOKY BUDGET — données : opérations, dépenses fixes (récurrentes), budgets par catégorie, objectifs d'épargne,
comptes (courant, livret, espèces…) et virements entre comptes. Sans interface.

Fichiers : ~/.local/share/smoky-budget/budget.json et, à côté, epargne.json (objectifs d'épargne), comptes.json
(comptes, compte de chaque opération, virements) et fixes.json (mois supprimés d'une dépense fixe), chacun écrit en entier puis remplacé, avec sa copie de secours
.json.bak. budget.json garde exactement sa forme d'avant les comptes : une ancienne version de Budget (retour arrière
ostree) le relit et le réécrit sans rien perdre ni planter.
Montants en centimes (entiers) : jamais d'erreur d'arrondi. Toujours positifs ; le sens est dans « kind ».
"""

from __future__ import annotations

import calendar
import csv
import fcntl
import io
import json
import os
import re
import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import date, datetime
from pathlib import Path

FORMAT = 1
EXPENSE, INCOME = "depense", "revenu"
PRINCIPAL = "principal"                # le compte par défaut : toujours là, jamais supprimé
PRINCIPAL_NOM = "Compte courant"

# Catégories pensées pour un budget étudiant (nom, couleur)
EXPENSE_CATEGORIES = [
    ("Loyer", "#C8D2E8"), ("Courses", "#6FD3A0"), ("Resto & CROUS", "#F0B46E"), ("Transport", "#7FD6E0"),
    ("Sorties", "#FF8A6B"), ("Abonnements", "#C49BFF"), ("Études", "#E8E8EC"), ("Santé", "#FF9FB8"),
    ("Shopping", "#D8C07A"), ("Autre", "#8E8E96"),
]
INCOME_CATEGORIES = [
    ("Bourse", "#C8D2E8"), ("APL / CAF", "#6FD3A0"), ("Job", "#F0B46E"), ("Parents", "#C49BFF"), ("Autre revenu", "#8E8E96"),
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


def parse_signed(text: str) -> int | None:
    """Comme parse_amount, avec un signe moins facultatif (solde de départ à découvert) ; « 0 » et vide → 0."""
    t = str(text).strip()
    if not t or re.fullmatch(r"[−-]?\s*0+([.,]0{1,2})?\s*€?", t):
        return 0
    neg = t[0] in "-−"
    v = parse_amount(t[1:] if neg else t)
    if v is None:
        return None
    return -v if neg else v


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


MOIS_COURTS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def month_short(key: str) -> str:
    y, mth = map(int, key.split("-"))
    return f"{MOIS_COURTS[mth - 1]} {y}"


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
class Goal:
    """Objectif d'épargne : ce qui est mis de côté est la somme des versements (jamais stocké à part,
    donc jamais incohérent). Un retrait est un versement négatif."""
    id: str
    name: str
    target: int               # centimes visés, > 0
    deadline: str = ""        # dernier mois pour l'atteindre « 2027-06 » (vide = sans date limite)
    created: str = ""         # « 2026-12-08 »
    deposits: list = field(default_factory=list)   # [{"id", "date", "amount"}], montant signé en centimes

    @property
    def saved(self) -> int:
        return max(0, sum(d["amount"] for d in self.deposits))


@dataclass
class Account:
    """Compte (courant, livret, espèces…). Son solde = solde de départ + revenus − dépenses ± virements."""
    id: str
    name: str
    initial: int = 0          # solde de départ en centimes (négatif : découvert)
    created: str = ""         # « 2026-12-08 »


@dataclass
class Transfer:
    """Virement d'un compte à un autre : ni dépense ni revenu (absent des bilans et des budgets ; dans l'export CSV
    seulement sur demande)."""
    id: str
    date: str
    amount: int               # centimes, > 0
    source: str               # id du compte débité
    dest: str                 # id du compte crédité
    label: str = ""


def parse_month(text: str) -> str | None:
    """« 2027-06 », « 2027-6 », « 06/2027 », « 6/2027 » → « 2027-06 ». None si illisible."""
    t = str(text).strip()
    mt = re.fullmatch(r"(\d{4})-(\d{1,2})", t) or re.fullmatch(r"(\d{1,2})/(\d{4})", t)
    if not mt:
        return None
    a, b = mt.groups()
    y, mth = (int(a), int(b)) if len(a) == 4 else (int(b), int(a))
    if not 1 <= mth <= 12 or y < 2000:
        return None
    return f"{y:04d}-{mth:02d}"


def percentages(values: list) -> list:
    """Parts entières en pour cent, dont la somme fait exactement 100 (méthode du plus fort reste) : une répartition
    affichée « 33 % · 33 % · 33 % » ne fait pas 99 %. Liste vide ou total nul → des zéros."""
    total = sum(values)
    if total <= 0:
        return [0] * len(values)
    exacts = [v * 100 / total for v in values]
    parts = [int(e) for e in exacts]
    for i in sorted(range(len(values)), key=lambda i: (-(exacts[i] - parts[i]), i))[:100 - sum(parts)]:
        parts[i] += 1
    return parts


def nice_scale(top: int, steps: int = 4) -> tuple:
    """Échelle d'un graphique en centimes : (haut, pas), le pas étant 1, 2, 2,5 ou 5 × 10ⁿ euros et le haut un
    multiple du pas au moins égal à « top ». Au plus « steps » graduations ; jamais moins de 10 € de haut."""
    top = max(int(top), 1000)
    brut = top / steps
    puissance = 100
    while puissance * 10 <= brut:
        puissance *= 10
    for m in (1, 2, 2.5, 5, 10):
        pas = int(m * puissance)
        if pas * steps >= top:
            break
    return -(-top // pas) * pas, pas


def euros_ronds(cents: int) -> str:
    """Graduation d'axe : 150000 → « 1 500 € », 25050 → « 250,50 € » (centimes seulement s'il y en a)."""
    texte = euros(cents)
    return texte.replace(",00 €", " €")


def months_between(start: str, end: str) -> int:
    """Nombre de mois de « start » à « end », les deux compris (0 si « end » est avant « start »)."""
    y1, m1 = map(int, start.split("-"))
    y2, m2 = map(int, end.split("-"))
    return max(0, (y2 * 12 + m2) - (y1 * 12 + m1) + 1)


def _goal_from(raw: dict) -> Goal:
    """Objectif relu du fichier : clés inconnues ignorées, montants remis en entiers."""
    deposits = [{"id": str(d.get("id") or uuid.uuid4().hex[:12]), "date": str(d.get("date", "")),
                 "amount": int(d["amount"])} for d in raw.get("deposits", [])]
    return Goal(str(raw["id"]), str(raw["name"]), int(raw["target"]), str(raw.get("deadline") or ""),
                str(raw.get("created") or ""), deposits)


def _principal() -> list:
    return [Account(PRINCIPAL, PRINCIPAL_NOM)]


_ABSENT = object()


def fusionner(avant, moi, autre):
    """Deux écritures croisées (deux fenêtres) : ce que j'ai changé depuis `avant`, reporté sur
    ce que l'autre a enregistré. Les listes d'éléments à « id » se fusionnent élément par élément. Le même élément changé
    des deux côtés : le mien ; supprimé d'un côté et changé de l'autre : gardé, jamais perdu."""
    if all(isinstance(x, list) for x in (avant, moi, autre)):
        if not all(isinstance(e, dict) and "id" in e for x in (avant, moi, autre) for e in x):
            return moi
        return list(fusionner(*({e["id"]: e for e in x} for x in (avant, moi, autre))).values())
    if not all(isinstance(x, dict) for x in (avant, moi, autre)):
        return moi
    if "id" in moi:                      # un élément est pris entier (montant et comptes vont ensemble), sauf ses listes
        return {k: fusionner(avant.get(k, []), v, autre.get(k, [])) if isinstance(v, list) else v for k, v in moi.items()}
    out = {}
    for k in {**autre, **moi}:
        a, m, o = (x.get(k, _ABSENT) for x in (avant, moi, autre))
        if m == a or m is _ABSENT and o != a:
            v = o
        elif o == a or o is _ABSENT:
            v = m
        else:
            v = fusionner(type(m)() if a is _ABSENT else a, m, o)
        if v is not _ABSENT:
            out[k] = v
    return out


def _signature(path: Path):
    """De quoi savoir si quelqu'un d'autre a réécrit le fichier ; None s'il n'existe pas."""
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_ino, st.st_size, st.st_mtime_ns


@dataclass
class Budget:
    operations: list = field(default_factory=list)
    recurring: list = field(default_factory=list)
    budgets: dict = field(default_factory=dict)       # catégorie → centimes par mois
    goals: list = field(default_factory=list)         # objectifs d'épargne (clé « goals », absente des anciens fichiers)
    accounts: list = field(default_factory=_principal)  # comptes (comptes.json) ; le compte principal en tête
    op_accounts: dict = field(default_factory=dict)   # id d'opération → id de compte (absente = compte principal)
    rec_accounts: dict = field(default_factory=dict)  # id de dépense fixe → id de compte (absente = compte principal)
    transfers: list = field(default_factory=list)     # virements entre comptes
    last_account: str = PRINCIPAL                     # compte proposé à la prochaine saisie
    skipped: set = field(default_factory=set)         # « id de dépense fixe:2026-12 » supprimés : jamais recréés
    path: Path = field(default_factory=data_path, repr=False)
    abimes: list = field(default_factory=list, repr=False)      # fichiers illisibles à l'ouverture (voir save)
    perdu: bool = field(default=False, repr=False)              # un fichier et sa copie illisibles : à dire à l'ouverture

    _vus: dict = field(default_factory=dict, repr=False)        # fichiers tels qu'on les a lus ou écrits (voir save)
    _base: dict = field(default_factory=dict, repr=False)
    _retirees: set = field(default_factory=set, repr=False)     # opérations supprimées depuis l'ouverture

    # ---------------------------------------------------------------- fichier
    @property
    def goals_path(self) -> Path:
        """Objectifs d'épargne : fichier à part, à côté de budget.json. Une ancienne version de Budget (après un
        retour arrière ostree) réécrit budget.json sans connaître les objectifs : ils ne doivent pas y être."""
        return self.path.with_name("epargne.json")

    @property
    def accounts_path(self) -> Path:
        """Comptes, compte de chaque opération et virements : fichier à part, à côté de budget.json, pour la même
        raison que epargne.json. Une ancienne version ne sait rien des comptes : ce qu'elle ajoute va au principal."""
        return self.path.with_name("comptes.json")

    @property
    def fixed_path(self) -> Path:
        """Mois supprimés d'une dépense fixe : fichier à part, écrit seulement s'il sert (ancienne version : ignoré)."""
        return self.path.with_name("fixes.json")

    def _read(self, path: Path, lire=dict) -> dict | None:
        """Le fichier, ou sa copie de secours .json.bak s'il est absent ou abîmé, passé par « lire » ; None si aucun
        n'est lisible. Un fichier abîmé est noté : save() le met de côté au lieu de l'écraser."""
        abimes = []
        for candidate in (path, path.with_suffix(".json.bak")):
            try:
                raw = json.loads(candidate.read_text())
                if not isinstance(raw, dict):
                    raise ValueError("pas un budget")
                lu = lire(raw)
            except FileNotFoundError:
                continue
            except (OSError, ValueError, TypeError, AttributeError):
                abimes.append(candidate)
                continue
            self.abimes += abimes
            return lu
        self.abimes += abimes
        self.perdu = self.perdu or bool(abimes)
        return None

    @staticmethod
    def _write(path: Path, data: dict):
        """Écriture atomique : fichier temporaire mis sur le disque (fsync : sinon une coupure peut laisser un fichier
        vide sous le bon nom), ancienne version gardée en .json.bak, puis remplacement."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        with open(tmp, "w", opener=lambda p, o: os.open(p, o, 0o600)) as f:      # comptes : lisibles par soi seul
            f.write(json.dumps(data, ensure_ascii=False, indent=1))
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            os.replace(path, path.with_suffix(".json.bak"))
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: Path | None = None) -> "Budget":
        path = path or data_path()
        b = cls(path=path)
        b._vus = b._signatures()

        def lire(raw):
            return raw, cls._operations(raw)
        raw, _ = b._read(path, lire) or ({}, None)
        # epargne.json (ou sa copie) ; sinon migration depuis l'ancienne clé « goals » de budget.json
        epargne = b._read(b.goals_path)
        b._remplir({"budget": raw, "epargne": epargne if epargne is not None else raw,
                    "comptes": b._read(b.accounts_path) or {}, "fixes": b._read(b.fixed_path) or {}})
        b._base = json.loads(json.dumps(b._donnees()))
        return b

    @staticmethod
    def _operations(raw: dict):
        def connu(c, d):         # une clé ajoutée par une version plus récente est ignorée (retour arrière ostree)
            noms = {f.name for f in fields(c)}
            return c(**{k: v for k, v in d.items() if k in noms})
        return ([connu(Operation, o) for o in raw.get("operations", [])], [connu(Recurring, r) for r in raw.get("recurring", [])],
                {k: int(v) for k, v in raw.get("budgets", {}).items()})

    def _remplir(self, lus: dict):
        self.operations, self.recurring, self.budgets = self._operations(lus["budget"])
        self.goals = []
        for g in lus["epargne"].get("goals", []):
            try:
                self.goals.append(_goal_from(g))
            except (KeyError, TypeError, ValueError, AttributeError):
                continue                                  # objectif abîmé : on garde le reste du fichier
        self._load_accounts(lus["comptes"])
        sautees = lus["fixes"].get("sautees")
        self.skipped = {str(x["id"]) for x in sautees if isinstance(x, dict) and x.get("id")} if isinstance(sautees, list) else set()

    def _chemins(self) -> dict:
        return {"epargne": self.goals_path, "comptes": self.accounts_path, "fixes": self.fixed_path, "budget": self.path}

    def _signatures(self) -> dict:
        return {nom: _signature(p) for nom, p in self._chemins().items()}

    def _load_accounts(self, raw: dict):
        """comptes.json relu avec indulgence : un compte, un lien ou un virement abîmé est laissé de côté, le reste
        est gardé ; le compte principal existe toujours (fichier absent = ancien fichier : tout est au principal)."""
        comptes = {}
        for a in raw.get("accounts", []) if isinstance(raw.get("accounts"), list) else []:
            try:
                acc = Account(str(a["id"]), str(a["name"]).strip(), int(a.get("initial") or 0), str(a.get("created") or ""))
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            if acc.id and acc.name and acc.id not in comptes:
                comptes[acc.id] = acc
        principal = comptes.pop(PRINCIPAL, None) or Account(PRINCIPAL, PRINCIPAL_NOM)
        self.accounts = [principal, *comptes.values()]
        ids = {a.id for a in self.accounts}

        def liens(cle):
            d = raw.get(cle)
            return {str(k): str(v) for k, v in d.items() if str(v) in ids} if isinstance(d, dict) else {}
        # un lien vers le compte principal n'est écrit que pour une opération de dépense fixe d'un autre compte,
        # remise au principal (sinon elle suivrait le compte de sa dépense fixe) ; partout ailleurs il est inutile
        self.rec_accounts = {k: v for k, v in liens("recurring").items() if v != PRINCIPAL}
        self.op_accounts = {k: v for k, v in liens("operations").items()
                            if v != PRINCIPAL or self._lien_principal_utile(k)}
        self.transfers = []
        for t in raw.get("transfers", []) if isinstance(raw.get("transfers"), list) else []:
            try:
                tr = Transfer(str(t["id"]), str(t["date"]), int(t["amount"]), str(t["source"]), str(t["dest"]),
                              str(t.get("label") or ""))
                date.fromisoformat(tr.date)
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            if tr.amount > 0 and tr.source in ids and tr.dest in ids and tr.source != tr.dest:
                self.transfers.append(tr)
        last = str(raw.get("last") or PRINCIPAL)
        self.last_account = last if last in ids else PRINCIPAL

    def _donnees(self) -> dict:
        """Le contenu des fichiers, dans l'ordre d'écriture."""
        # le lien d'une opération qu'on vient de supprimer n'est oublié qu'à la session suivante : une coupure entre
        # comptes.json et budget.json laissait sinon l'opération, mais plus son compte
        gardes = {o.id for o in self.operations} | self._retirees
        return {
            # epargne.json d'abord : une migration depuis budget.json n'efface « goals » qu'une fois les objectifs à l'abri
            "epargne": {"format": FORMAT, "goals": [asdict(g) for g in self.goals]},
            # comptes.json avant budget.json : une opération enregistrée a déjà son compte
            "comptes": {
                "format": FORMAT, "accounts": [asdict(a) for a in self.accounts],
                "operations": {k: v for k, v in self.op_accounts.items()
                               if (v != PRINCIPAL or self._lien_principal_utile(k)) and (k in gardes or self.perdu)},
                "recurring": {k: v for k, v in self.rec_accounts.items() if v != PRINCIPAL},
                "transfers": [asdict(t) for t in self.transfers], "last": self.last_account},
            "fixes": {"format": FORMAT, "sautees": [{"id": x} for x in sorted(self.skipped)]},
            "budget": {"format": FORMAT, "operations": [asdict(o) for o in self.operations],
                       "recurring": [asdict(r) for r in self.recurring], "budgets": self.budgets}}

    def _reprendre(self):
        """Une autre fenêtre a enregistré depuis notre lecture : on reporte nos changements sur sa version, au lieu
        d'effacer les siens. Un fichier devenu illisible est mis de côté par save, et notre version reste."""
        for nom, p in self._chemins().items():
            if _signature(p) in (None, self._vus.get(nom)):
                continue
            try:
                raw = json.loads(p.read_text())
                if not isinstance(raw, dict):
                    raise ValueError("pas un budget")
                if nom == "budget":
                    self._operations(raw)
            except (OSError, ValueError, TypeError, AttributeError):
                self.abimes.append(p)
        if self.abimes or any(_signature(p) is None and self._vus.get(nom) for nom, p in self._chemins().items()):
            return
        autre = Budget.load(self.path)
        moi, lui = self._donnees(), autre._donnees()
        tout = {nom: fusionner(self._base.get(nom, {}), moi[nom], lui[nom]) for nom in moi}
        # une opération que l'autre a supprimée et que j'ai corrigée revient avec son compte
        chez_lui = {o.id for o in autre.operations}
        tout["comptes"]["operations"].update({k: v for k, v in moi["comptes"]["operations"].items() if k not in chez_lui})
        self._remplir(tout)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path.with_suffix(".lock"), "w", opener=lambda p, o: os.open(p, o, 0o600)) as verrou:
            fcntl.flock(verrou, fcntl.LOCK_EX)           # une seule fenêtre écrit à la fois
            if self._signatures() != self._vus:
                self._reprendre()
            for f in self.abimes:    # illisibles : gardés à côté, jamais écrasés ni pris pour la bonne copie
                if f.exists():
                    os.replace(f, f.with_name(f"{f.name}.abime-{datetime.now():%Y%m%d-%H%M%S}"))
            self.abimes = []
            donnees = self._donnees()
            for nom, p in self._chemins().items():
                if nom != "fixes" or self.skipped or p.exists():
                    self._write(p, donnees[nom])
            self._vus, self._base = self._signatures(), json.loads(json.dumps(donnees))

    # ---------------------------------------------------------------- opérations
    def add(self, kind: str, amount: int, category: str, label: str = "", day: str = "", recurring: str = "",
            account: str = PRINCIPAL, op_id: str = "") -> Operation:
        if kind not in (EXPENSE, INCOME) or amount <= 0 or self.find_account(account) is None:
            raise ValueError("opération invalide")
        op = Operation(op_id or uuid.uuid4().hex[:12], day or today().isoformat(), amount, kind, category, label.strip(), recurring)
        self.operations.append(op)
        if account != PRINCIPAL:
            self.op_accounts[op.id] = account
        return op

    def _lien_principal_utile(self, op_id: str) -> bool:
        """Vrai si l'opération vient d'une dépense fixe rattachée à un autre compte que le principal."""
        op = self.find_operation(op_id)
        return bool(op and op.recurring and self.rec_accounts.get(op.recurring, PRINCIPAL) != PRINCIPAL)

    def find_operation(self, op_id: str) -> Operation | None:
        return next((o for o in self.operations if o.id == op_id), None)

    def find_transfer(self, t_id: str) -> Transfer | None:
        return next((t for t in self.transfers if t.id == t_id), None)

    def update_operation(self, op_id: str, kind: str, amount: int, category: str, label: str, day: str,
                         account: str) -> Operation:
        """Corrige une opération : sens, montant, catégorie, libellé, date et compte. Seules ses clés de toujours
        changent dans budget.json, et le compte va dans comptes.json : une ancienne version la relit telle quelle.
        Une opération créée par une dépense fixe reste dans son mois (sinon la dépense fixe la recréerait)."""
        op = self.find_operation(op_id)
        if op is None:
            raise ValueError("opération inconnue")
        if kind not in (EXPENSE, INCOME) or amount <= 0 or not category or self.find_account(account) is None:
            raise ValueError("opération invalide")
        date.fromisoformat(day)                                       # ValueError si la date est illisible
        if op.recurring and day[:7] != op.date[:7]:
            raise ValueError("une opération fixe reste dans son mois")
        op.kind, op.amount, op.category, op.label, op.date = kind, amount, category, label.strip(), day
        if account == PRINCIPAL and not self._lien_principal_utile(op_id):
            self.op_accounts.pop(op_id, None)
        else:
            self.op_accounts[op_id] = account
        return op

    def update_transfer(self, t_id: str, source: str, dest: str, amount: int, label: str) -> Transfer:
        """Corrige un virement : comptes de départ et d'arrivée, montant, libellé (sa date ne change pas)."""
        t = self.find_transfer(t_id)
        if t is None:
            raise ValueError("virement inconnu")
        if (amount <= 0 or source == dest or self.find_account(source) is None
                or self.find_account(dest) is None):
            raise ValueError("virement invalide")
        t.source, t.dest, t.amount, t.label = source, dest, amount, label.strip()
        return t

    def remove(self, op_id: str) -> bool:
        """Supprime une opération ou un virement. Celle d'une dépense fixe n'est plus recréée pour ce mois-là."""
        op = self.find_operation(op_id)
        self._retirees.add(op_id)
        if op and op.recurring:
            self.skipped.add(f"{op.recurring}:{op.date[:7]}")
        n = len(self.operations) + len(self.transfers)
        self.operations = [o for o in self.operations if o.id != op_id]
        self.transfers = [t for t in self.transfers if t.id != op_id]
        return len(self.operations) + len(self.transfers) != n

    def account_of(self, op: Operation) -> str:
        """Compte d'une opération : son lien dans comptes.json ; sinon, pour une opération de dépense fixe créée par une
        ancienne version (retour arrière), le compte de la dépense fixe ; sinon le compte principal."""
        acc = self.op_accounts.get(op.id)
        if acc is None and op.recurring:
            acc = self.rec_accounts.get(op.recurring)
        return acc if acc and self.find_account(acc) is not None else PRINCIPAL

    def account_of_recurring(self, r: Recurring) -> str:
        acc = self.rec_accounts.get(r.id, PRINCIPAL)
        return acc if self.find_account(acc) is not None else PRINCIPAL

    def month_ops(self, key: str, account: str | None = None) -> list:
        """Opérations du mois (les plus récentes d'abord) ; « account » : celles de ce compte seulement."""
        return sorted((o for o in self.operations if o.date.startswith(key)
                       and (account is None or self.account_of(o) == account)),
                      key=lambda o: (o.date, o.id), reverse=True)

    def month_transfers(self, key: str, account: str | None = None) -> list:
        return sorted((t for t in self.transfers if t.date.startswith(key)
                       and (account is None or account in (t.source, t.dest))),
                      key=lambda t: (t.date, t.id), reverse=True)

    # ---------------------------------------------------------------- comptes
    def find_account(self, account_id: str) -> Account | None:
        return next((a for a in self.accounts if a.id == account_id), None)

    def _check_name(self, name: str, sauf: str = "") -> str:
        name = " ".join(str(name).split())
        if not name:
            raise ValueError("nom de compte vide")
        if any(a.name.casefold() == name.casefold() and a.id != sauf for a in self.accounts):
            raise ValueError("un compte porte déjà ce nom")
        return name

    def add_account(self, name: str, initial: int = 0) -> Account:
        acc = Account(uuid.uuid4().hex[:12], self._check_name(name), int(initial), today().isoformat())
        self.accounts.append(acc)
        return acc

    def update_account(self, account_id: str, name: str, initial: int) -> Account:
        """Renomme un compte et corrige son solde de départ."""
        acc = self.find_account(account_id)
        if acc is None:
            raise ValueError("compte inconnu")
        acc.name = self._check_name(name, account_id)
        acc.initial = int(initial)
        return acc

    def account_usage(self, account_id: str) -> tuple:
        """(opérations et virements, dépenses fixes encore actives) rattachés à ce compte. Une dépense fixe arrêtée
        ne compte plus à partir du mois suivant : ses opérations passées, elles, comptent tant qu'elles existent."""
        ops = (sum(1 for o in self.operations if self.account_of(o) == account_id)
               + sum(1 for t in self.transfers if account_id in (t.source, t.dest)))
        return ops, sum(1 for r in self.active_recurring() if self.account_of_recurring(r) == account_id)

    def remove_account(self, account_id: str) -> bool:
        """Supprime un compte vide. Refusé (ValueError) pour le compte principal ou un compte qui sert encore :
        on ne fait jamais disparaître de l'argent en silence."""
        if account_id == PRINCIPAL:
            raise ValueError("le compte principal ne se supprime pas")
        if self.find_account(account_id) is None:
            return False
        if any(self.account_usage(account_id)):
            raise ValueError("compte encore utilisé")
        self.accounts = [a for a in self.accounts if a.id != account_id]
        self.op_accounts = {k: v for k, v in self.op_accounts.items() if v != account_id}    # liens orphelins
        self.rec_accounts = {k: v for k, v in self.rec_accounts.items() if v != account_id}
        if self.last_account == account_id:
            self.last_account = PRINCIPAL
        return True

    def transfer(self, source: str, dest: str, amount: int, day: str = "", label: str = "") -> Transfer:
        if (amount <= 0 or source == dest or self.find_account(source) is None
                or self.find_account(dest) is None):
            raise ValueError("virement invalide")
        t = Transfer(uuid.uuid4().hex[:12], day or today().isoformat(), amount, source, dest, label.strip())
        self.transfers.append(t)
        return t

    def balance(self, account_id: str, until: date | None = None) -> int:
        """Solde du compte à la date « until » (aujourd'hui par défaut) : les opérations datées après n'y sont pas."""
        acc = self.find_account(account_id)
        if acc is None:
            raise ValueError("compte inconnu")
        fin = (until or today()).isoformat()
        total = acc.initial
        for o in self.operations:
            if o.date <= fin and self.account_of(o) == account_id:
                total += o.amount if o.kind == INCOME else -o.amount
        for t in self.transfers:
            if t.date <= fin:
                total += (t.amount if t.dest == account_id else 0) - (t.amount if t.source == account_id else 0)
        return total

    def total_balance(self, until: date | None = None) -> int:
        """Somme des soldes : les virements s'y annulent."""
        return sum(self.balance(a.id, until) for a in self.accounts)

    # ---------------------------------------------------------------- dépenses fixes
    def add_recurring(self, label, amount, kind, category, day=1, start="", account=PRINCIPAL) -> Recurring:
        if self.find_account(account) is None:
            raise ValueError("compte inconnu")
        r = Recurring(uuid.uuid4().hex[:12], label.strip() or category, amount, kind, category,
                      max(1, min(28, int(day))), start or month_key(today()))
        self.recurring.append(r)
        if account != PRINCIPAL:
            self.rec_accounts[r.id] = account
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
        # horloge fausse (« 2099 ») : plus de deux ans d'un coup, on attend une date croyable au lieu de tout remplir
        connus = [r.start for r in self.recurring] + [o.date[:7] for o in self.operations]
        if connus and month_key(until) > shift_month(max(connus), 24):
            return 0
        for r in self.recurring:
            key = r.start
            while key <= month_key(until) and (not r.end or key <= r.end):
                y, mth = map(int, key.split("-"))
                d = date(y, mth, r.day)
                if d <= until and (r.id, key) not in done and f"{r.id}:{key}" not in self.skipped:
                    # identifiant tiré du mois : créée par deux fenêtres à la fois, c'est la même opération
                    self.add(r.kind, r.amount, r.category, r.label, d.isoformat(), r.id, self.account_of_recurring(r),
                             uuid.uuid5(uuid.NAMESPACE_OID, f"{r.id}:{key}").hex[:12])
                    created += 1
                key = shift_month(key, 1)
        return created

    def active_recurring(self) -> list:
        k = month_key(today())
        return [r for r in self.recurring if not r.end or r.end >= k]

    # ---------------------------------------------------------------- bilan du mois
    def summary(self, key: str) -> dict:
        """Bilan du mois, tous comptes confondus. Les virements n'y sont pas : ni dépense ni revenu."""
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
                           if r.kind == EXPENSE and r.id not in done and r.start <= key and f"{r.id}:{key}" not in self.skipped)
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

    # ---------------------------------------------------------------- objectifs d'épargne
    def add_goal(self, name: str, target: int, deadline: str = "", initial: int = 0) -> Goal:
        """Nouvel objectif ; « initial » = ce qui est déjà mis de côté (premier versement)."""
        name = name.strip()
        if not name or target <= 0 or initial < 0:
            raise ValueError("objectif invalide")
        if deadline:
            key = parse_month(deadline)
            if key is None:
                raise ValueError("date limite illisible")
            deadline = key
        g = Goal(uuid.uuid4().hex[:12], name, target, deadline, today().isoformat())
        if initial:
            self._move(g, initial, "")
        self.goals.append(g)
        return g

    def find_goal(self, goal_id: str) -> Goal | None:
        return next((g for g in self.goals if g.id == goal_id), None)

    def remove_goal(self, goal_id: str) -> bool:
        n = len(self.goals)
        self.goals = [g for g in self.goals if g.id != goal_id]
        return len(self.goals) != n

    def _move(self, g: Goal, amount: int, day: str):
        g.deposits.append({"id": uuid.uuid4().hex[:12], "date": day or today().isoformat(), "amount": amount})

    def deposit(self, goal_id: str, amount: int, day: str = "") -> Goal:
        """Met de l'argent de côté pour un objectif."""
        g = self.find_goal(goal_id)
        if g is None or amount <= 0:
            raise ValueError("versement invalide")
        self._move(g, amount, day)
        return g

    def withdraw(self, goal_id: str, amount: int, day: str = "") -> Goal:
        """Reprend de l'argent d'un objectif : jamais plus que ce qui y est (le total ne devient pas négatif)."""
        g = self.find_goal(goal_id)
        if g is None or amount <= 0:
            raise ValueError("retrait invalide")
        if amount > g.saved:
            raise ValueError("retrait supérieur à ce qui est mis de côté")
        self._move(g, -amount, day)
        return g

    def goal_status(self, g: Goal) -> dict:
        """Progression, reste, mensualité conseillée (arrondie au centime supérieur), atteint, dépassé."""
        saved = g.saved
        remaining = max(0, g.target - saved)
        reached = remaining == 0
        now = month_key(today())
        months_left = months_between(now, g.deadline) if g.deadline else 0
        overdue = bool(g.deadline) and not reached and g.deadline < now
        per_month = -(-remaining // months_left) if months_left and remaining else 0
        return {"saved": saved, "target": g.target, "remaining": remaining,
                "ratio": min(1.0, saved / g.target), "percent": min(100, saved * 100 // g.target),
                "reached": reached, "overdue": overdue, "months_left": months_left, "per_month": per_month}

    def sorted_goals(self) -> list:
        """En cours d'abord (date limite la plus proche en tête, puis sans date), atteints à la fin."""
        def cle(g):
            return (g.saved >= g.target, g.deadline or "9999-99", g.created, g.id)
        return sorted(self.goals, key=cle)

    def goals_summary(self) -> dict:
        st = [self.goal_status(g) for g in self.goals]
        return {"saved": sum(s["saved"] for s in st), "count": len(st),
                "reached": sum(1 for s in st if s["reached"]),
                "per_month": sum(s["per_month"] for s in st if not s["overdue"])}

    # ---------------------------------------------------------------- graphiques (lecture seule)
    def monthly_totals(self, end: str, n: int) -> list:
        """Revenus et dépenses des « n » mois qui finissent en « end » (le plus ancien d'abord), tous comptes
        confondus. Les virements n'y sont pas : ni dépense ni revenu (comme le bilan du mois)."""
        keys = [shift_month(end, i - n + 1) for i in range(n)]
        totals = {k: [0, 0] for k in keys}
        for o in self.operations:
            t = totals.get(o.date[:7])
            if t is not None:
                t[0 if o.kind == INCOME else 1] += o.amount
        return [{"key": k, "income": totals[k][0], "expense": totals[k][1], "balance": totals[k][0] - totals[k][1]}
                for k in keys]

    def category_breakdown(self, end: str, n: int) -> list:
        """Dépenses par catégorie sur les « n » mois qui finissent en « end » : la plus grosse d'abord, avec sa part
        en pour cent (entiers dont la somme fait exactement 100). Une catégorie inconnue (fichier d'une autre version)
        est gardée, couleur de « Autre » : la somme des parts reste celle des dépenses."""
        debut = shift_month(end, 1 - n)
        totals = {}
        for o in self.operations:
            if o.kind == EXPENSE and debut <= o.date[:7] <= end:
                totals[o.category] = totals.get(o.category, 0) + o.amount
        ordre = {name: i for i, (name, _) in enumerate(EXPENSE_CATEGORIES)}
        cats = sorted(totals.items(), key=lambda kv: (-kv[1], ordre.get(kv[0], len(ordre)), kv[0]))
        parts = percentages([v for _, v in cats])
        return [{"name": name, "color": COLORS.get(name, COLORS["Autre"]), "total": v, "percent": p,
                 "share": v / cats[0][1]} for (name, v), p in zip(cats, parts)]

    # ---------------------------------------------------------------- export
    def csv(self, key: str | None = None, transfers: bool = False) -> str:
        """Export pour un tableur français : séparateur ; et virgule décimale (BOM UTF-8 ajouté à l'écriture).
        « key » : un mois (« 2026-12 ») ou None pour tout. Colonnes de la première version dans le même ordre, puis
        « Compte » à la fin. Les virements n'y sont que sur demande, en deux lignes (sortie du compte de départ,
        entrée du compte d'arrivée) dont la somme fait 0 : les totaux de dépenses et revenus ne bougent pas.
        Une cellule de texte qui commencerait par = + - @ est neutralisée (apostrophe devant) : LibreOffice
        n'y voit jamais une formule. Les montants restent des nombres (−12,50 s'écrit -12,50)."""
        def dans(jour):
            return key is None or jour.startswith(key)

        lignes = []
        for o in self.operations:
            if dans(o.date):
                value = o.amount if o.kind == INCOME else -o.amount
                lignes.append((o.date, o.id, 0, "Revenu" if o.kind == INCOME else "Dépense", o.category, o.label,
                               value, self._nom_compte(self.account_of(o))))
        if transfers:
            for t in self.transfers:
                if dans(t.date):
                    note = f" : {t.label}" if t.label else ""
                    lignes.append((t.date, t.id, 1, "Virement", "", f"Virement vers {self._nom_compte(t.dest)}{note}",
                                   -t.amount, self._nom_compte(t.source)))
                    lignes.append((t.date, t.id, 2, "Virement", "", f"Virement de {self._nom_compte(t.source)}{note}",
                                   t.amount, self._nom_compte(t.dest)))
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        w.writerow(["Date", "Type", "Catégorie", "Libellé", "Montant (€)", "Compte"])
        for jour, _, _, genre, categorie, libelle, value, compte in sorted(lignes, key=lambda x: x[:3]):
            w.writerow([jour, genre, cellule(categorie), cellule(libelle), f"{value / 100:.2f}".replace(".", ","),
                        cellule(compte)])
        return buf.getvalue()

    def _nom_compte(self, account_id: str) -> str:
        a = self.find_account(account_id)
        return a.name if a else PRINCIPAL_NOM

def cellule(texte: str) -> str:
    """Texte d'une cellule CSV sans risque de formule : « =SOMME(…) », « +33… », « -5 € resto », « @… » (et une
    tabulation ou un retour chariot en tête) reçoivent une apostrophe devant, comme le recommande l'OWASP."""
    texte = str(texte)
    return "'" + texte if texte[:1] in ("=", "+", "-", "@", "\t", "\r") else texte


def parse_day(text: str, year: int | None = None) -> str | None:
    """« 03/12/2026 », « 3/12/26 », « 3/12 » (année « year ») ou « 2026-12-03 » → « 2026-12-03 ». None si
    illisible ou si le jour n'existe pas (31/02)."""
    t = str(text).strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", t):
            return date.fromisoformat(t).isoformat()
        mt = re.fullmatch(r"(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2}|\d{4}))?", t)
        if not mt:
            return None
        j, mo, a = mt.groups()
        if a is None:
            if year is None:
                return None
            a = year
        a = int(a)
        if a < 100:
            a += 2000
        return date(a, int(mo), int(j)).isoformat()
    except ValueError:
        return None


def day_text(iso: str) -> str:
    """« 2026-12-03 » → « 03/12/2026 » (champ de date de la fiche)."""
    d = date.fromisoformat(iso)
    return f"{d.day:02d}/{d.month:02d}/{d.year:04d}"


def export_path(key: str | None) -> Path:
    docs = Path.home() / "Documents"
    try:
        out = __import__("subprocess").run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=3)
        if out.returncode == 0 and out.stdout.strip():
            docs = Path(out.stdout.strip())
    except (OSError, Exception):
        pass
    return docs / (f"budget-{key}.csv" if key else f"budget-tout-{today().isoformat()}.csv")


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")
