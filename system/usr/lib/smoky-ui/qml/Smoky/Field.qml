// Champ de saisie : grand (cible tactile), contour glacier quand il a le focus.
import QtQuick
import QtQuick.Controls.Basic

TextField {
    id: field
    implicitHeight: Theme.touch
    color: Theme.ink
    placeholderTextColor: Theme.faint
    selectionColor: Theme.alpha(Theme.glacier, 0.4)
    font.family: Theme.text
    font.pixelSize: 15
    leftPadding: 14
    background: Rectangle {
        radius: Theme.radiusMd
        color: Theme.raised
        border.color: field.activeFocus ? Theme.glacier : Theme.strokeStrong
        border.width: field.activeFocus ? 1.5 : 1
    }
}
