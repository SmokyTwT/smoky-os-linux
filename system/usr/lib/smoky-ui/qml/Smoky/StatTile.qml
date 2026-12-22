// Tuile chiffrée (« Compte courant 684,50 € », « CPU 46 °C ») : légende Inter 12, valeur Inter 600 17,
// chiffres tabulaires (ne bougent pas quand la valeur change).
import QtQuick
import QtQuick.Layouts

Rectangle {
    id: tuile
    property string label: ""
    property string value: ""
    property color valueColor: Theme.ink
    property bool large: false            // grande valeur en Unbounded Light (28 px), comme Campus
    implicitHeight: col.implicitHeight + 24
    implicitWidth: Math.max(120, col.implicitWidth + 28)
    radius: Theme.radiusSm
    color: Theme.raised
    Accessible.role: Accessible.StaticText
    Accessible.name: label + " : " + value
    ColumnLayout {
        id: col
        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 14; rightMargin: 14 }
        spacing: 2
        Text { textFormat: Text.PlainText; Accessible.ignored: true; text: tuile.label; color: Theme.dim; font.family: Theme.text; font.pixelSize: Theme.sizeCaption; elide: Text.ElideRight; Layout.fillWidth: true }
        Text {
            textFormat: Text.PlainText
            objectName: "valeur"
            Accessible.ignored: true      // déjà lu dans le nom de la tuile (« CPU : 46 °C »)
            text: tuile.value
            color: tuile.valueColor
            font.family: tuile.large ? Theme.display : Theme.text
            font.weight: tuile.large ? Font.Light : Font.DemiBold
            font.pixelSize: tuile.large ? 28 : Theme.sizeTitle
            font.features: { "tnum": 1 }
            // un montant ne s'élide pas : le chiffre rétrécit pour tenir (« 1 234 567,89 € » à deux tuiles de front),
            // jusqu'à la taille d'une légende ; l'ellipse n'est que le dernier recours, signalé par les tests
            fontSizeMode: Text.HorizontalFit; minimumPixelSize: Theme.sizeCaption; verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight; Layout.fillWidth: true
        }
    }
}
