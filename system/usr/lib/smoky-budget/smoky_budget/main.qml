// SMOKY BUDGET — budget étudiant (charte « Chrome liquide sombre », pensé pour le tactile)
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
    title: "SMOKY BUDGET"
    color: Theme.bg

    property string page: "mois"
    readonly property color ink: Theme.ink
    readonly property color dim: Theme.dim
    readonly property color glacier: Theme.glacier
    readonly property color ember: Theme.ember
    readonly property color mint: Theme.mint
    readonly property bool narrow: width < 1000
    // l'épargne ne dépend pas du mois affiché : ni mois ni flèches sur cette page
    readonly property bool parMois: page !== "epargne"

    // ---------------------------------------------------------------- petites briques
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

    // ---------------------------------------------------------------- barre de titre (charte)
    readonly property bool navVisible: width >= 900          // fenêtre étroite (tablette) : onglets en haut
    header: TitleBar {
        title: "Budget"
        context: win.parMois ? budget.monthLabel : ""
        Chip { text: "‹"; visible: win.parMois; Layout.preferredWidth: 44; onClicked: budget.prevMonth(); Accessible.name: "Mois précédent" }
        Chip { text: "›"; visible: win.parMois; Layout.preferredWidth: 44; onClicked: budget.nextMonth(); Accessible.name: "Mois suivant" }
        Chip { text: "Ce mois"; visible: win.parMois && !budget.isCurrentMonth; onClicked: budget.thisMonth() }
        Chip { text: "Mois"; visible: !win.navVisible; active: win.page === "mois"; onClicked: win.page = "mois" }
        Chip { text: "Fixes"; visible: !win.navVisible; active: win.page === "fixes"; onClicked: win.page = "fixes" }
        Chip { text: "Budgets"; visible: !win.navVisible; active: win.page === "budgets"; onClicked: win.page = "budgets" }
        Chip { text: "Épargne"; visible: !win.navVisible; active: win.page === "epargne"; onClicked: win.page = "epargne" }
    }

    // ---------------------------------------------------------------- navigation latérale (charte)
    SideNav {
        id: nav
        visible: win.navVisible
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        NavItem { text: "Mois"; active: win.page === "mois"; onClicked: win.page = "mois"; Layout.fillWidth: true }
        NavItem { text: "Fixes"; active: win.page === "fixes"; onClicked: win.page = "fixes"; Layout.fillWidth: true }
        NavItem { text: "Budgets"; active: win.page === "budgets"; onClicked: win.page = "budgets"; Layout.fillWidth: true }
        NavItem { text: "Épargne"; active: win.page === "epargne"; onClicked: win.page = "epargne"; Layout.fillWidth: true }
        Item { Layout.fillHeight: true }
        NavItem { text: "Exporter en CSV"; onClicked: budget.exportCsv(); Layout.fillWidth: true; Accessible.name: "Exporter le mois en CSV" }
    }
    readonly property int marge: (navVisible ? Theme.navWidth : 0) + 16

    // messages (export CSV, erreurs) : pilule flottante, plus de pied de 30 px vide sous la navigation (v1.02)
    Toast {
        id: toast
        objectName: "toast"
        text: budget.message
        Connections { target: budget; function onMessageChanged() { toast.montrer() } }
    }

    // ================================================================ page « Mois »
    RowLayout {
        anchors.fill: parent
        anchors.margins: 16
        anchors.leftMargin: win.marge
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
                    ChromeText {
                        objectName: "reste"
                        text: budget.summary.remaining
                        warm: budget.summary.remainingNegative      // dépassement : chrome braise
                        pixelSize: 46
                    }
                    Text {
                        visible: budget.summary.daysLeft > 0
                        text: budget.summary.remainingNegative ? "Budget dépassé : on lève le pied"
                              : "≈ " + budget.summary.perDay + " par jour · " + budget.summary.daysLeft + " jour" + (budget.summary.daysLeft > 1 ? "s" : "") + " restant" + (budget.summary.daysLeft > 1 ? "s" : "")
                        color: budget.summary.remainingNegative ? Theme.emberSoft : win.dim; font.pixelSize: 13
                    }
                    Text {
                        visible: budget.summary.hasUpcoming
                        text: "dont " + budget.summary.upcoming + " de dépenses fixes encore à venir"
                        color: win.dim; font.pixelSize: 12
                    }
                    Meter {
                        visible: budget.summary.hasBudget
                        Layout.fillWidth: true
                        value: budget.summary.usedRatio          // > 1 : dépassé, teinte braise
                        Accessible.name: "Part du budget utilisée"
                    }
                    // 2 tuiles par ligne, Solde en pleine largeur : à 3 de front, un montant à 4 chiffres
                    // (« 1 940,75 € ») était coupé en « 1 94… » même à 1180 px (audit v0.93)
                    GridLayout {
                        Layout.fillWidth: true; Layout.topMargin: 6
                        columns: 2; columnSpacing: 10; rowSpacing: 10
                        Repeater {
                            model: [
                                { label: "Revenus", value: budget.summary.income, color: win.mint },
                                { label: "Dépenses", value: budget.summary.expense, color: win.ink },
                                { label: "Solde", value: budget.summary.balance, color: budget.summary.balanceNegative ? win.ember : win.ink }
                            ]
                            delegate: StatTile {
                                required property var modelData
                                required property int index
                                objectName: "tuileBilan"
                                Layout.columnSpan: index === 2 ? 2 : 1
                                Layout.fillWidth: true; Layout.preferredWidth: 10
                                label: modelData.label; value: modelData.value; valueColor: modelData.color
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
                    // bascule seule sur sa ligne : à 960 px, montant + libellé à côté coupaient « Dépense » en « D… »
                    KindSwitch { id: kind; Layout.fillWidth: true }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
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
                                y: 8; text: modelData.day; color: Theme.faint; font.pixelSize: 12; font.capitalization: Font.AllUppercase; font.letterSpacing: 1
                            }
                            Rectangle {
                                anchors.bottom: parent.bottom; width: parent.width; height: 46; radius: Theme.radiusMd
                                color: ops.armed === modelData.id ? Theme.dangerFill : (rowArea.containsMouse ? Theme.raised : "transparent")
                                RowLayout {
                                    anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10
                                    spacing: 12
                                    Rectangle { width: 4; height: 28; radius: 2; color: modelData.color }
                                    Column {
                                        Layout.fillWidth: true
                                        Text { objectName: "libelleLibre"; width: parent.width; text: modelData.label + (modelData.fixed ? "  ·  fixe" : ""); color: win.ink; font.pixelSize: 14; elide: Text.ElideRight }
                                        Text { width: parent.width; text: modelData.category; color: Theme.faint; font.pixelSize: 12; elide: Text.ElideRight }
                                    }
                                    Text {
                                        text: ops.armed === modelData.id ? "Toucher encore pour supprimer" : modelData.amount
                                        color: ops.armed === modelData.id ? Theme.emberSoft : (modelData.income ? win.mint : win.ink)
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
        anchors.leftMargin: win.marge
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
                        width: recs.width; height: 54; radius: Theme.radiusMd
                        color: recs.armed === modelData.id ? Theme.dangerFill : Theme.raised
                        border.color: Theme.strokeStrong
                        RowLayout {
                            anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12
                            spacing: 12
                            Rectangle { width: 4; height: 30; radius: 2; color: modelData.color }
                            Column {
                                Layout.fillWidth: true
                                Text { objectName: "libelleLibre"; width: parent.width; text: modelData.label; color: win.ink; font.pixelSize: 14; elide: Text.ElideRight }
                                Text { text: "le " + modelData.day + " · " + modelData.category; color: Theme.faint; font.pixelSize: 12 }
                            }
                            Text {
                                text: recs.armed === modelData.id ? "Toucher encore pour arrêter" : modelData.amount
                                color: recs.armed === modelData.id ? Theme.emberSoft : (modelData.income ? win.mint : win.ink)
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
            Layout.preferredWidth: win.narrow ? 340 : 420          // 770 px : la liste des fixes garde ≈ 380 px (audit v0.93)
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
                    Chip { text: "−"; Layout.preferredWidth: Theme.touch; onClicked: rday.value = Math.max(1, rday.value - 1) }
                    Text { id: rday; property int value: 5; text: value; color: win.ink; font.pixelSize: 18; font.weight: Font.DemiBold; horizontalAlignment: Text.AlignHCenter; Layout.preferredWidth: 30 }
                    Chip { text: "+"; Layout.preferredWidth: Theme.touch; onClicked: rday.value = Math.min(28, rday.value + 1) }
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
        anchors.leftMargin: win.marge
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

    // ================================================================ page « Épargne »
    RowLayout {
        anchors.fill: parent
        anchors.margins: 16
        anchors.leftMargin: win.marge
        spacing: 16
        visible: win.page === "epargne"

        // ---------------- objectifs en cours (puis atteints)
        Glass {
            Layout.fillWidth: true
            Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 18
                spacing: 12
                Caption { text: "OBJECTIFS D'ÉPARGNE" }
                RowLayout {
                    visible: budget.goalsSummary.count > 0
                    Layout.fillWidth: true
                    spacing: 10
                    StatTile {
                        objectName: "tuileEpargne"
                        Layout.fillWidth: true; Layout.preferredWidth: 10
                        label: "Mis de côté"; value: budget.goalsSummary.saved; valueColor: win.mint
                    }
                    StatTile {
                        objectName: "tuileEpargne"
                        Layout.fillWidth: true; Layout.preferredWidth: 10
                        label: "À verser par mois"; value: budget.goalsSummary.perMonth
                    }
                }
                Text {
                    visible: budget.goalsSummary.count === 0
                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                    text: "Aucun objectif pour l'instant. Vacances, permis, ordinateur… crée un objectif à droite : SMOKY BUDGET calcule combien mettre de côté chaque mois."
                    color: win.dim; font.pixelSize: 13
                }
                ListView {
                    id: goals
                    Layout.fillWidth: true; Layout.fillHeight: true
                    clip: true; spacing: 10
                    model: budget.goals
                    delegate: Rectangle {
                        id: carte
                        required property var modelData
                        width: goals.width
                        implicitHeight: carteCol.implicitHeight + 28
                        height: implicitHeight
                        radius: Theme.radiusMd
                        color: Theme.raised
                        border.color: modelData.reached ? Theme.alpha(Theme.mint, 0.5) : Theme.strokeStrong
                        ColumnLayout {
                            id: carteCol
                            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 14 }
                            spacing: 8
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text {
                                    objectName: "libelleLibre"
                                    text: carte.modelData.name
                                    color: win.ink; font.pixelSize: Theme.sizeTitle; font.weight: Font.DemiBold
                                    elide: Text.ElideRight; Layout.fillWidth: true
                                }
                                ConfirmButton {
                                    text: "Supprimer"
                                    confirmText: "Toucher encore pour supprimer"
                                    leftPadding: 14; rightPadding: 14
                                    Accessible.name: "Supprimer l'objectif " + carte.modelData.name
                                    onConfirmed: budget.removeGoal(carte.modelData.id)
                                }
                            }
                            Meter {
                                Layout.fillWidth: true
                                value: carte.modelData.ratio
                                accent: carte.modelData.reached ? win.mint : (carte.modelData.overdue ? win.ember : win.glacier)
                                Accessible.name: "Progression : " + carte.modelData.percent
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text {
                                    text: carte.modelData.progress
                                    color: win.ink; font.pixelSize: Theme.sizeBody; font.features: { "tnum": 1 }
                                    Layout.fillWidth: true
                                }
                                Text {
                                    text: carte.modelData.percent
                                    color: carte.modelData.reached ? win.mint : win.dim
                                    font.pixelSize: Theme.sizeBody; font.weight: Font.DemiBold; font.features: { "tnum": 1 }
                                }
                            }
                            Text {
                                Layout.fillWidth: true; wrapMode: Text.WordWrap
                                text: carte.modelData.advice
                                color: carte.modelData.reached ? win.mint : (carte.modelData.overdue ? Theme.emberSoft : win.dim)
                                font.pixelSize: 13
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Field {
                                    id: montant
                                    Layout.fillWidth: true; Layout.minimumWidth: 90
                                    placeholderText: "0,00 €"
                                    inputMethodHints: Qt.ImhFormattedNumbersOnly
                                    Accessible.name: "Montant pour " + carte.modelData.name
                                    onAccepted: verser.clicked()
                                }
                                Chip {
                                    id: verser
                                    text: "+ Verser"
                                    active: true; accent: win.mint
                                    onClicked: if (budget.moveGoal(carte.modelData.id, montant.text, false)) montant.text = ""
                                }
                                Chip {
                                    text: "− Retirer"
                                    enabled: carte.modelData.canWithdraw
                                    onClicked: if (budget.moveGoal(carte.modelData.id, montant.text, true)) montant.text = ""
                                }
                            }
                        }
                    }
                }
            }
        }

        // ---------------- nouvel objectif
        Glass {
            Layout.preferredWidth: win.narrow ? 340 : 420
            Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 18
                spacing: 12
                Caption { text: "NOUVEL OBJECTIF" }
                Field { id: gname; Layout.fillWidth: true; placeholderText: "Nom : vacances, permis, ordi…"; onAccepted: gcreate.clicked() }
                Field {
                    id: gtarget
                    Layout.fillWidth: true
                    placeholderText: "Montant visé : 1 200 €"
                    inputMethodHints: Qt.ImhFormattedNumbersOnly
                    onAccepted: gcreate.clicked()
                }
                Field {
                    id: gdeadline
                    Layout.fillWidth: true
                    placeholderText: "Date limite : 2027-06 (facultatif)"
                    inputMethodHints: Qt.ImhPreferNumbers
                    onAccepted: gcreate.clicked()
                }
                Field {
                    id: ginitial
                    Layout.fillWidth: true
                    placeholderText: "Déjà mis de côté (facultatif)"
                    inputMethodHints: Qt.ImhFormattedNumbersOnly
                    onAccepted: gcreate.clicked()
                }
                Text {
                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                    text: "Avec une date limite, SMOKY BUDGET calcule ce qu'il faut verser chaque mois, ce mois-ci compris."
                    color: win.dim; font.pixelSize: 13
                }
                Item { Layout.fillHeight: true }
                Chip {
                    id: gcreate
                    Layout.fillWidth: true
                    text: "+ Créer l'objectif"; active: true; accent: win.glacier
                    onClicked: {
                        if (budget.addGoal(gname.text, gtarget.text, gdeadline.text, ginitial.text)) {
                            gname.text = ""; gtarget.text = ""; gdeadline.text = ""; ginitial.text = ""
                        }
                    }
                }
            }
        }
    }
}
