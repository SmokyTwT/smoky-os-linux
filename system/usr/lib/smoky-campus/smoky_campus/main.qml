// SMOKY CAMPUS — Moodle de l'université (style « Chrome Smoke », tactile)
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

ApplicationWindow {
    id: win
    width: 1180
    height: 820
    minimumWidth: 760
    minimumHeight: 560
    visible: true
    title: "SMOKY CAMPUS"
    color: "#050506"

    readonly property color ink: "#F2F2F4"
    readonly property color dim: "#9A9AA2"
    readonly property color glacier: "#9FB8FF"
    readonly property color ember: "#FF6A45"

    component Glass: Rectangle { radius: 18; color: "#0F0F12"; border.color: "#1E1E24" }

    component Chip: Button {
        id: chip
        property bool active: false
        property color accent: win.glacier
        implicitHeight: 40
        leftPadding: 14; rightPadding: 14
        enabled: campus.busy === "" || !chip.active
        background: Rectangle {
            radius: 12
            color: chip.active ? Qt.rgba(chip.accent.r, chip.accent.g, chip.accent.b, 0.16) : (chip.hovered ? "#1A1A20" : "#141418")
            border.color: chip.active ? chip.accent : "#24242B"
            border.width: chip.active ? 1.5 : 1
            opacity: chip.enabled ? 1 : 0.5
        }
        contentItem: Text { text: chip.text; color: win.ink; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }

    component Field: TextField {
        implicitHeight: 48
        color: win.ink
        placeholderTextColor: "#62626A"
        font.pixelSize: 15
        leftPadding: 14
        background: Rectangle { radius: 12; color: "#141418"; border.color: parent.activeFocus ? win.glacier : "#24242B" }
    }

    component Label2: Text { color: win.dim; font.pixelSize: 11; font.family: "Fredoka"; font.letterSpacing: 2; font.weight: Font.DemiBold }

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
                RowLayout {
                    Image { source: logoUrl; visible: logoUrl !== ""; Layout.preferredHeight: 40; Layout.preferredWidth: 104; fillMode: Image.PreserveAspectFit; mipmap: true }
                    Text { text: "campus"; color: win.dim; font.pixelSize: 17; Layout.alignment: Qt.AlignBottom; Layout.bottomMargin: 6 }
                }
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
            spacing: 8
            Image { source: logoUrl; visible: logoUrl !== ""; Layout.preferredHeight: 36; Layout.preferredWidth: 92; fillMode: Image.PreserveAspectFit; mipmap: true }
            Text { text: "campus"; color: win.dim; font.pixelSize: 15; Layout.alignment: Qt.AlignBottom; Layout.bottomMargin: 6 }
            Item { Layout.preferredWidth: 12 }
            Rectangle {
                implicitWidth: stateRow.implicitWidth + 24; implicitHeight: 30; radius: 15
                color: campus.online ? Qt.rgba(0.62, 0.72, 1, 0.12) : Qt.rgba(1, 0.42, 0.27, 0.12)
                border.color: campus.online ? win.glacier : win.ember
                Row {
                    id: stateRow; anchors.centerIn: parent; spacing: 7
                    Rectangle { width: 7; height: 7; radius: 4; anchors.verticalCenter: parent.verticalCenter; color: campus.online ? win.glacier : win.ember }
                    Text { text: campus.online ? "En ligne" : "Hors ligne"; color: win.ink; font.pixelSize: 12 }
                }
            }
            Text { text: campus.busy !== "" ? campus.busy : campus.fetched; color: win.dim; font.pixelSize: 12; Layout.fillWidth: true; elide: Text.ElideRight }
            Text { text: campus.user; color: win.ink; font.pixelSize: 13 }
            Chip { text: "Mettre à jour"; onClicked: campus.refresh() }
            Chip { text: "Se déconnecter"; onClicked: campus.logout() }
        }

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
                        delegate: Rectangle {
                            required property var modelData
                            width: courseList.width; height: 60; radius: 12
                            color: modelData.current ? "#17171C" : (ma.containsMouse ? "#121216" : "transparent")
                            border.color: modelData.current ? "#2C2C34" : "transparent"
                            Column {
                                anchors.verticalCenter: parent.verticalCenter; x: 12; width: parent.width - 24; spacing: 2
                                Text { width: parent.width; text: modelData.name; color: win.ink; font.pixelSize: 14; elide: Text.ElideRight }
                                Text { width: parent.width; text: modelData.short; color: win.dim; font.pixelSize: 11; elide: Text.ElideRight }
                            }
                            MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; onClicked: campus.openCourse(modelData.id) }
                        }
                    }
                }
            }

            // Contenu du cours
            Glass {
                Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 600
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 18; spacing: 10
                    Text { text: campus.courseName; color: win.ink; font.pixelSize: 20; font.weight: Font.DemiBold; Layout.fillWidth: true; elide: Text.ElideRight }
                    ListView {
                        id: secList
                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 14
                        model: campus.sections
                        ScrollBar.vertical: ScrollBar { width: 8 }
                        delegate: Column {
                            required property var modelData
                            width: secList.width - 10
                            spacing: 6
                            Label2 { text: modelData.name.toUpperCase() }
                            Repeater {
                                model: modelData.items
                                delegate: Rectangle {
                                    id: itemBox
                                    required property var modelData
                                    width: parent.width
                                    height: Math.max(52, itemCol.implicitHeight + 20)
                                    radius: 12; color: "#141418"
                                    ColumnLayout {
                                        id: itemCol
                                        x: 14; y: 10; width: parent.width - 28; spacing: 6
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Text { text: itemBox.modelData.name; color: win.ink; font.pixelSize: 14; Layout.fillWidth: true; elide: Text.ElideRight }
                                            Text { text: itemBox.modelData.type; color: win.dim; font.pixelSize: 11 }
                                            Chip {
                                                visible: itemBox.modelData.url !== "" && itemBox.modelData.files.length === 0
                                                text: "Ouvrir"; implicitHeight: 34
                                                onClicked: campus.openLink(itemBox.modelData.url)
                                            }
                                        }
                                        Repeater {
                                            model: itemBox.modelData.files
                                            delegate: RowLayout {
                                                required property var modelData
                                                Layout.fillWidth: true
                                                Text { text: "▸ " + modelData.name; color: win.dim; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideMiddle }
                                                Text { text: modelData.size; color: "#62626A"; font.pixelSize: 11 }
                                                Text { visible: modelData.local; text: "hors ligne ✓"; color: win.glacier; font.pixelSize: 11 }
                                                Chip {
                                                    text: modelData.local ? "Ouvrir" : "Télécharger"; implicitHeight: 34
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
                        radius: 12; color: "#121216"; border.color: "#1E1E24"
                        ColumnLayout {
                            id: gradeCol
                            x: 14; y: 12; width: parent.width - 28; spacing: 6
                            Label2 { text: "MES NOTES" }
                            Repeater {
                                model: campus.grades
                                delegate: RowLayout {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    Text { text: modelData.name; color: modelData.total ? win.ink : win.dim; font.pixelSize: 13; font.weight: modelData.total ? Font.DemiBold : Font.Normal; Layout.fillWidth: true; elide: Text.ElideRight }
                                    Text { text: modelData.grade + (modelData.max ? " / " + modelData.max : ""); color: win.ink; font.pixelSize: 14; font.weight: Font.DemiBold }
                                }
                            }
                        }
                    }
                }
            }

            // Devoirs
            Glass {
                Layout.preferredWidth: 300; Layout.maximumWidth: 300; Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 16; spacing: 8
                    Label2 { text: "À RENDRE" }
                    ListView {
                        id: asgList
                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 6
                        model: campus.assignments
                        delegate: Rectangle {
                            required property var modelData
                            width: asgList.width; height: asgCol.implicitHeight + 20; radius: 12; color: "#141418"
                            border.color: modelData.late ? Qt.rgba(1, 0.42, 0.27, 0.6) : (modelData.soon ? Qt.rgba(0.94, 0.71, 0.43, 0.5) : "transparent")
                            ColumnLayout {
                                id: asgCol
                                x: 12; y: 10; width: parent.width - 24; spacing: 4
                                Text { text: modelData.name; color: win.ink; font.pixelSize: 14; Layout.fillWidth: true; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight }
                                Text { text: modelData.course; color: win.dim; font.pixelSize: 11; Layout.fillWidth: true; elide: Text.ElideRight }
                                RowLayout {
                                    Layout.fillWidth: true
                                    Text { text: modelData.due; color: modelData.late ? win.ember : (modelData.soon ? "#F0B46E" : win.dim); font.pixelSize: 12; Layout.fillWidth: true }
                                    Chip {
                                        implicitHeight: 32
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
        color: "#1A1A20"; border.color: "#2C2C34"
        opacity: 0
        Text { id: toastText; anchors.centerIn: parent; width: Math.min(implicitWidth, win.width - 76); elide: Text.ElideRight; text: campus.message; color: win.ink; font.pixelSize: 13 }
        Connections { target: campus; function onMessageChanged() { toast.opacity = 1; toastTimer.restart() } }
        Timer { id: toastTimer; interval: 4000; onTriggered: toast.opacity = 0 }
        Behavior on opacity { NumberAnimation { duration: 250 } }
    }
}
