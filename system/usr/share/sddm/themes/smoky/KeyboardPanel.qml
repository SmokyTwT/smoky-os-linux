// Clavier virtuel (Qt Virtual Keyboard) : chargé à part pour que l'écran marche même sans ce module.
import QtQuick
import QtQuick.VirtualKeyboard

InputPanel {
    id: panel
    property bool wanted: false
    width: parent ? parent.width : 800
    visible: wanted && active
    externalLanguageSwitchEnabled: false
}
