// SMOKY OS v0.15 : remet la pastille Mode SMOKY dans la barre du haut si elle n'y est pas.
// Exécuté une fois par utilisateur. Messages visibles avec :  journalctl --user -b | grep SMOKY
(function () {
    var ps = panels();
    print("SMOKY pastille : " + ps.length + " barre(s)");
    var cible = null;
    for (var i = 0; i < ps.length; i++) {
        var p = ps[i], types = [];
        var ws = p.widgets();
        for (var j = 0; j < ws.length; j++) types.push(ws[j].type);
        print("SMOKY pastille : barre " + i + " position=" + p.location + " : " + types.join(", "));
        if (types.indexOf("org.smoky.mode") >= 0) { print("SMOKY pastille : déjà présente"); return; }
        // la barre du haut ; à défaut, celle qui a la zone de notification sans le dock
        if (p.location === "top") cible = p;
        else if (!cible && types.indexOf("org.kde.plasma.systemtray") >= 0 && types.indexOf("org.kde.plasma.icontasks") < 0) cible = p;
    }
    if (!cible) { print("SMOKY pastille : aucune barre du haut trouvée"); return; }
    var pastille = cible.addWidget("org.smoky.mode");
    if (!pastille) { print("SMOKY pastille : ajout refusé (widget introuvable ?)"); return; }
    var ws2 = cible.widgets(), ids = [], tray = -1;
    for (var k = 0; k < ws2.length; k++) {
        if (ws2[k].id === pastille.id) continue;
        if (ws2[k].type === "org.kde.plasma.systemtray") tray = ids.length;
        ids.push(ws2[k].id);
    }
    ids.splice(tray >= 0 ? tray : ids.length, 0, pastille.id);
    cible.currentConfigGroup = ["General"];
    cible.writeConfig("AppletOrder", ids.join(";"));
    cible.reloadConfig();
    print("SMOKY pastille : ajoutée");
})();
