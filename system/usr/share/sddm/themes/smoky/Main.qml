// SMOKY OS — écran de connexion (SDDM, Qt 6)
// Fumée argentée en fond, grande horloge fine, carte de verre fumé, clavier virtuel tactile.
// Objets fournis par SDDM : sddm, userModel, sessionModel, keyboard, config.
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Effects

Rectangle {
    id: root
    width: 1920
    height: 1200
    color: "#050506"

    readonly property string uiFont: "Nunito"
    readonly property string displayFont: "Fredoka"
    readonly property color ink: "#F2F2F4"
    readonly property color dim: "#A4A4AC"
    readonly property color accent: config && config.accent ? config.accent : "#9FB8FF"
    readonly property real s: Math.max(0.75, Math.min(1.6, height / 1200))   // échelle selon l'écran
    property int userIndex: userModel && userModel.lastIndex >= 0 ? userModel.lastIndex : 0
    property int sessionIndex: sessionModel && sessionModel.lastIndex >= 0 ? sessionModel.lastIndex : 0
    property bool keyboardWanted: false
    property string error: ""
    property bool busy: false

    function userData(role) {
        var idx = userModel.index(root.userIndex, 0)
        return userModel.data(idx, role)
    }
    // Deux claviers possibles : celui du compositeur (Fedora : maliit sous KWin), via Qt.inputMethod,
    // ou Qt Virtual Keyboard si SDDM l'a chargé (InputMethod=qtvirtualkeyboard).
    function toggleKeyboard(on) {
        keyboardWanted = on
        password.forceActiveFocus()
        if (on) Qt.inputMethod.show(); else Qt.inputMethod.hide()
    }
    function login() {
        if (busy) return
        busy = true
        error = ""
        sddm.login(userRepeater.count > 0 ? userRepeater.itemAt(root.userIndex).userName : "", password.text, root.sessionIndex)
    }

    Connections {
        target: sddm
        function onLoginFailed() {
            root.busy = false
            root.error = "Mot de passe incorrect"
            password.selectAll()
            password.forceActiveFocus()
            shake.restart()
        }
        function onLoginSucceeded() { root.error = "" }
    }

    // Noms et avatars des comptes (le modèle de SDDM n'est lisible que par des délégués)
    Repeater {
        id: userRepeater
        model: userModel
        delegate: Item {
            required property string name
            required property string realName
            required property string icon
            readonly property string userName: name
            readonly property string display: realName !== "" ? realName : name
            readonly property string avatar: icon
        }
    }
    readonly property var currentUser: userRepeater.count > 0 ? userRepeater.itemAt(Math.min(root.userIndex, userRepeater.count - 1)) : null

    Repeater {
        id: sessionRepeater
        model: sessionModel
        delegate: Item { required property string name; readonly property string label: name }
    }

    // ---------------------------------------------------------------- fond
    Image {
        id: bg
        anchors.fill: parent
        source: config && config.background ? (config.background.indexOf("/") === 0 ? "file://" + config.background : config.background) : ""
        fillMode: Image.PreserveAspectCrop
        asynchronous: false
        smooth: true
    }
    // voile pour la lisibilité : plus sombre en bas, comme la maquette
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(0, 0, 0, 0.35) }
            GradientStop { position: 0.45; color: Qt.rgba(0, 0, 0, 0.15) }
            GradientStop { position: 1.0; color: Qt.rgba(0, 0, 0, 0.7) }
        }
    }

    // ---------------------------------------------------------------- horloge
    Column {
        id: clock
        anchors.horizontalCenter: parent.horizontalCenter
        y: parent.height * 0.12
        spacing: 4 * root.s
        property date now: new Date()
        Timer { interval: 1000; running: true; repeat: true; onTriggered: clock.now = new Date() }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: Qt.formatTime(clock.now, "HH:mm")
            color: root.ink
            font.family: root.displayFont
            font.pixelSize: 132 * root.s
            font.weight: Font.Light
            font.letterSpacing: -2
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: {
                var t = Qt.locale("fr_FR").toString(clock.now, "dddd d MMMM")
                return t.charAt(0).toUpperCase() + t.slice(1)
            }
            color: "#D8D8DE"
            font.family: root.uiFont
            font.pixelSize: 22 * root.s
            font.letterSpacing: 1
        }
    }

    // ---------------------------------------------------------------- carte de connexion
    Item {
        id: card
        width: 400 * root.s
        height: cardCol.implicitHeight + 56 * root.s
        anchors.horizontalCenter: parent.horizontalCenter
        readonly property real kbHeight: (keyboardLoader.item && keyboardLoader.item.visible) ? keyboardLoader.item.height
                                         : (Qt.inputMethod.visible ? Qt.inputMethod.keyboardRectangle.height : 0)
        y: kbHeight > 0 ? Math.max(16, parent.height - kbHeight - height - 24) : parent.height * 0.46
        Behavior on y { NumberAnimation { duration: 250; easing.type: Easing.OutCubic } }

        // verre : flou du fond derrière la carte
        ShaderEffectSource {
            id: behind
            anchors.fill: parent
            sourceItem: bg
            sourceRect: Qt.rect(card.x, card.y, card.width, card.height)
            visible: false
        }
        MultiEffect {
            anchors.fill: parent
            source: behind
            blurEnabled: true
            blur: 1.0
            blurMax: 48
            maskEnabled: true
            maskSource: cardMask
        }
        Rectangle { id: cardMask; anchors.fill: parent; radius: 28 * root.s; visible: false; layer.enabled: true }
        Rectangle {
            anchors.fill: parent
            radius: 28 * root.s
            color: Qt.rgba(0.05, 0.05, 0.06, 0.62)
            border.width: 1
            border.color: Qt.rgba(1, 1, 1, 0.14)
        }
        // liseré chromé en haut
        Rectangle {
            anchors.top: parent.top; anchors.horizontalCenter: parent.horizontalCenter
            width: parent.width - 56 * root.s; height: 1
            gradient: Gradient { orientation: Gradient.Horizontal
                GradientStop { position: 0; color: "transparent" }
                GradientStop { position: 0.5; color: Qt.rgba(1, 1, 1, 0.55) }
                GradientStop { position: 1; color: "transparent" }
            }
        }

        ColumnLayout {
            id: cardCol
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.margins: 28 * root.s
            spacing: 14 * root.s

            // avatar : photo du compte, sinon silhouette dans un anneau chromé
            Item {
                Layout.alignment: Qt.AlignHCenter
                width: 104 * root.s; height: width
                Rectangle {
                    anchors.fill: parent; radius: width / 2
                    gradient: Gradient {
                        GradientStop { position: 0; color: "#FFFFFF" }
                        GradientStop { position: 0.4; color: "#8A8A92" }
                        GradientStop { position: 0.6; color: "#E6E6EA" }
                        GradientStop { position: 1; color: "#4E4E56" }
                    }
                }
                Rectangle {
                    anchors.fill: parent; anchors.margins: 3 * root.s; radius: width / 2
                    color: "#101014"
                    Image {
                        id: face
                        anchors.fill: parent; anchors.margins: 2
                        source: root.currentUser && root.currentUser.avatar !== "" ? root.currentUser.avatar : ""
                        fillMode: Image.PreserveAspectCrop
                        visible: false
                        smooth: true
                    }
                    Rectangle { id: faceMask; anchors.fill: face; radius: width / 2; visible: false; layer.enabled: true }
                    MultiEffect {
                        anchors.fill: face; source: face
                        maskEnabled: true; maskSource: faceMask
                        visible: face.status === Image.Ready
                    }
                    Image {
                        anchors.centerIn: parent
                        width: parent.width * 0.62; height: width
                        source: "icones/utilisateur.svg"
                        sourceSize: Qt.size(width, height)
                        visible: face.status !== Image.Ready
                    }
                }
            }

            Text {
                Layout.alignment: Qt.AlignHCenter
                text: root.currentUser ? root.currentUser.display : ""
                color: root.ink
                font.family: root.uiFont
                font.pixelSize: 24 * root.s
                font.weight: Font.DemiBold
            }
            // plusieurs comptes : petites flèches pour changer
            RowLayout {
                Layout.alignment: Qt.AlignHCenter
                visible: userRepeater.count > 1
                spacing: 18 * root.s
                Repeater {
                    model: [{ t: "‹", d: -1 }, { t: "›", d: 1 }]
                    delegate: Text {
                        required property var modelData
                        text: modelData.t; color: root.dim; font.pixelSize: 26 * root.s
                        MouseArea {
                            anchors.fill: parent; anchors.margins: -12
                            onClicked: root.userIndex = (root.userIndex + modelData.d + userRepeater.count) % userRepeater.count
                        }
                    }
                }
            }

            Item {
                Layout.fillWidth: true
                Layout.topMargin: 6 * root.s
                implicitHeight: 52 * root.s
                transform: Translate { id: shakeX }
                SequentialAnimation {
                    id: shake
                    loops: 1
                    NumberAnimation { target: shakeX; property: "x"; to: -12; duration: 50 }
                    NumberAnimation { target: shakeX; property: "x"; to: 12; duration: 70 }
                    NumberAnimation { target: shakeX; property: "x"; to: -8; duration: 70 }
                    NumberAnimation { target: shakeX; property: "x"; to: 0; duration: 60 }
                }
                TextField {
                    id: password
                    anchors.left: parent.left; anchors.right: go.left; anchors.rightMargin: 10 * root.s
                    height: parent.height
                    echoMode: TextInput.Password
                    passwordCharacter: "●"
                    placeholderText: "Mot de passe"
                    placeholderTextColor: "#7A7A82"
                    color: root.ink
                    font.family: root.uiFont
                    font.pixelSize: 17 * root.s
                    leftPadding: 18 * root.s
                    focus: true
                    enabled: !root.busy
                    inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                    background: Rectangle {
                        radius: height / 2
                        color: Qt.rgba(1, 1, 1, password.activeFocus ? 0.10 : 0.07)
                        border.width: password.activeFocus ? 1.5 : 1
                        border.color: root.error !== "" ? "#FF6A45" : (password.activeFocus ? root.accent : Qt.rgba(1, 1, 1, 0.16))
                    }
                    onAccepted: root.login()
                    onTextChanged: if (text !== "") root.error = ""
                }
                Button {
                    id: go
                    anchors.right: parent.right
                    width: parent.height; height: parent.height
                    enabled: password.text !== "" && !root.busy
                    onClicked: root.login()
                    Accessible.name: "Se connecter"
                    background: Rectangle {
                        radius: width / 2
                        gradient: Gradient {
                            GradientStop { position: 0; color: go.enabled ? "#FFFFFF" : "#5A5A62" }
                            GradientStop { position: 1; color: go.enabled ? "#B8B8C0" : "#3A3A40" }
                        }
                    }
                    contentItem: Image {
                        source: "icones/fleche.svg"
                        sourceSize: Qt.size(24 * root.s, 24 * root.s)
                        fillMode: Image.Pad
                        opacity: root.busy ? 0.3 : 1
                    }
                }
            }

            Text {
                Layout.alignment: Qt.AlignHCenter
                Layout.preferredHeight: 18 * root.s
                text: root.error !== "" ? root.error
                      : (root.busy ? "Ouverture de la session…" : (keyboard.capsLock ? "Majuscules activées" : ""))
                color: root.error !== "" ? "#FF8A6B" : root.dim
                font.family: root.uiFont
                font.pixelSize: 14 * root.s
            }
        }
    }

    // ---------------------------------------------------------------- bas de l'écran
    RowLayout {
        id: bottomLeft
        anchors.left: parent.left; anchors.bottom: parent.bottom
        anchors.margins: 28 * root.s
        visible: card.kbHeight === 0
        spacing: 12 * root.s

        GlassButton {
            icon: "icones/clavier.svg"
            label: root.keyboardWanted ? "Masquer le clavier" : "Clavier virtuel"
            active: root.keyboardWanted
            onClicked: root.toggleKeyboard(!root.keyboardWanted)
        }
        GlassButton {
            label: sessionRepeater.count > 0 ? sessionRepeater.itemAt(Math.min(root.sessionIndex, sessionRepeater.count - 1)).label : ""
            visible: sessionRepeater.count > 1
            onClicked: root.sessionIndex = (root.sessionIndex + 1) % sessionRepeater.count
        }
    }

    RowLayout {
        anchors.right: parent.right; anchors.bottom: parent.bottom
        anchors.margins: 28 * root.s
        visible: bottomLeft.visible
        spacing: 12 * root.s
        GlassButton { icon: "icones/veille.svg"; label: "Veille"; visible: sddm.canSuspend; onClicked: sddm.suspend() }
        GlassButton { icon: "icones/redemarrer.svg"; label: "Redémarrer"; visible: sddm.canReboot; onClicked: sddm.reboot() }
        GlassButton { icon: "icones/eteindre.svg"; label: "Éteindre"; visible: sddm.canPowerOff; onClicked: sddm.powerOff() }
    }

    Image {
        anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom
        anchors.bottomMargin: 18 * root.s
        visible: bottomLeft.visible
        source: "logo.png"
        height: 78 * root.s
        fillMode: Image.PreserveAspectFit
        smooth: true; mipmap: true
        opacity: 0.92
    }

    // ---------------------------------------------------------------- clavier virtuel
    Loader {
        id: keyboardLoader
        source: "KeyboardPanel.qml"
        anchors.left: parent.left; anchors.right: parent.right
        y: item && item.visible ? parent.height - item.height : parent.height
        Behavior on y { NumberAnimation { duration: 200 } }
        onLoaded: item.wanted = Qt.binding(function () { return root.keyboardWanted })
    }

    // Toucher l'écran = on utilise le tactile : le clavier virtuel s'ouvre tout seul
    TapHandler {
        acceptedDevices: PointerDevice.TouchScreen
        onTapped: if (!root.keyboardWanted) root.toggleKeyboard(true)
    }

    Component.onCompleted: password.forceActiveFocus()

    // bouton rond de verre avec libellé dessous
    component GlassButton: Item {
        id: gb
        property string icon: ""
        property string label: ""
        property bool active: false
        signal clicked()
        implicitWidth: Math.max(labelText.implicitWidth, bubble.width) + 8
        implicitHeight: (icon !== "" ? bubble.height + 6 * root.s : 0) + labelText.implicitHeight + (icon !== "" ? 0 : 16 * root.s)
        Rectangle {
            id: bubble
            visible: gb.icon !== ""
            anchors.horizontalCenter: parent.horizontalCenter
            width: 52 * root.s; height: width; radius: width / 2
            color: Qt.rgba(1, 1, 1, gbArea.pressed ? 0.20 : (gb.active ? 0.16 : (gbArea.containsMouse ? 0.12 : 0.07)))
            border.color: gb.active ? root.accent : Qt.rgba(1, 1, 1, 0.16)
            Image {
                anchors.centerIn: parent
                source: gb.icon
                sourceSize: Qt.size(24 * root.s, 24 * root.s)
            }
        }
        Rectangle {
            visible: gb.icon === ""
            anchors.fill: labelText; anchors.margins: -10 * root.s
            radius: height / 2
            color: Qt.rgba(1, 1, 1, gbArea.containsMouse ? 0.12 : 0.07)
            border.color: Qt.rgba(1, 1, 1, 0.16)
        }
        Text {
            id: labelText
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: gb.icon !== "" ? 0 : 8 * root.s
            text: gb.label
            color: root.dim
            font.family: root.uiFont
            font.pixelSize: 13 * root.s
        }
        MouseArea { id: gbArea; anchors.fill: parent; hoverEnabled: true; onClicked: gb.clicked() }
    }
}
