// Énergie SMOKY : panneau de bureau qui se commande au doigt.
// Lecture : /run/smoky/state.json (smokyd). Action : smokyctl (socket de smokyd, groupe wheel).
// SILENT / SECTEUR : batterie, autonomie ; BEAST : XG Mobile RTX 3080. Mode et limite de charge modifiables ici.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as P5Support
import Smoky

PlasmoidItem {
    id: root

    property var st: ({})
    property string pendingProfile: ""     // retour immédiat au toucher, avant la confirmation de smokyd
    property string pendingCharge: ""
    readonly property bool online: st.mode !== undefined
    readonly property string mode: st.mode ? st.mode : "—"
    readonly property bool beast: mode === "BEAST"
    readonly property var bat: st.battery ? st.battery : ({})
    readonly property var hp: st.helper ? st.helper : ({})
    readonly property string profile: pendingProfile !== "" ? pendingProfile : (hp.profile || "auto")
    readonly property string charge: pendingCharge !== "" ? pendingCharge : String(hp.charge_limit || "")
    readonly property color accent: beast ? Theme.ember : (mode === "SILENT" ? Theme.glacier : Theme.ink)

    function fr(x, d) { return Number(x).toFixed(d).replace(".", ",") }
    function hm(m) { return (m === null || m === undefined) ? "—" : Math.floor(m / 60) + " h " + ("0" + (m % 60)).slice(-2) }
    function gpuLabel() {
        var g = hp.gpu_current
        return g === "xg" ? "RTX 3080" : g === "eco" ? "coupée" : g === "standard" ? "à la demande" : g === "ultimate" ? "Ultimate" : "—"
    }
    function run(cmd) { actions.connectSource(cmd) }
    function setProfile(k) { pendingProfile = k; run("smokyctl profil " + k); settle.restart() }
    function setCharge(k) { pendingCharge = k; run("smokyctl charge " + k); settle.restart() }

    preferredRepresentation: fullRepresentation
    toolTipMainText: "Mode " + mode

    P5Support.DataSource {
        id: state
        engine: "executable"
        connectedSources: ["cat /run/smoky/state.json"]
        interval: 2000
        onNewData: function (sourceName, data) {
            try { root.st = JSON.parse(data["stdout"]) } catch (e) { root.st = ({}) }
        }
    }
    // Commandes envoyées à smokyd ; la réponse « err … » s'affiche sous les boutons
    P5Support.DataSource {
        id: actions
        engine: "executable"
        property string lastError: ""
        onNewData: function (sourceName, data) {
            var out = (data["stdout"] || "") + (data["stderr"] || "")
            lastError = out.indexOf("err") >= 0 ? out.substring(out.indexOf("err") + 3).trim() : ""
            disconnectSource(sourceName)
        }
    }
    // Après 4 s, on se fie de nouveau à l'état publié par smokyd
    Timer { id: settle; interval: 4000; onTriggered: { root.pendingProfile = ""; root.pendingCharge = "" } }

    // Rangée de puces : une seule active, touchable au doigt
    component Segmented: RowLayout {
        id: seg
        property var options: []
        property string current: ""
        property color tint: Theme.glacier
        signal picked(string key)
        spacing: 6
        Repeater {
            model: seg.options
            delegate: Rectangle {
                required property var modelData
                readonly property bool on: seg.current === modelData.k
                Layout.fillWidth: true
                Layout.preferredWidth: 10
                implicitHeight: 38
                radius: Theme.radiusMd
                color: on ? Theme.alpha(seg.tint, 0.18) : (tap.pressed ? Theme.strokeStrong : Theme.alpha("#FFFFFF", 0.07))
                border.color: on ? seg.tint : Theme.alpha("#FFFFFF", 0.11)
                border.width: on ? 1.5 : 1
                Behavior on color { ColorAnimation { duration: Theme.fast } }
                Text {
                    anchors.centerIn: parent
                    text: modelData.t
                    color: Theme.ink
                    font.family: Theme.text
                    font.pixelSize: 13
                    font.weight: on ? Font.Bold : Font.Normal
                }
                MouseArea { id: tap; anchors.fill: parent; onClicked: seg.picked(modelData.k) }
                Accessible.role: Accessible.RadioButton
                Accessible.name: modelData.t
                Accessible.checked: on
            }
        }
    }

    fullRepresentation: Item {
        Layout.minimumWidth: 280
        Layout.minimumHeight: 360
        Layout.preferredWidth: 320
        Layout.preferredHeight: 400

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 16
            spacing: 10

            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: root.beast ? "PERFORMANCE" : "ÉNERGIE"
                    color: root.accent; font.family: Theme.display; font.pixelSize: 12; font.letterSpacing: 2; font.weight: Font.DemiBold
                }
                Item { Layout.fillWidth: true }
                // le badge du mode ouvre SMOKY Helper (réglages complets)
                Rectangle {
                    implicitWidth: modeText.implicitWidth + 30; implicitHeight: 24; radius: 12
                    color: Theme.alpha(root.accent, badge.pressed ? 0.28 : 0.14)
                    border.color: Theme.alpha(root.accent, 0.6)
                    Text { id: modeText; anchors.centerIn: parent; anchors.horizontalCenterOffset: -4; text: root.mode; color: Theme.ink; font.family: Theme.display; font.pixelSize: 10; font.letterSpacing: 1.5; font.weight: Font.DemiBold }
                    Text { anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter; text: "›"; color: Theme.dim; font.pixelSize: 14 }
                    MouseArea { id: badge; anchors.fill: parent; onClicked: root.run("smoky-helper") }
                    Accessible.role: Accessible.Button
                    Accessible.name: "Ouvrir SMOKY Helper"
                }
            }

            RowLayout {
                spacing: 10
                Text {
                    text: root.bat.percent !== undefined ? root.bat.percent + " %" : "—"
                    color: Theme.ink; font.family: Theme.display; font.pixelSize: 40; font.weight: Font.Light
                }
                Text {
                    Layout.alignment: Qt.AlignBottom; Layout.bottomMargin: 8
                    Layout.fillWidth: true; elide: Text.ElideRight
                    text: root.st.on_ac ? "sur secteur" : "≈ " + root.hm(root.bat.minutes_left) + " restantes"
                    color: Theme.dim; font.family: Theme.text; font.pixelSize: 13
                }
            }

            Rectangle {
                Layout.fillWidth: true; height: 6; radius: 3; color: Theme.alpha("#FFFFFF", 0.08)
                Rectangle {
                    width: parent.width * Math.max(0, Math.min(1, (root.bat.percent || 0) / 100)); height: 6; radius: 3
                    gradient: Gradient { orientation: Gradient.Horizontal
                        GradientStop { position: 0; color: "#7C7C84" } GradientStop { position: 1; color: root.accent } }
                    Behavior on width { NumberAnimation { duration: 600 } }
                }
            }

            // trois mesures sur une ligne
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Repeater {
                    model: [
                        { label: "Conso", value: root.bat.watts !== null && root.bat.watts !== undefined ? root.fr(root.bat.watts, 1) + " W" : "—" },
                        { label: "Processeur", value: root.st.cpu_temp_c !== null && root.st.cpu_temp_c !== undefined ? root.st.cpu_temp_c + " °C" : "—" },
                        { label: "Graphique", value: root.gpuLabel() }
                    ]
                    delegate: Rectangle {
                        required property var modelData
                        Layout.fillWidth: true; Layout.preferredWidth: 10
                        implicitHeight: 50; radius: Theme.radiusMd
                        color: Theme.alpha("#FFFFFF", 0.05)
                        clip: true
                        Column {
                            anchors.verticalCenter: parent.verticalCenter; x: 10; width: parent.width - 14; spacing: 1
                            Text { text: modelData.label; color: Theme.dim; font.family: Theme.text; font.pixelSize: 11 }
                            Text { width: parent.width; text: modelData.value; color: Theme.ink; font.family: Theme.text; font.pixelSize: 14; font.weight: Font.Bold; elide: Text.ElideRight }
                        }
                    }
                }
            }

            Text { text: "MODE"; color: Theme.dim; font.family: Theme.display; font.pixelSize: 10; font.letterSpacing: 2; font.weight: Font.DemiBold; Layout.topMargin: 2 }
            Segmented {
                Layout.fillWidth: true
                enabled: root.online
                options: [{ k: "auto", t: "Auto" }, { k: "silent", t: "Silent" }, { k: "secteur", t: "Équilibré" }, { k: "beast", t: "Beast" }]
                current: root.profile
                tint: root.profile === "beast" ? Theme.ember : Theme.glacier
                onPicked: (k) => root.setProfile(k)
            }

            Text { text: "LIMITE DE CHARGE"; color: Theme.dim; font.family: Theme.display; font.pixelSize: 10; font.letterSpacing: 2; font.weight: Font.DemiBold; Layout.topMargin: 2 }
            Segmented {
                Layout.fillWidth: true
                enabled: root.online
                options: [{ k: "60", t: "60 %" }, { k: "80", t: "80 %" }, { k: "100", t: "100 %" }]
                current: root.charge
                onPicked: (k) => root.setCharge(k)
            }

            Text {
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                visible: text !== ""
                text: !root.online ? "smokyd ne répond pas"
                      : actions.lastError !== "" ? actions.lastError
                      : (root.st.hint === "xg_detected" ? "XG Mobile branché : choisis Beast" : "")
                color: Theme.emberSoft; font.family: Theme.text; font.pixelSize: 12
            }
            Item { Layout.fillHeight: true }
        }
    }
}
