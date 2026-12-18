// Panneau de verre (cartes, colonnes) — charte « Chrome liquide sombre » : surface sombre, contour fin,
// reflet d'un pixel en haut (la lumière vient d'en haut, comme sur le bureau).
import QtQuick

Rectangle {
    id: verre
    radius: Theme.radiusLg
    color: Theme.surface
    border.color: Theme.stroke
    Rectangle {
        anchors { top: parent.top; left: parent.left; right: parent.right; topMargin: 1
                  leftMargin: verre.radius * 0.6; rightMargin: verre.radius * 0.6 }
        height: 1
        color: Theme.highlight
    }
}
