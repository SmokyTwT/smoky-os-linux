// Mode SMOKY : pastille dans la barre du haut.
// Lit l'état publié par smokyd (/run/smoky/state.json) toutes les 2 s ;
// un clic ouvre SMOKY Helper. Couleur : bleu glacier = SILENT, braise = BEAST.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as P5Support

PlasmoidItem {
    id: root

    property var st: ({})
    readonly property string mode: st.mode || "…"
    readonly property var bat: st.battery || ({})
    readonly property color accent: mode === "BEAST" ? "#FF6A45" : mode === "SILENT" ? "#9FB8FF" : "#E8E8EC"
    readonly property string battery: bat.percent !== undefined ? bat.percent + " %" : ""

    function remaining(m) {
        return (m === null || m === undefined) ? "" : Math.floor(m / 60) + " h " + ("0" + (m % 60)).slice(-2)
    }

    preferredRepresentation: compactRepresentation
    toolTipMainText: "Mode " + mode
    toolTipSubText: {
        if (!st.mode) return "smokyd ne répond pas"
        let t = st.on_ac ? "Sur secteur" : "Sur batterie" + (bat.minutes_left ? " · ≈ " + remaining(bat.minutes_left) : "")
        if (st.egpu_enabled) t += "\nXG Mobile RTX 3080 actif"
        else if (st.hint === "xg_detected") t += "\nXG Mobile branché : clic pour passer en BEAST"
        return t + "\nClic : SMOKY Helper"
    }

    P5Support.DataSource {
        id: smokyState
        engine: "executable"
        connectedSources: ["cat /run/smoky/state.json"]
        interval: 2000
        onNewData: (source, data) => {
            try { root.st = JSON.parse(data["stdout"]) } catch (e) { root.st = ({}) }
        }
    }

    P5Support.DataSource {
        id: launcher
        engine: "executable"
        onNewData: (source, data) => disconnectSource(source)
    }

    compactRepresentation: MouseArea {
        id: area
        hoverEnabled: true
        Layout.minimumWidth: pill.width + 8
        Layout.preferredWidth: pill.width + 8
        onClicked: launcher.connectSource("smoky-helper")

        Rectangle {
            id: pill
            anchors.centerIn: parent
            height: Math.min(parent.height - 6, 24)
            width: row.implicitWidth + 20
            radius: height / 2
            color: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, area.containsMouse ? 0.22 : 0.12)
            border.width: 1
            border.color: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.55)
            Behavior on color { ColorAnimation { duration: 300 } }

            Row {
                id: row
                anchors.centerIn: parent
                spacing: 7
                Rectangle {
                    width: 7; height: 7; radius: 4
                    color: root.accent
                    anchors.verticalCenter: parent.verticalCenter
                    SequentialAnimation on opacity {
                        running: root.mode === "BEAST" || root.st.hint === "xg_detected"
                        loops: Animation.Infinite
                        NumberAnimation { to: 0.3; duration: 800 }
                        NumberAnimation { to: 1; duration: 800 }
                    }
                }
                Text {
                    text: root.mode
                    color: "#F2F2F4"
                    font.pixelSize: 11
                    font.letterSpacing: 1.5
                    font.weight: Font.DemiBold
                    anchors.verticalCenter: parent.verticalCenter
                }
                Text {
                    visible: root.battery !== ""
                    text: root.battery
                    color: "#B8B8C0"
                    font.pixelSize: 11
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
        }
    }
}
