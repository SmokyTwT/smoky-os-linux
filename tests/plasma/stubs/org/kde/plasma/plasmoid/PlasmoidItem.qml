// Faux PlasmoidItem pour les tests : affiche la représentation compacte (barre) ou complète (bureau).
import QtQuick
Item {
    id: item
    property Component compactRepresentation
    property Component fullRepresentation
    property var preferredRepresentation
    property string toolTipMainText
    property string toolTipSubText
    property bool expanded: typeof stubForm !== "undefined" && stubForm !== "panel"   // bureau : panneau ouvert
    width: 520; height: 340
    Loader {
        anchors.fill: parent
        sourceComponent: (typeof stubForm !== "undefined" && stubForm === "panel") ? item.compactRepresentation
                         : (item.fullRepresentation || item.compactRepresentation)
    }
}
