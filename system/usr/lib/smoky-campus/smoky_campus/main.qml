// SMOKY CAMPUS — Moodle de l'université (charte « Chrome liquide sombre », tactile)
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Smoky

ApplicationWindow {
    id: win
    width: 1180
    height: 820
    minimumWidth: 760
    minimumHeight: 560
    visible: true
    title: "SMOKY CAMPUS"
    color: Theme.bg

    readonly property color ink: Theme.ink
    readonly property color dim: Theme.dim
    readonly property color glacier: Theme.glacier
    readonly property color ember: Theme.ember
    // Fenêtre étroite (demi-écran du Z13, ~770 px, ou 960 px) : trois colonnes ne tiennent pas (contenu du cours
    // réduit à 150 px, « Télécharger » coupé, v0.97). La colonne « À rendre » s'ouvre alors à la place du cours,
    // avec le bouton « À rendre » de la barre (comme « Devoirs » dans Planner).
    readonly property bool narrow: width < 1100
    property bool asgOpen: false

    component Label2: Caption {}          // titres de section de la charte (Unbounded 500, capitales espacées)

    // ---------------------------------------------------------------- barre de titre (charte)
    header: TitleBar {
        visible: campus.page === "main"
        title: "Campus"
        context: campus.busy !== "" ? campus.busy : (win.narrow ? "" : campus.fetched)
        Rectangle {
            implicitWidth: stateRow.implicitWidth + 24; implicitHeight: 30; radius: 15
            color: campus.online ? Theme.alpha(Theme.mint, 0.10) : Theme.alpha(Theme.ember, 0.12)
            border.color: campus.online ? Theme.alpha(Theme.mint, 0.5) : Theme.ember
            Accessible.name: campus.online ? "En ligne" : "Hors ligne"
            Row {
                id: stateRow; anchors.centerIn: parent; spacing: 7
                Rectangle { width: 6; height: 6; radius: 3; anchors.verticalCenter: parent.verticalCenter; color: campus.online ? Theme.mint : win.ember }
                Text { text: campus.online ? "En ligne" : "Hors ligne"; color: win.ink; font.pixelSize: 12; font.family: Theme.text }
            }
        }
        Text { visible: !win.narrow; text: campus.user; color: win.dim; font.pixelSize: 13; font.family: Theme.text }
        Chip {
            objectName: "boutonARendre"
            visible: win.narrow; active: win.asgOpen
            text: campus.assignments.length > 0 ? "À rendre · " + campus.assignments.length : "À rendre"
            onClicked: win.asgOpen = !win.asgOpen
        }
        Chip { text: "Mettre à jour"; onClicked: campus.refresh() }
        Chip { text: "Se déconnecter"; onClicked: campus.logout() }
    }

    // ---------------------------------------------------------------- page de connexion
    Item {
        anchors.fill: parent
        visible: campus.page === "login"

        Glass {
            anchors.centerIn: parent
            width: Math.min(480, parent.width - 40)
            height: loginCol.implicitHeight + 56
            ColumnLayout {
                id: loginCol
                x: 28; y: 28; width: parent.width - 56
                spacing: 12
                ChromeText { objectName: "nomAppli"; text: "Campus"; pixelSize: 30; weight: Font.Medium; Accessible.name: "Campus" }
                Text {
                    Layout.fillWidth: true; wrapMode: Text.WordWrap; color: win.dim; font.pixelSize: 13
                    text: "Connecte-toi à la Moodle de ton université. Ton mot de passe n'est jamais enregistré : seul le jeton donné par Moodle est gardé, dans le trousseau chiffré du système."
                }
                Field {
                    id: siteF; Layout.fillWidth: true
                    placeholderText: "Adresse de la Moodle (ex. moodle.mon-universite.fr)"
                    inputMethodHints: Qt.ImhUrlCharactersOnly | Qt.ImhNoAutoUppercase
                    onEditingFinished: if (text.trim() !== "") campus.checkSite(text)
                }
                Field {
                    id: userF; Layout.fillWidth: true; visible: campus.loginMode === "password"
                    placeholderText: "Identifiant universitaire"; inputMethodHints: Qt.ImhNoAutoUppercase
                }
                Field {
                    id: passF; Layout.fillWidth: true; visible: campus.loginMode === "password"
                    placeholderText: "Mot de passe"; echoMode: TextInput.Password
                    onAccepted: connectBtn.clicked()
                }
                Chip {
                    id: connectBtn; Layout.fillWidth: true; active: true; implicitHeight: 48
                    visible: campus.loginMode === "password"
                    text: "Se connecter"
                    onClicked: { campus.login(siteF.text, userF.text, passF.text); passF.text = "" }
                }
                Chip {
                    Layout.fillWidth: true; implicitHeight: 48
                    active: campus.loginMode === "sso"
                    text: "Se connecter avec la page de l'université"
                    onClicked: campus.ssoStart(siteF.text)
                }
                Text {
                    visible: !campus.keyringAvailable
                    Layout.fillWidth: true; wrapMode: Text.WordWrap; color: win.ember; font.pixelSize: 12
                    text: "Trousseau indisponible : la connexion ne sera pas gardée après la fermeture."
                }
            }
        }
    }

    // ---------------------------------------------------------------- page principale
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 14
        visible: campus.page === "main"

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 14

            // Cours
            Glass {
                Layout.preferredWidth: 250; Layout.maximumWidth: 250; Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 14; spacing: 8
                    Label2 { text: "MES COURS"; Layout.leftMargin: 4 }
                    ListView {
                        id: courseList
                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 4
                        model: campus.courses
                        delegate: Rectangle {        // comme une entrée de navigation de la charte
                            required property var modelData
                            width: courseList.width; height: 58; radius: Theme.radiusSm
                            color: modelData.current ? Qt.rgba(1, 1, 1, 0.08) : (ma.containsMouse ? Qt.rgba(1, 1, 1, 0.04) : "transparent")
                            Accessible.role: Accessible.PageTab; Accessible.name: modelData.name; Accessible.checked: modelData.current
                            Rectangle { visible: modelData.current; width: 3; height: parent.height - 18; radius: 1.5; color: Theme.glacier; anchors.verticalCenter: parent.verticalCenter }
                            Column {
                                anchors.verticalCenter: parent.verticalCenter; x: 12; width: parent.width - 24; spacing: 2
                                // noms des cours : données de la Moodle, ils peuvent s'élider (nom complet au survol du titre)
                                Text { objectName: "libelleLibre"; width: parent.width; text: modelData.name; color: modelData.current ? win.ink : Theme.silver; font.pixelSize: 14; font.weight: modelData.current ? Font.DemiBold : Font.Normal; elide: Text.ElideRight }
                                Text { objectName: "libelleLibre"; width: parent.width; text: modelData.short; color: win.dim; font.pixelSize: 12; elide: Text.ElideRight }
                            }
                            MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; onClicked: campus.openCourse(modelData.id) }
                        }
                    }
                }
            }

            // Contenu du cours
            Glass {
                objectName: "contenuCours"
                visible: !win.narrow || !win.asgOpen
                Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 600
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 18; spacing: 10
                    Text {
                        objectName: "libelleLibre"              // nom donné par la Moodle : 2 lignes, puis « … »
                        text: campus.courseName; color: win.ink; font.pixelSize: 20; font.weight: Font.DemiBold
                        Layout.fillWidth: true; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                    }
                    ListView {
                        id: secList
                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 14
                        model: campus.sections
                        ScrollBar.vertical: ScrollBar { width: 8 }
                        delegate: Column {
                            required property var modelData
                            width: secList.width - 10
                            spacing: 6
                            // titre de section de la Moodle : il passe à la ligne (v0.97 : il sortait du cadre)
                            Label2 { width: parent.width; wrapMode: Text.WordWrap; text: modelData.name.toUpperCase() }
                            Repeater {
                                model: modelData.items
                                delegate: Rectangle {
                                    id: itemBox
                                    required property var modelData
                                    width: parent.width
                                    height: Math.max(52, itemCol.implicitHeight + 20)
                                    radius: Theme.radiusMd; color: Theme.raised
                                    ColumnLayout {
                                        id: itemCol
                                        x: 14; y: 10; width: parent.width - 28; spacing: 6
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Text {
                                                objectName: "libelleLibre"      // nom de l'activité (Moodle) : 2 lignes, puis « … »
                                                text: itemBox.modelData.name; color: win.ink; font.pixelSize: 14; Layout.fillWidth: true
                                                wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                                            }
                                            Text { text: itemBox.modelData.type; color: win.dim; font.pixelSize: 12 }
                                            Chip {
                                                visible: itemBox.modelData.url !== "" && itemBox.modelData.files.length === 0
                                                text: "Ouvrir"; implicitHeight: Theme.touch
                                                onClicked: campus.openLink(itemBox.modelData.url)
                                            }
                                        }
                                        Repeater {
                                            model: itemBox.modelData.files
                                            delegate: RowLayout {
                                                required property var modelData
                                                Layout.fillWidth: true
                                                Text { objectName: "libelleLibre"; text: "▸ " + modelData.name; color: win.dim; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideMiddle }
                                                Text { text: modelData.size; color: Theme.faint; font.pixelSize: 12 }
                                                Text { visible: modelData.local; text: "hors ligne ✓"; color: win.glacier; font.pixelSize: 12 }
                                                Chip {
                                                    text: modelData.local ? "Ouvrir" : "Télécharger"; implicitHeight: Theme.touch
                                                    active: !modelData.local
                                                    onClicked: campus.openFile(modelData.url, modelData.name)
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                        Text { anchors.centerIn: parent; visible: secList.count === 0; text: "Aucun contenu pour ce cours"; color: win.dim; font.pixelSize: 13 }
                    }
                    // Notes du cours
                    Rectangle {
                        Layout.fillWidth: true
                        visible: campus.grades.length > 0
                        implicitHeight: gradeCol.implicitHeight + 24
                        radius: Theme.radiusMd; color: Theme.raised; border.color: Theme.stroke
                        ColumnLayout {
                            id: gradeCol
                            x: 14; y: 12; width: parent.width - 28; spacing: 6
                            Label2 { text: "MES NOTES" }
                            Repeater {
                                model: campus.grades
                                delegate: RowLayout {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    Text { objectName: modelData.total ? "" : "libelleLibre"; text: modelData.name; color: modelData.total ? win.ink : win.dim; font.pixelSize: 13; font.weight: modelData.total ? Font.DemiBold : Font.Normal; Layout.fillWidth: true; elide: Text.ElideRight }
                                    Text { text: modelData.grade + (modelData.max ? " / " + modelData.max : ""); color: win.ink; font.pixelSize: 14; font.weight: Font.DemiBold }
                                }
                            }
                        }
                    }
                }
            }

            // Devoirs
            Glass {
                objectName: "colonneARendre"
                visible: !win.narrow || win.asgOpen
                Layout.fillWidth: win.narrow
                Layout.preferredWidth: 300; Layout.maximumWidth: win.narrow ? 100000 : 300; Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 16; spacing: 8
                    Label2 { text: "À RENDRE" }
                    ListView {
                        id: asgList
                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 6
                        model: campus.assignments
                        delegate: Rectangle {
                            required property var modelData
                            width: asgList.width; height: asgCol.implicitHeight + 20; radius: Theme.radiusMd; color: Theme.raised
                            border.color: modelData.late ? Qt.rgba(1, 0.42, 0.27, 0.6) : (modelData.soon ? Qt.rgba(0.94, 0.71, 0.43, 0.5) : "transparent")
                            ColumnLayout {
                                id: asgCol
                                x: 12; y: 10; width: parent.width - 24; spacing: 4
                                Text { objectName: "libelleLibre"; text: modelData.name; color: win.ink; font.pixelSize: 14; Layout.fillWidth: true; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight }
                                Text { objectName: "libelleLibre"; text: modelData.course; color: win.dim; font.pixelSize: 12; Layout.fillWidth: true; elide: Text.ElideRight }
                                RowLayout {
                                    Layout.fillWidth: true
                                    Text { text: modelData.due; color: modelData.late ? win.ember : (modelData.soon ? Theme.amber : win.dim); font.pixelSize: 12; Layout.fillWidth: true }
                                    Chip {
                                        implicitHeight: Theme.touch
                                        text: modelData.planned ? "Dans Planner ✓" : "→ Planner"
                                        active: !modelData.planned
                                        enabled: !modelData.planned
                                        onClicked: campus.addToPlanner(modelData.id)
                                    }
                                }
                            }
                        }
                        Text { anchors.centerIn: parent; visible: asgList.count === 0; text: "Rien à rendre"; color: win.dim; font.pixelSize: 13 }
                    }
                }
            }
        }
    }

    // ---------------------------------------------------------------- message
    Rectangle {
        id: toast
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom; anchors.bottomMargin: 24
        width: Math.min(toastText.implicitWidth + 36, win.width - 40); height: 40; radius: 20
        color: Theme.hover; border.color: Theme.strokeStrong
        opacity: 0
        Text { id: toastText; anchors.centerIn: parent; width: Math.min(implicitWidth, win.width - 76); elide: Text.ElideRight; text: campus.message; color: win.ink; font.pixelSize: 13 }
        Connections { target: campus; function onMessageChanged() { toast.opacity = 1; toastTimer.restart() } }
        Timer { id: toastTimer; interval: 4000; onTriggered: toast.opacity = 0 }
        Behavior on opacity { NumberAnimation { duration: 250 } }
    }
}
