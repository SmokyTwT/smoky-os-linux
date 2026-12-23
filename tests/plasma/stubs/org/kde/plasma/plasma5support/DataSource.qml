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
    // « smokyctl suivre » : répond une fois avec les mêmes fichiers, puis attend (rien ne change), comme la vraie commande
    function suivre(s) {
        if (s.indexOf(" stub ") >= 0) return
        var f = function (k, vide) { return stubFiles[k] !== undefined ? stubFiles[k] : vide }
        var top = JSON.parse(f("smoky/stats", "{}")).top
        var corps = s.indexOf("suivre planner") > 0 ? f("planner.json", "{}")
                  : '{"etat":' + f("state.json", "{}") + (s.indexOf("--top") > 0 && top ? ',"top":' + JSON.stringify(top) : "") + "}"
        newData(s, { "stdout": "stub\n" + corps, "exit code": 0 })
    }
    function deliver(s) {
        if (s.indexOf("smokyctl suivre") === 0) { suivre(s); return }
        var out = "", best = -1
        for (var k in stubFiles) if (s.indexOf(k) >= 0 && k.length > best) { out = stubFiles[k]; best = k.length }   // la clé la plus précise
        newData(s, { "stdout": out, "exit code": 0 })
    }
    onConnectedSourcesChanged: tick.restart()
    Timer { id: tick; running: true; interval: 30; onTriggered: { for (var i = 0; i < ds.connectedSources.length; i++) ds.deliver(ds.connectedSources[i]) } }
}
