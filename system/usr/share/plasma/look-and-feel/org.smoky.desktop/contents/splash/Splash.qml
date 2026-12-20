// SMOKY OS : écran de chargement de la session (ksplashqml), dans la suite de l'écran de démarrage (Plymouth) :
// même noir, même logo au même endroit, trois points qui s'allument avec l'avancée de la session.
// Plasma l'affiche quand le thème global SMOKY est appliqué (kdedefaults/ksplashrc : Engine=KSplashQML,
// Theme=org.smoky.desktop) ; sans lui, Plasma retombait sur l'écran de Breeze (mesuré sur le Z13, v1.01).
// ksplashqml fournit « stage » (1 à 6) et ferme la fenêtre tout seul quand le bureau est prêt.
// Couleurs = charte « Chrome liquide sombre » (Theme.qml : bg, silver, track) : ce thème est chargé hors des
// applis SMOKY, le module Smoky n'y est pas importable. Aucune animation en boucle (rien à calculer pour rien).
import QtQuick

Rectangle {
    id: root
    color: "#070709"                                   // Theme.bg
    property int stage: 0
    readonly property int allumes: Math.max(0, Math.min(3, Math.ceil(stage / 2)))

    Image {
        id: logo
        objectName: "logo"
        source: "images/logo.png"
        width: Math.round(root.width * 0.46)           // comme Plymouth : 46 % de la largeur, centré à 42 %
        height: Math.round(width * sourceSize.height / Math.max(1, sourceSize.width))
        x: Math.round((root.width - width) / 2)
        y: Math.round(root.height * 0.42 - height / 2)
        fillMode: Image.PreserveAspectFit
        smooth: true
        mipmap: true
    }

    Row {
        id: points
        objectName: "points"
        spacing: 20
        anchors.horizontalCenter: parent.horizontalCenter
        y: Math.round(logo.y + logo.height + root.height * 0.06)
        Repeater {
            model: 3
            Rectangle {
                required property int index
                width: 8; height: 8; radius: 4
                color: index < root.allumes ? "#D1D5DB" : "#1F2127"     // Theme.silver / Theme.track
                Behavior on color { ColorAnimation { duration: 250; easing.type: Easing.OutCubic } }
            }
        }
    }
}
