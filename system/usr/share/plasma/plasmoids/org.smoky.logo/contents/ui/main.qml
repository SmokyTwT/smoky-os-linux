// Logo SMOKY de la barre du haut : « smoky » écrit dans la police chromée « Smoky Liquide »
// (le chrome, le halo et les étoiles sont dans la police elle-même). Un clic ouvre le menu des
// applications (le lanceur placé au début du dock), comme le logo Pomme d'un Mac.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as P5Support

PlasmoidItem {
    id: root
    preferredRepresentation: compactRepresentation
    toolTipMainText: "SMOKY OS"
    toolTipSubText: "Applications"

    // même commande avec qdbus6 (Fedora) ou qdbus : ouvre/ferme le lanceur d'applications
    readonly property string ouvrir: "for q in qdbus6 qdbus-qt6 qdbus; do command -v $q >/dev/null && exec $q org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.activateLauncherMenu; done"

    P5Support.DataSource {
        id: exec
        engine: "executable"
        onNewData: (src) => disconnectSource(src)
    }

    compactRepresentation: MouseArea {
        id: zone
        objectName: "logoSmoky"
        hoverEnabled: true
        Layout.minimumWidth: mot.implicitWidth + 14
        Layout.preferredWidth: mot.implicitWidth + 14
        Layout.fillHeight: true
        onClicked: exec.connectSource("sh -c '" + root.ouvrir + "'")

        Text {
            id: mot
            anchors.centerIn: parent
            anchors.verticalCenterOffset: -height * 0.04
            text: "smoky"
            color: "#F2F3F7"                 // couleur de secours si le moteur ne dessine pas le chrome
            font.family: "Smoky Liquide"
            font.pixelSize: Math.max(14, Math.round(zone.height * 0.66))
            scale: zone.pressed ? 0.94 : (zone.containsMouse ? 1.06 : 1.0)
            Behavior on scale { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
        }
    }
}
