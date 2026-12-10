// SMOKY OS v0.25 : barre du haut dans le thème chrome (une fois par utilisateur, après smoky-zz-maquette.js).
//   barre : le bouton du menu (icône carrée) est remplacé par « smoky » en police chromée (org.smoky.logo),
//           placé tout à gauche ; un clic ouvre le menu des applications.
//   dock  : le menu des applications (Kickoff) devient la première icône du dock (« s » chromé).
// Messages : journalctl --user -b | grep SMOKY
(function () {
    function find(p, type) {
        var ws = p.widgets();
        for (var i = 0; i < ws.length; i++) if (ws[i].type === type) return ws[i];
        return null;
    }
    function putFirst(panel, widget) {
        // l'ordre des widgets d'une barre est la liste AppletOrder du groupe [General]
        var ids = [], ws = panel.widgets();
        for (var i = 0; i < ws.length; i++) if (ws[i].id !== widget.id) ids.push(ws[i].id);
        ids.unshift(widget.id);
        panel.currentConfigGroup = ["General"];
        panel.writeConfig("AppletOrder", ids.join(";"));
    }
    var ps = panels(), top = null, dock = null;
    for (var i = 0; i < ps.length; i++) {
        if (ps[i].location === "top") top = ps[i];
        if (find(ps[i], "org.kde.plasma.icontasks")) dock = ps[i];
    }
    if (!top || !dock) { print("SMOKY barre chrome : barre ou dock introuvable, rien changé"); return; }

    // 1. le menu des applications passe dans le dock (en premier)
    var menu = find(dock, "org.kde.plasma.kickoff");
    if (!menu) {
        menu = dock.addWidget("org.kde.plasma.kickoff");
        print("SMOKY barre chrome : menu des applications ajouté au dock");
    }
    menu.currentConfigGroup = ["General"];
    menu.writeConfig("icon", "start-here");
    putFirst(dock, menu);

    // 2. dans la barre : « smoky » chromé à la place de l'ancien bouton carré
    var ancien = find(top, "org.kde.plasma.kickoff");
    if (ancien) ancien.remove();
    var logo = find(top, "org.smoky.logo");
    if (!logo) logo = top.addWidget("org.smoky.logo");
    putFirst(top, logo);
    print("SMOKY barre chrome : logo « smoky » dans la barre, menu dans le dock");
})();
