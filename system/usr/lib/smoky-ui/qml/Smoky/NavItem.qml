// Entrée de la navigation latérale : 44 px, active = fond clair + trait glacier à gauche (charte).
// Accessibilité : onglet de page (sélectionné = active), nom avec le compteur (« Échéances, 3 »), Tab ou flèches
// haut/bas pour passer d'une entrée à l'autre, Espace ou Entrée pour ouvrir, anneau de focus au clavier seulement.
import QtQuick
import QtQuick.Controls.Basic

Button {
    id: nav
    property bool active: false
    property color accent: Theme.glacier
    property string badge: ""             // compteur à droite (« 3 »), facultatif
    implicitHeight: Theme.touch
    leftPadding: 14; rightPadding: 12
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.PageTab
    Accessible.name: badge !== "" ? nav.text + ", " + badge : nav.text
    Accessible.selected: active
    checked: active                       // état coché lu par Orca (un bouton Qt impose son checked à Accessible)
    Keys.onReturnPressed: nav.click()
    Keys.onEnterPressed: nav.click()
    Keys.onUpPressed: (evenement) => { evenement.accepted = nav.voisin(-1) }
    Keys.onDownPressed: (evenement) => { evenement.accepted = nav.voisin(1) }

    // Donne le focus clavier à l'entrée voisine (pas = -1 : au-dessus, 1 : au-dessous) ; faux s'il n'y en a pas
    // (la flèche reste alors à la liste qui défile, s'il y en a une).
    function voisin(pas) {
        const freres = nav.parent ? nav.parent.children : []
        let i = -1
        for (let k = 0; k < freres.length; k++) if (freres[k] === nav) i = k
        for (let k = i + pas; i >= 0 && k >= 0 && k < freres.length; k += pas) {
            const f = freres[k]
            if (f.activeFocusOnTab && f.visible && f.enabled) { f.forceActiveFocus(Qt.TabFocusReason); return true }
        }
        return false
    }

    background: Rectangle {
        radius: Theme.radiusSm
        color: nav.active ? Qt.rgba(1, 1, 1, 0.08) : (nav.down ? Theme.raised : (nav.hovered ? Qt.rgba(1, 1, 1, 0.04) : "transparent"))
        border.color: "transparent"
        Behavior on color { ColorAnimation { duration: Theme.fast } }
        Rectangle {
            visible: nav.active
            anchors { left: parent.left; verticalCenter: parent.verticalCenter }
            width: 3; height: parent.height - 16; radius: 1.5
            color: nav.accent
        }
        FocusRing { control: nav; rayon: Theme.radiusSm }
    }
    contentItem: Item {
        implicitHeight: libelle.implicitHeight
        Text {
            textFormat: Text.PlainText
            id: libelle
            anchors.left: parent.left; anchors.right: pastille.left; anchors.verticalCenter: parent.verticalCenter
            text: nav.text
            color: nav.active ? Theme.ink : Theme.silver
            font.family: Theme.text; font.pixelSize: Theme.sizeBody
            font.weight: nav.active ? Font.DemiBold : Font.Normal
            elide: Text.ElideRight
        }
        Text {
            textFormat: Text.PlainText
            id: pastille
            anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            text: nav.badge; visible: text !== ""
            color: Theme.dim; font.family: Theme.text; font.pixelSize: Theme.sizeCaption
            font.features: { "tnum": 1 }
        }
    }
}
