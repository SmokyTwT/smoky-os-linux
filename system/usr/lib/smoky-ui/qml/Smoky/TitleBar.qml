// Barre de titre des applis SMOKY (charte, planches « Applis ») : 44 px, nom de l'appli en Unbounded 500,
// contexte en Inter 12 à droite du nom, actions à droite (mettre les Chip/Button comme enfants).
// Accessibilité : le nom est un titre (Heading) pour Orca, le contexte un texte ; l'ordre de tabulation suit les actions.
import QtQuick
import QtQuick.Layouts

Rectangle {
    id: barre
    property string title: ""
    property string context: ""           // ex. « décembre 2026 », « Automatique › Cours 7 »
    property alias titleObjectName: nom.objectName
    property bool actionsFill: false      // true : les actions prennent la largeur restante (fil d'Ariane de Fichiers)
    default property alias actions: zone.data
    implicitHeight: Theme.titleBar + 8
    color: Theme.bar
    Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.stroke }
    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: Theme.space4; anchors.rightMargin: Theme.space3
        spacing: Theme.space3
        Text {
            textFormat: Text.PlainText
            id: nom
            objectName: "nomAppli"
            text: barre.title
            color: Theme.ink
            font.family: Theme.display; font.weight: Font.Medium; font.pixelSize: Theme.sizeAppName
            Accessible.role: Accessible.Heading
            Accessible.name: barre.title
        }
        Text {
            textFormat: Text.PlainText
            text: barre.context; visible: text !== ""
            Accessible.role: Accessible.StaticText
            Accessible.name: barre.context
            color: Theme.dim; font.family: Theme.text; font.pixelSize: Theme.sizeCaption
            font.features: { "tnum": 1 }
            elide: Text.ElideRight
            Layout.fillWidth: true
        }
        Item { Layout.fillWidth: barre.context === "" && !barre.actionsFill }
        RowLayout { id: zone; spacing: Theme.space2; Layout.fillWidth: barre.actionsFill }
    }
}
