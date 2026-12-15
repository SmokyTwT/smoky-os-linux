// Clavier virtuel (Qt Virtual Keyboard) : chargé à part pour que l'écran marche même sans ce module.
// Disposition française (AZERTY) seule : pas de touche « globe » pour changer de langue.
import QtQuick
import QtQuick.VirtualKeyboard
import QtQuick.VirtualKeyboard.Settings

InputPanel {
    id: panel
    objectName: "clavierVirtuel"
    property bool wanted: false
    width: parent ? parent.width : 800
    visible: wanted && active
    externalLanguageSwitchEnabled: false
    Component.onCompleted: {
        VirtualKeyboardSettings.activeLocales = ["fr_FR"]
        VirtualKeyboardSettings.locale = "fr_FR"
    }
}
