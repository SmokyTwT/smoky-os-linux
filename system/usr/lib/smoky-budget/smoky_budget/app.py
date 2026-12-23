"""SMOKY BUDGET — lien entre les données (model.py) et la fenêtre (main.qml)."""

from __future__ import annotations

import importlib
import os
import sys
from datetime import date
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine

from . import model as m

HERE = Path(__file__).resolve().parent
LOGO = Path(os.environ.get("SMOKY_LOGO", "/usr/share/plymouth/themes/smoky/logo.png"))
JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
PERIODES = (6, 12)                    # page Graphiques : nombre de mois montrés


class Backend(QObject):
    changed = Signal()
    messageChanged = Signal()

    def __init__(self, budget: m.Budget):
        super().__init__()
        self.b = budget
        self._month = m.month_key(m.today())
        self._message = ""
        self._filter = ""             # compte affiché dans la liste des opérations du mois ("" : tous)
        self._periode = PERIODES[0]   # page Graphiques : 6 ou 12 mois (choix d'affichage, jamais enregistré)
        if self.b.perdu:
            self._message = "Fichier de budget illisible : il sera gardé à côté, rien n'est effacé."
        if self.b.apply_recurring():
            self._commit()               # disque plein : l'appli s'ouvre quand même et le dit

    # ------------------------------------------------------------ messages
    def _get_message(self):
        return self._message

    message = Property(str, _get_message, notify=messageChanged)

    def say(self, text):
        self._message = text
        self.messageChanged.emit()

    def _commit(self, text=""):
        try:
            self.b.save()
        except OSError as e:
            text = f"Enregistrement impossible : {e}"
        if text:
            self.say(text)
        self.changed.emit()

    # ------------------------------------------------------------ mois affiché
    @Property(str, notify=changed)
    def monthLabel(self):
        label = m.month_label(self._month)
        return label[0].upper() + label[1:]

    @Property(str, notify=changed)
    def monthShort(self):
        """« sept. 2026 » : barre de titre d'une fenêtre étroite."""
        return m.month_short(self._month)

    @Property(bool, notify=changed)
    def isCurrentMonth(self):
        return self._month == m.month_key(m.today())

    @Slot()
    def prevMonth(self):
        self._month = m.shift_month(self._month, -1)
        self.changed.emit()

    @Slot()
    def nextMonth(self):
        self._month = m.shift_month(self._month, 1)
        self.changed.emit()

    @Slot()
    def thisMonth(self):
        self._month = m.month_key(m.today())
        self.changed.emit()

    # ------------------------------------------------------------ données affichées
    @Property("QVariantMap", notify=changed)
    def summary(self):
        s = self.b.summary(self._month)
        cats = [{**c, "spentText": m.euros(c["spent"]), "budgetText": m.euros(c["budget"]) if c["budget"] else ""}
                for c in s["categories"]]
        return {
            "income": m.euros(s["income"]), "expense": m.euros(s["expense"]), "balance": m.euros(s["balance"], sign=True),
            "balanceNegative": s["balance"] < 0, "remaining": m.euros(s["remaining"]), "remainingNegative": s["remaining"] < 0,
            "perDay": m.euros(s["per_day"]), "daysLeft": s["days_left"], "upcoming": m.euros(s["upcoming"]),
            "hasUpcoming": s["upcoming"] > 0, "hasBudget": s["budget"] > 0, "budget": m.euros(s["budget"]),
            "usedRatio": (s["expense"] / s["budget"]) if s["budget"] else 0.0, "categories": cats,
        }

    def _account_name(self, account_id):
        a = self.b.find_account(account_id)
        return a.name if a else m.PRINCIPAL_NOM

    @Property("QVariantList", notify=changed)
    def operations(self):
        """Opérations du mois et virements (couleur « glacier », ni dépense ni revenu), filtrés par compte au besoin."""
        filtre = self._filter if self.b.find_account(self._filter) else None
        plusieurs = len(self.b.accounts) > 1
        lignes = []
        for o in self.b.month_ops(self._month, filtre):
            compte = self._account_name(self.b.account_of(o))
            lignes.append((o.date, o.id, {
                "id": o.id, "label": o.label or o.category, "transfer": False,
                "category": o.category + (f" · {compte}" if plusieurs and filtre is None else ""),
                "color": m.COLORS.get(o.category, "#8E8E96"), "income": o.kind == m.INCOME,
                "amount": m.euros(o.amount if o.kind == m.INCOME else -o.amount, sign=True), "fixed": bool(o.recurring)}))
        for t in self.b.month_transfers(self._month, filtre):
            if filtre is None:
                montant = m.euros(t.amount)                        # sans signe : l'argent reste à toi
            else:
                montant = m.euros(t.amount if t.dest == filtre else -t.amount, sign=True)
            lignes.append((t.date, t.id, {
                "id": t.id, "label": "Virement" + (f" : {t.label}" if t.label else ""), "transfer": True,
                "category": f"{self._account_name(t.source)} → {self._account_name(t.dest)}",
                "color": "", "income": False, "amount": montant, "fixed": False}))
        lignes.sort(key=lambda x: (x[0], x[1]), reverse=True)
        out, last = [], None
        for jour, _, ligne in lignes:
            d = date.fromisoformat(jour)
            ligne["day"] = f"{JOURS[d.weekday()]} {d.day}" if jour != last else ""
            last = jour
            out.append(ligne)
        return out

    @Property("QVariantList", notify=changed)
    def recurring(self):
        plusieurs = len(self.b.accounts) > 1
        return [{"id": r.id, "label": r.label, "day": r.day,
                 "category": r.category + (f" · {self._account_name(self.b.account_of_recurring(r))}" if plusieurs else ""),
                 "income": r.kind == m.INCOME, "color": m.COLORS.get(r.category, "#8E8E96"),
                 "amount": m.euros(r.amount if r.kind == m.INCOME else -r.amount, sign=True)}
                for r in sorted(self.b.active_recurring(), key=lambda r: (r.kind != m.INCOME, r.day))]

    # ------------------------------------------------------------ comptes
    @Property("QVariantList", notify=changed)
    def accounts(self):
        out = []
        for a in self.b.accounts:
            solde = self.b.balance(a.id)
            n, fixes = self.b.account_usage(a.id)
            infos = ["Compte principal"] if a.id == m.PRINCIPAL else []
            infos.append("aucune opération" if n == 0 else f"{n} opération{'s' if n > 1 else ''}")
            if fixes:
                infos.append(f"{fixes} fixe{'s' if fixes > 1 else ''}")
            infos.append("départ\u00a0" + m.euros(a.initial).replace(" €", "\u00a0€"))   # « départ 0,00 € » jamais coupé
            out.append({"id": a.id, "name": a.name, "balance": m.euros(solde), "negative": solde < 0,
                        "principal": a.id == m.PRINCIPAL, "info": " · ".join(infos),
                        "initial": m.euros(a.initial).replace(" €", "") if a.initial else ""})
        return out

    @Property("QVariantMap", notify=changed)
    def accountsTotal(self):
        total = self.b.total_balance()
        return {"total": m.euros(total), "negative": total < 0, "count": len(self.b.accounts)}

    @Property(str, notify=changed)
    def lastAccount(self):
        return self.b.last_account

    @Property(str, notify=changed)
    def accountFilter(self):
        return self._filter if self.b.find_account(self._filter) else ""

    @Slot(str)
    def setAccountFilter(self, account_id):
        self._filter = account_id if self.b.find_account(account_id) else ""
        self.changed.emit()

    @Slot(str, str, result=bool)
    def addAccount(self, name, initial_text):
        initial = m.parse_signed(initial_text)
        if initial is None:
            self.say("Solde de départ illisible : écris par exemple 150 ou -20,50")
            return False
        try:
            a = self.b.add_account(name, initial)
        except ValueError as e:
            self.say("Donne un nom au compte : Livret A, espèces…" if "vide" in str(e)
                     else f"Un compte s'appelle déjà « {' '.join(name.split())} »")
            return False
        self._commit(f"Compte « {a.name} » créé")
        return True

    @Slot(str, str, str, result=bool)
    def updateAccount(self, account_id, name, initial_text):
        initial = m.parse_signed(initial_text)
        if initial is None:
            self.say("Solde de départ illisible : écris par exemple 150 ou -20,50")
            return False
        try:
            a = self.b.update_account(account_id, name, initial)
        except ValueError as e:
            self.say("Le nom du compte ne peut pas être vide" if "vide" in str(e)
                     else f"Un compte s'appelle déjà « {' '.join(name.split())} »")
            return False
        self._commit(f"Compte « {a.name} » enregistré")
        return True

    @Slot(str)
    def removeAccount(self, account_id):
        a = self.b.find_account(account_id)
        if a is None:
            return
        if account_id == m.PRINCIPAL:
            self.say(f"« {a.name} » est le compte principal : il ne se supprime pas")
            return
        n, fixes = self.b.account_usage(account_id)
        if n or fixes:
            reste = [f"{n} opération{'s' if n > 1 else ''}"] if n else []
            if fixes:
                reste.append(f"{fixes} dépense{'s' if fixes > 1 else ''} fixe{'s' if fixes > 1 else ''}")
            quoi = "supprime-les" + (" ou arrête-les" if fixes else "")
            self.say(f"Impossible de supprimer « {a.name} » : il a encore {' et '.join(reste)}, {quoi} d'abord")
            return
        self.b.remove_account(account_id)
        if self._filter == account_id:
            self._filter = ""
        self._commit(f"Compte « {a.name} » supprimé")

    @Slot(str, str, str, str, result=bool)
    def addTransfer(self, source, dest, amount_text, label):
        if source == dest:
            self.say("Choisis deux comptes différents")
            return False
        if self.b.find_account(source) is None or self.b.find_account(dest) is None:
            self.say("Choisis le compte de départ et celui d'arrivée")
            return False
        cents = m.parse_amount(amount_text)
        if cents is None:
            self.say("Montant illisible : écris par exemple 50")
            return False
        self.b.transfer(source, dest, cents, "", label)
        self._commit(f"Virement de {m.euros(cents)} : {self._account_name(source)} → {self._account_name(dest)}")
        return True

    @Property("QVariantList", constant=True)
    def expenseCategories(self):
        return [{"name": n, "color": c} for n, c in m.EXPENSE_CATEGORIES]

    @Property("QVariantList", constant=True)
    def incomeCategories(self):
        return [{"name": n, "color": c} for n, c in m.INCOME_CATEGORIES]

    @Property("QVariantList", notify=changed)
    def budgets(self):
        return [{"name": n, "color": c, "value": m.euros(self.b.budgets[n]).replace(" €", "") if self.b.budgets.get(n) else ""}
                for n, c in m.EXPENSE_CATEGORIES]

    @Property("QVariantList", notify=changed)
    def goals(self):
        out = []
        for g in self.b.sorted_goals():
            s = self.b.goal_status(g)
            fin = m.month_label(g.deadline) if g.deadline else ""
            if s["reached"]:
                avance = s["saved"] - s["target"]
                advice = "Objectif atteint" + (f", avec {m.euros(avance)} d'avance" if avance else "")
            elif s["overdue"]:
                advice = f"Date limite dépassée ({fin}) : il manque encore {m.euros(s['remaining'])}"
            elif s["months_left"] == 1:
                advice = f"Encore {m.euros(s['remaining'])} à mettre de côté d'ici fin {fin}"
            elif g.deadline:
                advice = (f"Encore {m.euros(s['remaining'])} : {m.euros(s['per_month'])} par mois "
                          f"jusqu'à fin {fin} ({s['months_left']} mois)")
            else:
                advice = f"Encore {m.euros(s['remaining'])} à mettre de côté, sans date limite"
            out.append({"id": g.id, "name": g.name, "progress": f"{m.euros(s['saved'])} sur {m.euros(s['target'])}",
                        "percent": f"{s['percent']} %", "ratio": s["ratio"], "reached": s["reached"],
                        "overdue": s["overdue"], "advice": advice, "canWithdraw": s["saved"] > 0})
        return out

    @Property("QVariantMap", notify=changed)
    def goalsSummary(self):
        s = self.b.goals_summary()
        return {"saved": m.euros(s["saved"]), "perMonth": m.euros(s["per_month"]), "count": s["count"],
                "reached": s["reached"]}

    # ------------------------------------------------------------ graphiques (période qui finit au mois affiché)
    @Property(int, notify=changed)
    def periode(self):
        return self._periode

    @Slot(int)
    def setPeriode(self, n):
        self._periode = n if n in PERIODES else PERIODES[0]
        self.changed.emit()

    def _plage(self):
        return f"{m.month_short(m.shift_month(self._month, 1 - self._periode))} – {m.month_short(self._month)}"

    @Property("QVariantMap", notify=changed)
    def evolution(self):
        """Revenus et dépenses mois par mois (barres), graduations de l'axe, et le détail de chaque mois (toucher
        une colonne l'affiche). Hauteurs en fraction du haut de l'échelle : QML n'a qu'à multiplier."""
        mois = self.b.monthly_totals(self._month, self._periode)
        haut, pas = m.nice_scale(max(max(x["income"], x["expense"]) for x in mois))
        colonnes = []
        for i, x in enumerate(mois):
            annee, numero = map(int, x["key"].split("-"))
            nom = m.month_label(x["key"])
            colonnes.append({
                "key": x["key"], "label": m.MOIS_COURTS[numero - 1],
                "year": str(annee) if i == 0 or numero == 1 else "",       # l'année sous le 1er mois et sous janvier
                "long": nom[0].upper() + nom[1:],
                "incomeRatio": x["income"] / haut, "expenseRatio": x["expense"] / haut,
                "income": m.euros(x["income"]), "expense": m.euros(x["expense"]),
                "balance": m.euros(x["balance"], sign=True), "balanceNegative": x["balance"] < 0})
        return {"months": colonnes, "range": self._plage(),
                "ticks": [{"ratio": v / haut, "label": m.euros_ronds(v)} for v in range(0, haut + 1, pas)],
                "empty": not any(x["income"] or x["expense"] for x in mois)}

    @Property("QVariantMap", notify=changed)
    def repartition(self):
        """Dépenses de la période par catégorie : part en pour cent, montant, et fraction pour la barre empilée."""
        cats = self.b.category_breakdown(self._month, self._periode)
        total = sum(c["total"] for c in cats)
        return {"categories": [{"name": c["name"], "color": c["color"], "amount": m.euros(c["total"]),
                                "percent": f"{c['percent']}\u00a0%", "fraction": c["total"] / total} for c in cats],
                "empty": not cats, "range": self._plage(), "total": m.euros(total),
                "average": m.euros(total // self._periode)}

    @Property(str, constant=True)
    def todayIso(self):
        return m.today().isoformat()

    # ------------------------------------------------------------ actions
    @Slot(str, str, str, str, str, str, result=bool)
    def addOperation(self, kind, amount_text, category, label, day, account):
        account = account if self.b.find_account(account) else m.PRINCIPAL
        cents = m.parse_amount(amount_text)
        if cents is None:
            self.say("Montant illisible : écris par exemple 12,50")
            return False
        if not day:
            day = m.today().isoformat() if self.isCurrentMonth else f"{self._month}-01"
        try:
            date.fromisoformat(day)
        except ValueError:
            self.say("Date illisible")
            return False
        self.b.add(kind, cents, category, label, day, account=account)
        self.b.last_account = account
        self._commit(f"{'Revenu' if kind == m.INCOME else 'Dépense'} de {m.euros(cents)} ajouté{'' if kind == m.INCOME else 'e'}")
        return True

    @Slot(str)
    def removeOperation(self, op_id):
        virement = any(t.id == op_id for t in self.b.transfers)
        op = self.b.find_operation(op_id)
        if self.b.remove(op_id):
            self._commit("Virement supprimé" if virement else "Opération supprimée"
                         + (f" : elle ne reviendra pas en {m.month_label(op.date[:7])}" if op and op.recurring else ""))

    # ------------------------------------------------------------ fiche d'une opération ou d'un virement
    @Slot(str, result="QVariantMap")
    def operationDetail(self, op_id):
        """Ce que la fiche affiche pour corriger une opération ou un virement ({} s'il n'existe plus)."""
        o = self.b.find_operation(op_id)
        if o is not None:
            return {"id": o.id, "transfer": False, "income": o.kind == m.INCOME, "category": o.category,
                    "amount": m.euros(o.amount).replace(" €", ""), "label": o.label, "date": m.day_text(o.date),
                    "account": self.b.account_of(o), "fixed": bool(o.recurring)}
        t = self.b.find_transfer(op_id)
        if t is not None:
            d = date.fromisoformat(t.date)
            return {"id": t.id, "transfer": True, "amount": m.euros(t.amount).replace(" €", ""), "label": t.label,
                    "source": t.source, "dest": t.dest, "when": f"le {d.day} {m.MOIS[d.month - 1]} {d.year}"}
        return {}

    @Slot(str, str, str, str, str, str, str, result=bool)
    def updateOperation(self, op_id, kind, amount_text, category, label, date_text, account):
        o = self.b.find_operation(op_id)
        if o is None:
            self.say("Cette opération n'existe plus")
            return False
        cents = m.parse_amount(amount_text)
        if cents is None:
            self.say("Montant illisible : écris par exemple 12,50")
            return False
        day = m.parse_day(date_text, int(o.date[:4]))
        if day is None:
            self.say("Date illisible : écris par exemple 03/12/2026")
            return False
        if o.recurring and day[:7] != o.date[:7]:
            self.say(f"Opération d'une dépense fixe : elle reste en {m.month_label(o.date[:7])}")
            return False
        account = account if self.b.find_account(account) else m.PRINCIPAL
        self.b.update_operation(op_id, kind, cents, category, label, day, account)
        ailleurs = "" if day[:7] == self._month else f" (déplacée en {m.month_label(day[:7])})"
        self._commit(f"{'Revenu' if kind == m.INCOME else 'Dépense'} de {m.euros(cents)} "
                     f"enregistré{'' if kind == m.INCOME else 'e'}{ailleurs}")
        return True

    @Slot(str, str, str, str, str, result=bool)
    def updateTransfer(self, t_id, source, dest, amount_text, label):
        if self.b.find_transfer(t_id) is None:
            self.say("Ce virement n'existe plus")
            return False
        if source == dest:
            self.say("Choisis deux comptes différents")
            return False
        cents = m.parse_amount(amount_text)
        if cents is None:
            self.say("Montant illisible : écris par exemple 50")
            return False
        self.b.update_transfer(t_id, source, dest, cents, label)
        self._commit(f"Virement de {m.euros(cents)} enregistré : {self._account_name(source)} → {self._account_name(dest)}")
        return True

    @Slot(str, str, str, str, int, str, result=bool)
    def addRecurring(self, kind, amount_text, category, label, day, account):
        account = account if self.b.find_account(account) else m.PRINCIPAL
        cents = m.parse_amount(amount_text)
        if cents is None:
            self.say("Montant illisible : écris par exemple 450")
            return False
        self.b.add_recurring(label, cents, kind, category, day, account=account)
        n = self.b.apply_recurring()
        self._commit(f"Ajouté : chaque mois le {day}" + (" (déjà compté ce mois-ci)" if n else ""))
        return True

    @Slot(str)
    def stopRecurring(self, rec_id):
        if self.b.stop_recurring(rec_id):
            self._commit("Arrêté à partir du mois prochain")

    @Slot(str, str)
    def setBudget(self, category, amount_text):
        if not amount_text.strip():
            self.b.budgets.pop(category, None)
        else:
            cents = m.parse_amount(amount_text)
            if cents is None:
                self.say("Montant illisible")
                return
            self.b.budgets[category] = cents
        self._commit()

    @Slot(str, str, str, str, result=bool)
    def addGoal(self, name, target_text, deadline_text, initial_text):
        if not name.strip():
            self.say("Donne un nom à l'objectif : vacances, permis, ordinateur…")
            return False
        target = m.parse_amount(target_text)
        if target is None:
            self.say("Montant visé illisible : écris par exemple 1 200")
            return False
        deadline = ""
        if deadline_text.strip():
            deadline = m.parse_month(deadline_text)
            if deadline is None:
                self.say("Date limite illisible : écris par exemple 2027-06 ou 06/2027")
                return False
        initial = 0
        if initial_text.strip():
            initial = m.parse_amount(initial_text)
            if initial is None:
                self.say("Montant déjà mis de côté illisible : écris par exemple 150")
                return False
        g = self.b.add_goal(name, target, deadline, initial)
        self._commit(f"Objectif « {g.name} » créé : {m.euros(target)}")
        return True

    @Slot(str, str, bool, result=bool)
    def moveGoal(self, goal_id, amount_text, withdraw):
        """Verse (withdraw = false) ou retire de l'argent d'un objectif."""
        cents = m.parse_amount(amount_text)
        if cents is None:
            self.say("Montant illisible : écris par exemple 50")
            return False
        g = self.b.find_goal(goal_id)
        if g is None:
            return False
        if withdraw:
            if cents > g.saved:
                self.say(f"Impossible : il n'y a que {m.euros(g.saved)} de côté pour « {g.name} »")
                return False
            self.b.withdraw(goal_id, cents)
            self._commit(f"{m.euros(cents)} retiré de « {g.name} »")
            return True
        avant = g.saved >= g.target
        self.b.deposit(goal_id, cents)
        atteint = not avant and g.saved >= g.target
        self._commit(f"Objectif « {g.name} » atteint !" if atteint else f"{m.euros(cents)} mis de côté pour « {g.name} »")
        return True

    @Slot(str)
    def removeGoal(self, goal_id):
        g = self.b.find_goal(goal_id)
        if g is not None and self.b.remove_goal(goal_id):
            self._commit(f"Objectif « {g.name} » supprimé")

    @Slot(str, bool, result=str)
    def exportCsv(self, scope, transfers):
        """Exporte le mois affiché (scope « mois ») ou tout (« tout »), virements compris si demandé."""
        key = None if scope == "tout" else self._month
        path = m.export_path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.tmp")       # disque plein : l'export précédent reste entier
            try:
                tmp.write_text(self.b.csv(key, transfers), encoding="utf-8-sig")  # BOM : accents corrects dans Excel
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
        except OSError as e:
            self.say(f"Export impossible : {e}")
            return ""
        self.say(f"Exporté : {path}")
        return str(path)




def single_instance(key):
    """Une seule fenêtre par appli : si elle tourne déjà, on la réveille et on s'arrête.
    Renvoie le serveur local (à brancher sur la fenêtre) ou None si une autre instance a répondu."""
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    if os.environ.get("SMOKY_MULTI_INSTANCE"):      # tests : plusieurs fenêtres autorisées
        return False
    name = f"{key}-{os.getuid()}"
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):
        sock.write(b"show")
        sock.waitForBytesWritten(500)
        sock.disconnectFromServer()
        return None
    QLocalServer.removeServer(name)                 # socket orphelin d'un plantage
    server = QLocalServer()
    server.listen(name)
    return server


def wake_on(server, window):
    """Ramène la fenêtre au premier plan quand une autre instance frappe à la porte."""
    if not server:
        return
    def incoming():
        c = server.nextPendingConnection()
        if c:
            c.waitForReadyRead(300)
            c.close()
        w = window() if callable(window) else window   # fenêtre cherchée au dernier moment
        w.show()
        w.raise_()
        w.requestActivate() if hasattr(w, "requestActivate") else w.activateWindow()
    server.newConnection.connect(incoming)

def _smoky_ui(module="capture"):
    """Module partagé smoky_ui.<module> (capture : tests ; assistant : Claude) : dossier smoky-ui voisin, comme le module QML."""
    ici = Path(__file__).resolve().parents[2]
    for d in (os.environ.get("SMOKY_UI_DIR"), ici / "smoky-ui", ici / "lib/smoky-ui", "/usr/lib/smoky-ui"):
        if d and Path(d, "smoky_ui/capture.py").is_file():
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))
            break
    return importlib.import_module("smoky_ui." + module)


