// Énergie / Performance — panneau de bureau de la maquette SMOKY, avec de vraies mesures.
// SILENT / SECTEUR : batterie, autonomie, conso, processeur, dGPU, applis les plus gourmandes.
// BEAST : RTX 3080 du XG Mobile (watts, fréquence, température, VRAM, applis sur la carte).
// Données : /run/smoky/state.json (smokyd) + /usr/libexec/smoky/stats (nvidia-smi seulement en BEAST).
// Le mode se change au doigt en bas du panneau (smokyctl).
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as P5Support
import Smoky

PlasmoidItem {
    id: root

    property var st: ({})
    property var stats: ({})
    property string pendingProfile: ""
    readonly property bool online: st.mode !== undefined
    readonly property string mode: st.mode ? st.mode : "—"
    readonly property bool beast: mode === "BEAST"
    readonly property var bat: st.battery ? st.battery : ({})
    readonly property var hp: st.helper ? st.helper : ({})
    readonly property var g: (stats.gpu && beast) ? stats.gpu : null
    readonly property string profile: pendingProfile !== "" ? pendingProfile : (hp.profile || "auto")
    readonly property color accent: beast ? Theme.ember : Theme.glacier

    function fr(x, d) { return Number(x).toFixed(d).replace(".", ",") }
    function hm(m) { return (m === null || m === undefined) ? "" : Math.floor(m / 60) + " h " + ("0" + (m % 60)).slice(-2) }
    function has(x) { return x !== null && x !== undefined }
    function fans() { return hp.fans === "perf" ? "Turbo" : (hp.fans === "quiet" || hp.fans === "silencieux") ? "Silencieux" : "Auto" }
    function dgpu() {
        var c = hp.gpu_current
        return c === "eco" ? "Coupé" : c === "standard" ? "En veille" : c === "ultimate" ? "Actif (MUX)" : c === "xg" ? "XG Mobile" : "—"
    }
    function mhz(v) { var s = String(Math.round(v)); return s.length > 3 ? s.slice(0, -3) + " " + s.slice(-3) : s }

    // ---- valeurs affichées, comme la maquette
    readonly property string bigValue: beast ? (g && has(g.power) ? Math.round(g.power) + " W" : "—")
                                             : (has(bat.percent) ? bat.percent + " %" : "—")
    readonly property string bigCaption: beast ? (g ? g.name + (has(g.clock) ? " · " + mhz(g.clock) + "\u00a0MHz" : "") : "RTX 3080 : mesure…")
                                               : (st.on_ac ? "sur secteur" + (hp.charge_limit ? " · limite " + hp.charge_limit + " %" : "")
                                                           : (bat.minutes_left ? "environ " + hm(bat.minutes_left) + " restantes" : "sur batterie"))
    readonly property real barRatio: beast ? (g && has(g.util) ? g.util / 100 : 0) : (has(bat.percent) ? bat.percent / 100 : 0)
    readonly property var tiles: beast
        ? [{ label: "GPU", value: g && has(g.temp) ? Math.round(g.temp) + " °C" : "—" },
           { label: "VRAM", value: g && has(g.mem_used) ? fr(g.mem_used / 1024, 1) + " / " + Math.round(g.mem_total / 1024) + " Go" : "—" },
           { label: "CPU", value: st.cpu_mhz ? fr(st.cpu_mhz / 1000, 1) + " GHz" : "—" },
           { label: "Ventilateurs", value: fans() }]
        : [{ label: "Consommation", value: has(bat.watts) ? fr(bat.watts, 1) + " W" : "—" },
           { label: "CPU", value: has(st.cpu_temp_c) ? st.cpu_temp_c + " °C" : "—" },
           { label: "Fréquence", value: st.cpu_mhz ? fr(st.cpu_mhz / 1000, 1) + " GHz" : "—" },
           { label: "dGPU", value: dgpu() }]
    readonly property var list: beast ? (g ? g.procs : []) : (stats.top || [])

    function setProfile(k) { pendingProfile = k; actions.connectSource("smokyctl profil " + k); settle.restart() }

    preferredRepresentation: fullRepresentation
    toolTipMainText: "Mode " + mode

    P5Support.DataSource {
        engine: "executable"
        connectedSources: ["cat /run/smoky/state.json"]
        interval: 5000                 // smokyd n'écrit son état que toutes les quelques secondes
        onNewData: function (sourceName, data) {
            try { root.st = JSON.parse(data["stdout"]) } catch (e) { root.st = ({}) }
        }
    }
    // mesures : le GPU n'est interrogé qu'en BEAST (l'interroger le réveille et vide la batterie)
    P5Support.DataSource {
        engine: "executable"
        connectedSources: [root.beast ? "/usr/libexec/smoky/stats --gpu" : "/usr/libexec/smoky/stats"]
        interval: 10000                // script Python (et nvidia-smi en BEAST) : 13 % du processeur toutes les 3 s
        onNewData: function (sourceName, data) {
            try { root.stats = JSON.parse(data["stdout"]) } catch (e) { }
        }
    }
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
    Timer { id: settle; interval: 4000; onTriggered: root.pendingProfile = "" }

    fullRepresentation: Item {
        Layout.minimumWidth: 280
        Layout.minimumHeight: 380
        Layout.preferredWidth: 300
        Layout.preferredHeight: 440

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 20
            spacing: 14

            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: root.beast ? "PERFORMANCE" : "ÉNERGIE"
                    color: root.accent; font.family: Theme.display; font.pixelSize: 13; font.letterSpacing: 1.3; font.weight: Font.Medium
                }
                Item { Layout.fillWidth: true }
                Text {
                    text: root.online ? "en direct" : "smokyd absent"
                    color: root.online ? "#8E8E96" : Theme.emberSoft; font.family: Theme.text; font.pixelSize: 11
                    MouseArea { anchors.fill: parent; anchors.margins: -8; onClicked: actions.connectSource("smoky-helper") }
                }
            }

            RowLayout {
                spacing: 10
                ChromeText { text: root.bigValue; pixelSize: 46; warm: root.beast }
                Text {
                    Layout.alignment: Qt.AlignVCenter
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                    text: root.bigCaption; color: "#A4A4AC"; font.family: Theme.text; font.pixelSize: 13
                }
            }

            Rectangle {
                Layout.fillWidth: true; height: 6; radius: 6; color: Theme.alpha("#FFFFFF", 0.08); clip: true
                Rectangle {
                    width: parent.width * Math.max(0, Math.min(1, root.barRatio)); height: 6; radius: 6
                    gradient: Gradient { orientation: Gradient.Horizontal
                        GradientStop { position: 0; color: "#8A8A92" } GradientStop { position: 1; color: root.accent } }
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 2; columnSpacing: 10; rowSpacing: 10
                Repeater {
                    model: root.tiles
                    delegate: Rectangle {
                        required property var modelData
                        Layout.fillWidth: true; Layout.preferredWidth: 10
                        implicitHeight: 56; radius: 12
                        color: Theme.alpha("#FFFFFF", 0.05)
                        clip: true
                        Column {
                            anchors.verticalCenter: parent.verticalCenter; x: 12; width: parent.width - 18; spacing: 2
                            Text { text: modelData.label; color: "#8E8E96"; font.family: Theme.text; font.pixelSize: 11 }
                            Text { width: parent.width; text: modelData.value; color: Theme.ink; font.family: Theme.text; font.pixelSize: 16; font.weight: Font.DemiBold; elide: Text.ElideRight }
                        }
                    }
                }
            }

            Text {
                text: root.beast ? "CHARGE GPU" : "LES PLUS GOURMANDES"
                color: "#8E8E96"; font.family: Theme.text; font.pixelSize: 11; font.letterSpacing: 0.7
            }
            Repeater {
                model: root.list
                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    Text { Layout.fillWidth: true; text: modelData.name; color: Theme.ink; font.family: Theme.text; font.pixelSize: 13; elide: Text.ElideRight }
                    Text { text: modelData.val; color: "#A4A4AC"; font.family: Theme.text; font.pixelSize: 13 }
                }
            }
            Text {
                visible: root.list.length === 0
                text: root.beast ? "Aucune appli sur la RTX 3080" : "Mesure en cours…"
                color: Theme.faint; font.family: Theme.text; font.pixelSize: 13
            }

            Item { Layout.fillHeight: true }

            // mode, au doigt
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                enabled: root.online
                Repeater {
                    model: [{ k: "auto", t: "Auto" }, { k: "silent", t: "Silent" }, { k: "secteur", t: "Équilibré" }, { k: "beast", t: "Beast" }]
                    delegate: Rectangle {
                        required property var modelData
                        readonly property bool on: root.profile === modelData.k
                        readonly property color tint: modelData.k === "beast" ? Theme.ember : Theme.glacier
                        Layout.fillWidth: true; Layout.preferredWidth: 10
                        implicitHeight: 34; radius: 11
                        color: on ? Theme.alpha(tint, 0.18) : (tap.pressed ? Theme.strokeStrong : Theme.alpha("#FFFFFF", 0.06))
                        border.color: on ? tint : Theme.alpha("#FFFFFF", 0.10)
                        border.width: on ? 1.5 : 1
                        Behavior on color { ColorAnimation { duration: Theme.fast } }
                        Text { anchors.centerIn: parent; text: modelData.t; color: Theme.ink; font.family: Theme.text; font.pixelSize: 12; font.weight: on ? Font.Bold : Font.Normal }
                        MouseArea { id: tap; anchors.fill: parent; onClicked: root.setProfile(modelData.k) }
                        Accessible.role: Accessible.RadioButton
                        Accessible.name: "Mode " + modelData.t
                        Accessible.checked: on
                    }
                }
            }
            Text {
                visible: actions.lastError !== ""
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: actions.lastError
                color: Theme.emberSoft; font.family: Theme.text; font.pixelSize: 12
            }
        }
    }
}
