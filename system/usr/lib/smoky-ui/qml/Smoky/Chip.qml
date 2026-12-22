// Puce / bouton tactile : neutre, ou « active » teintée de son accent.
// Accessibilité : rôle bouton (état coché = active), nom en toutes lettres pour un signe seul (« ‹ » → Précédent,
// Theme.nomAccessible), Tab pour l'atteindre, Espace ou Entrée pour l'activer, anneau de focus au clavier seulement.
import QtQuick
import QtQuick.Controls.Basic

Button {
    id: chip
    property bool active: false
    property color accent: Theme.glacier
    property bool libre: false       // texte choisi par l'utilisateur (nom de dossier…) : il peut s'élider
    implicitHeight: Theme.touch      // 44 px : cible tactile
    // … et au moins 44 px de large : une puce d'un seul signe (« ↻ ») faisait 41 px (v0.97)
    implicitWidth: Math.max(Theme.touch, implicitContentWidth + leftPadding + rightPadding)
    leftPadding: 14; rightPadding: 14
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.Button
    Accessible.name: Theme.nomAccessible(chip.text)
    // état « coché » lu par Orca : un bouton Qt impose son propre checked à Accessible.checked, on le suit donc
    // (sans checkable, un clic ne le bascule pas : c'est toujours l'appli qui décide de active)
    checked: active
    // Espace active déjà un bouton Qt ; Entrée aussi, comme dans les applis KDE
    Keys.onReturnPressed: chip.click()
    Keys.onEnterPressed: chip.click()
    background: Rectangle {
        radius: Theme.radiusMd
        color: chip.active ? Theme.alpha(chip.accent, 0.16) : (chip.down ? Theme.strokeStrong : (chip.hovered ? Theme.hover : Theme.raised))
        border.color: chip.active ? chip.accent : Theme.strokeStrong
        border.width: chip.active ? 1.5 : 1
        opacity: chip.enabled ? 1 : 0.45
        Behavior on color { ColorAnimation { duration: Theme.fast } }
        FocusRing { control: chip; rayon: Theme.radiusMd }
    }
    contentItem: Text {
        textFormat: Text.PlainText
        objectName: chip.libre ? "libelleLibre" : ""
        text: chip.text; color: Theme.ink
        font.family: Theme.text; font.pixelSize: Theme.sizeBody
        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
}
