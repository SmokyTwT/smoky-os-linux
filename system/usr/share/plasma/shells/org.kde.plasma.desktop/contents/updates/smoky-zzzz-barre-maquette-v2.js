// SMOKY OS v0.81 : barre du haut IDENTIQUE à la maquette (docs/maquette/Main.dc.html), une fois par utilisateur.
// Capture du 17 déc. : barre sans logo ni pastille, date en gros et en gras, 7 icônes système.
//   ordre : smoky · menu de l'appli · (espace) · ● SILENT  CPU 46 °C  78 % · 6 h 40 · Wi-Fi · jeu. 3 déc. 01:42 · ⇄
//   - logo et pastille remis s'ils manquent ; ancien bouton carré retiré
//   - zone de notification : seulement le Wi-Fi visible (son, luminosité, Bluetooth dans le centre de contrôle)
//   - date en Inter 13 px, poids 500, format « jeu. 3 déc. 01:42 »
//   - widgets ajoutés par l'utilisateur gardés (avant la pastille)
// Messages : journalctl --user -b | grep SMOKY
(function () {
    function find(p, type) {
        var ws = p.widgets();
        for (var i = 0; i < ws.length; i++) if (ws[i].type === type) return ws[i];
        return null;
    }
    var ps = panels(), top = null;
    for (var i = 0; i < ps.length; i++) if (ps[i].location === "top") top = ps[i];
    if (!top) { print("SMOKY barre v2 : barre du haut introuvable"); return; }
    try { top.height = 38; } catch (e) { }

    var ancien = find(top, "org.kde.plasma.kickoff");
    if (ancien) ancien.remove();
    var voulu = ["org.smoky.logo", "org.kde.plasma.appmenu", "org.kde.plasma.panelspacer",
                 "org.smoky.mode", "org.kde.plasma.systemtray", "org.kde.plasma.digitalclock", "org.smoky.centre"];
    var w = {};
    for (var k = 0; k < voulu.length; k++) {
        w[voulu[k]] = find(top, voulu[k]) || top.addWidget(voulu[k]);
        if (!w[voulu[k]]) print("SMOKY barre v2 : impossible d'ajouter " + voulu[k]);
    }
    // ordre : les 3 premiers, puis les widgets de l'utilisateur, puis la pastille, la zone, l'heure, le centre
    var ids = [], tous = top.widgets(), connus = {};
    for (var a = 0; a < voulu.length; a++) if (w[voulu[a]]) connus[w[voulu[a]].id] = true;
    for (var b = 0; b < 3; b++) if (w[voulu[b]]) ids.push(w[voulu[b]].id);
    for (var c = 0; c < tous.length; c++) if (!connus[tous[c].id]) ids.push(tous[c].id);
    for (var d = 3; d < voulu.length; d++) if (w[voulu[d]]) ids.push(w[voulu[d]].id);
    top.currentConfigGroup = ["General"];
    top.writeConfig("AppletOrder", ids.join(";"));

    var horloge = w["org.kde.plasma.digitalclock"];
    if (horloge) {
        horloge.currentConfigGroup = ["Appearance"];
        horloge.writeConfig("showDate", true);
        horloge.writeConfig("dateFormat", "custom");
        horloge.writeConfig("customDateFormat", "ddd d MMM");
        horloge.writeConfig("dateDisplayFormat", 1);          // à côté de l'heure, comme la maquette
        horloge.writeConfig("showSeconds", 0);
        horloge.writeConfig("use24hFormat", 2);
        horloge.writeConfig("autoFontAndSize", false);       // sinon Plasma grossit et met en gras
        horloge.writeConfig("fontFamily", "Inter");
        horloge.writeConfig("fontWeight", 500);
        horloge.writeConfig("boldText", false);
        horloge.writeConfig("fontSize", 10);                  // 10 pt ≈ 13 px à l'échelle 1,25
    }
    var tray = w["org.kde.plasma.systemtray"];
    if (tray) {
        var cont = desktopById(tray.readConfig("SystrayContainmentId"));
        if (cont) {
            cont.currentConfigGroup = ["General"];
            cont.writeConfig("shownItems", ["org.kde.plasma.networkmanagement"]);
            cont.writeConfig("hiddenItems", ["org.kde.plasma.battery", "org.kde.plasma.volume", "org.kde.plasma.brightness",
                "org.kde.plasma.bluetooth", "org.kde.plasma.clipboard", "org.kde.plasma.notifications",
                "org.kde.plasma.devicenotifier", "org.kde.plasma.mediacontroller", "org.kde.plasma.keyboardlayout",
                "org.kde.plasma.keyboardindicator", "org.kde.plasma.manage-inputmethod", "org.kde.kscreen",
                "org.kde.plasma.printmanager", "org.kde.plasma.weather", "org.kde.kdeconnect", "org.kde.plasma.cameraindicator"]);
            cont.writeConfig("showAllItems", false);
        }
    }
    print("SMOKY barre v2 : barre du haut comme la maquette (" + ids.length + " widgets)");
})();
