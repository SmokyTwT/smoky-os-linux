// Puce / bouton tactile : neutre, ou « active » teintée de son accent.
import QtQuick
import QtQuick.Controls.Basic

Button {
    id: chip
    property bool active: false
    property color accent: Theme.glacier
    implicitHeight: Theme.touch      // 44 px : cible tactile
    leftPadding: 14; rightPadding: 14
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.Button
    Accessible.checked: active
    background: Rectangle {
        radius: Theme.radiusMd
        color: chip.active ? Theme.alpha(chip.accent, 0.16) : (chip.down ? Theme.strokeStrong : (chip.hovered ? Theme.hover : Theme.raised))
        border.color: chip.visualFocus ? Theme.ink : (chip.active ? chip.accent : Theme.strokeStrong)
        border.width: chip.active || chip.visualFocus ? 1.5 : 1
        opacity: chip.enabled ? 1 : 0.45
        Behavior on color { ColorAnimation { duration: Theme.fast } }
    }
    contentItem: Text {
        text: chip.text; color: Theme.ink
        font.family: Theme.text; font.pixelSize: Theme.sizeBody
        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
}
