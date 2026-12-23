"""SMOKY NAS : interface (Qt Quick, même style que les autres applis SMOKY) et ligne de commande.

    smoky-nas                 ouvre l'appli
    smoky-nas sync            synchronise toutes les paires (utilisé par le minuteur smoky-nas-sync)
"""
from __future__ import annotations

import importlib
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from smoky_nas import core  # noqa: E402



def _qt():
    from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
    from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QIcon
    from PySide6.QtQml import QQmlApplicationEngine
    return locals()


def build_backend():
    q = _qt()
    QObject, Signal, Slot, Property = q["QObject"], q["Signal"], q["Slot"], q["Property"]

    class Nas(QObject):
        changed = Signal()
        busyChanged = Signal()
        messageChanged = Signal()
        _done = Signal(str, "QVariant")          # travail fini dans un fil → retour au fil de l'interface

        def __init__(self):
            super().__init__()
            self._c = core.load_config()
            self._state = core.load_state()
            self._shares: list[str] = []
            self._busy = False
            self._msg = ""
            self._connected = bool(self._c["adresse"] and self._c["utilisateur"])
            self._done.connect(self._finish)

        # ---------------------------------------------------------------- propriétés
        def _get_adresse(self): return self._c["adresse"]
        def _get_user(self): return self._c["utilisateur"]
        def _get_connected(self): return self._connected
        def _get_shares(self): return self._shares
        def _get_busy(self): return self._busy
        def _get_msg(self): return self._msg

        def _get_pairs(self):
            out = []
            for p in self._c["paires"]:
                st = self._state.get(p["id"], {})
                quand = st.get("quand")
                j = core.jours_sans_synchro(p, self._state)
                out.append({**p, "ok": st.get("ok"), "message": st.get("message", "jamais synchronisé"),
                            "retard": j if (j is not None and j >= core.ALERTE_JOURS) else 0,
                            "quand": time.strftime("%d/%m %H:%M", time.localtime(quand)) if quand else "",
                            "nom": Path(p["local"]).name or p["local"]})
            return out

        adresse = Property(str, _get_adresse, notify=changed)
        utilisateur = Property(str, _get_user, notify=changed)
        connecte = Property(bool, _get_connected, notify=changed)
        partages = Property("QVariantList", _get_shares, notify=changed)
        paires = Property("QVariantList", _get_pairs, notify=changed)
        occupe = Property(bool, _get_busy, notify=busyChanged)
        message = Property(str, _get_msg, notify=messageChanged)

        def say(self, m):
            self._msg = m
            self.messageChanged.emit()

        def _run(self, kind, fn):
            if self._busy:
                return
            self._busy = True
            self.busyChanged.emit()

            def work():
                try:
                    res = fn()
                except core.NasError as e:
                    res = e
                except Exception as e:       # jamais « occupé » pour toujours (disque plein, réponse inattendue…)
                    res = core.NasError(f"échec : {e}")
                self._done.emit(kind, res)
            threading.Thread(target=work, daemon=True).start()

        def _finish(self, kind, res):
            self._busy = False
            self.busyChanged.emit()
            if isinstance(res, core.NasError):
                self.say(str(res))
                return
            if kind == "partages":
                self._shares = res
                self._connected = True
                self.say(f"connecté · {len(res)} partage(s)")
            elif kind == "sync":
                self._state = res
                bad = [p for p in self._c["paires"] if not res.get(p["id"], {}).get("ok")]
                self.say("tout est à jour" if not bad else f"{len(bad)} synchro(s) en échec")
            self.changed.emit()

        # ---------------------------------------------------------------- actions
        @Slot(str, str, str)
        def seConnecter(self, adresse, utilisateur, motdepasse):
            adresse, utilisateur = adresse.strip(), utilisateur.strip()
            if not adresse or not utilisateur or not motdepasse:
                self.say("adresse, utilisateur et mot de passe nécessaires")
                return
            c = dict(self._c, adresse=adresse, utilisateur=utilisateur)

            def fn():
                shares = core.list_shares(c, motdepasse)          # vérifie d'abord
                core.secret_set(utilisateur, adresse, motdepasse)  # puis range le secret
                core.save_config(c)
                self._c = c
                return shares
            self._run("partages", fn)

        @Slot()
        def rafraichir(self):
            c = self._c
            self._run("partages", lambda: core.list_shares(c, core.secret_get(c["utilisateur"], c["adresse"])))

        @Slot()
        def oublier(self):
            if self._c["utilisateur"]:
                core.secret_clear(self._c["utilisateur"], self._c["adresse"])
            self._c.update(adresse="", utilisateur="")
            core.save_config(self._c)
            self._connected, self._shares = False, []
            self.say("NAS oublié (mot de passe retiré du trousseau)")
            self.changed.emit()

        @Slot(str, str, str, str)
        def ajouterPaire(self, local, partage, dossier, sens):
            local = local.removeprefix("file://")
            try:
                self._c["paires"].append(core.new_pair(local, partage, dossier, sens))
            except core.NasError as e:
                self.say(str(e))
                return
            core.save_config(self._c)
            self.say("synchro ajoutée")
            self.changed.emit()

        def _get_proposition(self):
            return core.proposition_sauvegarde(self._c) if self._c.get("adresse") else []

        proposition = Property("QVariantList", _get_proposition, notify=changed)

        @Slot(str)
        def sauvegarderDonnees(self, partage):
            if not partage:
                self.say("choisis d'abord un partage du NAS")
                return
            try:
                n = core.ajouter_sauvegarde(self._c, partage)
            except core.NasError as e:
                self.say(str(e))
                return
            core.save_config(self._c)
            self.say(f"{len(n)} sauvegarde(s) ajoutée(s) vers {partage}/SMOKY OS")
            self.changed.emit()

        @Slot(str)
        def retirerPaire(self, pid):
            self._c["paires"] = [p for p in self._c["paires"] if p["id"] != pid]
            core.save_config(self._c)
            self.say("synchro retirée (rien n'est supprimé, ni sur le PC ni sur le NAS)")
            self.changed.emit()

        @Slot()
        def synchroniser(self):
            c = self._c
            self.say("synchronisation…")
            self._run("sync", lambda: core.sync_all(c))

        @Slot()
        def ouvrirFichiers(self):
            try:
                subprocess.Popen(["xdg-open", core.smb_url(self._c)])
            except (core.NasError, OSError) as e:
                self.say(str(e))

        @Slot()
        def ouvrirWeb(self):
            try:
                subprocess.Popen(["xdg-open", core.web_url(self._c)])
            except OSError as e:
                self.say(str(e))

    return Nas


