// SMOKY BUDGET — budget étudiant (style « Chrome Smoke », pensé pour le tactile)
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
    title: "SMOKY BUDGET"
    color: "#050506"

    property string page: "mois"
    readonly property color ink: "#F2F2F4"
    readonly property color dim: "#9A9AA2"
    readonly property color glacier: "#9FB8FF"
    readonly property color ember: "#FF6A45"
    readonly property color mint: "#6FD3A0"
    readonly property bool narrow: width < 1000

    // ---------------------------------------------------------------- petites briques
    component Glass: Rectangle {
        radius: 18
        color: "#0F0F12"
        border.color: "#1E1E24"
    }

    component Caption: Text {
        color: "#C8C8CE"; font.pixelSize: 12; font.family: "Fredoka"; font.letterSpacing: 2; font.weight: Font.DemiBold
    }

    component Chip: Button {
        id: chip
        property bool active: false
        property color accent: win.glacier
        implicitHeight: 40
        leftPadding: 14; rightPadding: 14
        background: Rectangle {
            radius: 12
            color: chip.active ? Qt.rgba(chip.accent.r, chip.accent.g, chip.accent.b, 0.16) : (chip.hovered ? "#1A1A20" : "#141418")
            border.color: chip.active ? chip.accent : "#24242B"
            border.width: chip.active ? 1.5 : 1
        }
        contentItem: Text {
            text: chip.text; color: win.ink; font.pixelSize: 14
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
        }
    }

    component Field: TextField {
        implicitHeight: 44
        color: win.ink
        placeholderTextColor: "#62626A"
        font.pixelSize: 15
        leftPadding: 14
        background: Rectangle { radius: 12; color: "#141418"; border.color: parent.activeFocus ? win.glacier : "#24242B" }
    }

    // Choix de catégorie : pastilles colorées
    component CategoryPicker: Flow {
        id: picker
        property var model: []
        property string current: model.length ? model[0].name : ""
        spacing: 8
        Repeater {
            model: picker.model
            delegate: Chip {
                required property var modelData
                text: modelData.name
                active: picker.current === modelData.name
                accent: modelData.color
                implicitHeight: 36
                onClicked: picker.current = modelData.name
            }
        }
    }

    // Bascule Dépense / Revenu
    component KindSwitch: RowLayout {
        id: ks
        property bool income: false
        spacing: 8
        Chip { text: "Dépense"; active: !ks.income; accent: win.ember; Layout.fillWidth: true; onClicked: ks.income = false }
        Chip { text: "Revenu"; active: ks.income; accent: win.mint; Layout.fillWidth: true; onClicked: ks.income = true }
    }

    // ---------------------------------------------------------------- barre du haut
    header: Rectangle {
        height: 64
        color: "#0E0E11"
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: "#1E1E24" }
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 16; anchors.rightMargin: 16
            spacing: 8
            Image {
                source: logoUrl; visible: logoUrl !== ""
                Layout.preferredHeight: 48; Layout.preferredWidth: 84
                fillMode: Image.PreserveAspectFit; smooth: true; mipmap: true
            }
            Text { text: "budget"; color: win.dim; font.pixelSize: 15; Layout.alignment: Qt.AlignBottom; Layout.bottomMargin: 14 }
            Item { Layout.preferredWidth: 12 }
            Chip { text: "‹"; Layout.preferredWidth: 44; onClicked: budget.prevMonth(); Accessible.name: "Mois précédent" }
            Chip { text: "›"; Layout.preferredWidth: 44; onClicked: budget.nextMonth(); Accessible.name: "Mois suivant" }
            Chip { text: "Ce mois"; visible: !budget.isCurrentMonth; onClicked: budget.thisMonth() }
            Text {
                text: budget.monthLabel
                color: win.ink; font.pixelSize: 17; font.weight: Font.DemiBold
                Layout.leftMargin: 8; elide: Text.ElideRight; Layout.fillWidth: true
            }
            Chip { text: "Mois"; active: win.page === "mois"; onClicked: win.page = "mois" }
            Chip { text: "Fixes"; active: win.page === "fixes"; onClicked: win.page = "fixes" }
            Chip { text: "Budgets"; active: win.page === "budgets"; onClicked: win.page = "budgets" }
            Item { Layout.preferredWidth: 8 }
            Chip { text: "Exporter"; onClicked: budget.exportCsv(); Accessible.name: "Exporter le mois en CSV" }
        }
    }

    footer: Text {
        height: 30
        text: budget.message
        color: win.dim; font.pixelSize: 13
        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
        elide: Text.ElideMiddle
    }

    // ================================================================ page « Mois »
    RowLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 16
        visible: win.page === "mois"

        // ---------------- colonne gauche : bilan + catégories
        ColumnLayout {
            Layout.preferredWidth: win.narrow ? 330 : 400
            Layout.maximumWidth: win.narrow ? 330 : 400
            Layout.fillWidth: false
            Layout.fillHeight: true
            spacing: 16

            Glass {
                Layout.fillWidth: true
                implicitHeight: bilan.implicitHeight + 36
                ColumnLayout {
                    id: bilan
                    anchors.fill: parent; anchors.margins: 18
                    spacing: 10
                    Caption { text: budget.summary.hasBudget ? "RESTE DANS LE BUDGET" : "RESTE CE MOIS" }
                    Text {
                        text: budget.summary.remaining
                        color: budget.summary.remainingNegative ? win.ember : win.ink
                        font.family: "Fredoka"; font.pixelSize: 44; font.weight: Font.Light
                    }
                    Text {
                        visible: budget.summary.daysLeft > 0
                        text: budget.summary.remainingNegative ? "Budget dépassé : on lève le pied"
                              : "≈ " + budget.summary.perDay + " par jour · " + budget.summary.daysLeft + " jour" + (budget.summary.daysLeft > 1 ? "s" : "") + " restant" + (budget.summary.daysLeft > 1 ? "s" : "")
                        color: budget.summary.remainingNegative ? "#FF8A6B" : win.dim; font.pixelSize: 13
                    }
                    Text {
                        visible: budget.summary.hasUpcoming
                        text: "dont " + budget.summary.upcoming + " de dépenses fixes encore à venir"
                        color: win.dim; font.pixelSize: 12
                    }
                    Rectangle {
                        visible: budget.summary.hasBudget
                        Layout.fillWidth: true; height: 6; radius: 3; color: Qt.rgba(1, 1, 1, 0.08)
                        Rectangle {
                            width: parent.width * Math.min(1, budget.summary.usedRatio); height: 6; radius: 3
                            color: budget.summary.usedRatio > 1 ? win.ember : win.glacier
                            Behavior on width { NumberAnimation { duration: 400 } }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true; Layout.topMargin: 6
                        spacing: 10
                        Repeater {
                            model: [
                                { label: "Revenus", value: budget.summary.income, color: win.mint },
                                { label: "Dépenses", value: budget.summary.expense, color: win.ink },
                                { label: "Solde", value: budget.summary.balance, color: budget.summary.balanceNegative ? win.ember : win.ink }
                            ]
                            delegate: Rectangle {
                                required property var modelData
                                Layout.fillWidth: true; Layout.preferredWidth: 10
                                implicitHeight: 56; radius: 12; color: Qt.rgba(1, 1, 1, 0.05)
                                Column {
                                    anchors.verticalCenter: parent.verticalCenter; x: 12; width: parent.width - 16; spacing: 2
                                    Text { text: modelData.label; color: "#8E8E96"; font.pixelSize: 11 }
                                    Text { width: parent.width; text: modelData.value; color: modelData.color; font.pixelSize: 14; font.weight: Font.DemiBold; elide: Text.ElideRight }
                                }
                            }
                        }
                    }
                }
            }

            Glass {
                Layout.fillWidth: true
                Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 18
                    spacing: 12
                    Caption { text: "PAR CATÉGORIE" }
                    Text {
                        visible: budget.summary.categories.length === 0
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "Aucune dépense ce mois-ci. Fixe des budgets dans l'onglet Budgets pour suivre chaque poste."
                        color: win.dim; font.pixelSize: 13
                    }
                    ListView {
                        Layout.fillWidth: true; Layout.fillHeight: true
                        clip: true; spacing: 12
                        model: budget.summary.categories
                        delegate: ColumnLayout {
                            required property var modelData
                            width: ListView.view.width
                            spacing: 5
                            RowLayout {
                                Layout.fillWidth: true
                                Rectangle { width: 8; height: 8; radius: 4; color: modelData.color }
                                Text { text: modelData.name; color: win.ink; font.pixelSize: 14; Layout.fillWidth: true; elide: Text.ElideRight }
                                Text {
                                    text: modelData.spentText + (modelData.budgetText ? " / " + modelData.budgetText : "")
                                    color: modelData.over ? win.ember : win.dim; font.pixelSize: 13
                                }
                            }
                            Rectangle {
                                Layout.fillWidth: true; height: 5; radius: 3; color: Qt.rgba(1, 1, 1, 0.07)
                                Rectangle {
                                    width: parent.width * Math.min(1, modelData.ratio); height: 5; radius: 3
                                    color: modelData.over ? win.ember : modelData.color
                                }
                            }
                        }
                    }
                }
            }
        }

        // ---------------- colonne droite : ajout rapide + opérations
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 16

            Glass {
                Layout.fillWidth: true
                implicitHeight: ajout.implicitHeight + 36
                ColumnLayout {
                    id: ajout
                    anchors.fill: parent; anchors.margins: 18
                    spacing: 12
                    Caption { text: "AJOUTER" }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        KindSwitch { id: kind; Layout.preferredWidth: 240 }
                        Field {
                            id: amount
                            Layout.preferredWidth: 150
                            placeholderText: "0,00 €"
                            inputMethodHints: Qt.ImhFormattedNumbersOnly
                            font.pixelSize: 18
                            onAccepted: addBtn.clicked()
                        }
                        Field {
                            id: label
                            Layout.fillWidth: true
                            placeholderText: kind.income ? "Libellé (facultatif)" : "Libellé : Leclerc, ciné…"
                            onAccepted: addBtn.clicked()
                        }
                    }
                    CategoryPicker {
                        id: cat
                        Layout.fillWidth: true
                        model: kind.income ? budget.incomeCategories : budget.expenseCategories
                        current: "Courses"
                        onModelChanged: current = kind.income ? model[0].name : "Courses"
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Text {
                            text: budget.isCurrentMonth ? "Date : aujourd'hui" : "Date : 1er " + budget.monthLabel.toLowerCase()
                            color: win.dim; font.pixelSize: 12; Layout.fillWidth: true
                        }
                        Chip {
                            id: addBtn
                            text: kind.income ? "+ Ajouter le revenu" : "+ Ajouter la dépense"
                            active: true
                            accent: kind.income ? win.mint : win.ember
                            onClicked: {
                                if (budget.addOperation(kind.income ? "revenu" : "depense", amount.text, cat.current, label.text, "")) {
                                    amount.text = ""; label.text = ""
                                }
                            }
                        }
                    }
                }
            }

            Glass {
                Layout.fillWidth: true
                Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 18
                    spacing: 6
                    Caption { text: "OPÉRATIONS" }
                    Text {
                        visible: budget.operations.length === 0
                        text: "Rien ce mois-ci."; color: win.dim; font.pixelSize: 13
                    }
                    ListView {
                        id: ops
                        Layout.fillWidth: true; Layout.fillHeight: true
                        clip: true
                        model: budget.operations
                        property string armed: ""
                        delegate: Item {
                            required property var modelData
                            width: ops.width
                            height: modelData.day !== "" ? 76 : 50
                            Text {
                                visible: modelData.day !== ""
                                y: 8; text: modelData.day; color: "#8E8E96"; font.pixelSize: 12; font.capitalization: Font.AllUppercase; font.letterSpacing: 1
                            }
                            Rectangle {
                                anchors.bottom: parent.bottom; width: parent.width; height: 46; radius: 12
                                color: ops.armed === modelData.id ? "#2A1712" : (rowArea.containsMouse ? "#141418" : "transparent")
                                RowLayout {
                                    anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10
                                    spacing: 12
                                    Rectangle { width: 4; height: 28; radius: 2; color: modelData.color }
                                    Column {
                                        Layout.fillWidth: true
                                        Text { width: parent.width; text: modelData.label + (modelData.fixed ? "  ·  fixe" : ""); color: win.ink; font.pixelSize: 14; elide: Text.ElideRight }
                                        Text { width: parent.width; text: modelData.category; color: "#8E8E96"; font.pixelSize: 12; elide: Text.ElideRight }
                                    }
                                    Text {
                                        text: ops.armed === modelData.id ? "Toucher encore pour supprimer" : modelData.amount
                                        color: ops.armed === modelData.id ? "#FF8A6B" : (modelData.income ? win.mint : win.ink)
                                        font.pixelSize: ops.armed === modelData.id ? 13 : 15; font.weight: Font.DemiBold
                                    }
                                }
                                MouseArea {
                                    id: rowArea
                                    anchors.fill: parent; hoverEnabled: true
                                    onClicked: {
                                        if (ops.armed === modelData.id) { ops.armed = ""; budget.removeOperation(modelData.id) }
                                        else { ops.armed = modelData.id; disarm.restart() }
                                    }
                                }
                            }
                        }
                        Timer { id: disarm; interval: 4000; onTriggered: ops.armed = "" }
                    }
                }
            }
        }
    }

    // ================================================================ page « Fixes »
    RowLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 16
        visible: win.page === "fixes"

        Glass {
            Layout.fillWidth: true
            Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 18
                spacing: 10
                Caption { text: "CHAQUE MOIS" }
                Text {
                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                    text: "Loyer, abonnements, bourse, APL… comptés automatiquement le jour prévu. Toucher deux fois pour arrêter."
                    color: win.dim; font.pixelSize: 13
                }
                ListView {
                    id: recs
                    Layout.fillWidth: true; Layout.fillHeight: true
                    clip: true; spacing: 6
                    model: budget.recurring
                    property string armed: ""
                    delegate: Rectangle {
                        required property var modelData
                        width: recs.width; height: 54; radius: 12
                        color: recs.armed === modelData.id ? "#2A1712" : "#141418"
                        border.color: "#24242B"
                        RowLayout {
                            anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12
                            spacing: 12
                            Rectangle { width: 4; height: 30; radius: 2; color: modelData.color }
                            Column {
                                Layout.fillWidth: true
                                Text { width: parent.width; text: modelData.label; color: win.ink; font.pixelSize: 14; elide: Text.ElideRight }
                                Text { text: "le " + modelData.day + " · " + modelData.category; color: "#8E8E96"; font.pixelSize: 12 }
                            }
                            Text {
                                text: recs.armed === modelData.id ? "Toucher encore pour arrêter" : modelData.amount
                                color: recs.armed === modelData.id ? "#FF8A6B" : (modelData.income ? win.mint : win.ink)
                                font.pixelSize: 15; font.weight: Font.DemiBold
                            }
                        }
                        MouseArea {
                            anchors.fill: parent
                            onClicked: {
                                if (recs.armed === modelData.id) { recs.armed = ""; budget.stopRecurring(modelData.id) }
                                else { recs.armed = modelData.id; recDisarm.restart() }
                            }
                        }
                    }
                    Timer { id: recDisarm; interval: 4000; onTriggered: recs.armed = "" }
                }
                Text { visible: budget.recurring.length === 0; text: "Aucune pour l'instant."; color: win.dim; font.pixelSize: 13 }
            }
        }

        Glass {
            Layout.preferredWidth: 420
            Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 18
                spacing: 12
                Caption { text: "NOUVELLE DÉPENSE FIXE" }
                KindSwitch { id: rkind; Layout.fillWidth: true }
                Field { id: rlabel; Layout.fillWidth: true; placeholderText: rkind.income ? "Bourse CROUS, APL…" : "Loyer, forfait, Spotify…" }
                RowLayout {
                    Layout.fillWidth: true; spacing: 10
                    Field { id: ramount; Layout.fillWidth: true; placeholderText: "0,00 €"; inputMethodHints: Qt.ImhFormattedNumbersOnly }
                    Text { text: "le"; color: win.dim; font.pixelSize: 14 }
                    Chip { text: "−"; Layout.preferredWidth: 40; onClicked: rday.value = Math.max(1, rday.value - 1) }
                    Text { id: rday; property int value: 5; text: value; color: win.ink; font.pixelSize: 18; font.weight: Font.DemiBold; horizontalAlignment: Text.AlignHCenter; Layout.preferredWidth: 30 }
                    Chip { text: "+"; Layout.preferredWidth: 40; onClicked: rday.value = Math.min(28, rday.value + 1) }
                }
                CategoryPicker {
                    id: rcat
                    Layout.fillWidth: true
                    model: rkind.income ? budget.incomeCategories : budget.expenseCategories
                    onModelChanged: current = model[0].name
                }
                Item { Layout.fillHeight: true }
                Chip {
                    Layout.fillWidth: true
                    text: "+ Ajouter"; active: true; accent: rkind.income ? win.mint : win.ember
                    onClicked: {
                        if (budget.addRecurring(rkind.income ? "revenu" : "depense", ramount.text, rcat.current, rlabel.text, rday.value)) {
                            ramount.text = ""; rlabel.text = ""
                        }
                    }
                }
            }
        }
    }

    // ================================================================ page « Budgets »
    Glass {
        anchors.fill: parent
        anchors.margins: 16
        visible: win.page === "budgets"
        ColumnLayout {
            anchors.fill: parent; anchors.margins: 18
            spacing: 12
            Caption { text: "BUDGET PAR MOIS" }
            Text {
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: "Un plafond mensuel par poste. Laisse vide pour ne pas suivre une catégorie. Le total sert à calculer ce qu'il te reste par jour."
                color: win.dim; font.pixelSize: 13
            }
            GridLayout {
                Layout.fillWidth: true
                columns: win.narrow ? 1 : 2
                columnSpacing: 24; rowSpacing: 10
                Repeater {
                    model: budget.budgets
                    delegate: RowLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 12
                        Rectangle { width: 10; height: 10; radius: 5; color: modelData.color }
                        Text { text: modelData.name; color: win.ink; font.pixelSize: 15; Layout.fillWidth: true }
                        Field {
                            Layout.preferredWidth: 140
                            text: modelData.value
                            placeholderText: "—"
                            horizontalAlignment: Text.AlignRight
                            rightPadding: 30
                            inputMethodHints: Qt.ImhFormattedNumbersOnly
                            onEditingFinished: if (text !== modelData.value) budget.setBudget(modelData.name, text)
                            Text { anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter; text: "€"; color: win.dim; font.pixelSize: 15 }
                        }
                    }
                }
            }
            Item { Layout.fillHeight: true }
            Text {
                text: budget.summary.hasBudget ? "Total : " + budget.summary.budget + " par mois" : ""
                color: win.ink; font.pixelSize: 15; font.weight: Font.DemiBold
            }
        }
    }
}
