// SMOKY OS v0.19 : barre du haut et dock comme la maquette (une fois par utilisateur, après les autres scripts).
//   barre : « smoky » à gauche (bouton du menu), pastille + mesure + batterie, date « jeu. 3 déc. 01:42 »,
//           bouton du centre de contrôle à droite ; la batterie quitte la zone de notification (elle est dans la pastille).
//   dock  : Notes, Planner, Budget, Campus, Fichiers, Navigateur, Terminal, Paramètres.
// Messages : journalctl --user -b | grep SMOKY
(function () {
    function find(p, type) {
        var ws = p.widgets();
        for (var i = 0; i < ws.length; i++) if (ws[i].type === type) return ws[i];
        return null;
    }
    var ps = panels(), top = null, dock = null;
    for (var i = 0; i < ps.length; i++) {
        if (ps[i].location === "top") top = ps[i];
        if (find(ps[i], "org.kde.plasma.icontasks")) dock = ps[i];
    }

    if (top) {
        try { top.height = 38; } catch (e) { }
        var menu = find(top, "org.kde.plasma.kickoff");
        if (menu) {
            menu.currentConfigGroup = ["General"];
            menu.writeConfig("useCustomButtonImage", true);
            menu.writeConfig("customButtonImage", "/usr/share/smoky/barre/smoky.png");
            print("SMOKY maquette : « smoky » dans la barre");
        }
        var clock = find(top, "org.kde.plasma.digitalclock");
        if (clock) {
            clock.currentConfigGroup = ["Appearance"];
            clock.writeConfig("showDate", true);
            clock.writeConfig("dateFormat", "custom");
            clock.writeConfig("customDateFormat", "ddd d MMM");
            clock.writeConfig("dateDisplayFormat", 1);        // à côté de l'heure
            clock.writeConfig("showSeconds", 0);
        }
        var tray = find(top, "org.kde.plasma.systemtray");
        if (tray) {
            var trayCont = desktopById(tray.readConfig("SystrayContainmentId"));
            if (trayCont) {
                trayCont.currentConfigGroup = ["General"];
                var hidden = String(trayCont.readConfig("hiddenItems", "")).split(",").filter(function (x) { return x !== ""; });
                if (hidden.indexOf("org.kde.plasma.battery") < 0) hidden.push("org.kde.plasma.battery");
                trayCont.writeConfig("hiddenItems", hidden);
            }
        }
        if (!find(top, "org.smoky.centre")) {
            top.addWidget("org.smoky.centre");                  // ajouté à la fin : après la date
            print("SMOKY maquette : centre de contrôle ajouté");
        }
    } else {
        print("SMOKY maquette : barre du haut introuvable");
    }

    if (dock) {
        var tasks = find(dock, "org.kde.plasma.icontasks");
        tasks.currentConfigGroup = ["General"];
        var order = ["smoky-notes", "smoky-planner", "smoky-budget", "smoky-campus", "smoky-fichiers",
                     "org.mozilla.firefox", "org.kde.konsole", "systemsettings"];
        var cur = String(tasks.readConfig("launchers", "")).split(",").filter(function (x) { return x !== ""; });
        var out = order.map(function (n) { return "applications:" + n + ".desktop"; });
        for (var j = 0; j < cur.length; j++) {
            if (out.indexOf(cur[j]) < 0 && cur[j].indexOf("org.kde.dolphin") < 0) out.push(cur[j]);   // garder les épingles perso
        }
        tasks.writeConfig("launchers", out);
        print("SMOKY maquette : dock réordonné");
    }
})();