def _smoky_ui(module="capture"):
    """Module partagé smoky_ui.<module> (capture : tests ; assistant : Claude) : dossier smoky-ui voisin, comme le module QML."""
    ici = Path(__file__).resolve().parents[2]
    for d in (os.environ.get("SMOKY_UI_DIR"), ici / "smoky-ui", ici / "lib/smoky-ui", "/usr/lib/smoky-ui"):
        if d and Path(d, "smoky_ui/capture.py").is_file():
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))
            break
    return importlib.import_module("smoky_ui." + module)


def gui() -> int:
    q = _qt()
    QGuiApplication, QFont, QFontDatabase, QIcon = q["QGuiApplication"], q["QFont"], q["QFontDatabase"], q["QIcon"]
    QQmlApplicationEngine, QUrl, QTimer = q["QQmlApplicationEngine"], q["QUrl"], q["QTimer"]
    app = QGuiApplication(sys.argv)
    for f in sorted(Path(os.environ.get("SMOKY_FONTS_DIR", "/usr/share/fonts/smoky")).glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(f))
    # police système choisie dans Helper (« maquette » ou « classique », ~/.config/smoky/police)
    _choix = os.environ.get("SMOKY_POLICE") or ((lambda f: f.read_text().strip() if f.is_file() else "")(
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smoky/police"))
    font = QFont({"classique": "Nunito"}.get(_choix, "Inter"))
    font.setPointSizeF(max(10.0, app.font().pointSizeF()))
    app.setFont(font)
    app.setApplicationName("SMOKY NAS")
    app.setDesktopFileName("smoky-nas")
    app.setWindowIcon(QIcon.fromTheme("smoky-nas"))
    nas = build_backend()()
    engine = QQmlApplicationEngine()
    for d in (os.environ.get("SMOKY_QML_DIR"), "/usr/lib/smoky-ui/qml", str(HERE.parents[1] / "smoky-ui/qml")):
        if d and Path(d, "Smoky/qmldir").exists():
            engine.addImportPath(d)
            break
    logo = os.environ.get("SMOKY_LOGO", "/usr/share/plymouth/themes/smoky/logo.png")
    engine.rootContext().setContextProperty("logoUrl", QUrl.fromLocalFile(logo).toString() if Path(logo).exists() else "")
    engine.rootContext().setContextProperty("nas", nas)
    _smoky_ui("assistant").brancher(engine, "NAS")
    engine.load(QUrl.fromLocalFile(str(HERE / "main.qml")))
    if not engine.rootObjects():
        return 1
    shot = os.environ.get("SMOKY_NAS_SCREENSHOT")
    if shot:
        capture_ui = _smoky_ui()
        capture_ui.tailles(engine.rootObjects()[0], "NAS")

        def capture():
            try:
                capture_ui.capturer(engine.rootObjects()[0], shot)   # défauts puis image
            finally:
                app.quit()
        QTimer.singleShot(int(os.environ.get("SMOKY_NAS_DELAY", "1200")), capture)
    code = app.exec()
    del engine
    return code


def cli(args) -> int:
    if args[0] == "sync":
        c = core.load_config()
        if not c["paires"] or not c["adresse"]:
            return 0                                  # rien à faire : le minuteur reste silencieux
        if core.attendre_sur_batterie(core.load_state()):
            print("SMOKY NAS : sur batterie, prochaine synchro dans moins de 2 h", file=sys.stderr)
            return 0
        try:
            state = core.sync_all(c)
        except core.NasError as e:
            print(f"SMOKY NAS : {e}", file=sys.stderr)
            return 1
        if core.prevenir(c, state):
            core.save_state(state)
        bad = [p for p in c["paires"] if not state.get(p["id"], {}).get("ok")]
        for p in bad:
            print(f"SMOKY NAS : échec {p['local']} → {p['partage']}/{p['dossier']} : "
                  f"{state[p['id']].get('message')}", file=sys.stderr)
        return 1 if bad else 0
    print("usage : smoky-nas [sync]", file=sys.stderr)
    return 2


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    return cli(args) if args else gui()


if __name__ == "__main__":
    sys.exit(main())
