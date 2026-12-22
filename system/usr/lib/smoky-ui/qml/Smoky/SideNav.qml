// Colonne de navigation des applis (charte) : verre dépoli, trait à droite ; y mettre des NavItem.
// En fenêtre étroite (mode tablette), l'appli peut la masquer et garder des puces en haut.
// Accessibilité : liste d'onglets nommée « Navigation » pour le lecteur d'écran.
import QtQuick
import QtQuick.Layouts

Rectangle {
    id: col
    default property alias items: liste.data
    implicitWidth: Theme.navWidth
    color: Theme.glass
    Accessible.role: Accessible.PageTabList   // les NavItem sont ses onglets (Tab ou flèches pour les parcourir)
    Accessible.name: "Navigation"
    Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: Theme.stroke }
    ColumnLayout {
        id: liste
        anchors { fill: parent; topMargin: Theme.space4; bottomMargin: Theme.space4; leftMargin: 10; rightMargin: 11 }
        spacing: Theme.space1
    }
}
