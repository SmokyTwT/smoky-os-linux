// Énergie SMOKY : panneau de bureau de la maquette.
// SILENT / SECTEUR : batterie, autonomie, consommation, processeur, carte graphique.
// BEAST : XG Mobile RTX 3080, profil performances. Données : /run/smoky/state.json (smokyd).
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as P5Support

PlasmoidItem {
    id: root

    property var st: ({})
    readonly property bool online: st.mode !== undefined
    readonly property string mode: st.mode ? st.mode : "—"
    readonly property bool beast: mode === "BEAST"
    readonly property var bat: st.battery ? st.battery : ({})
    readonly property var hp: st.helper ? st.helper : ({})
    readonly property color accent: beast ? "#FF6A45" : (mode === "SILENT" ? "#9FB8FF" : "#E8E8EC")

    function fr(x, d) { return Number(x).toFixed(d).replace(".", ",") }
    function hm(m) { return (m === null || m === undefined) ? "—" : Math.floor(m / 60) + " h " + ("0" + (m % 60)).slice(-2) }
    function gpuLabel() {
        var g = hp.gpu_current
        return g === "xg" ? "RTX 3080" : g === "eco" ? "3050 Ti coupée" : g === "standard" ? "3050 Ti à la demande" : g === "ultimate" ? "Ultimate" : "—"
    }

    preferredRepresentation: fullRepresentation
    toolTipMainText: "Mode " + mode

    P5Support.DataSource {
        engine: "executable"
        connectedSources: ["cat /run/smoky/state.json"]
        interval: 3000
        onNewData: function (sourceName, data) {
            try { root.st = JSON.parse(data["stdout"]) } catch (e) { root.st = ({}) }
        }
    }
    P5Support.DataSource {
        id: launcher
        engine: "executable"
        onNewData: function (sourceName, data) { disconnectSource(sourceName) }
    }

    fullRepresentation: Item {
        Layout.minimumWidth: 280
        Layout.minimumHeight: 300
        Layout.preferredWidth: 320
        Layout.preferredHeight: 380

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 14
            spacing: 12

            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: root.beast ? "PERFORMANCE" : "ÉNERGIE"
                    color: root.accent; font.pixelSize: 12; font.family: "Fredoka"; font.letterSpacing: 2; font.weight: Font.DemiBold
                }
                Item { Layout.fillWidth: true }
                Rectangle {
                    implicitWidth: modeText.implicitWidth + 20; implicitHeight: 22; radius: 11
                    color: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.13)
                    border.color: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.55)
                    Text { id: modeText; anchors.centerIn: parent; text: root.mode; color: "#F2F2F4"; font.pixelSize: 10; font.family: "Fredoka"; font.letterSpacing: 1.5; font.weight: Font.DemiBold }
                }
            }

            RowLayout {
                spacing: 10
                Text {
                    text: root.bat.percent !== undefined ? root.bat.percent + " %" : "—"
                    color: "#F2F2F4"; font.family: "Fredoka"; font.pixelSize: 42; font.weight: Font.Light
                }
                Text {
                    Layout.alignment: Qt.AlignBottom; Layout.bottomMargin: 8
                    Layout.fillWidth: true; elide: Text.ElideRight
                    text: root.st.on_ac ? (root.hp.charge_limit ? "sur secteur · limite " + root.hp.charge_limit + " %" : "sur secteur")
                                        : "≈ " + root.hm(root.bat.minutes_left) + " restantes"
                    color: "#A4A4AC"; font.pixelSize: 13
                }
            }

            Rectangle {
                Layout.fillWidth: true; height: 6; radius: 3; color: Qt.rgba(1, 1, 1, 0.08)
                Rectangle {
                    width: parent.width * Math.max(0, Math.min(1, (root.bat.percent || 0) / 100)); height: 6; radius: 3
                    gradient: Gradient { orientation: Gradient.Horizontal
                        GradientStop { position: 0; color: "#7C7C84" } GradientStop { position: 1; color: root.accent } }
                    Behavior on width { NumberAnimation { duration: 600 } }
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 2; columnSpacing: 10; rowSpacing: 10
                Repeater {
                    model: [
                        { label: "Consommation", value: root.bat.watts !== null && root.bat.watts !== undefined ? root.fr(root.bat.watts, 1) + " W" : "—" },
                        { label: "Processeur", value: root.st.cpu_temp_c !== null && root.st.cpu_temp_c !== undefined ? root.st.cpu_temp_c + " °C" : "—" },
                        { label: "Fréquence", value: root.st.cpu_mhz ? root.fr(root.st.cpu_mhz / 1000, 1) + " GHz" : "—" },
                        { label: "Carte graphique", value: root.gpuLabel() }
                    ]
                    delegate: Rectangle {
                        required property var modelData
                        Layout.fillWidth: true; Layout.preferredWidth: 10; implicitHeight: 54; radius: 12
                        clip: true
                        color: Qt.rgba(1, 1, 1, 0.05)
                        Column {
                            anchors.verticalCenter: parent.verticalCenter; x: 12; spacing: 2
                            Text { text: modelData.label; color: "#8E8E96"; font.pixelSize: 11 }
                            Text { text: modelData.value; color: "#F2F2F4"; font.pixelSize: 15; font.weight: Font.DemiBold }
                        }
                    }
                }
            }

            Text {
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                visible: root.st.hint === "xg_detected" || !root.online
                text: !root.online ? "smokyd ne répond pas" : "XG Mobile branché : touche pour passer en BEAST"
                color: "#FF8A6B"; font.pixelSize: 12
            }
            Item { Layout.fillHeight: true }
            Text {
                Layout.fillWidth: true
                text: "Profil : " + (root.hp.profile === "auto" || !root.hp.profile ? "automatique" : root.hp.profile) +
                      " · ventilateurs " + (root.hp.fans || "auto")
                color: "#8E8E96"; font.pixelSize: 11; elide: Text.ElideRight
            }
        }
        MouseArea { anchors.fill: parent; onClicked: launcher.connectSource("smoky-helper") }
    }
}
