// Action à confirmer (supprimer, débrancher…) : un premier toucher arme,
// un second dans les 4 s exécute. Pas de boîte de dialogue : adapté au tactile, impossible par erreur.
// Accessibilité : décrit comme « action à confirmer » ; une fois armé, son nom devient le texte de confirmation et
// le lecteur d'écran l'annonce (Accessible.announce). Au clavier : Tab, Espace ou Entrée (deux fois), Échap désarme.
import QtQuick
import QtQuick.Controls.Basic

Button {
    id: cb
    property string confirmText: "Toucher encore pour confirmer"
    property bool armed: false
    signal confirmed()
    implicitHeight: Theme.touch
    focusPolicy: Qt.StrongFocus
    onClicked: {
        if (armed) { armed = false; disarm.stop(); confirmed() }
        else { armed = true; disarm.restart() }
    }
    onArmedChanged: if (armed) cb.annoncer(cb.confirmText)
    // Qt 6.8 et plus : message parlé sans déplacer le focus (sans effet si aucun lecteur d'écran n'écoute)
    function annoncer(message) {
        if (typeof cb.Accessible.announce === "function") cb.Accessible.announce(message, Accessible.Assertive)
    }
    Timer { id: disarm; interval: Theme.confirmDelay; onTriggered: cb.armed = false }
    Accessible.role: Accessible.Button
    Accessible.name: armed ? confirmText : Theme.nomAccessible(cb.text)
    Accessible.description: armed ? "Activer encore pour confirmer, Échap pour annuler"
                                  : "Action à confirmer : activer deux fois de suite"
    Keys.onReturnPressed: cb.click()
    Keys.onEnterPressed: cb.click()
    Keys.onEscapePressed: (evenement) => {
        if (cb.armed) { cb.armed = false; disarm.stop() }
        else evenement.accepted = false          // pas armé : Échap reste à la fenêtre (fermer un panneau…)
    }
    background: Rectangle {
        radius: Theme.radiusMd
        color: cb.armed ? Theme.dangerFill : (cb.hovered ? Theme.hover : Theme.raised)
        border.color: cb.armed ? Theme.ember : Theme.strokeStrong
        border.width: cb.armed ? 1.5 : 1
        opacity: cb.enabled ? 1 : 0.45
        Behavior on color { ColorAnimation { duration: Theme.fast } }
        FocusRing { control: cb; rayon: Theme.radiusMd }
    }
    contentItem: Text {
        textFormat: Text.PlainText
        text: cb.armed ? cb.confirmText : cb.text
        color: cb.armed ? Theme.emberSoft : Theme.ink
        font.family: Theme.text; font.pixelSize: Theme.sizeBody
        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
        wrapMode: Text.WordWrap
    }
}
