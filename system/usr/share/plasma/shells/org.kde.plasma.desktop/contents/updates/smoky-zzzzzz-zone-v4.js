// SMOKY OS v0.85 (v4) : zone de notification de la barre du haut réduite au Wi-Fi, comme la maquette, une fois par utilisateur.
// Z13, 18 déc. : Plasma range désormais la zone DANS la barre (le widget systemtray est lui-même le conteneur,
// [Containments][25][Applets][30]) ; il n'y a plus de SystrayContainmentId, donc le script v2 n'avait rien écrit.
// Ici : ancien emplacement s'il existe, sinon le widget lui-même (son groupe General = celui que lit la zone).
// v4 (18 déc.) : KDE Connect s'affiche en icône d'application sous l'identifiant « kdeconnectd », pas sous
// celui du widget : on cache les deux. Relancé une fois pour les comptes où la v3 est déjà passée.
// Messages : journalctl --user -b | grep "SMOKY zone"
(function () {
    var VISIBLES = ["org.kde.plasma.networkmanagement"];
    var CACHEES = ["org.kde.plasma.battery", "org.kde.plasma.volume", "org.kde.plasma.brightness",
        "org.kde.plasma.bluetooth", "org.kde.plasma.clipboard", "org.kde.plasma.notifications",
        "org.kde.plasma.devicenotifier", "org.kde.plasma.mediacontroller", "org.kde.plasma.keyboardlayout",
        "org.kde.plasma.keyboardindicator", "org.kde.plasma.manage-inputmethod", "org.kde.kscreen",
        "org.kde.plasma.printmanager", "org.kde.plasma.weather", "org.kde.kdeconnect", "org.kde.plasma.cameraindicator",
        "org.kde.plasma.vault", "kdeconnectd", "KDE Connect Indicator"];
    function ecrire(cible) {
        cible.currentConfigGroup = ["General"];
        cible.writeConfig("shownItems", VISIBLES);
        cible.writeConfig("hiddenItems", CACHEES);
        cible.writeConfig("showAllItems", false);
    }
    var ps = panels(), n = 0;
    for (var i = 0; i < ps.length; i++) {
        if (ps[i].location !== "top") continue;
        var ws = ps[i].widgets();
        for (var j = 0; j < ws.length; j++) {
            if (ws[j].type !== "org.kde.plasma.systemtray") continue;
            var ancien = null, id = ws[j].readConfig("SystrayContainmentId");
            if (!id) { ws[j].currentConfigGroup = ["General"]; id = ws[j].readConfig("SystrayContainmentId"); }
            if (id) ancien = desktopById(id);
            ecrire(ancien || ws[j]);
            print("SMOKY zone v4 : zone de notification réduite au Wi-Fi (" + (ancien ? "conteneur " + id : "dans la barre") + ")");
            n++;
        }
    }
    if (!n) print("SMOKY zone v4 : pas de zone de notification dans la barre du haut");
})();
