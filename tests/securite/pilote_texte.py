"""Lancé par test_texte_externe.py (pas un test en soi) : affiche hors écran, dans un processus à part, ce qui n'a pas de
mode capture (composants du module Smoky, widgets Plasma, SMOKY Notes) avec un texte piégé.
    python3 pilote_texte.py composants|widgets|notes|temoin http://127.0.0.1:PORT
"""
import json, os, sys, tempfile, time
from pathlib import Path

ICI = Path(__file__).resolve().parent
QUOI, SERVEUR = sys.argv[1:3]
TEXTES_SMOKY = ("TitleBar { width: 600; title: p('barre-titre'); context: p('barre-contexte') }",
                "Toast { text: p('toast') }", "Chip { text: p('chip') }", "Caption { text: p('caption') }",
                "NavItem { width: 300; text: p('nav'); badge: p('nav-badge') }", "ConfirmButton { text: p('confirmer') }",
                "StatTile { width: 300; label: p('tuile-nom'); value: p('tuile-valeur') }")


def piege(nom):
    return f'<img src="{SERVEUR}/{nom}">{nom}'


def attendre(app, secondes=1.0):
    fin = time.monotonic() + secondes
    while time.monotonic() < fin:
        app.processEvents()
        time.sleep(0.01)


def qml(lignes):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlComponent
    from PySide6.QtQuick import QQuickView
    app = QGuiApplication([])
    v = QQuickView()
    v.engine().addImportPath(os.environ["SMOKY_QML_DIR"])
    c = QQmlComponent(v.engine())
    c.setData(("import QtQuick\nimport Smoky\nItem { width: 700; height: 900\n"
               f"function p(n) {{ return '<img src=\"{SERVEUR}/' + n + '\">' + n }}\n"
               "Column { anchors.fill: parent; spacing: 4\n" + "\n".join(f"Item {{ width: 700; height: 90; {l} }}" for l in lignes)
               + "\n} }").encode(), QUrl())
    racine = c.create()
    if racine is None:
        sys.exit(c.errorString())
    v.setContent(QUrl(), c, racine)
    v.show()
    attendre(app)
    v.grabWindow()
    print("affiché")


def widgets():
    sys.path.insert(0, str(ICI.parent / "plasma"))
    import test_widgets as tw
    for s in tw.PLANNER["sessions"]:
        s.update(title=piege("widget-cours"), room=piege("widget-salle"), kind="CM")
    tw.PLANNER["homework"][0].update(title=piege("widget-devoir"), course=piege("widget-matiere"))
    tw.TOP[0]["name"] = piege("widget-processus")
    tw.GPU["procs"][0]["name"] = piege("widget-processus-gpu")
    tw.GPU["name"] = piege("widget-carte")
    tw.CENTRE["wifi"]["ssid"] = piege("widget-wifi")          # nom choisi par quiconque a un point d'accès à portée
    tw.CENTRE["bt"]["device"] = piege("widget-bluetooth")
    for mode in ("BEAST", "SECTEUR"):
        tw.STATE["mode"] = mode
        for pid, forme in (("aujourdhui", "desktop"), ("centre", "desktop"), ("energie", "desktop"), ("mode", "panel")):
            v, erreurs = tw.load(f"org.smoky.{pid}", forme, 520, 38 if forme == "panel" else 700)
            attendre(tw.app, 0.4)
            v.grabWindow()
    print("affiché")


def notes():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import Qt as QtTexte, QTextDocument
    from PySide6.QtWidgets import QApplication, QLabel
    app = QApplication([])
    d = Path(tempfile.mkdtemp())
    os.environ["SMOKY_NOTES_DIR"] = str(d)
    os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp()
    from smoky_notes import main, model
    from smoky_notes.dialogue_dossiers import DialogueDossiers
    nom = "<b>Cours</b> <a href='http://exemple.fr'>lien</a> <img src=x>"
    nb = model.Notebook.create(nom)
    dossiers = model.Folders.load(nb.path.parent)
    dossiers.place(nb.path, dossiers.create(nom))
    dossiers.save()
    titre = main.ElidedLabel()
    titre.resize(900, 40)
    titre.setFullText(nom)
    dlg = DialogueDossiers(dossiers, nb.path, nom)
    f = main.NotesWindow()
    f.open_notebook(nb.path)
    f.show(); dlg.show()
    attendre(app, 0.5)

    def lu(texte):
        """Ce que montre une infobulle : interprété si Qt y voit du texte riche, tel quel sinon."""
        doc = QTextDocument()
        (doc.setHtml if QtTexte.mightBeRichText(texte) else doc.setPlainText)(texte)
        return doc.toPlainText()

    def riche(lab):
        return lab.textFormat() == Qt.RichText or (lab.textFormat() == Qt.AutoText and QtTexte.mightBeRichText(lab.text()))
    labels = [l for w in (titre, dlg, f) for l in ([w] if isinstance(w, QLabel) else w.findChildren(QLabel))]
    bulles = [titre.toolTip()] + [f.list.item(i).toolTip() for i in range(f.list.count())]
    print(json.dumps({"nom": nom, "labels_riches": [l.text() for l in labels if riche(l)],
                      "avec_nom": sum("<b>Cours" in l.text() for l in labels), "bulles": [lu(b) for b in bulles]}))
    sys.stdout.flush()
    os._exit(0)


{"composants": lambda: qml(TEXTES_SMOKY), "widgets": widgets, "notes": notes,
 "temoin": lambda: qml(["Text { text: p('temoin') }"])}[QUOI]()
