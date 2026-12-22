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
    // l'épargne et les comptes ne dépendent pas du mois affiché : ni mois ni flèches sur ces pages
    readonly property bool parMois: page !== "epargne" && page !== "comptes"
    readonly property bool plusieursComptes: budget.accountsTotal.count > 1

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

    // compte valide : celui demandé s'il existe encore, sinon le premier (le compte principal)
    function compteValide(id) {
        return budget.accounts.some(a => a.id === id) ? id : (budget.accounts.length ? budget.accounts[0].id : "")
    }

    // Rangée de pastilles qui défile au doigt (fenêtre étroite : une seule ligne de haut) ; bord droit en fondu
    // quand d'autres pastilles attendent plus loin, pour qu'on voie qu'il faut faire défiler.
    component ChipRow: Item {
        id: cr
        property alias model: liste.model
        property alias delegate: liste.delegate
        property alias header: liste.header
        implicitHeight: Theme.touch
        ListView {
            id: liste
            anchors.fill: parent
            orientation: ListView.Horizontal
            clip: true; spacing: 8
            boundsBehavior: Flickable.StopAtBounds
        }
        Rectangle {
            anchors { right: parent.right; top: parent.top; bottom: parent.bottom }
            width: 36
            visible: liste.contentWidth > liste.width + 1 && !liste.atXEnd
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: Theme.alpha(Theme.surface, 0) }
                GradientStop { position: 1; color: Theme.surface }
            }
        }
    }

    // Choix d'un compte à la saisie : légende puis une pastille par compte (noms saisis : ils peuvent s'élider)
    component AccountRow: ChipRow {
        id: ap
        property string label: "Compte"
        property string current: budget.lastAccount
        readonly property string effective: win.compteValide(current)
        model: budget.accounts
        header: Item {
            width: legende.implicitWidth + 10; height: Theme.touch
            Text { id: legende; anchors.verticalCenter: parent.verticalCenter; text: ap.label; color: win.dim; font.pixelSize: 13 }
        }
        delegate: Chip {
            required property var modelData
            width: Math.min(implicitWidth, 240)
            text: modelData.name; libre: true
            active: ap.effective === modelData.id
            accent: win.glacier
            Accessible.name: ap.label + " : " + modelData.name
            onClicked: ap.current = modelData.id
        }
    }

    // Même choix, sur plusieurs lignes quand la place en hauteur ne manque pas (virement : tout se voit d'un coup)
    component AccountFlow: Flow {
        id: af
        property string label: "Compte"
        property string current: ""
        readonly property string effective: win.compteValide(current)
        spacing: 8
        Item {
            width: legendeF.implicitWidth + 4; height: Theme.touch
            Text { id: legendeF; anchors.verticalCenter: parent.verticalCenter; text: af.label; color: win.dim; font.pixelSize: 13 }
        }
        Repeater {
            model: budget.accounts
            delegate: Chip {
                required property var modelData
                width: Math.min(implicitWidth, af.width)
                text: modelData.name; libre: true
                active: af.effective === modelData.id
                accent: win.glacier
                Accessible.name: af.label + " : " + modelData.name
                onClicked: af.current = modelData.id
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
        id: titre
        title: "Budget"
        // fenêtre étroite sur un autre mois : « Ce mois » devient « ↺ » et le mois s'abrège, sinon il serait coupé
        readonly property bool serre: !win.navVisible && !budget.isCurrentMonth
        context: win.parMois ? (serre ? budget.monthShort : budget.monthLabel) : ""
        Chip { text: "‹"; visible: win.parMois; Layout.preferredWidth: 44; onClicked: budget.prevMonth(); Accessible.name: "Mois précédent" }
        Chip { text: "›"; visible: win.parMois; Layout.preferredWidth: 44; onClicked: budget.nextMonth(); Accessible.name: "Mois suivant" }
        Chip {
            text: titre.serre ? "↺" : "Ce mois"
            visible: win.parMois && !budget.isCurrentMonth
            onClicked: budget.thisMonth()
            Accessible.name: "Revenir au mois en cours"
        }
        Chip { text: "Mois"; visible: !win.navVisible; active: win.page === "mois"; onClicked: win.page = "mois" }
        Chip { text: "Comptes"; visible: !win.navVisible; active: win.page === "comptes"; onClicked: win.page = "comptes" }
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
        NavItem { text: "Comptes"; active: win.page === "comptes"; onClicked: win.page = "comptes"; Layout.fillWidth: true }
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
                    AccountRow { id: acc; Layout.fillWidth: true; visible: win.plusieursComptes }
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
                                if (budget.addOperation(kind.income ? "revenu" : "depense", amount.text, cat.current, label.text, "", acc.effective)) {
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
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        Caption { text: "OPÉRATIONS" }
                        Item { Layout.fillWidth: true; visible: !win.plusieursComptes }
                        // filtre par compte (s'il y en a plusieurs) : la liste seule, le bilan du mois reste global ;
                        // une rangée qui défile, sur la ligne du titre (pas de hauteur prise à la liste)
                        ChipRow {
                            id: filtre
                            visible: win.plusieursComptes
                            Layout.fillWidth: true
                            model: budget.accounts
                            header: Item {
                                width: tous.width + 8; height: Theme.touch
                                Chip {
                                    id: tous
                                    text: "Tous"; active: budget.accountFilter === ""
                                    Accessible.name: "Opérations de tous les comptes"
                                    onClicked: budget.setAccountFilter("")
                                }
                            }
                            delegate: Chip {
                                required property var modelData
                                width: Math.min(implicitWidth, 240)
                                text: modelData.name; libre: true
                                active: budget.accountFilter === modelData.id
                                Accessible.name: "Opérations du compte " + modelData.name
                                onClicked: budget.setAccountFilter(modelData.id)
                            }
                        }
                    }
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
                                    Rectangle { width: 4; height: 28; radius: 2; color: modelData.transfer ? win.glacier : modelData.color }
                                    Column {
                                        Layout.fillWidth: true
                                        Text { objectName: "libelleLibre"; width: parent.width; text: modelData.label + (modelData.fixed ? "  ·  fixe" : ""); color: win.ink; font.pixelSize: 14; elide: Text.ElideRight }
                                        // catégorie · compte, ou « compte → compte » : noms saisis, ils peuvent s'élider
                                        Text { objectName: "libelleLibre"; width: parent.width; text: modelData.category; color: Theme.faint; font.pixelSize: 12; elide: Text.ElideRight }
                                    }
                                    Text {
                                        text: ops.armed === modelData.id ? "Toucher encore pour supprimer" : modelData.amount
                                        color: ops.armed === modelData.id ? Theme.emberSoft
                                               : (modelData.transfer ? win.glacier : (modelData.income ? win.mint : win.ink))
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
                                Text { objectName: "libelleLibre"; width: parent.width; text: "le " + modelData.day + " · " + modelData.category; color: Theme.faint; font.pixelSize: 12; elide: Text.ElideRight }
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
                AccountFlow { id: racc; Layout.fillWidth: true; visible: win.plusieursComptes; current: budget.lastAccount }
                Item { Layout.fillHeight: true }
                Chip {
                    Layout.fillWidth: true
                    text: "+ Ajouter"; active: true; accent: rkind.income ? win.mint : win.ember
                    onClicked: {
                        if (budget.addRecurring(rkind.income ? "revenu" : "depense", ramount.text, rcat.current, rlabel.text, rday.value, racc.effective)) {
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

    // ================================================================ page « Comptes »
    RowLayout {
        anchors.fill: parent
        anchors.margins: 16
        anchors.leftMargin: win.marge
        spacing: 16
        visible: win.page === "comptes"

        // ---------------- comptes et soldes
        Glass {
            Layout.fillWidth: true
            Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 18
                spacing: 12
                Caption { text: "COMPTES" }
                StatTile {
                    objectName: "tuileTotal"
                    Layout.fillWidth: true
                    large: true
                    label: win.plusieursComptes ? "Total des " + budget.accountsTotal.count + " comptes, aujourd'hui" : "Solde aujourd'hui"
                    value: budget.accountsTotal.total
                    valueColor: budget.accountsTotal.negative ? win.ember : win.ink
                }
                // les cartes des comptes puis « Nouveau compte », dans une seule zone qui défile : en fenêtre étroite
                // ou avec beaucoup de comptes, rien ne sort du panneau
                Flickable {
                    id: comptes
                    Layout.fillWidth: true; Layout.fillHeight: true
                    clip: true
                    contentWidth: width; contentHeight: listeComptes.implicitHeight
                    boundsBehavior: Flickable.StopAtBounds
                    ColumnLayout {
                        id: listeComptes
                        width: comptes.width
                        spacing: 10
                        Repeater {
                            model: budget.accounts
                            delegate: Rectangle {
                                id: compte
                                required property var modelData
                                property bool edition: false
                                Layout.fillWidth: true
                                implicitHeight: compteCol.implicitHeight + 28
                                height: implicitHeight
                                radius: Theme.radiusMd
                                color: Theme.raised
                                border.color: compte.edition ? Theme.alpha(Theme.glacier, 0.5) : Theme.strokeStrong
                                ColumnLayout {
                                    id: compteCol
                                    anchors { left: parent.left; right: parent.right; top: parent.top; margins: 14 }
                                    spacing: 8
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 10
                                        Text {
                                            objectName: "libelleLibre"
                                            text: compte.modelData.name
                                            color: win.ink; font.pixelSize: Theme.sizeTitle; font.weight: Font.DemiBold
                                            elide: Text.ElideRight; Layout.fillWidth: true
                                        }
                                        Text {
                                            objectName: "soldeCompte"
                                            text: compte.modelData.balance
                                            color: compte.modelData.negative ? win.ember : win.ink
                                            font.pixelSize: Theme.sizeTitle; font.weight: Font.DemiBold; font.features: { "tnum": 1 }
                                        }
                                    }
                                    Text {
                                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                                        text: compte.modelData.info
                                        color: win.dim; font.pixelSize: 13
                                    }
                                    RowLayout {
                                        visible: !compte.edition
                                        Layout.fillWidth: true
                                        spacing: 8
                                        Item { Layout.fillWidth: true }
                                        Chip {
                                            text: "Modifier"
                                            Accessible.name: "Modifier le compte " + compte.modelData.name
                                            onClicked: { nomCompte.text = compte.modelData.name; departCompte.text = compte.modelData.initial; compte.edition = true }
                                        }
                                        ConfirmButton {
                                            visible: !compte.modelData.principal
                                            text: "Supprimer"
                                            confirmText: "Toucher encore pour supprimer"
                                            leftPadding: 14; rightPadding: 14
                                            Accessible.name: "Supprimer le compte " + compte.modelData.name
                                            onConfirmed: budget.removeAccount(compte.modelData.id)
                                        }
                                    }
                                    Text { visible: compte.edition; text: "Nom"; color: win.dim; font.pixelSize: 12 }
                                    Field {
                                        id: nomCompte
                                        visible: compte.edition
                                        Layout.fillWidth: true
                                        placeholderText: "Nom du compte"
                                        Accessible.name: "Nouveau nom du compte"
                                        onAccepted: enregistrer.clicked()
                                    }
                                    Text { visible: compte.edition; text: "Solde de départ (négatif : découvert)"; color: win.dim; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                                    Field {
                                        id: departCompte
                                        visible: compte.edition
                                        Layout.fillWidth: true
                                        placeholderText: "0,00 €"
                                        Accessible.name: "Solde de départ"
                                        inputMethodHints: Qt.ImhFormattedNumbersOnly
                                        onAccepted: enregistrer.clicked()
                                    }
                                    RowLayout {
                                        visible: compte.edition
                                        Layout.fillWidth: true
                                        spacing: 8
                                        Item { Layout.fillWidth: true }
                                        Chip { text: "Annuler"; onClicked: compte.edition = false }
                                        Chip {
                                            id: enregistrer
                                            text: "Enregistrer"; active: true; accent: win.glacier
                                            onClicked: if (budget.updateAccount(compte.modelData.id, nomCompte.text, departCompte.text)) compte.edition = false
                                        }
                                    }
                                }
                            }
                        }
                        // nouveau compte : au bout de la liste, il défile avec elle
                        Rectangle {
                            id: nouveau
                            Layout.fillWidth: true
                            implicitHeight: nouveauCol.implicitHeight + 28
                            height: implicitHeight
                            radius: Theme.radiusMd
                            color: "transparent"
                            border.color: Theme.strokeStrong
                            ColumnLayout {
                                id: nouveauCol
                                anchors { left: parent.left; right: parent.right; top: parent.top; margins: 14 }
                                spacing: 10
                                Caption { text: "NOUVEAU COMPTE" }
                                Field { id: nomNouveau; Layout.fillWidth: true; placeholderText: "Nom : Livret A, espèces…"; onAccepted: creer.clicked() }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    Field {
                                        id: departNouveau
                                        Layout.fillWidth: true; Layout.minimumWidth: 120
                                        placeholderText: "Solde de départ"
                                        inputMethodHints: Qt.ImhFormattedNumbersOnly
                                        onAccepted: creer.clicked()
                                    }
                                    Chip {
                                        id: creer
                                        text: "+ Créer"; active: true; accent: win.glacier
                                        Accessible.name: "Créer le compte"
                                        onClicked: if (budget.addAccount(nomNouveau.text, departNouveau.text)) { nomNouveau.text = ""; departNouveau.text = "" }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // ---------------- virement entre deux comptes
        Glass {
            Layout.preferredWidth: win.narrow ? 340 : 420
            Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 18
                spacing: 12
                Caption { text: "VIREMENT" }
                Text {
                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                    text: win.plusieursComptes
                          ? "D'un compte à l'autre : ni dépense ni revenu, le bilan du mois et les budgets ne bougent pas."
                          : "Crée un deuxième compte (livret, espèces…) pour y virer de l'argent."
                    color: win.dim; font.pixelSize: 13
                }
                AccountFlow {
                    id: de
                    visible: win.plusieursComptes
                    Layout.fillWidth: true
                    label: "De"
                    current: budget.accounts.length ? budget.accounts[0].id : ""
                }
                AccountFlow {
                    id: vers
                    visible: win.plusieursComptes
                    Layout.fillWidth: true
                    label: "Vers"
                    current: budget.accounts.length > 1 ? budget.accounts[1].id : ""
                }
                Field {
                    id: montantVirement
                    visible: win.plusieursComptes
                    Layout.fillWidth: true
                    placeholderText: "Montant : 0,00 €"
                    inputMethodHints: Qt.ImhFormattedNumbersOnly
                    onAccepted: virer.clicked()
                }
                Field {
                    id: libelleVirement
                    visible: win.plusieursComptes
                    Layout.fillWidth: true
                    placeholderText: "Libellé (facultatif)"
                    onAccepted: virer.clicked()
                }
                Item { Layout.fillHeight: true }
                Chip {
                    id: virer
                    visible: win.plusieursComptes
                    Layout.fillWidth: true
                    text: "Faire le virement"; active: true; accent: win.glacier
                    onClicked: {
                        if (budget.addTransfer(de.effective, vers.effective, montantVirement.text, libelleVirement.text)) {
                            montantVirement.text = ""; libelleVirement.text = ""
                        }
                    }
                }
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
