// Barre de titre des applis SMOKY (charte, planches « Applis ») : 44 px, nom de l'appli en Unbounded 500,
// contexte en Inter 12 à droite du nom, actions à droite (mettre les Chip/Button comme enfants).
// Accessibilité : le nom est un titre (Heading) pour Orca, le contexte un texte ; l'ordre de tabulation suit les actions.
import QtQuick
import QtQuick.Controls.Basic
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
    Regard { id: regard }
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
        // « ✦ » après le nom : Claude (v1.22). Le nom fait partie du bouton, la barre ne perd que quelques pixels.
        Text {
            id: etoile
            visible: regard.branche
            text: "✦"; textFormat: Text.PlainText
            color: Theme.glacier; font.pixelSize: 14
            Layout.leftMargin: -Theme.space2
            Accessible.ignored: true
            AbstractButton {
                id: versClaude
                objectName: "boutonClaude"
                x: -etoile.x + nom.x - 4; y: (parent.height - height) / 2
                width: Math.max(Theme.touch, etoile.x + etoile.width - nom.x + 8); height: Theme.touch
                focusPolicy: Qt.StrongFocus
                Accessible.role: Accessible.Button
                Accessible.name: "Demander à Claude"
                Keys.onReturnPressed: click()
                Keys.onEnterPressed: click()
                onClicked: regard.ouvrir()
                HoverHandler { cursorShape: Qt.PointingHandCursor }
                background: Rectangle {
                    radius: Theme.radiusMd
                    color: versClaude.hovered || versClaude.down ? Theme.alpha(Theme.glacier, 0.12) : "transparent"
                    FocusRing { control: versClaude; rayon: Theme.radiusMd }
                }
            }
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
