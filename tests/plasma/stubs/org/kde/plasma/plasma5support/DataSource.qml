// Faux moteur « executable » : renvoie le contenu de fichiers donnés par le test (stubFiles).
import QtQuick
Item {
    id: ds
    property string engine
    property var connectedSources: []
    property int interval: 0
    signal newData(string sourceName, var data)
    function connectSource(s) { ds.launched.push(s); if (typeof stubLog !== "undefined") stubLog.record(s); deliver(s) }
    function disconnectSource(s) {}
    property var launched: []
    function deliver(s) {
        var out = "", best = -1
        for (var k in stubFiles) if (s.indexOf(k) >= 0 && k.length > best) { out = stubFiles[k]; best = k.length }   // la clé la plus précise
        newData(s, { "stdout": out, "exit code": 0 })
    }
    onConnectedSourcesChanged: tick.restart()
    Timer { id: tick; running: true; interval: 30; onTriggered: { for (var i = 0; i < ds.connectedSources.length; i++) ds.deliver(ds.connectedSources[i]) } }
}
