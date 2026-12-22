"""Recherche SMOKY — greffon de KRunner et du menu, par D-Bus (interface org.kde.krunner1).

Lancé par D-Bus à la première question, arrêté seul après 60 s sans question. N'écrit rien sur le disque et ne note
jamais le texte cherché. Interface : github.com/KDE/krunner, src/data/org.kde.krunner1.xml et src/dbusrunner.cpp.
"""

from __future__ import annotations

import os
import sys

from gi.repository import Gio, GLib

from smoky_ui.ouvrir import lire

from .index import LETTRES_MINI, Index

NOM = "org.smoky.recherche"
CHEMIN = "/runner"
INTERFACE = """<node><interface name="org.kde.krunner1">
<method name="Match"><arg name="query" type="s" direction="in"/><arg name="matches" type="a(sssida{sv})" direction="out"/></method>
<method name="Run"><arg name="matchId" type="s" direction="in"/><arg name="actionId" type="s" direction="in"/></method>
<method name="Actions"><arg name="matches" type="a(sss)" direction="out"/></method>
<method name="Config"><arg name="config" type="a{sv}" direction="out"/></method>
<method name="SetActivationToken"><arg name="token" type="s" direction="in"/></method>
<method name="Teardown"/>
</interface></node>"""

# Début de l'identifiant d'un résultat → appli à ouvrir, et genre de l'élément pour son option --ouvrir. Rien d'autre
# ne peut être lancé, et l'élément n'est transmis que s'il a exactement l'une des formes de smoky_ui.ouvrir.
APPLIS = {"cahier": ("smoky-notes", "cahier"), "formule": ("smoky-notes", "cahier"), "cours": ("smoky-planner", "seance"),
          "devoir": ("smoky-planner", "devoir"), "moodle": ("smoky-campus", "cours"), "echeance": ("smoky-campus", "echeance"),
          "activite": ("smoky-campus", "activite"), "reglage": ("smoky-helper", "")}


def cible(ident):
    """« formule:Maths:3:0 » → ("smoky-notes", ["--ouvrir", "cahier:Maths:3"]) ; (None, []) si rien n'est à ouvrir."""
    sorte, _, reste = ident.partition(":")
    appli, genre = APPLIS.get(sorte, (None, ""))
    if sorte == "formule":
        reste = reste.rpartition(":")[0]            # page seulement : le rang de la formule ne sert qu'à KRunner
    element = f"{genre}:{reste}" if genre else reste
    return appli, ["--ouvrir", element] if appli and lire(element) else []


def en_variant(resultats):
    """Résultats → a(sssida{sv}) : identifiant, texte, icône, importance de la catégorie (0 à 100), pertinence (0 à 1),
    propriétés. À importance égale KRunner garde ses propres catégories devant : une appli reste en tête."""
    vus, out = {}, []
    for r in resultats:
        rang = vus[r.categorie] = vus.get(r.categorie, -1) + 1
        out.append((r.ident, r.texte, r.icone, 70 if r.note >= 0.95 else 50, max(0.01, r.note - rang / 1000), {
            "subtext": GLib.Variant("s", r.detail), "category": GLib.Variant("s", r.categorie),
            "actions": GLib.Variant("as", [])}))
    return GLib.Variant("(a(sssida{sv}))", (out,))


