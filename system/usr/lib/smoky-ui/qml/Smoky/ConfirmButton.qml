// Action à confirmer (supprimer, redémarrer sous Windows, débrancher…) : un premier toucher arme,
// un second dans les 4 s exécute. Pas de boîte de dialogue : adapté au tactile, impossible par erreur.
import QtQuick
import QtQuick.Controls.Basic

Button {
    id: cb
    property string confirmText: "Toucher encore pour confirmer"
    property bool armed: false
    signal confirmed()
    implicitHeight: Theme.touch
    onClicked: {
        if (armed) { armed = false; disarm.stop(); confirmed() }
        else { armed = true; disarm.restart() }
    }
    Timer { id: disarm; interval: Theme.confirmDelay; onTriggered: cb.armed = false }
    Accessible.description: armed ? confirmText : ""
    background: Rectangle {
        radius: Theme.radiusMd
        color: cb.armed ? Theme.dangerFill : (cb.hovered ? Theme.hover : Theme.raised)
        border.color: cb.armed ? Theme.ember : (cb.visualFocus ? Theme.ink : Theme.strokeStrong)
        border.width: cb.armed ? 1.5 : 1
        opacity: cb.enabled ? 1 : 0.45
        Behavior on color { ColorAnimation { duration: Theme.fast } }
    }
    contentItem: Text {
        text: cb.armed ? cb.confirmText : cb.text
        color: cb.armed ? Theme.emberSoft : Theme.ink
        font.family: Theme.text; font.pixelSize: Theme.sizeBody
        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
        wrapMode: Text.WordWrap
    }
}
