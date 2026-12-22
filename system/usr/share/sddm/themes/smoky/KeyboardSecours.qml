// Clavier virtuel de secours : le strict minimum, chargé par Main.qml seulement si KeyboardPanel.qml est en
// erreur (réglage renommé par une mise à jour de Qt, par exemple). Sans aucun InputPanel dans la page, Qt
// Virtual Keyboard ouvre sa propre fenêtre par-dessus l'écran de connexion. Même contrat que KeyboardPanel :
// wanted, active, visible, height.
import QtQuick
import QtQuick.VirtualKeyboard

InputPanel {
    objectName: "clavierVirtuel"
    property bool wanted: false
    width: parent ? parent.width : 800
    visible: wanted && active
}
