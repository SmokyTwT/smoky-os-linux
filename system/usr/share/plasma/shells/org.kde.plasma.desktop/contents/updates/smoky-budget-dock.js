// SMOKY OS v0.9 : épingle SMOKY BUDGET dans le dock (une seule fois par utilisateur), après SMOKY CAMPUS.
(function () {
    var ps = panels();
    for (var i = 0; i < ps.length; i++) {
        var ws = ps[i].widgets();
        for (var j = 0; j < ws.length; j++) {
            var w = ws[j];
            if (w.type !== "org.kde.plasma.icontasks") continue;
            w.currentConfigGroup = ["General"];
            var l = String(w.readConfig("launchers", "")).split(",").filter(function (x) { return x !== ""; });
            if (l.length === 0 || l.indexOf("applications:smoky-budget.desktop") >= 0) return;
            var at = l.indexOf("applications:smoky-campus.desktop");
            l.splice(at >= 0 ? at + 1 : l.length, 0, "applications:smoky-budget.desktop");
            w.writeConfig("launchers", l);
            return;
        }
    }
})();
