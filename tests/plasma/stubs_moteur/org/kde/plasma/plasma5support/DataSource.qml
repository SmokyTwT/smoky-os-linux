// Moteur « executable » de Plasma, au comportement près, avec de vraies commandes (objet « moteur » de
// test_centre_actions.py). D'après plasma5support (datasource.cpp, dataengine.cpp, executable.cpp) :
// une source déjà connectée est ignorée ; reconnectée aussitôt, elle rend l'ANCIEN résultat sans relancer la commande.
import QtQuick
Item {
    id: ds
    property string engine
    property var connectedSources: []
    property int interval: 0
    signal newData(string sourceName, var data)
    property var actives: []
    function connectSource(s) {
        if (actives.indexOf(s) >= 0) return
        actives.push(s)
        var ancien = moteur.connecter(s)
        if (ancien["stdout"] !== undefined) newData(s, ancien)
    }
    function disconnectSource(s) {
        var i = actives.indexOf(s)
        if (i < 0) return
        actives.splice(i, 1)
        moteur.deconnecter(s)
    }
    function accorder() {
        var voulues = connectedSources, avant = actives.slice()
        for (var i = 0; i < avant.length; i++) if (voulues.indexOf(avant[i]) < 0) disconnectSource(avant[i])
        for (var j = 0; j < voulues.length; j++) connectSource(voulues[j])
    }
    onConnectedSourcesChanged: accorder()
    Component.onCompleted: accorder()
    Connections {
        target: moteur
        function onDonnees(s, data) { if (ds.actives.indexOf(s) >= 0) ds.newData(s, data) }
    }
    Timer {
        interval: Math.max(1000, ds.interval); repeat: true; running: ds.interval > 0 && ds.actives.length > 0
        onTriggered: { for (var i = 0; i < ds.actives.length; i++) moteur.relancer(ds.actives[i]) }
    }
}
