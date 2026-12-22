"""SMOKY BUDGET — lien entre les données (model.py) et la fenêtre (main.qml)."""

from __future__ import annotations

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


class Backend(QObject):
    changed = Signal()
    messageChanged = Signal()

    def __init__(self, budget: m.Budget):
        super().__init__()
        self.b = budget
        self._month = m.month_key(m.today())
        self._message = ""
        if self.b.apply_recurring():
            self.b.save()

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
            self.say(f"Enregistrement impossible : {e}")
            return
        if text:
            self.say(text)
        self.changed.emit()

    # ------------------------------------------------------------ mois affiché
    @Property(str, notify=changed)
    def monthLabel(self):
        label = m.month_label(self._month)
        return label[0].upper() + label[1:]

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

    @Property("QVariantList", notify=changed)
    def operations(self):
        out, last = [], None
        for o in self.b.month_ops(self._month):
            d = date.fromisoformat(o.date)
            head = f"{JOURS[d.weekday()]} {d.day}" if o.date != last else ""
            last = o.date
            out.append({"id": o.id, "day": head, "label": o.label or o.category, "category": o.category,
                        "color": m.COLORS.get(o.category, "#8E8E96"), "income": o.kind == m.INCOME,
                        "amount": m.euros(o.amount if o.kind == m.INCOME else -o.amount, sign=True),
                        "fixed": bool(o.recurring)})
        return out

    @Property("QVariantList", notify=changed)
    def recurring(self):
        return [{"id": r.id, "label": r.label, "category": r.category, "day": r.day,
                 "income": r.kind == m.INCOME, "color": m.COLORS.get(r.category, "#8E8E96"),
                 "amount": m.euros(r.amount if r.kind == m.INCOME else -r.amount, sign=True)}
                for r in sorted(self.b.active_recurring(), key=lambda r: (r.kind != m.INCOME, r.day))]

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

    @Property(str, constant=True)
    def todayIso(self):
        return m.today().isoformat()

    # ------------------------------------------------------------ actions
    @Slot(str, str, str, str, str, result=bool)
    def addOperation(self, kind, amount_text, category, label, day):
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
        self.b.add(kind, cents, category, label, day)
        self._commit(f"{'Revenu' if kind == m.INCOME else 'Dépense'} de {m.euros(cents)} ajouté{'' if kind == m.INCOME else 'e'}")
        return True

    @Slot(str)
    def removeOperation(self, op_id):
        if self.b.remove(op_id):
            self._commit("Opération supprimée")

    @Slot(str, str, str, str, int, result=bool)
    def addRecurring(self, kind, amount_text, category, label, day):
        cents = m.parse_amount(amount_text)
        if cents is None:
            self.say("Montant illisible : écris par exemple 450")
            return False
        self.b.add_recurring(label, cents, kind, category, day)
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

    @Slot(result=str)
    def exportCsv(self):
        path = m.export_path(self._month)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.b.csv(self._month), encoding="utf-8-sig")  # BOM : accents corrects dans Excel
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

def _smoky_ui():
    """Module partagé smoky_ui.capture (mode capture des tests) : dossier smoky-ui voisin, comme le module QML."""
    ici = Path(__file__).resolve().parents[2]
    for d in (os.environ.get("SMOKY_UI_DIR"), ici / "smoky-ui", ici / "lib/smoky-ui", "/usr/lib/smoky-ui"):
        if d and Path(d, "smoky_ui/capture.py").is_file():
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))
            break
    from smoky_ui import capture
    return capture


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
    engine.load(QUrl.fromLocalFile(str(HERE / "main.qml")))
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
            page = os.environ.get("SMOKY_BUDGET_PAGE")
            if page:
                root.setProperty("page", page)
                QTimer.singleShot(300, lambda: grab(root))
                return
            grab(root)

        QTimer.singleShot(900, capture)
    code = app.exec()
    del engine
    return code


if __name__ == "__main__":
    sys.exit(main())