class Service:
    def __init__(self, bus, boucle, repos=60):
        self.bus, self.boucle, self.repos = bus, boucle, repos
        self.index, self.jeton = Index(), ""
        self.minuteur = self.nom = self.fond = 0
        self.appels = 0
        bus.register_object(CHEMIN, Gio.DBusNodeInfo.new_for_xml(INTERFACE).interfaces[0], self.appel, None, None)
        self.nom = Gio.bus_own_name_on_connection(bus, NOM, Gio.BusNameOwnerFlags.DO_NOT_QUEUE, None,
                                                  lambda *_: boucle.quit())     # déjà lancé, ou bus fermé
        self.reveiller()

    # -- arrêt automatique
    def reveiller(self):
        self.appels += 1
        if self.minuteur:
            GLib.source_remove(self.minuteur)
        self.minuteur = GLib.timeout_add_seconds(self.repos, self.s_endormir) if self.nom else 0

    def s_endormir(self):
        """Le nom est rendu d'abord : une question arrivée entre-temps reçoit sa réponse, la suivante relance le service."""
        self.minuteur = 0
        Gio.bus_unown_name(self.nom)
        self.nom = 0
        GLib.timeout_add(200, self.finir, self.appels)
        return GLib.SOURCE_REMOVE

    def finir(self, appels):
        if appels != self.appels:
            GLib.timeout_add(200, self.finir, self.appels)
        else:
            self.boucle.quit()
        return GLib.SOURCE_REMOVE

    # -- D-Bus
    def appel(self, _bus, _de, _chemin, _interface, methode, parametres, retour):
        self.reveiller()
        try:
            retour.return_value(getattr(self, "d_" + methode)(*parametres.unpack()))
        except Exception as e:          # ni la question ni la trace dans le journal
            print(f"recherche : {methode} en erreur ({type(e).__name__})", file=sys.stderr)
            retour.return_dbus_error(NOM + ".Erreur", "erreur interne")

    def d_Match(self, requete):
        v = en_variant(self.index.chercher(requete))
        if not self.fond and self.index.notes.completer(0):
            self.fond = GLib.idle_add(self.completer)
        return v

    def completer(self):
        """Clés complètes des formules, par petits morceaux entre deux questions, une seule fois."""
        reste = self.index.notes.completer(20)
        self.fond = self.fond if reste else 0
        return reste

    def d_Actions(self):
        return GLib.Variant("(a(sss))", ([],))

    def d_Config(self):
        return GLib.Variant("(a{sv})", ({"MinLetterCount": GLib.Variant("i", LETTRES_MINI)},))

    def d_SetActivationToken(self, jeton):
        self.jeton = jeton

    def d_Teardown(self):
        self.jeton = ""

    def d_Run(self, ident, action):
        jeton, self.jeton = self.jeton, ""
        appli, options = cible(ident)
        if appli and not action:
            self.lancer(appli, options, jeton)

    # -- lancement
    def lancer(self, appli, options, jeton):
        """L'appli démarre dans sa propre unité systemd (comme depuis le menu) : elle ne dépend pas de ce service, qui
        s'arrête bientôt. Sans systemd-run, ou s'il échoue, elle est lancée directement."""
        commande = [os.path.join(os.environ.get("SMOKY_RECHERCHE_BIN", "/usr/bin"), appli), *options]
        outil = GLib.find_program_in_path("systemd-run")
        if not outil:
            return self.executer(commande, jeton)
        unite = f"app-{appli.replace('-', chr(92) + 'x2d')}@{os.urandom(8).hex()}.service"
        argv = [outil, "--user", "--quiet", "--collect", "--slice=app.slice", f"--unit={unite}", f"--description={appli}"]
        if jeton:                       # la valeur passe par l'environnement, pas par la ligne de commande
            argv.append("--setenv=XDG_ACTIVATION_TOKEN")
        self.executer(argv + commande, jeton, lambda: self.executer(commande, jeton))

    def executer(self, argv, jeton, secours=None):
        lanceur = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE)
        if jeton:
            lanceur.setenv("XDG_ACTIVATION_TOKEN", jeton, True)
        try:
            p = lanceur.spawnv(argv)
        except GLib.Error:
            print(f"recherche : {os.path.basename(argv[0])} ne démarre pas", file=sys.stderr)
            if secours:
                secours()
            return

        def fini(p, res):
            p.wait_finish(res)
            if secours and not p.get_successful():
                secours()
        p.wait_async(None, fini)


def main():
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    boucle = GLib.MainLoop()
    service = Service(bus, boucle, max(1, int(os.environ.get("SMOKY_RECHERCHE_REPOS", "60"))))
    boucle.run()
    del service
    return 0