def moteur(backend) -> QQmlApplicationEngine:
    """Charge la fenêtre (main.qml) avec le module QML « Smoky » partagé et le Backend donné. Les tests de la page
    Graphiques s'en servent aussi pour toucher une colonne comme le ferait un doigt."""
    engine = QQmlApplicationEngine()
    # Système de design SMOKY partagé (module QML « Smoky » : jetons + composants)
    for _d in (os.environ.get("SMOKY_QML_DIR"), "/usr/lib/smoky-ui/qml",
               str(Path(__file__).resolve().parents[2] / "smoky-ui/qml"),
               str(Path(__file__).resolve().parents[2] / "lib/smoky-ui/qml")):
        if _d and Path(_d, "Smoky/qmldir").exists():
            engine.addImportPath(_d)
            break
    engine.rootContext().setContextProperty("budget", backend)
    engine.rootContext().setContextProperty("logoUrl", QUrl.fromLocalFile(str(LOGO)) if LOGO.exists() else "")
    _smoky_ui("assistant").brancher(engine, "Budget")
    engine.load(QUrl.fromLocalFile(str(HERE / "main.qml")))
    return engine


def main():
    app = QGuiApplication(sys.argv)
    _server = single_instance("smoky-budget")
    if _server is None:
        return 0
    # Typo SMOKY : Inter (texte) et Unbounded (titres), comme la maquette ; Nunito en « classique »
    from PySide6.QtGui import QFont, QFontDatabase
    for _f in sorted(Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(_f))
    # police système choisie dans Helper (« maquette » ou « classique », ~/.config/smoky/police)
    _choix = os.environ.get("SMOKY_POLICE") or ((lambda f: f.read_text().strip() if f.is_file() else "")(
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky/police"))
    _font = QFont({"classique": "Nunito"}.get(_choix, "Inter"))
    _font.setPointSizeF(max(10.0, app.font().pointSizeF()))
    app.setFont(_font)
    app.setApplicationName("SMOKY BUDGET")
    app.setDesktopFileName("smoky-budget")
    app.setWindowIcon(QIcon.fromTheme("smoky-budget"))
    backend = Backend(m.Budget.load())
    engine = moteur(backend)
    if not engine.rootObjects():
        return 1
    wake_on(_server, lambda: engine.rootObjects()[0])
    shot = os.environ.get("SMOKY_BUDGET_SCREENSHOT")
    if shot:
        capture_ui = _smoky_ui()
        capture_ui.tailles(engine.rootObjects()[0], "BUDGET")

        def grab(root):
            try:
                capture_ui.capturer(root, shot)    # défauts (tronqué, déborde, hors cadre, cible < 44) puis image
            except Exception as e:  # noqa: BLE001 — jamais en silence : le test verrait « rien de coupé »
                print("capture impossible :", e, file=sys.stderr)
            finally:
                app.quit()

        def capture():
            root = engine.rootObjects()[0]
            mois = os.environ.get("SMOKY_BUDGET_MONTH")     # tests : un autre mois que le mois en cours
            if mois:
                backend._month = mois
                backend.changed.emit()
            if os.environ.get("SMOKY_BUDGET_PERIODE"):    # tests : page Graphiques sur 12 mois
                backend.setPeriode(int(os.environ["SMOKY_BUDGET_PERIODE"]))
            fiche = os.environ.get("SMOKY_BUDGET_FICHE")   # tests : fiche d'une opération ouverte (son id, ou « export »)
            if fiche:
                root.setProperty("fiche", fiche)
            page = os.environ.get("SMOKY_BUDGET_PAGE")
            if page:
                root.setProperty("page", page)
            if page or fiche:
                QTimer.singleShot(300, lambda: grab(root))
                return
            grab(root)

        QTimer.singleShot(900, capture)
    code = app.exec()
    del engine
    return code


if __name__ == "__main__":
    sys.exit(main())
