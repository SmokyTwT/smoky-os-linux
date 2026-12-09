// SMOKY OS v0.16 : SMOKY FICHIERS remplace Dolphin dans le dock (une fois par utilisateur).
(function () {
    var ps = panels();
    for (var i = 0; i < ps.length; i++) {
        var ws = ps[i].widgets();
        for (var j = 0; j < ws.length; j++) {
            if (ws[j].type !== "org.kde.plasma.icontasks") continue;
            var w = ws[j];
            w.currentConfigGroup = ["General"];
            var l = String(w.readConfig("launchers", "")).split(",").filter(function (x) { return x !== ""; });
            var at = l.indexOf("applications:org.kde.dolphin.desktop");
            if (l.indexOf("applications:smoky-fichiers.desktop") >= 0) return;
            if (at >= 0) l[at] = "applications:smoky-fichiers.desktop";
            else l.unshift("applications:smoky-fichiers.desktop");
            w.writeConfig("launchers", l);
            print("SMOKY : SMOKY FICHIERS épinglé dans le dock");
            return;
        }
    }
})();
