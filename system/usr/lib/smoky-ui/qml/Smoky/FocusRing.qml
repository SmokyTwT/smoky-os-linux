// Anneau de focus clavier (accessibilité) : trait de 2 px à l'encre de la charte (Theme.ink, au moins 12:1 sur
// tous les fonds SMOKY, la norme demande 3:1), tracé 2 px à l'intérieur du contrôle : jamais coupé par une liste
// ou un cadre qui découpe. Visible seulement quand le focus vient du clavier (Tab, Maj+Tab, raccourci :
// visualFocus des Qt Quick Controls) : au toucher et à la souris, rien ne change.
// Usage, dans le fond (background) d'un bouton : FocusRing { control: monBouton; rayon: Theme.radiusMd }
import QtQuick

Rectangle {
    id: anneau
    property Item control: null           // le contrôle dont on montre le focus (Button, TextField…)
    property real rayon: Theme.radiusMd   // rayon du contrôle : l'anneau suit sa forme
    objectName: "anneauFocus"
    anchors.fill: parent
    anchors.margins: 2
    radius: Math.max(0, rayon - 2)
    color: "transparent"
    border.color: Theme.ink
    border.width: 2
    visible: control !== null && control.visualFocus === true
}
