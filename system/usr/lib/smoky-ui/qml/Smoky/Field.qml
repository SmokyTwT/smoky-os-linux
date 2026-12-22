// Champ de saisie : grand (cible tactile), contour glacier quand il a le focus.
// Accessibilité : nom lu par Orca = label (s'il est donné), sinon le texte d'exemple (placeholderText), qui reste
// le nom même une fois le champ rempli ; le texte d'exemple devient la description quand un label existe.
import QtQuick
import QtQuick.Controls.Basic

TextField {
    id: field
    property string label: ""             // étiquette pour le lecteur d'écran (« Montant », « Mot de passe »)
    Accessible.role: Accessible.EditableText
    Accessible.name: label !== "" ? label : placeholderText
    Accessible.description: label !== "" && placeholderText !== label ? placeholderText : ""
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
