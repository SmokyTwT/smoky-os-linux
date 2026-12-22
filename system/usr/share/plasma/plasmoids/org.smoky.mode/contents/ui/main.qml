// Barre du haut SMOKY (maquette) : pastille du mode + mesure + batterie.
//   SILENT  ● SILENT   CPU 46 °C   78 % · 6 h 40
//   BEAST   ● BEAST    GPU 62 °C · 148 W   Secteur · 100 %      (le point pulse en BEAST)
// Données : /run/smoky/state.json (smokyd) ; GPU via /usr/libexec/smoky/stats --gpu-seul, seulement en BEAST.
// Un clic ouvre SMOKY Helper.
// Avis de smokyd (XG Mobile branché, BEAST arrêté sur batterie, XG absent) : un libellé discret à côté de la
// pastille, visible sans survol (au doigt, l'infobulle ne s'ouvre jamais) ; l'explication complète est dans Helper.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as P5Support
import Smoky

PlasmoidItem {
    id: root

    property var st: ({})
    property var gpu: null
    readonly property string mode: st.mode ? st.mode : "SMOKY"
    readonly property bool beast: mode === "BEAST"
    readonly property var bat: st.battery ? st.battery : ({})
    readonly property color accent: beast ? Theme.ember : Theme.glacier

    function hm(m) { return Math.floor(m / 60) + " h " + ("0" + (m % 60)).slice(-2) }
    readonly property string stat: beast
        ? (gpu ? (gpu.veille ? "GPU en veille" : "GPU " + Math.round(gpu.temp) + " °C" + (gpu.power ? " · " + Math.round(gpu.power) + " W" : "")) : "GPU …")
        : (st.cpu_temp_c !== undefined && st.cpu_temp_c !== null ? "CPU " + st.cpu_temp_c + " °C" : "")
    readonly property string battery: bat.percent === undefined ? ""
        : (st.on_ac ? "Secteur · " + bat.percent + " %" : bat.percent + " %" + (bat.minutes_left ? " · " + hm(bat.minutes_left) : ""))

    // libellé court de l'avis (« » : rien à signaler) et sa couleur
    readonly property string avis: st.hint === "xg_detected" ? "XG branché"
                                   : st.hint === "beast_released" ? "BEAST arrêté"
                                   : st.hint === "xg_enabled_but_absent" ? "XG absent" : ""
    readonly property color teinteAvis: st.hint === "beast_released" ? Theme.glacier : Theme.emberSoft
    property real largeurVue: 0        // largeur prise dans la barre (tests)

    function describe() {
        if (!st.mode) return "smokyd ne répond pas"
        var t = st.on_ac ? "Sur secteur" : "Sur batterie"
        if (st.egpu_enabled) t += "\nXG Mobile RTX 3080 actif"
        else if (st.hint === "xg_detected") t += "\nXG Mobile branché : choisis BEAST"
        else if (st.hint === "beast_released") t += "\nBEAST arrêté sur batterie (autonomie)"
        else if (st.hint === "xg_enabled_but_absent") t += "\neGPU activé mais XG Mobile absent"
        return t + "\nClic : SMOKY Helper"
    }

    preferredRepresentation: compactRepresentation
    toolTipMainText: "Mode " + mode
    toolTipSubText: describe()

    P5Support.DataSource {
        engine: "executable"
        connectedSources: ["cat /run/smoky/state.json"]
        interval: 5000                 // smokyd n'écrit son état que toutes les quelques secondes
        onNewData: function (sourceName, data) {
            try { root.st = JSON.parse(data["stdout"]) } catch (e) { root.st = ({}) }
        }
    }
    P5Support.DataSource {
        engine: "executable"
        connectedSources: root.beast ? ["/usr/libexec/smoky/stats --gpu-seul"] : []
        interval: 10000                // script Python + nvidia-smi : pas plus souvent
        onNewData: function (sourceName, data) {
            try { root.gpu = JSON.parse(data["stdout"]).gpu } catch (e) { root.gpu = null }
        }
    }
    P5Support.DataSource {
        id: launcher
        engine: "executable"
        onNewData: function (sourceName, data) { disconnectSource(sourceName) }
    }

    // Plasma 6 récent n'affiche plus la petite vue d'un widget sans vue complète (barre vide sur le Z13,
    // 18 déc.) : la même vue sert aux deux.
    compactRepresentation: vue
    fullRepresentation: vue

    Component {
        id: vue
        Item {
            id: compact
            readonly property real w: Math.max(row.implicitWidth + 12, Theme.touch)
            Binding { target: root; property: "largeurVue"; value: compact.w }
            Layout.minimumWidth: w
            Layout.preferredWidth: w
            Layout.maximumWidth: w
            Layout.fillHeight: true

            Row {
                id: row
                anchors.centerIn: parent
                spacing: 14

                Rectangle {
                    id: pill
                    anchors.verticalCenter: parent.verticalCenter
                    height: 24
                    width: pillRow.implicitWidth + 24
                    radius: 12
                    color: Theme.alpha(root.accent, area.containsMouse ? 0.22 : (root.beast ? 0.14 : 0.08))
                    border.width: 1
                    border.color: Theme.alpha(root.accent, root.beast ? 0.55 : 0.35)
                    Behavior on color { ColorAnimation { duration: 300 } }
                    Row {
                        id: pillRow
                        anchors.centerIn: parent
                        spacing: 8
                        Item {
                            width: 7; height: 7
                            anchors.verticalCenter: parent.verticalCenter
                            Rectangle {   // halo
                                anchors.centerIn: parent; width: 15; height: 15; radius: 8
                                color: Theme.alpha(root.accent, 0.35)
                                opacity: dot.opacity * 0.8
                            }
                            Rectangle {
                                id: dot
                                anchors.fill: parent; radius: 4
                                color: root.accent
                                // 3 pulsations quand le mode ou l'alerte XG change, puis fixe : une animation
                                // sans fin forçait KWin à redessiner la barre en permanence (22–31 % du processeur)
                                SequentialAnimation on opacity {
                                    id: pulse
                                    running: false
                                    loops: 3
                                    NumberAnimation { to: 0.35; duration: 700; easing.type: Easing.InOutSine }
                                    NumberAnimation { to: 1; duration: 700; easing.type: Easing.InOutSine }
                                }
                                property string signal: root.mode + (root.st.hint === "xg_detected" ? "+xg" : "")
                                onSignalChanged: if (root.beast || root.st.hint === "xg_detected") pulse.restart()
                            }
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: root.mode
                            color: Theme.ink
                            font.family: Theme.display
                            font.pixelSize: 11
                            font.letterSpacing: 1.3
                            font.weight: Font.Medium
                        }
                    }
                }
                // avis de smokyd : point + libellé, juste après la pastille
                Row {
                    anchors.verticalCenter: parent.verticalCenter
                    visible: root.avis !== ""
                    spacing: 6
                    Rectangle {
                        anchors.verticalCenter: parent.verticalCenter
                        width: 6; height: 6; radius: 3
                        color: root.teinteAvis
                    }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: root.avis
                        color: root.teinteAvis
                        font.family: Theme.text
                        font.pixelSize: 12
                        font.weight: Font.Medium
                    }
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    visible: text !== ""
                    text: root.stat
                    color: Theme.silver
                    font.family: Theme.text
                    font.pixelSize: 13
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    visible: text !== ""
                    text: root.battery
                    color: Theme.ink
                    font.family: Theme.text
                    font.pixelSize: 13
                }
            }

            MouseArea {
                id: area
                anchors.fill: parent
                hoverEnabled: true
                onClicked: launcher.connectSource("smoky-helper")
                Accessible.role: Accessible.Button
                Accessible.name: "Mode " + root.mode + (root.avis !== "" ? " : " + root.avis : "") + ", ouvrir SMOKY Helper"
            }
        }
    }
}
