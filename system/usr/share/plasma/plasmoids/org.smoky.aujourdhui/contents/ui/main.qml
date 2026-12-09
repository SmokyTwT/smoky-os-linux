// Aujourd'hui : panneau de bureau de la maquette (prochains cours et devoirs de SMOKY PLANNER).
// Lit ~/.local/share/smoky-planner/planner.json toutes les 30 s ; un clic ouvre SMOKY PLANNER.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as P5Support
import Smoky

PlasmoidItem {
    id: root

    property var planner: ({ sessions: [], homework: [] })
    property var now: new Date()
    property var hidden: ({})          // devoirs cochés à l'instant (retour immédiat)
    property string lastDone: ""       // pour « Annuler »
    readonly property var colors: ({ "CM": "#9FB8FF", "TD": "#6FD3A0", "TP": "#F0B46E", "Examen": "#FF6A45", "Autre": "#C8C8CE" })

    function pad(n) { return (n < 10 ? "0" : "") + n }
    function iso(d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) }
    function parse(s) {   // « 2026-12-08T10:15 » → Date locale
        var p = s.split(/[-T:]/)
        return new Date(+p[0], +p[1] - 1, +p[2], +(p[3] || 0), +(p[4] || 0))
    }
    // Séances d'un jour donné, en tenant compte des répétitions hebdomadaires et des exceptions.
    function sessionsOn(day) {
        var out = []
        var list = root.planner.sessions || []
        for (var i = 0; i < list.length; i++) {
            var s = list[i], b = parse(s.start), e = parse(s.end)
            var d0 = new Date(b.getFullYear(), b.getMonth(), b.getDate())
            var diff = Math.round((day - d0) / 86400000)
            var ok = diff === 0
            if (!ok && s.weekly_until && diff > 0 && diff % 7 === 0 && iso(day) <= s.weekly_until)
                ok = true
            if (ok && (s.exdates || []).indexOf(iso(day)) < 0) {
                var start = new Date(day.getFullYear(), day.getMonth(), day.getDate(), b.getHours(), b.getMinutes())
                var end = new Date(day.getFullYear(), day.getMonth(), day.getDate(), e.getHours(), e.getMinutes())
                out.push({ title: s.title, kind: s.kind, room: s.room, start: start, end: end })
            }
        }
        return out.sort(function (a, b) { return a.start - b.start })
    }
    function upcoming() {
        var today = new Date(root.now.getFullYear(), root.now.getMonth(), root.now.getDate())
        var tomorrow = new Date(today.getTime() + 86400000)
        var t = sessionsOn(today).filter(function (x) { return x.end > root.now })
        var m = sessionsOn(tomorrow)
        var rows = []
        t.forEach(function (x) { rows.push({ when: pad(x.start.getHours()) + ":" + pad(x.start.getMinutes()), x: x, now: x.start <= root.now }) })
        m.forEach(function (x) { rows.push({ when: "dem. " + pad(x.start.getHours()) + ":" + pad(x.start.getMinutes()), x: x, now: false }) })
        return rows.slice(0, 4)
    }
    function homework() {
        var hw = (root.planner.homework || []).filter(function (h) { return !h.done && h.due && !root.hidden[h.id] })
        hw.sort(function (a, b) { return a.due < b.due ? -1 : 1 })
        var today = iso(root.now)
        return hw.slice(0, 3).map(function (h) {
            var d = h.due.slice(0, 10)
            return { id: h.id, title: h.title, course: h.course, late: d < today, label: d < today ? "en retard" : d === today ? "aujourd'hui" : d === iso(new Date(root.now.getTime() + 86400000)) ? "demain" : d.slice(8, 10) + "/" + d.slice(5, 7) }
        })
    }

    function markDone(id) {
        var hd = Object.assign({}, hidden); hd[id] = true; hidden = hd
        lastDone = id
        actions.connectSource("smoky-planner fait " + id)
        undoTimer.restart()
    }
    function undo() {
        if (lastDone === "") return
        actions.connectSource("smoky-planner afaire " + lastDone)
        var hd = Object.assign({}, hidden); delete hd[lastDone]; hidden = hd
        lastDone = ""
    }
    Timer { id: undoTimer; interval: 5000; onTriggered: root.lastDone = "" }
    P5Support.DataSource {
        id: actions
        engine: "executable"
        onNewData: function (sourceName, data) { disconnectSource(sourceName) }
    }

    preferredRepresentation: fullRepresentation
    toolTipMainText: "Aujourd'hui"

    P5Support.DataSource {
        engine: "executable"
        connectedSources: ["sh -c 'cat \"${XDG_DATA_HOME:-$HOME/.local/share}/smoky-planner/planner.json\" 2>/dev/null'"]
        interval: 30000
        onNewData: function (sourceName, data) {
            try { root.planner = JSON.parse(data["stdout"]) } catch (e) { root.planner = ({ sessions: [], homework: [] }) }
            root.now = new Date()
        }
    }
    P5Support.DataSource {
        id: launcher
        engine: "executable"
        onNewData: function (sourceName, data) { disconnectSource(sourceName) }
    }

    fullRepresentation: Item {
        Layout.minimumWidth: 280
        Layout.minimumHeight: 200
        Layout.preferredWidth: 320
        Layout.preferredHeight: 260

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 14
            spacing: 10

            RowLayout {
                Layout.fillWidth: true
                Text { text: "AUJOURD’HUI"; color: "#C8C8CE"; font.family: Theme.display; font.pixelSize: 12; font.letterSpacing: 2; font.weight: Font.DemiBold }
                Item { Layout.fillWidth: true }
                Rectangle {
                    implicitWidth: openText.implicitWidth + 22; implicitHeight: 24; radius: 12
                    color: Theme.alpha("#FFFFFF", openArea.pressed ? 0.14 : 0.07); border.color: Theme.alpha("#FFFFFF", 0.12)
                    Text { id: openText; anchors.centerIn: parent; text: "Planner ›"; color: Theme.dim; font.family: Theme.text; font.pixelSize: 11 }
                    MouseArea { id: openArea; anchors.fill: parent; onClicked: launcher.connectSource("smoky-planner") }
                    Accessible.role: Accessible.Button
                    Accessible.name: "Ouvrir SMOKY PLANNER"
                }
            }

            Repeater {
                model: root.upcoming()
                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredHeight: 38
                    spacing: 12
                    Text {
                        text: modelData.when; Layout.preferredWidth: 72
                        color: modelData.now ? "#FF6A45" : "#8E8E96"; font.pixelSize: 13
                    }
                    Rectangle { Layout.preferredWidth: 3; Layout.preferredHeight: 32; radius: 2; color: root.colors[modelData.x.kind] || "#C8C8CE" }
                    Column {
                        Layout.fillWidth: true
                        Text { width: parent.width; text: modelData.x.title; color: "#F2F2F4"; font.pixelSize: 14; font.weight: Font.DemiBold; elide: Text.ElideRight }
                        Text { width: parent.width; text: modelData.x.room || modelData.x.kind; color: "#8E8E96"; font.pixelSize: 12; elide: Text.ElideRight }
                    }
                }
            }
            Text {
                visible: root.upcoming().length === 0
                text: "Plus de cours aujourd'hui ni demain"; color: "#8E8E96"; font.pixelSize: 13
            }

            Rectangle { Layout.fillWidth: true; height: 1; color: Qt.rgba(1, 1, 1, 0.08); visible: root.homework().length > 0 }
            Repeater {
                model: root.homework()
                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredHeight: 36
                    spacing: 10
                    // rond à cocher : devoir fait (annulable 5 s)
                    Rectangle {
                        Layout.preferredWidth: 26; Layout.preferredHeight: 26; radius: 13
                        color: check.pressed ? Theme.alpha(Theme.mint, 0.3) : "transparent"
                        border.color: modelData.late ? Theme.ember : Theme.alpha("#FFFFFF", 0.35)
                        border.width: 1.5
                        MouseArea { id: check; anchors.fill: parent; anchors.margins: -8; onClicked: root.markDone(modelData.id) }
                        Accessible.role: Accessible.CheckBox
                        Accessible.name: "Marquer « " + modelData.title + " » comme fait"
                    }
                    Text { text: modelData.label; Layout.preferredWidth: 62; color: modelData.late ? Theme.ember : Theme.glacier; font.family: Theme.text; font.pixelSize: 12; font.weight: Font.Bold }
                    Text { Layout.fillWidth: true; text: modelData.title; color: Theme.ink; font.family: Theme.text; font.pixelSize: 13; elide: Text.ElideRight }
                }
            }
            Rectangle {
                visible: root.lastDone !== ""
                Layout.fillWidth: true; implicitHeight: 34; radius: Theme.radiusMd
                color: Theme.alpha(Theme.mint, 0.12); border.color: Theme.alpha(Theme.mint, 0.5)
                Text { anchors.left: parent.left; anchors.leftMargin: 12; anchors.verticalCenter: parent.verticalCenter; text: "Devoir fait ✓"; color: Theme.ink; font.family: Theme.text; font.pixelSize: 13 }
                Text {
                    anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter
                    text: "Annuler"; color: Theme.mint; font.family: Theme.text; font.pixelSize: 13; font.weight: Font.Bold
                    MouseArea { anchors.fill: parent; anchors.margins: -10; onClicked: root.undo() }
                }
            }
            Item { Layout.fillHeight: true }
        }

    }
}
