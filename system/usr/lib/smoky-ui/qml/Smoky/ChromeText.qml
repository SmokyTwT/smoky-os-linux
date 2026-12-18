// Titres et grands chiffres SMOKY, comme la maquette du bureau (3 déc.) : Unbounded, blanc #F2F2F4,
// sans chrome ni halo (v0.73). Grands chiffres (≥ 30 px) en Unbounded Light, comme « 78 % » de la maquette.
// L'API reste celle de l'ancien titre chromé (text, pixelSize, warm, glow, horizontalAlignment) :
// aucune appli n'a besoin d'être modifiée. warm = BEAST : texte braise clair.
// Une copie identique vit dans le thème SDDM (vérifié par les tests).
import QtQuick

Item {
    id: root
    property string text: ""
    property real pixelSize: 44
    property string family: "Unbounded"
    property bool glow: false             // gardé pour compatibilité : la maquette n'a pas de halo
    property bool warm: false             // BEAST
    property int horizontalAlignment: Text.AlignLeft
    property int weight: pixelSize >= 30 ? Font.Light : Font.Medium

    implicitWidth: Math.ceil(tm.advanceWidth) + 2
    implicitHeight: Math.ceil(fm.height)

    TextMetrics { id: tm; font: label.font; text: root.text }
    FontMetrics { id: fm; font: label.font }

    Text {
        id: label
        text: root.text
        font.family: root.family
        font.weight: root.weight
        font.pixelSize: Math.max(1, Math.round(root.pixelSize))
        font.features: { "tnum": 1 }        // chiffres tabulaires : ne bougent pas quand la valeur change
        color: root.warm ? "#FF8A6B" : "#F2F2F4"
        width: root.width
        horizontalAlignment: root.horizontalAlignment
    }
}
