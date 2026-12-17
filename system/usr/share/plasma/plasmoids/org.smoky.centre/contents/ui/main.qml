// Centre de contrôle SMOKY (maquette) : bouton de la barre du haut + panneau de verre.
// Tuiles Wi-Fi / Bluetooth / Mode / Écran / Rotation, luminosité, limite de charge, XG Mobile.
// Lecture et réglages : /usr/libexec/smoky/centre (sans droits administrateur) et smokyctl.
import QtQuick
import QtQuick.Layouts
import QtQuick.Shapes
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as P5Support
import Smoky

PlasmoidItem {
    id: root

    property var st: ({})          // smokyd
    property var cc: ({})          // centre etat
    property string note: ""
    property real pendingLum: -1
    property real pendingSon: -1
    readonly property bool beast: st.mode === "BEAST"
    readonly property var hp: st.helper ? st.helper : ({})
    readonly property color accent: beast ? Theme.ember : Theme.glacier

    function run(cmd) { actions.connectSource(cmd); refresh.restart() }

    preferredRepresentation: compactRepresentation
    toolTipMainText: "Centre de contrôle"
    toolTipSubText: "Wi-Fi, Bluetooth, mode, écran, son, luminosité"

    P5Support.DataSource {
        engine: "executable"
        connectedSources: ["cat /run/smoky/state.json"]
        interval: 5000                 // smokyd n'écrit son état que toutes les quelques secondes
        onNewData: function (s, data) { try { root.st = JSON.parse(data["stdout"]) } catch (e) { } }
    }
    // l'état réseau / écran n'est lu que panneau ouvert (inutile de lancer nmcli toutes les 3 s sinon)
    P5Support.DataSource {
        id: etat
        engine: "executable"
        connectedSources: root.expanded ? ["/usr/libexec/smoky/centre etat"] : []
        interval: 3000
        onNewData: function (s, data) { try { root.cc = JSON.parse(data["stdout"]) } catch (e) { } }
    }
    P5Support.DataSource {
        id: actions
        engine: "executable"
        onNewData: function (s, data) {
            var out = (data["stdout"] || "").trim()
            root.note = out.indexOf("err") === 0 ? out.substring(4) : ""
            disconnectSource(s)
        }
    }
    Timer {     // relire l'état juste après une action
        id: refresh; interval: 700
        onTriggered: { etat.disconnectSource("/usr/libexec/smoky/centre etat"); if (root.expanded) etat.connectSource("/usr/libexec/smoky/centre etat") }
    }

    // ---------------------------------------------------------------- bouton de la barre
    compactRepresentation: Item {
        Layout.minimumWidth: 38
        Layout.preferredWidth: 38
        Layout.maximumWidth: 38
        Layout.fillHeight: true
        Rectangle {
            anchors.centerIn: parent
            width: 30; height: 26; radius: 8
            color: Theme.alpha("#FFFFFF", root.expanded ? 0.16 : (btn.containsMouse ? 0.11 : 0.06))
            border.color: Theme.alpha("#FFFFFF", 0.12)
            Shape {
                anchors.centerIn: parent
                width: 16; height: 16
                scale: 16 / 24
                ShapePath {
                    strokeColor: Theme.ink; strokeWidth: 1.8; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                    PathSvg { path: "M4 7h10M18 7h2M4 17h2M10 17h10M16 4v6M8 14v6" }
                }
            }
        }
        MouseArea { id: btn; anchors.fill: parent; hoverEnabled: true; onClicked: root.expanded = !root.expanded }
        Accessible.role: Accessible.Button
        Accessible.name: "Centre de contrôle"
    }

    // ---------------------------------------------------------------- tuile
    component Tile: Rectangle {
        id: tile
        property string title: ""
        property string detail: ""
        property bool on: false
        property color tint: Theme.glacier
        signal tapped()
        Layout.fillWidth: true; Layout.preferredWidth: 10
        implicitHeight: 62
        radius: 14
        color: on ? Theme.alpha(tint, tileArea.pressed ? 0.24 : 0.14) : Theme.alpha("#FFFFFF", tileArea.pressed ? 0.14 : 0.08)
        border.color: on ? Theme.alpha(tint, 0.45) : "transparent"
        Behavior on color { ColorAnimation { duration: Theme.fast } }
        Column {
            anchors.verticalCenter: parent.verticalCenter; x: 12; width: parent.width - 20; spacing: 2
            Text { text: tile.title; color: Theme.ink; font.family: Theme.text; font.pixelSize: 13; font.weight: Font.DemiBold }
            Text { width: parent.width; text: tile.detail; color: tile.on ? tile.tint : "#A4A4AC"; font.family: Theme.text; font.pixelSize: 12; elide: Text.ElideRight }
        }
        MouseArea { id: tileArea; anchors.fill: parent; onClicked: tile.tapped() }
        Accessible.role: Accessible.Button
        Accessible.name: tile.title + " : " + tile.detail
    }

    // ---------------------------------------------------------------- panneau
    fullRepresentation: Item {
        Layout.minimumWidth: 340
        Layout.preferredWidth: 340
        Layout.preferredHeight: col.implicitHeight + 32
        Layout.minimumHeight: col.implicitHeight + 32

        ColumnLayout {
            id: col
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.margins: 16
            spacing: 12

            GridLayout {
                Layout.fillWidth: true
                columns: 2; columnSpacing: 10; rowSpacing: 10
                Tile {
                    title: "Wi-Fi"
                    readonly property var w: root.cc.wifi || ({})
                    on: w.on === true
                    detail: !w.present ? "…" : (w.on ? (w.ssid || "aucun réseau") : "désactivé")
                    onTapped: if (w.present) root.run("/usr/libexec/smoky/centre wifi " + (w.on ? "off" : "on"))
                }
                Tile {
                    title: "Bluetooth"
                    readonly property var b: root.cc.bt || ({})
                    on: b.on === true
                    detail: !b.present ? "…" : (b.on ? (b.device || "aucun appareil") : "désactivé")
                    onTapped: if (b.present) root.run("/usr/libexec/smoky/centre bt " + (b.on ? "off" : "on"))
                }
                Tile {
                    title: "Mode"
                    on: true
                    tint: root.accent
                    detail: root.st.mode || "—"
                    onTapped: { root.run("smoky-helper"); root.expanded = false }
                }
                Tile {
                    title: "Écran"
                    readonly property var s: root.cc.screen || ({})
                    detail: !s.present ? "…" : s.hz + " Hz" + (s.hz >= 100 ? " · fluide" : " (économie)")
                    onTapped: {
                        if (!s.present || !s.rates || s.rates.length < 2) return
                        var target = s.hz >= 100 ? s.rates[0] : s.rates[s.rates.length - 1]
                        root.run("/usr/libexec/smoky/centre hz " + target)
                    }
                }
                Tile {
                    // le Z13 ne signale pas le mode tablette : la rotation automatique ne marche pas, d'où ce bouton
                    title: "Rotation"
                    readonly property var s: root.cc.screen || ({})
                    detail: !s.present ? "…" : (s.orientation || "paysage") + " · toucher pour tourner"
                    onTapped: if (s.present) root.run("/usr/libexec/smoky/centre tourner")
                }
            }

            // son : glisser au doigt (le Wi-Fi seul reste dans la barre, comme la maquette)
            Rectangle {
                Layout.fillWidth: true
                visible: (root.cc.sound || {}).present === true
                implicitHeight: 64; radius: 14
                color: Theme.alpha("#FFFFFF", 0.06)
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 12; spacing: 8
                    Text {
                        text: "Son" + (((root.cc.sound || {}).muted && root.pendingSon < 0) ? " · coupé" : "")
                        color: "#A4A4AC"; font.family: Theme.text; font.pixelSize: 12
                    }
                    Rectangle {
                        id: pisteSon
                        objectName: "pisteSon"
                        Layout.fillWidth: true; height: 22; radius: 11
                        color: Theme.alpha("#FFFFFF", 0.08); clip: true
                        readonly property real pct: root.pendingSon >= 0 ? root.pendingSon : ((root.cc.sound || {}).muted ? 0 : ((root.cc.sound || {}).pct || 0))
                        Rectangle {
                            width: Math.max(22, parent.width * pisteSon.pct / 100); height: parent.height; radius: 11
                            gradient: Gradient { orientation: Gradient.Horizontal
                                GradientStop { position: 0; color: "#6A6A72" } GradientStop { position: 1; color: "#F2F2F4" } }
                        }
                        MouseArea {
                            anchors.fill: parent
                            preventStealing: true
                            function setAt(x) { root.pendingSon = Math.round(Math.max(0, Math.min(100, x / width * 100))) }
                            onPressed: (m) => setAt(m.x)
                            onPositionChanged: (m) => { setAt(m.x); sonApply.restart() }
                            onReleased: { sonApply.stop(); root.run("/usr/libexec/smoky/centre son " + root.pendingSon); sonReset.restart() }
                        }
                        Timer { id: sonApply; interval: 120; onTriggered: actions.connectSource("/usr/libexec/smoky/centre son " + root.pendingSon) }
                        Timer { id: sonReset; interval: 1500; onTriggered: root.pendingSon = -1 }
                        Accessible.role: Accessible.Slider
                        Accessible.name: "Son " + Math.round(pisteSon.pct) + " %"
                    }
                }
            }

            // luminosité : glisser au doigt
            Rectangle {
                Layout.fillWidth: true
                visible: (root.cc.brightness || {}).present === true
                implicitHeight: 64; radius: 14
                color: Theme.alpha("#FFFFFF", 0.06)
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 12; spacing: 8
                    Text { text: "Luminosité"; color: "#A4A4AC"; font.family: Theme.text; font.pixelSize: 12 }
                    Rectangle {
                        id: track
                        Layout.fillWidth: true; height: 22; radius: 11
                        color: Theme.alpha("#FFFFFF", 0.08); clip: true
                        readonly property real pct: root.pendingLum >= 0 ? root.pendingLum : ((root.cc.brightness || {}).pct || 0)
                        Rectangle {
                            width: Math.max(22, parent.width * track.pct / 100); height: parent.height; radius: 11
                            gradient: Gradient { orientation: Gradient.Horizontal
                                GradientStop { position: 0; color: "#6A6A72" } GradientStop { position: 1; color: "#F2F2F4" } }
                        }
                        MouseArea {
                            anchors.fill: parent
                            preventStealing: true
                            function setAt(x) { root.pendingLum = Math.round(Math.max(5, Math.min(100, x / width * 100))) }
                            onPressed: (m) => setAt(m.x)
                            onPositionChanged: (m) => { setAt(m.x); lumApply.restart() }
                            onReleased: { lumApply.stop(); root.run("/usr/libexec/smoky/centre lum " + root.pendingLum); lumReset.restart() }
                        }
                        Timer { id: lumApply; interval: 120; onTriggered: actions.connectSource("/usr/libexec/smoky/centre lum " + root.pendingLum) }
                        Timer { id: lumReset; interval: 1500; onTriggered: root.pendingLum = -1 }
                        Accessible.role: Accessible.Slider
                        Accessible.name: "Luminosité " + Math.round(track.pct) + " %"
                    }
                }
            }

            // limite de charge
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 76; radius: 14
                color: Theme.alpha("#FFFFFF", 0.06)
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 12; spacing: 8
                    Text { text: "Limite de charge"; color: "#A4A4AC"; font.family: Theme.text; font.pixelSize: 12 }
                    RowLayout {
                        Layout.fillWidth: true; spacing: 6
                        Repeater {
                            model: ["60", "80", "100"]
                            delegate: Rectangle {
                                required property string modelData
                                readonly property bool on: String(root.hp.charge_limit) === modelData
                                Layout.fillWidth: true; Layout.preferredWidth: 10
                                implicitHeight: 30; radius: 10
                                color: on ? Theme.alpha(Theme.glacier, 0.18) : Theme.alpha("#FFFFFF", chg.pressed ? 0.14 : 0.06)
                                border.color: on ? Theme.glacier : Theme.alpha("#FFFFFF", 0.10)
                                Text { anchors.centerIn: parent; text: modelData + " %"; color: Theme.ink; font.family: Theme.text; font.pixelSize: 12; font.weight: on ? Font.Bold : Font.Normal }
                                MouseArea { id: chg; anchors.fill: parent; onClicked: root.run("smokyctl charge " + modelData) }
                            }
                        }
                    }
                }
            }

            // XG Mobile : retrait sûr (BEAST) — jamais ouvrir le verrou quand la RTX 3080 est active
            ConfirmButton {
                visible: root.beast
                Layout.fillWidth: true
                text: "Retirer le XG Mobile en sécurité"
                confirmText: "Toucher encore : repasser sur la 3050 Ti au redémarrage"
                onConfirmed: { root.run("smokyctl gpu standard"); root.note = "Redémarre, puis ouvre le verrou du câble" }
            }
            Text {
                visible: !root.beast && root.st.on_ac === false
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: "Sur batterie : " + (root.hp.gpu_current === "eco" ? "dGPU coupé" : "dGPU à la demande")
                      + ", écran à " + (((root.cc.screen || {}).hz || 0) >= 100 ? "120 Hz" : "60 Hz") + "."
                color: "#8E8E96"; font.family: Theme.text; font.pixelSize: 12; lineHeight: 1.3
            }
            Text {
                visible: root.note !== ""
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: root.note
                color: Theme.emberSoft; font.family: Theme.text; font.pixelSize: 12
            }
        }
    }
}
