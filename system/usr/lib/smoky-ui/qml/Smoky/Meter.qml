// Barre de progression de la charte : 6 px, piste sombre, remplissage argent (ou accent si fourni).
import QtQuick

Rectangle {
    id: m
    property real value: 0                // 0 → 1 (au-delà : plein, teinte d'alerte)
    property color accent: "transparent"  // vide = dégradé argent
    implicitHeight: 6
    radius: 3
    color: Theme.track
    Accessible.role: Accessible.ProgressBar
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
