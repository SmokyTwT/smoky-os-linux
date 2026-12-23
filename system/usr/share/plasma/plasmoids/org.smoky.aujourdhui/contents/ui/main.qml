// Aujourd'hui : panneau de bureau de la maquette (prochains cours et devoirs de SMOKY PLANNER).
// Lit ~/.local/share/smoky-planner/planner.json quand il change (Suivi) ; un clic ouvre SMOKY PLANNER.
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
    property real contentHeight: 0     // hauteur dont le contenu a besoin (marges comprises), pour Plasma et les tests

    function pad(n) { return (n < 10 ? "0" : "") + n }
    function iso(d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) }
    // Le lendemain par le calendrier : + 24 h reste le même jour la nuit du passage à l'heure d'hiver
    function lendemain(d) { return new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1) }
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
        var tomorrow = lendemain(today)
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
            return { id: h.id, title: h.title, course: h.course, late: d < today, label: d < today ? "retard" : d === today ? (h.due.length > 10 ? h.due.slice(11, 16) : "auj.") : d === iso(lendemain(root.now)) ? "dem." : d.slice(8, 10) + "/" + d.slice(5, 7) }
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

    Suivi {
        sujet: "planner"
        onRecu: function (d) { root.planner = d || ({ sessions: [], homework: [] }); root.now = new Date() }
    }
    // Le temps passe sans rien relire : à chaque minute pile, et le panneau n'est refait que si un cours commence ou
    // finit, ou si le jour change (sinon KWin redessinerait le bureau pour rien).
    function moment(d) {
        var jour = new Date(d.getFullYear(), d.getMonth(), d.getDate())
        return iso(d) + sessionsOn(jour).map(function (x) { return x.end <= d ? "f" : x.start <= d ? "e" : "a" }).join("")
    }
    function passerLeTemps() {
        var d = new Date()
        if (moment(d) !== moment(root.now)) root.now = d
        minute.interval = 60050 - d % 60000
    }
    Timer { id: minute; interval: 1000; running: true; repeat: true; onTriggered: root.passerLeTemps() }
    P5Support.DataSource {
        id: launcher
        engine: "executable"
        onNewData: function (sourceName, data) { disconnectSource(sourceName) }
    }

    // Hauteur demandée = celle du contenu (avant : 250 px fixes, les devoirs passaient sous le bord avec 4 cours).
    // Si Plasma garde le widget plus petit, la liste défile au doigt, coupée au bord ; l'en-tête et « Annuler »
    // restent visibles. Toute zone touchable fait au moins 44 × 44 px (Theme.touch).
    fullRepresentation: Item {
        id: panneau
        readonly property int margeH: 20
        readonly property int margeV: 18
        readonly property real besoin: entete.implicitHeight + liste.implicitHeight + (annuler.visible ? annuler.implicitHeight + col.spacing : 0)
                                       + col.spacing + 2 * margeV
        Layout.minimumWidth: 280
        Layout.minimumHeight: 200
        Layout.preferredWidth: 300
        Layout.preferredHeight: besoin
        Binding { target: root; property: "contentHeight"; value: panneau.besoin }

        ColumnLayout {
            id: col
            anchors.fill: parent
            anchors.leftMargin: panneau.margeH; anchors.rightMargin: panneau.margeH
            anchors.topMargin: panneau.margeV; anchors.bottomMargin: panneau.margeV
            spacing: 10

            RowLayout {
                id: entete
                Layout.fillWidth: true
                z: 1                                   // la zone de « Planner › » déborde sur la liste
                Text { text: "AUJOURD’HUI"; color: Theme.silver; font.family: Theme.display; font.pixelSize: 13; font.letterSpacing: 1.3; font.weight: Font.Medium }
                Item { Layout.fillWidth: true }
                Rectangle {
                    implicitWidth: openText.implicitWidth + 22; implicitHeight: 24; radius: 12
                    color: Theme.alpha(Theme.ink, openArea.pressed ? 0.14 : 0.07); border.color: Theme.alpha(Theme.ink, 0.12)
                    Text { id: openText; anchors.centerIn: parent; text: "Planner ›"; color: Theme.dim; font.family: Theme.text; font.pixelSize: 11 }
                    // pastille de 24 px, zone touchable de 44 px (10 px dessus et dessous)
                    MouseArea {
                        id: openArea
                        anchors.centerIn: parent
                        width: Math.max(parent.width, Theme.touch); height: Theme.touch
                        onClicked: launcher.connectSource("smoky-planner")
                    }
                    Accessible.role: Accessible.Button
                    Accessible.name: "Ouvrir SMOKY PLANNER"
                }
            }

            Flickable {
                id: defil
                objectName: "defilement"
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: width
                contentHeight: liste.implicitHeight
                interactive: contentHeight > height + 1
                boundsBehavior: Flickable.StopAtBounds
                flickableDirection: Flickable.VerticalFlick

                ColumnLayout {
                    id: liste
                    width: defil.width
                    spacing: 10

                    // titres sur deux lignes au plus (« Devoir · Rédaction anglais » était coupé à 300 px)
                    Repeater {
                        model: root.upcoming()
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 12
                            Text {
                                text: modelData.when; Layout.preferredWidth: 72
                                color: modelData.now ? Theme.ember : Theme.faint; font.family: Theme.text; font.pixelSize: 13
                            }
                            Column {
                                Layout.fillWidth: true
                                Text { textFormat: Text.PlainText; width: parent.width; text: (modelData.x.kind && modelData.x.kind !== "Autre" && modelData.x.title.indexOf(modelData.x.kind) !== 0 ? modelData.x.kind + " · " : "") + modelData.x.title; color: Theme.ink; font.family: Theme.text; font.pixelSize: 14; font.weight: Font.DemiBold; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight }
                                Text { textFormat: Text.PlainText; width: parent.width; visible: text !== ""; text: modelData.x.room || ""; color: Theme.faint; font.family: Theme.text; font.pixelSize: 12; elide: Text.ElideRight }
                            }
                        }
                    }
                    Text {
                        visible: root.upcoming().length === 0
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "Plus de cours aujourd'hui ni demain"; color: Theme.faint; font.family: Theme.text; font.pixelSize: 13
                    }

                    Repeater {
                        model: root.homework()
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 12
                            Text {
                                textFormat: Text.PlainText
                                text: modelData.label; Layout.preferredWidth: 72
                                color: Theme.ember; font.family: Theme.text; font.pixelSize: 13
                            }
                            Column {
                                Layout.fillWidth: true
                                Text { textFormat: Text.PlainText; width: parent.width; text: "Devoir · " + modelData.title; color: Theme.ink; font.family: Theme.text; font.pixelSize: 14; font.weight: Font.DemiBold; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight }
                                Text { textFormat: Text.PlainText; width: parent.width; visible: text !== ""; text: modelData.course || ""; color: Theme.faint; font.family: Theme.text; font.pixelSize: 12; elide: Text.ElideRight }
                            }
                            // rond à cocher de 24 px, zone touchable de 44 px : devoir fait (annulable 5 s)
                            Rectangle {
                                Layout.preferredWidth: 24; Layout.preferredHeight: 24; radius: 12
                                color: check.pressed ? Theme.alpha(Theme.mint, 0.3) : "transparent"
                                border.color: Theme.alpha(Theme.ink, 0.30)
                                border.width: 1.5
                                MouseArea { id: check; anchors.centerIn: parent; width: Theme.touch; height: Theme.touch; onClicked: root.markDone(modelData.id) }
                                Accessible.role: Accessible.CheckBox
                                Accessible.name: "Marquer « " + modelData.title + " » comme fait"
                            }
                        }
                    }
                }
            }

            // « Devoir fait ✓ — Annuler » : bandeau de 44 px, hors de la liste (toujours visible)
            Rectangle {
                id: annuler
                visible: root.lastDone !== ""
                Layout.fillWidth: true; implicitHeight: Theme.touch; radius: Theme.radiusMd
                color: Theme.alpha(Theme.mint, 0.12); border.color: Theme.alpha(Theme.mint, 0.5)
                Text { anchors.left: parent.left; anchors.leftMargin: 12; anchors.verticalCenter: parent.verticalCenter; text: "Devoir fait ✓"; color: Theme.ink; font.family: Theme.text; font.pixelSize: 13 }
                Text {
                    id: annulerTexte
                    anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter
                    text: "Annuler"; color: Theme.mint; font.family: Theme.text; font.pixelSize: 13; font.weight: Font.Bold
                }
                MouseArea {
                    anchors.right: parent.right; anchors.top: parent.top; anchors.bottom: parent.bottom
                    width: Math.max(annulerTexte.implicitWidth + 24, Theme.touch)
                    onClicked: root.undo()
                }
                Accessible.role: Accessible.Button
                Accessible.name: "Annuler : remettre le devoir à faire"
            }
        }
    }
}
