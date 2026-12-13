// Titres SMOKY : police « Smoky Fumée » (couleur, dessinée par Qt) ; ou « Smoky Liquide » remplie d'un dégradé métal,
// liseré clair et halo doux, comme le logo et le fond d'écran.
// Dessiné avec Canvas (Context2D) : pas de shader, fonctionne partout
// (Plasma, applis, écran de connexion SDDM, rendu logiciel).
// Une copie identique vit dans le thème SDDM (vérifié par les tests).
import QtQuick

Item {
    id: root
    property string text: ""
    property real pixelSize: 44
    property string family: "Smoky Fumée"
    // Police en couleur (COLRv1 : ruban, volutes, halo dans la police elle-même) : Qt la dessine
    // telle quelle. Le Canvas ne sait tracer que le contour : on le garde pour « Smoky Liquide ».
    readonly property bool couleur: family.indexOf("Fumée") >= 0
    property bool glow: true              // halo blanc autour des lettres
    property bool warm: false             // reflets braise (BEAST)
    property int horizontalAlignment: Text.AlignLeft

    readonly property real pad: glow ? Math.ceil(pixelSize * 0.32) : 2
    implicitWidth: Math.ceil(tm.advanceWidth) + 2
    implicitHeight: Math.ceil(fm.height)

    TextMetrics { id: tm; font.family: root.family; font.pixelSize: Math.max(1, Math.round(root.pixelSize)); text: root.text }
    FontMetrics { id: fm; font: tm.font }

    // bandes du chrome : ciel clair en haut, horizon sombre, sol réfléchi en bas
    readonly property var stops: warm
        ? [[0.0, "#FFF4EE"], [0.34, "#E9CFC4"], [0.50, "#8A5A4E"], [0.58, "#FFE6DA"], [0.80, "#D49A86"], [1.0, "#6E3C30"]]
        : [[0.0, "#FFFFFF"], [0.34, "#D3D5DB"], [0.50, "#767982"], [0.58, "#F5F6F9"], [0.80, "#B4B7BF"], [1.0, "#62656D"]]

    Text {
        visible: root.couleur
        text: root.text
        font.family: root.family
        font.pixelSize: Math.max(1, Math.round(root.pixelSize))
        color: root.warm ? "#FFD9C9" : "#F2F2F4"      // seulement pour un moteur sans couleur
        width: root.width
        horizontalAlignment: root.horizontalAlignment
        renderType: Text.QtRendering
    }

    Canvas {
        id: cv
        visible: !root.couleur
        x: -root.pad; y: -root.pad
        width: Math.max(1, root.width + 2 * root.pad)
        height: Math.max(1, root.height + 2 * root.pad)
        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            if (!root.text) return
            ctx.font = Math.max(1, Math.round(root.pixelSize)) + "px \"" + root.family + "\""
            var w = tm.advanceWidth
            var x = root.pad
            if (root.horizontalAlignment === Text.AlignRight) x = root.pad + root.width - w
            else if (root.horizontalAlignment === Text.AlignHCenter) x = root.pad + (root.width - w) / 2
            var base = root.pad + fm.ascent
            var g = ctx.createLinearGradient(0, base - root.pixelSize * 0.78, 0, base + root.pixelSize * 0.12)
            for (var i = 0; i < root.stops.length; i++) g.addColorStop(root.stops[i][0], root.stops[i][1])
            if (root.glow) {
                ctx.shadowColor = root.warm ? "rgba(255,150,110,0.40)" : "rgba(255,255,255,0.30)"
                ctx.shadowBlur = root.pixelSize * 0.22
                ctx.fillStyle = g
                ctx.fillText(root.text, x, base)
                ctx.shadowBlur = 0
                ctx.shadowColor = "transparent"
            }
            ctx.fillStyle = g
            ctx.fillText(root.text, x, base)
            ctx.lineWidth = Math.max(1, root.pixelSize / 42)
            ctx.strokeStyle = "rgba(255,255,255,0.38)"
            ctx.strokeText(root.text, x, base)
        }
    }
    onTextChanged: cv.requestPaint()
    onPixelSizeChanged: cv.requestPaint()
    onWarmChanged: cv.requestPaint()
    onWidthChanged: cv.requestPaint()
    onHeightChanged: cv.requestPaint()
    Component.onCompleted: cv.requestPaint()
}
