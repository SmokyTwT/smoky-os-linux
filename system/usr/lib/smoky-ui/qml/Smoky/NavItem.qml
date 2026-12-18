// Entrée de la navigation latérale : 44 px, active = fond clair + trait glacier à gauche (charte).
import QtQuick
import QtQuick.Controls.Basic

Button {
    id: nav
    property bool active: false
    property color accent: Theme.glacier
    property string badge: ""             // compteur à droite (« 3 »), facultatif
    implicitHeight: Theme.touch
    leftPadding: 14; rightPadding: 12
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.PageTab
    Accessible.checked: active
    background: Rectangle {
        radius: Theme.radiusSm
        color: nav.active ? Qt.rgba(1, 1, 1, 0.08) : (nav.down ? Theme.raised : (nav.hovered ? Qt.rgba(1, 1, 1, 0.04) : "transparent"))
        border.color: nav.visualFocus ? Theme.ink : "transparent"
        Behavior on color { ColorAnimation { duration: Theme.fast } }
        Rectangle {
            visible: nav.active
            anchors { left: parent.left; verticalCenter: parent.verticalCenter }
            width: 3; height: parent.height - 16; radius: 1.5
            color: nav.accent
        }
    }
    contentItem: Item {
        implicitHeight: libelle.implicitHeight
        Text {
            id: libelle
            anchors.left: parent.left; anchors.right: pastille.left; anchors.verticalCenter: parent.verticalCenter
            text: nav.text
            color: nav.active ? Theme.ink : Theme.silver
            font.family: Theme.text; font.pixelSize: Theme.sizeBody
            font.weight: nav.active ? Font.DemiBold : Font.Normal
            elide: Text.ElideRight
        }
        Text {
            id: pastille
            anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            text: nav.badge; visible: text !== ""
            color: Theme.dim; font.family: Theme.text; font.pixelSize: Theme.sizeCaption
            font.features: { "tnum": 1 }
        }
    }
}
