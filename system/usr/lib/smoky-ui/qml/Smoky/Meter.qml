// Barre de progression de la charte : 6 px, piste sombre, remplissage argent (ou accent si fourni).
// Accessibilité : barre de progression (valeur, minimumValue et maximumValue lus par Orca), nom = label,
// description = pourcentage (« 40 % », « 130 % » quand le budget est dépassé).
import QtQuick

Rectangle {
    id: m
    property real value: 0                // 0 → 1 (au-delà : plein, teinte d'alerte)
    property color accent: "transparent"  // vide = dégradé argent
    property string label: ""             // nom pour le lecteur d'écran (« Courses », « Batterie »)
    readonly property real minimumValue: 0   // bornes lues par l'interface de valeur d'AT-SPI
    readonly property real maximumValue: 1
    implicitHeight: 6
    radius: 3
    color: Theme.track
    Accessible.role: Accessible.ProgressBar
    Accessible.name: label
    Accessible.description: Math.round(Math.max(0, value) * 100) + " %"
    Rectangle {
        width: parent.width * Math.max(0, Math.min(1, m.value)); height: parent.height; radius: 3
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: m.value > 1 ? Theme.ember : (m.accent.a > 0 ? Qt.darker(m.accent, 1.35) : "#6A6A72") }
            GradientStop { position: 1; color: m.value > 1 ? Theme.emberSoft : (m.accent.a > 0 ? m.accent : Theme.silver) }
        }
        Behavior on width { NumberAnimation { duration: 400; easing.type: Easing.BezierSpline; easing.bezierCurve: Theme.easing } }
    }
}
