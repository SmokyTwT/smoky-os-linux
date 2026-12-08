// SMOKY OS : disposition du bureau, appliquée une seule fois par utilisateur.
//   - en haut : barre fine (lanceur, menu de l'appli, Mode SMOKY, icônes système, heure)
//   - en bas  : dock centré et flottant (applis épinglées + fenêtres ouvertes)
// Sécurité : les anciens panneaux ne sont retirés que si les deux nouveaux ont bien été créés.
// Si l'utilisateur change ensuite sa disposition, Plasma ne relance jamais ce script.
(function () {
    var anciens = panels();
    var barre = null, dock = null;
    try {
        barre = new Panel;
        barre.location = "top";
        barre.height = Math.round(gridUnit * 1.6);

        var lanceur = barre.addWidget("org.kde.plasma.kickoff");
        lanceur.currentConfigGroup = ["General"];
        lanceur.writeConfig("icon", "smoky-helper");
        barre.addWidget("org.kde.plasma.appmenu");
        barre.addWidget("org.kde.plasma.panelspacer");
        barre.addWidget("org.smoky.mode");
        barre.addWidget("org.kde.plasma.systemtray");
        var horloge = barre.addWidget("org.kde.plasma.digitalclock");
        horloge.currentConfigGroup = ["Appearance"];
        horloge.writeConfig("showDate", true);
        horloge.writeConfig("dateFormat", "shortDate");

        dock = new Panel;
        dock.location = "bottom";
        dock.height = Math.round(gridUnit * 3.2);
        dock.lengthMode = "fit";
        dock.alignment = "center";
        dock.floating = true;
        dock.hiding = "dodgewindows";
        var taches = dock.addWidget("org.kde.plasma.icontasks");
        taches.currentConfigGroup = ["General"];
        taches.writeConfig("launchers", [
            "applications:org.kde.dolphin.desktop",
            "applications:org.mozilla.firefox.desktop",
            "applications:smoky-notes.desktop",
            "applications:smoky-planner.desktop",
            "applications:smoky-campus.desktop",
            "applications:smoky-budget.desktop",
            "applications:smoky-helper.desktop",
            "applications:org.kde.konsole.desktop",
            "applications:systemsettings.desktop"
        ]);
        taches.writeConfig("maxStripes", 1);
    } catch (e) {
        print("SMOKY : disposition non appliquée : " + e);
    }

    if (barre && dock && dock.widgetIds.length > 0 && barre.widgetIds.length > 0) {
        for (var i = 0; i < anciens.length; i++) {
            anciens[i].remove();
        }
    } else {
        // Échec : on retire seulement ce qui a été créé, l'ancien bureau reste intact.
        if (barre) barre.remove();
        if (dock) dock.remove();
    }
})();
