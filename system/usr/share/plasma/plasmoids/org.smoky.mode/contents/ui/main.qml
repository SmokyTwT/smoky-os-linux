// Mode SMOKY : pastille de la barre du haut (comme sur la maquette).
// Lit l'état publié par smokyd (/run/smoky/state.json) toutes les 2 s ; un clic ouvre SMOKY Helper.
// Bleu glacier = SILENT, blanc = SECTEUR, braise qui pulse = BEAST.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as P5Support

PlasmoidItem {
    id: root

    property var st: ({})
    readonly property string mode: st.mode ? st.mode : "SMOKY"
    readonly property var bat: st.battery ? st.battery : ({})
    readonly property color accent: mode === "BEAST" ? "#FF6A45" : (mode === "SILENT" ? "#9FB8FF" : "#E8E8EC")
    readonly property string battery: bat.percent !== undefined ? bat.percent + " %" : ""

    function remaining(m) {
        return (m === null || m === undefined) ? "" : Math.floor(m / 60) + " h " + ("0" + (m % 60)).slice(-2)
    }
    function describe() {
        if (!st.mode)
            return "smokyd ne répond pas"
        var t = st.on_ac ? "Sur secteur" : "Sur batterie" + (bat.minutes_left ? " · ≈ " + remaining(bat.minutes_left) : "")
        if (st.egpu_enabled)
            t += "\nXG Mobile RTX 3080 actif"
        else if (st.hint === "xg_detected")
            t += "\nXG Mobile branché : clic pour passer en BEAST"
        return t + "\nClic : SMOKY Helper"
    }

    preferredRepresentation: compactRepresentation
    toolTipMainText: "Mode " + mode
    toolTipSubText: describe()

    P5Support.DataSource {
        id: smokyState
        engine: "executable"
        connectedSources: ["cat /run/smoky/state.json"]
        interval: 2000
        onNewData: function (sourceName, data) {
            try {
                root.st = JSON.parse(data["stdout"])
            } catch (e) {
                root.st = ({})
            }
        }
    }

    P5Support.DataSource {
        id: launcher
        engine: "executable"
        onNewData: function (sourceName, data) { disconnectSource(sourceName) }
    }

    compactRepresentation: Item {
        id: compact
        Layout.minimumWidth: pill.width + 8
        Layout.preferredWidth: pill.width + 8
        Layout.maximumWidth: pill.width + 8
        Layout.fillHeight: true

        Rectangle {
            id: pill
            anchors.centerIn: parent
            height: 24
            width: row.implicitWidth + 22
            radius: 12
            color: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, area.containsMouse ? 0.24 : 0.13)
            border.width: 1
            border.color: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.6)
            Behavior on color { ColorAnimation { duration: 300 } }

            Row {
                id: row
                anchors.centerIn: parent
                spacing: 7
                Rectangle {
                    width: 7; height: 7; radius: 4
                    anchors.verticalCenter: parent.verticalCenter
                    color: root.accent
                    SequentialAnimation on opacity {
                        running: root.mode === "BEAST" || root.st.hint === "xg_detected"
                        loops: Animation.Infinite
                        NumberAnimation { to: 0.3; duration: 800 }
                        NumberAnimation { to: 1; duration: 800 }
                    }
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: root.mode
                    color: "#F2F2F4"
                    font.pixelSize: 11
                    font.letterSpacing: 1.5
                    font.family: "Fredoka"
                    font.weight: Font.DemiBold
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    visible: root.battery !== ""
                    text: root.battery
                    color: "#B8B8C0"
                    font.pixelSize: 11
                }
            }
        }

        MouseArea {
            id: area
            anchors.fill: parent
            hoverEnabled: true
            onClicked: launcher.connectSource("smoky-helper")
        }
    }
}
