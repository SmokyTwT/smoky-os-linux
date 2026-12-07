// SMOKY OS v0.8 : panneaux de bureau de la maquette + pastille Mode SMOKY.
// Exécuté une seule fois par utilisateur (Plasma retient le nom du script).
//   - ajoute « Énergie » et « Aujourd'hui » sur le bureau de l'écran principal s'ils n'y sont pas ;
//   - remet la pastille Mode SMOKY dans la barre du haut, juste avant les icônes système.
(function () {
    function aWidget(cont, type) {
        var ws = cont.widgets();
        for (var i = 0; i < ws.length; i++) if (ws[i].type === type) return true;
        return false;
    }
    try {
        var bureau = desktopForScreen(0) || desktops()[0];
        if (bureau) {
            var u = gridUnit;
            if (!aWidget(bureau, "org.smoky.energie"))
                bureau.addWidget("org.smoky.energie", 2 * u, 4 * u, 20 * u, 24 * u);
            if (!aWidget(bureau, "org.smoky.aujourdhui"))
                bureau.addWidget("org.smoky.aujourdhui", 2 * u, 29 * u, 20 * u, 15 * u);
        }
    } catch (e) {
        print("SMOKY : widgets du bureau non ajoutés : " + e);
    }

    try {
        var ps = panels();
        for (var i = 0; i < ps.length; i++) {
            var p = ps[i];
            if (p.location !== "top" || aWidget(p, "org.smoky.mode")) continue;
            var pastille = p.addWidget("org.smoky.mode");
            // la placer avant la zone de notification (ordre stocké dans AppletOrder)
            var ws = p.widgets(), tray = null;
            for (var j = 0; j < ws.length; j++) if (ws[j].type === "org.kde.plasma.systemtray") tray = ws[j];
            if (pastille && tray) {
                var ids = [];
                for (j = 0; j < ws.length; j++) if (ws[j].id !== pastille.id) ids.push(ws[j].id);
                ids.splice(ids.indexOf(tray.id), 0, pastille.id);
                p.currentConfigGroup = ["General"];
                p.writeConfig("AppletOrder", ids.join(";"));
                p.reloadConfig();
            }
            break;
        }
    } catch (e) {
        print("SMOKY : pastille non ajoutée : " + e);
    }
})();
