// SMOKY OS v0.92 : barre du haut et dock dans leur état final, en UN seul script (une fois par utilisateur).
// Remplace les 4 scripts empilés depuis la v0.19 (zz-maquette, zzz-barre-chrome, zzzz-barre-maquette-v2, et
// l'ancien contenu de ce fichier, zone v4), qui se succédaient et se réécrivaient les uns les autres.
// Le NOM de ce fichier est gardé exprès : Plasma retient les scripts déjà passés par leur chemin ; un compte où
// la v4 est passée (le Z13) ne le relance donc pas, et sa barre n'est pas touchée. Seul un nouveau compte l'exécute,
// après smoky-disposition.js (ordre alphabétique) ; le résultat est identique aux 4 anciens (test tests/barre).
//   barre : smoky · menu de l'appli · (espace) · [widgets de l'utilisateur] · pastille · zone (Wi-Fi seul) · date · centre
//           38 px ; ancien bouton carré du menu retiré ; date « jeu. 3 déc. 01:42 » en Inter 13 px, poids 500.
//   zone  : Plasma récent la range DANS la barre (le widget systemtray est le conteneur) ; ancien Plasma :
//           conteneur séparé (SystrayContainmentId). KDE Connect se montre aussi sous « kdeconnectd » : caché.
//   dock  : menu des applications (« s ») en premier ; Notes, Planner, Budget, Campus, Fichiers, Navigateur,
//           Terminal, Paramètres ; épingles de l'utilisateur gardées à la suite, Dolphin retiré.
// Messages : journalctl --user -b | grep SMOKY
(function () {
    var BARRE = ["org.smoky.logo", "org.kde.plasma.appmenu", "org.kde.plasma.panelspacer",
                 "org.smoky.mode", "org.kde.plasma.systemtray", "org.kde.plasma.digitalclock", "org.smoky.centre"];
    var DOCK = ["smoky-notes", "smoky-planner", "smoky-budget", "smoky-campus", "smoky-fichiers",
                "org.mozilla.firefox", "org.kde.konsole", "systemsettings"];
    var ZONE_VISIBLES = ["org.kde.plasma.networkmanagement"];
    var ZONE_CACHEES = ["org.kde.plasma.battery", "org.kde.plasma.volume", "org.kde.plasma.brightness",
        "org.kde.plasma.bluetooth", "org.kde.plasma.clipboard", "org.kde.plasma.notifications",
        "org.kde.plasma.devicenotifier", "org.kde.plasma.mediacontroller", "org.kde.plasma.keyboardlayout",
        "org.kde.plasma.keyboardindicator", "org.kde.plasma.manage-inputmethod", "org.kde.kscreen",
        "org.kde.plasma.printmanager", "org.kde.plasma.weather", "org.kde.kdeconnect", "org.kde.plasma.cameraindicator",
        "org.kde.plasma.vault", "kdeconnectd", "KDE Connect Indicator"];

    function find(p, type) {
        var ws = p.widgets();
        for (var i = 0; i < ws.length; i++) if (ws[i].type === type) return ws[i];
        return null;
    }
    function liste(w, cle) {
        return String(w.readConfig(cle, "")).split(",").filter(function (x) { return x !== ""; });
    }

    var ps = panels(), top = null, dock = null;
    for (var i = 0; i < ps.length; i++) {
        if (ps[i].location === "top") top = ps[i];
        if (find(ps[i], "org.kde.plasma.icontasks")) dock = ps[i];
    }

    // 1. dock : menu des applications en premier, applis SMOKY dans l'ordre de la maquette
    if (dock) {
        var taches = find(dock, "org.kde.plasma.icontasks");
        taches.currentConfigGroup = ["General"];
        var cur = liste(taches, "launchers");
        var lanceurs = DOCK.map(function (n) { return "applications:" + n + ".desktop"; });
        for (var j = 0; j < cur.length; j++) {
            if (lanceurs.indexOf(cur[j]) < 0 && cur[j].indexOf("org.kde.dolphin") < 0) lanceurs.push(cur[j]);
        }
        taches.writeConfig("launchers", lanceurs);

        var menu = find(dock, "org.kde.plasma.kickoff") || dock.addWidget("org.kde.plasma.kickoff");
        if (menu) {
            menu.currentConfigGroup = ["General"];
            menu.writeConfig("icon", "start-here");
            var ordreDock = [menu.id], wd = dock.widgets();
            for (var m = 0; m < wd.length; m++) if (wd[m].id !== menu.id) ordreDock.push(wd[m].id);
            dock.currentConfigGroup = ["General"];
            dock.writeConfig("AppletOrder", ordreDock.join(";"));
        }
        print("SMOKY barre : dock réordonné, menu des applications en premier");
    } else {
        print("SMOKY barre : dock introuvable, laissé tel quel");
    }

    if (!top) { print("SMOKY barre : barre du haut introuvable"); return; }

    // 2. barre du haut : widgets de la maquette, dans l'ordre, ceux de l'utilisateur gardés avant la pastille
    try { top.height = 38; } catch (e) { }
    var ancien = find(top, "org.kde.plasma.kickoff");
    if (ancien) ancien.remove();
    var w = {};
    for (var k = 0; k < BARRE.length; k++) {
        w[BARRE[k]] = find(top, BARRE[k]) || top.addWidget(BARRE[k]);
        if (!w[BARRE[k]]) print("SMOKY barre : impossible d'ajouter " + BARRE[k]);
    }
    var ids = [], tous = top.widgets(), connus = {};
    for (var a = 0; a < BARRE.length; a++) if (w[BARRE[a]]) connus[w[BARRE[a]].id] = true;
    for (var b = 0; b < 3; b++) if (w[BARRE[b]]) ids.push(w[BARRE[b]].id);
    for (var c = 0; c < tous.length; c++) if (!connus[tous[c].id]) ids.push(tous[c].id);
    for (var d = 3; d < BARRE.length; d++) if (w[BARRE[d]]) ids.push(w[BARRE[d]].id);
    top.currentConfigGroup = ["General"];
    top.writeConfig("AppletOrder", ids.join(";"));

    // 3. date comme la maquette
    var horloge = w["org.kde.plasma.digitalclock"];
    if (horloge) {
        horloge.currentConfigGroup = ["Appearance"];
        horloge.writeConfig("showDate", true);
        horloge.writeConfig("dateFormat", "custom");
        horloge.writeConfig("customDateFormat", "ddd d MMM");
        horloge.writeConfig("dateDisplayFormat", 1);          // à côté de l'heure
        horloge.writeConfig("showSeconds", 0);
        horloge.writeConfig("use24hFormat", 2);
        horloge.writeConfig("autoFontAndSize", false);       // sinon Plasma grossit et met en gras
        horloge.writeConfig("fontFamily", "Inter");
        horloge.writeConfig("fontWeight", 500);
        horloge.writeConfig("boldText", false);
        horloge.writeConfig("fontSize", 10);                  // 10 pt ≈ 13 px à l'échelle 1,25
    }

    // 4. zone de notification réduite au Wi-Fi (son, luminosité, Bluetooth sont dans le centre de contrôle)
    var zone = w["org.kde.plasma.systemtray"];
    if (zone) {
        var conteneur = null, id = zone.readConfig("SystrayContainmentId");
        if (!id) { zone.currentConfigGroup = ["General"]; id = zone.readConfig("SystrayContainmentId"); }
        if (id) conteneur = desktopById(id);
        var cible = conteneur || zone;
        cible.currentConfigGroup = ["General"];
        cible.writeConfig("shownItems", ZONE_VISIBLES);
        cible.writeConfig("hiddenItems", ZONE_CACHEES);
        cible.writeConfig("showAllItems", false);
        print("SMOKY barre : zone de notification réduite au Wi-Fi (" + (conteneur ? "conteneur " + id : "dans la barre") + ")");
    }
    print("SMOKY barre : barre du haut comme la maquette (" + ids.length + " widgets)");
})();
