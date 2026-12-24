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

    // Lus une seule fois par changement, puis gardés : chaque « budget.xxx » refait tout le calcul (le bilan l'était 36 fois
    // à l'ouverture)
    readonly property var bilan: budget.summary
    readonly property var comptes: budget.accounts
    readonly property var totalComptes: budget.accountsTotal

    property string page: "mois"
    // fiche ouverte par-dessus la page : id d'une opération ou d'un virement, « export », ou "" (aucune)
    property string fiche: ""
    onPageChanged: fiche = ""
    // Fiche ouverte au clavier : le focus y entre, puis revient ici (la liste, le bouton Exporter) à la fermeture.
    // null au toucher et à la souris : le focus ne bouge pas.
    property Item retourClavier: null
    onFicheChanged: {
        if (fiche !== "" || retourClavier === null) return
        const la = retourClavier
        retourClavier = null
        if (la.visible) la.forceActiveFocus(Qt.TabFocusReason)
    }
    function ouvrirFiche(quoi, depuis) {      // depuis : l'élément à retrouver au clavier, sinon null
        retourClavier = depuis
        fiche = quoi
    }

    // Focus arrivé au clavier (Tab) : ce qui défile autour amène l'élément à l'écran, et une fiche ouverte le garde
    // (rien d'atteignable derrière le fond assombri). Sans effet au toucher et à la souris.
    onActiveFocusItemChanged: Qt.callLater(win.suivreLeFocus)
    function suivreLeFocus() {
        const it = activeFocusItem
        if (ficheL.item) ficheL.item.dedans = fiche !== "" && dansLaFiche(it)
        if (!it) return
        if (it.visualFocus !== true && it.focusReason !== Qt.TabFocusReason && it.focusReason !== Qt.BacktabFocusReason) return
        if (fiche !== "" && ficheL.item && !dansLaFiche(it)) { ficheL.item.entrer(); return }
        for (let f = it.parent; f; f = f.parent) {
            if (f.flickableDirection === undefined) continue
            const p = it.mapToItem(f.contentItem, 0, 0), air = 8
            const y = Math.max(p.y + it.height + air - f.height, Math.min(f.contentY, p.y - air))
            const x = Math.max(p.x + it.width + air - f.width, Math.min(f.contentX, p.x - air))
            if (f.contentHeight > f.height) f.contentY = Math.max(f.originY, Math.min(y, f.originY + f.contentHeight - f.height))
            if (f.contentWidth > f.width) f.contentX = Math.max(f.originX, Math.min(x, f.originX + f.contentWidth - f.width))
        }
    }
    function dansLaFiche(it) {
        for (let p = it; p; p = p.parent) if (p === ficheL) return true
        return false
    }
    readonly property color ink: Theme.ink
    readonly property color dim: Theme.dim
    readonly property color glacier: Theme.glacier
    readonly property color ember: Theme.ember
    readonly property color mint: Theme.mint
    readonly property bool narrow: width < 1000
    // l'épargne et les comptes ne dépendent pas du mois affiché : ni mois ni flèches sur ces pages
    readonly property bool parMois: page !== "epargne" && page !== "comptes"
    readonly property bool plusieursComptes: win.totalComptes.count > 1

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
        return win.comptes.some(a => a.id === id) ? id : (win.comptes.length ? win.comptes[0].id : "")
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
        model: win.comptes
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
            model: win.comptes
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

    // Page autre que « Mois » : créée à sa première visite, puis gardée (saisie en cours et défilement compris) ; elle
    // apparaît déjà complète, dans la même image que le changement d'onglet. Au lancement, ces cinq pages et la fiche
    // coûtaient du temps et de la mémoire sans être vues (v1.17, test tests/budget/test_demarrage.py).
    component Page: Loader {
        property string nom: ""
        readonly property bool affichee: win.page === nom
        onAfficheeChanged: if (affichee) active = true
        anchors.fill: parent
        anchors.margins: 16
        anchors.leftMargin: win.marge
        active: false
        visible: affichee
    }

    // Page à hauteur fixe qui défile seulement quand la fenêtre est trop basse pour elle (jusqu'à 560 px de haut, ou
    // clavier tactile ouvert) : sans ça, les opérations, « + Ajouter » ou le total sortaient de la fenêtre.
    component PageBasse: Flickable {
        property real besoin: 0               // hauteur sous laquelle le contenu ne tient plus
        clip: true
        contentWidth: width
        contentHeight: Math.max(height, besoin)
        boundsBehavior: Flickable.StopAtBounds
    }

    // Liste dont les lignes se touchent, utilisable au clavier : Tab y entre (une seule étape, quelle que soit sa
    // longueur) sur la ligne courante, ↑ ↓ Début Fin changent de ligne en faisant défiler, Tab en sort. Les lignes
    // gèrent Entrée et Espace. L'anneau se voit au clavier seulement : toucher ou cliquer une ligne l'efface.
    component ListeClavier: ListView {
        property bool anneau: false
        activeFocusOnTab: count > 0
        highlightMoveDuration: Theme.fast
        onActiveFocusChanged: anneau = activeFocus
        Keys.onPressed: (touche) => {
            anneau = true
            if (touche.key === Qt.Key_Home) currentIndex = 0
            else if (touche.key === Qt.Key_End) currentIndex = count - 1
            else return
            touche.accepted = true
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
        // fenêtre étroite : le mois s'abrège (« déc. 2026 ») et, sur un autre mois, « Ce mois » devient « ↺ » ;
        // les onglets ont des marges de 8 px : avec l'onglet Graphiques, « mars 2026 » aurait été coupé à 770 px
        readonly property bool serre: !win.navVisible && !budget.isCurrentMonth
        context: win.parMois ? (!win.navVisible ? budget.monthShort : budget.monthLabel) : ""
        Chip { text: "‹"; visible: win.parMois; Layout.preferredWidth: 44; onClicked: budget.prevMonth(); Accessible.name: "Mois précédent" }
        Chip { text: "›"; visible: win.parMois; Layout.preferredWidth: 44; onClicked: budget.nextMonth(); Accessible.name: "Mois suivant" }
        Chip {
            text: titre.serre ? "↺" : "Ce mois"
            visible: win.parMois && !budget.isCurrentMonth
            onClicked: budget.thisMonth()
            Accessible.name: "Revenir au mois en cours"
        }
        Chip { text: "Mois"; visible: !win.navVisible; active: win.page === "mois"; onClicked: win.page = "mois"; leftPadding: 8; rightPadding: 8 }
        Chip { text: "Comptes"; visible: !win.navVisible; active: win.page === "comptes"; onClicked: win.page = "comptes"; leftPadding: 8; rightPadding: 8 }
        Chip { text: "Fixes"; visible: !win.navVisible; active: win.page === "fixes"; onClicked: win.page = "fixes"; leftPadding: 8; rightPadding: 8 }
        Chip { text: "Budgets"; visible: !win.navVisible; active: win.page === "budgets"; onClicked: win.page = "budgets"; leftPadding: 8; rightPadding: 8 }
        Chip { text: "Épargne"; visible: !win.navVisible; active: win.page === "epargne"; onClicked: win.page = "epargne"; leftPadding: 8; rightPadding: 8 }
        // « Graphiques » en pictogramme (trois barres, nommé pour le lecteur d'écran) : le mot ne tenait pas à 770 px
        Chip {
            id: ongletGraphiques
            visible: !win.navVisible
            active: win.page === "graphiques"
            onClicked: win.page = "graphiques"
            Accessible.name: "Graphiques"
            leftPadding: 13; rightPadding: 13
            contentItem: Item {
                implicitWidth: 18; implicitHeight: 16
                Row {
                    anchors.centerIn: parent
                    spacing: 3
                    Repeater {
                        model: [8, 16, 11]
                        delegate: Rectangle {
                            required property int modelData
                            anchors.bottom: parent.bottom
                            width: 4; height: modelData; radius: 1
                            color: ongletGraphiques.active ? Theme.glacier : Theme.ink
                        }
                    }
                }
            }
        }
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
        NavItem { text: "Graphiques"; active: win.page === "graphiques"; onClicked: win.page = "graphiques"; Layout.fillWidth: true }
        Item { Layout.fillHeight: true }
        NavItem { id: exporterNav; text: "Exporter en CSV"; onClicked: win.ouvrirFiche("export", visualFocus ? exporterNav : null); Layout.fillWidth: true; Accessible.name: "Exporter en CSV" }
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
    PageBasse {
        id: mois
        objectName: "pageMois"
        anchors.fill: parent
        anchors.margins: 16
        anchors.leftMargin: win.marge
        visible: win.page === "mois"
        besoin: moisCol.implicitHeight
    RowLayout {
        id: moisCol
        width: mois.width; height: mois.contentHeight
        spacing: 16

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
                    Caption { text: win.bilan.hasBudget ? "RESTE DANS LE BUDGET" : "RESTE CE MOIS" }
                    // le chiffre rétrécit pour tenir dans la carte (« −12 345,67 € » à 760 px), jamais d'ellipse
                    TextMetrics {
                        id: mesureReste
                        font.family: grandReste.family; font.weight: grandReste.weight; font.pixelSize: 46; font.features: { "tnum": 1 }
                        text: win.bilan.remaining
                    }
                    ChromeText {
                        id: grandReste
                        objectName: "reste"
                        text: win.bilan.remaining
                        warm: win.bilan.remainingNegative      // dépassement : chrome braise
                        weight: Font.Light
                        pixelSize: Math.min(46, Math.floor(46 * bilan.width / (mesureReste.advanceWidth + 4)))
                    }
                    Text {
                        visible: win.bilan.daysLeft > 0
                        text: win.bilan.remainingNegative ? "Budget dépassé : on lève le pied"
                              : "≈ " + win.bilan.perDay + " par jour · " + win.bilan.daysLeft + " jour" + (win.bilan.daysLeft > 1 ? "s" : "") + " restant" + (win.bilan.daysLeft > 1 ? "s" : "")
                        color: win.bilan.remainingNegative ? Theme.emberSoft : win.dim; font.pixelSize: 13
                    }
                    Text {
                        visible: win.bilan.hasUpcoming
                        text: "dont " + win.bilan.upcoming + " de dépenses fixes encore à venir"
                        color: win.dim; font.pixelSize: 12
                    }
                    Meter {
                        visible: win.bilan.hasBudget
                        Layout.fillWidth: true
                        value: win.bilan.usedRatio          // > 1 : dépassé, teinte braise
                        Accessible.name: "Part du budget utilisée"
                    }
                    // 2 tuiles par ligne, Solde en pleine largeur : à 3 de front, un montant à 4 chiffres
                    // (« 1 940,75 € ») était coupé en « 1 94… » même à 1180 px (audit v0.93)
                    GridLayout {
                        Layout.fillWidth: true; Layout.topMargin: 6
                        columns: 2; columnSpacing: 10; rowSpacing: 10
                        Repeater {
                            model: [
                                { label: "Revenus", value: win.bilan.income, color: win.mint },
                                { label: "Dépenses", value: win.bilan.expense, color: win.ink },
                                { label: "Solde", value: win.bilan.balance, color: win.bilan.balanceNegative ? win.ember : win.ink }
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
                Layout.minimumHeight: 140             // au moins deux catégories
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 18
                    spacing: 12
                    Caption { text: "PAR CATÉGORIE" }
                    Text {
                        visible: win.bilan.categories.length === 0
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "Aucune dépense ce mois-ci. Fixe des budgets dans l'onglet Budgets pour suivre chaque poste."
                        color: win.dim; font.pixelSize: 13
                    }
                    ListView {
                        Layout.fillWidth: true; Layout.fillHeight: true
                        clip: true; spacing: 12
                        model: win.bilan.categories
                        delegate: ColumnLayout {
                            required property var modelData
                            width: ListView.view.width
                            spacing: 5
                            RowLayout {
                                Layout.fillWidth: true
                                Rectangle { width: 8; height: 8; radius: 4; color: modelData.color }
                                Text { textFormat: Text.PlainText; text: modelData.name; color: win.ink; font.pixelSize: 14; Layout.fillWidth: true; elide: Text.ElideRight }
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
                Layout.minimumHeight: 220             // le titre et au moins deux opérations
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
                            model: win.comptes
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
                        // fenêtre étroite : pas de navigation latérale, l'export se trouve ici
                        Chip {
                            id: exporterPuce
                            visible: !win.navVisible
                            text: "Exporter"
                            Accessible.name: "Exporter en CSV"
                            onClicked: win.ouvrirFiche("export", visualFocus ? exporterPuce : null)
                        }
                    }
                    Text {
                        visible: budget.operations.length === 0
                        text: "Rien ce mois-ci."; color: win.dim; font.pixelSize: 13
                    }
                    ListeClavier {
                        id: ops
                        objectName: "listeOperations"
                        Layout.fillWidth: true; Layout.fillHeight: true
                        clip: true
                        model: budget.operations
                        // toucher une ligne ouvre sa fiche (corriger, supprimer) ; plus de suppression d'un double toucher
                        delegate: Item {
                            id: operation
                            required property var modelData
                            readonly property bool visualFocus: activeFocus && ops.anneau
                            Keys.onReturnPressed: win.ouvrirFiche(modelData.id, ops)
                            Keys.onEnterPressed: win.ouvrirFiche(modelData.id, ops)
                            Keys.onSpacePressed: win.ouvrirFiche(modelData.id, ops)
                            Accessible.role: Accessible.Button
                            Accessible.name: "Modifier : " + modelData.label + ", " + modelData.amount
                            Accessible.description: modelData.category
                            Accessible.focusable: true
                            Accessible.focused: activeFocus
                            Accessible.onPressAction: win.fiche = modelData.id
                            width: ops.width
                            height: modelData.day !== "" ? 76 : 50
                            Text {
                                visible: modelData.day !== ""
                                y: 8; text: modelData.day; color: Theme.faint; font.pixelSize: 12; font.capitalization: Font.AllUppercase; font.letterSpacing: 1
                            }
                            Rectangle {
                                objectName: "ligneOperation"
                                anchors.bottom: parent.bottom; width: parent.width; height: 46; radius: Theme.radiusMd
                                color: win.fiche === modelData.id || rowArea.containsMouse ? Theme.raised : "transparent"
                                RowLayout {
                                    anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10
                                    spacing: 12
                                    Rectangle { width: 4; height: 28; radius: 2; color: modelData.transfer ? win.glacier : modelData.color }
                                    Column {
                                        Layout.fillWidth: true
                                        Text { textFormat: Text.PlainText; objectName: "libelleLibre"; width: parent.width; text: modelData.label + (modelData.fixed ? "  ·  fixe" : ""); color: win.ink; font.pixelSize: 14; elide: Text.ElideRight }
                                        // catégorie · compte, ou « compte → compte » : noms saisis, ils peuvent s'élider
                                        Text { textFormat: Text.PlainText; objectName: "libelleLibre"; width: parent.width; text: modelData.category; color: Theme.faint; font.pixelSize: 12; elide: Text.ElideRight }
                                    }
                                    Text {
                                        text: modelData.amount
                                        color: modelData.transfer ? win.glacier : (modelData.income ? win.mint : win.ink)
                                        font.pixelSize: 15; font.weight: Font.DemiBold; font.features: { "tnum": 1 }
                                    }
                                }
                                MouseArea {
                                    id: rowArea
                                    anchors.fill: parent; hoverEnabled: true
                                    onPressed: ops.anneau = false
                                    onClicked: win.fiche = modelData.id
                                }
                                FocusRing { control: operation; rayon: Theme.radiusMd }
                            }
                        }
                    }
                }
            }
        }
    } }

    // ================================================================ page « Fixes »
    Page { nom: "fixes"; sourceComponent: Component { PageBasse { id: fixes; besoin: fixesCol.implicitHeight; RowLayout {
        id: fixesCol
        width: fixes.width; height: fixes.contentHeight
        spacing: 16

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
                ListeClavier {
                    id: recs
                    objectName: "listeFixes"
                    Layout.fillWidth: true; Layout.fillHeight: true
                    clip: true; spacing: 6
                    model: budget.recurring
                    property string armed: ""
                    // premier appui : armé 4 s ; second : arrêtée (le même geste au doigt, à la souris et au clavier)
                    function arreter(id) {
                        if (armed === id) { armed = ""; budget.stopRecurring(id) }
                        else { armed = id; recDisarm.restart() }
                    }
                    delegate: Rectangle {
                        id: fixe
                        required property var modelData
                        readonly property bool visualFocus: activeFocus && recs.anneau
                        readonly property bool arme: recs.armed === modelData.id
                        objectName: "ligneFixe"
                        // touche gardée enfoncée : ses répétitions ne sont pas le second appui
                        Keys.onReturnPressed: (touche) => { if (!touche.isAutoRepeat) recs.arreter(modelData.id) }
                        Keys.onEnterPressed: (touche) => { if (!touche.isAutoRepeat) recs.arreter(modelData.id) }
                        Keys.onSpacePressed: (touche) => { if (!touche.isAutoRepeat) recs.arreter(modelData.id) }
                        Keys.onEscapePressed: (touche) => { if (arme) recs.armed = ""; else touche.accepted = false }
                        onArmeChanged: if (arme && typeof fixe.Accessible.announce === "function")
                                           fixe.Accessible.announce("Activer encore pour arrêter", Accessible.Assertive)
                        Accessible.role: Accessible.Button
                        Accessible.name: arme ? "Activer encore pour arrêter " + modelData.label
                                              : "Arrêter : " + modelData.label + ", " + modelData.amount + ", le " + modelData.day
                        Accessible.description: arme ? "Échap pour annuler" : "Action à confirmer : activer deux fois de suite"
                        Accessible.focusable: true
                        Accessible.focused: activeFocus
                        Accessible.onPressAction: recs.arreter(modelData.id)
                        width: recs.width; height: 54; radius: Theme.radiusMd
                        color: recs.armed === modelData.id ? Theme.dangerFill : Theme.raised
                        border.color: Theme.strokeStrong
                        RowLayout {
                            anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12
                            spacing: 12
                            Rectangle { width: 4; height: 30; radius: 2; color: modelData.color }
                            Column {
                                Layout.fillWidth: true
                                Text { textFormat: Text.PlainText; objectName: "libelleLibre"; width: parent.width; text: modelData.label; color: win.ink; font.pixelSize: 14; elide: Text.ElideRight }
                                Text { textFormat: Text.PlainText; objectName: "libelleLibre"; width: parent.width; text: "le " + modelData.day + " · " + modelData.category; color: Theme.faint; font.pixelSize: 12; elide: Text.ElideRight }
                            }
                            Text {
                                text: recs.armed === modelData.id ? "Toucher encore pour arrêter" : modelData.amount
                                color: recs.armed === modelData.id ? Theme.emberSoft : (modelData.income ? win.mint : win.ink)
                                font.pixelSize: 15; font.weight: Font.DemiBold
                            }
                        }
                        MouseArea {
                            anchors.fill: parent
                            onPressed: recs.anneau = false
                            onClicked: recs.arreter(modelData.id)
                        }
                        FocusRing { control: fixe; rayon: Theme.radiusMd }
                    }
                    Timer { id: recDisarm; interval: 4000; onTriggered: recs.armed = "" }
                }
                Text { visible: budget.recurring.length === 0; text: "Aucune pour l'instant."; color: win.dim; font.pixelSize: 13 }
            }
        }

        Glass {
            Layout.preferredWidth: win.narrow ? 340 : 420          // 770 px : la liste des fixes garde ≈ 380 px (audit v0.93)
            Layout.fillHeight: true
            implicitHeight: nouvelleFixe.implicitHeight + 36
            ColumnLayout {
                id: nouvelleFixe
                anchors.fill: parent; anchors.margins: 18
                spacing: 12
                Caption { text: "NOUVELLE DÉPENSE FIXE" }
                KindSwitch { id: rkind; Layout.fillWidth: true }
                Field { id: rlabel; objectName: "libelleFixe"; Layout.fillWidth: true; placeholderText: rkind.income ? "Bourse CROUS, APL…" : "Loyer, forfait, Spotify…" }
                RowLayout {
                    Layout.fillWidth: true; spacing: 10
                    Field { id: ramount; Layout.fillWidth: true; placeholderText: "0,00 €"; inputMethodHints: Qt.ImhFormattedNumbersOnly }
                    Text { text: "le"; color: win.dim; font.pixelSize: 14 }
                    Chip { text: "−"; Accessible.name: "Un jour plus tôt"; Accessible.description: rday.Accessible.name; Layout.preferredWidth: Theme.touch; onClicked: rday.value = Math.max(1, rday.value - 1) }
                    Text { id: rday; objectName: "jourFixe"; property int value: 5; text: value; Accessible.role: Accessible.StaticText; Accessible.name: "Le " + value + " du mois"; color: win.ink; font.pixelSize: 18; font.weight: Font.DemiBold; horizontalAlignment: Text.AlignHCenter; Layout.preferredWidth: 30 }
                    Chip { text: "+"; Accessible.name: "Un jour plus tard"; Accessible.description: rday.Accessible.name; Layout.preferredWidth: Theme.touch; onClicked: rday.value = Math.min(28, rday.value + 1) }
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
    } } } }

    // ================================================================ page « Budgets »
    Page { nom: "budgets"; sourceComponent: Component { PageBasse { id: budgets; besoin: plafonds.implicitHeight + 36; Glass {
        objectName: "pageBudgets"
        width: budgets.width; height: budgets.contentHeight
        ColumnLayout {
            id: plafonds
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
                        Text { textFormat: Text.PlainText; text: modelData.name; color: win.ink; font.pixelSize: 15; Layout.fillWidth: true }
                        Field {
                            Layout.preferredWidth: 140
                            text: modelData.value
                            placeholderText: "—"
                            Accessible.name: "Budget par mois : " + modelData.name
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
                text: win.bilan.hasBudget ? "Total : " + win.bilan.budget + " par mois" : ""
                color: win.ink; font.pixelSize: 15; font.weight: Font.DemiBold
            }
        }
    } } } }

    // ================================================================ page « Comptes »
    Page { nom: "comptes"; sourceComponent: Component { RowLayout {
        spacing: 16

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
                    label: win.plusieursComptes ? "Total des " + win.totalComptes.count + " comptes, aujourd'hui" : "Solde aujourd'hui"
                    value: win.totalComptes.total
                    valueColor: win.totalComptes.negative ? win.ember : win.ink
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
                            model: win.comptes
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
                                            textFormat: Text.PlainText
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
                    current: win.comptes.length ? win.comptes[0].id : ""
                }
                AccountFlow {
                    id: vers
                    visible: win.plusieursComptes
                    Layout.fillWidth: true
                    label: "Vers"
                    current: win.comptes.length > 1 ? win.comptes[1].id : ""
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
    } } }

    // ================================================================ page « Épargne »
    Page { nom: "epargne"; sourceComponent: Component { RowLayout {
        spacing: 16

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
                    objectName: "listeObjectifs"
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
                                    textFormat: Text.PlainText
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
                                    Accessible.name: "Verser pour " + carte.modelData.name
                                    active: true; accent: win.mint
                                    onClicked: if (budget.moveGoal(carte.modelData.id, montant.text, false)) montant.text = ""
                                }
                                Chip {
                                    text: "− Retirer"
                                    Accessible.name: "Retirer de " + carte.modelData.name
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
    } } }

    // ================================================================ page « Graphiques »
    // Revenus et dépenses mois par mois sur 6 ou 12 mois (jusqu'au mois affiché : les flèches font glisser la
    // période), puis les dépenses de la même période par catégorie. Dessiné en QML pur (rectangles), couleurs de
    // Theme et des catégories seulement ; toucher ou faire glisser le doigt sur une colonne montre ses montants.
    // Lecture seule : aucun fichier touché. Fenêtre basse : la page défile.
    Page { nom: "graphiques"; sourceComponent: Component { Flickable {
        id: graphes
        objectName: "pageGraphiques"
        clip: true
        contentWidth: width
        contentHeight: Math.max(height, colGraphes.implicitHeight)
        boundsBehavior: Flickable.StopAtBounds
        property int choisi: -1                    // colonne touchée ; -1 : la dernière (le mois affiché)
        readonly property var mois: budget.evolution.months
        readonly property int sel: choisi >= 0 && choisi < mois.length ? choisi : mois.length - 1
        readonly property var detail: mois.length ? mois[sel]
                                                  : ({ long: "", income: "", expense: "", balance: "", balanceNegative: false })
        function toucher(i) { choisi = Math.max(0, Math.min(mois.length - 1, i)) }
        // autre mois, autre période, nouvelle opération : on revient au mois affiché
        Connections { target: budget; function onChanged() { graphes.choisi = -1 } }

        ColumnLayout {
            id: colGraphes
            width: graphes.width
            height: graphes.contentHeight
            spacing: 16

            // ---------------- revenus et dépenses, mois par mois
            Glass {
                Layout.fillWidth: true
                Layout.fillHeight: true
                implicitHeight: evoCol.implicitHeight + 36
                Layout.minimumHeight: implicitHeight
                ColumnLayout {
                    id: evoCol
                    anchors.fill: parent; anchors.margins: 18
                    spacing: 10
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Caption { text: "REVENUS ET DÉPENSES"; Layout.fillWidth: true }
                        Chip { text: "6 mois"; active: budget.periode === 6; onClicked: budget.setPeriode(6); Accessible.name: "Montrer 6 mois" }
                        Chip { text: "12 mois"; active: budget.periode === 12; onClicked: budget.setPeriode(12); Accessible.name: "Montrer 12 mois" }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 16
                        Repeater {
                            model: [{ nom: "Revenus", couleur: win.mint }, { nom: "Dépenses", couleur: Theme.silver }]
                            delegate: RowLayout {
                                required property var modelData
                                spacing: 6
                                Rectangle { width: 10; height: 10; radius: 3; color: modelData.couleur }
                                Text { textFormat: Text.PlainText; text: modelData.nom; color: win.dim; font.pixelSize: Theme.sizeCaption }
                            }
                        }
                        Item { Layout.fillWidth: true }
                        Text {
                            objectName: "plageGraphique"
                            text: budget.evolution.range
                            color: win.dim; font.pixelSize: Theme.sizeCaption; font.features: { "tnum": 1 }
                        }
                    }

                    Item {
                        id: zone
                        objectName: "zoneGraphique"
                        visible: !budget.evolution.empty
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        implicitHeight: 200
                        Layout.minimumHeight: 200
                        // graduations à gauche (largeur de la plus longue, chiffres tabulaires), mois et année dessous
                        readonly property real gouttiere: mesure.advanceWidth + 16
                        readonly property real basBarres: height - 42
                        readonly property real hBarres: basBarres - 8           // la graduation du haut garde son texte
                        readonly property real largeurCol: (width - gouttiere) / Math.max(1, graphes.mois.length)
                        TextMetrics {
                            id: mesure
                            font.family: Theme.text; font.pixelSize: Theme.sizeCaption; font.features: { "tnum": 1 }
                            text: budget.evolution.ticks.reduce((a, t) => t.label.length > a.length ? t.label : a, "")
                        }
                        activeFocusOnTab: true
                        Keys.onLeftPressed: graphes.toucher(graphes.sel - 1)
                        Keys.onRightPressed: graphes.toucher(graphes.sel + 1)
                        Accessible.role: Accessible.Chart
                        Accessible.name: "Revenus et dépenses, " + graphes.detail.long + " : revenus " + graphes.detail.income
                                         + ", dépenses " + graphes.detail.expense + ", solde " + graphes.detail.balance

                        Repeater {
                            model: budget.evolution.ticks
                            delegate: Item {
                                required property var modelData
                                required property int index
                                y: zone.basBarres - modelData.ratio * zone.hBarres
                                width: zone.width; height: 1
                                Rectangle {
                                    x: zone.gouttiere; width: parent.width - zone.gouttiere; height: 1
                                    color: index === 0 ? Theme.strokeStrong : Theme.stroke
                                }
                                Text {
                                    textFormat: Text.PlainText
                                    width: zone.gouttiere - 10
                                    anchors.verticalCenter: parent.verticalCenter
                                    horizontalAlignment: Text.AlignRight
                                    text: modelData.label; color: Theme.faint
                                    font.pixelSize: Theme.sizeCaption; font.features: { "tnum": 1 }
                                }
                            }
                        }

                        Repeater {
                            model: graphes.mois
                            delegate: Item {
                                id: colonne
                                required property var modelData
                                required property int index
                                readonly property bool choisie: index === graphes.sel
                                readonly property real barre: Math.max(4, Math.min(22, (width - 16) / 2))
                                x: zone.gouttiere + index * zone.largeurCol
                                width: zone.largeurCol; height: zone.height
                                Rectangle {                            // fond de la colonne touchée
                                    x: 2; width: parent.width - 4; height: zone.basBarres + 2
                                    radius: Theme.radiusSm
                                    color: colonne.choisie ? Theme.alpha(Theme.ink, 0.06) : "transparent"
                                }
                                Repeater {
                                    model: [{ ratio: colonne.modelData.incomeRatio, couleur: win.mint, dx: -colonne.barre - 1 },
                                            { ratio: colonne.modelData.expenseRatio, couleur: Theme.silver, dx: 1 }]
                                    // coins arrondis en haut seulement : le rectangle arrondi dépasse sous l'axe et
                                    // y est coupé (un seul rectangle : l'opacité ne fait pas de bande plus claire)
                                    delegate: Item {
                                        required property var modelData
                                        objectName: "barre"
                                        x: colonne.width / 2 + modelData.dx
                                        width: colonne.barre
                                        height: modelData.ratio > 0 ? Math.max(2, modelData.ratio * zone.hBarres) : 0
                                        y: zone.basBarres - height
                                        clip: true
                                        Behavior on height {
                                            NumberAnimation { duration: Theme.base; easing.type: Easing.BezierSpline; easing.bezierCurve: Theme.easing }
                                        }
                                        Rectangle {
                                            width: parent.width; height: parent.height + radius
                                            radius: Math.min(4, width / 2)
                                            color: modelData.couleur
                                            opacity: colonne.choisie ? 1 : 0.55
                                        }
                                    }
                                }
                                Text {
                                    y: zone.basBarres + 8
                                    width: parent.width; horizontalAlignment: Text.AlignHCenter
                                    text: colonne.modelData.label
                                    color: colonne.choisie ? win.ink : win.dim
                                    font.pixelSize: Theme.sizeCaption; font.weight: colonne.choisie ? Font.DemiBold : Font.Normal
                                }
                                Text {
                                    y: zone.basBarres + 24
                                    visible: text !== ""
                                    width: parent.width; horizontalAlignment: Text.AlignHCenter
                                    text: colonne.modelData.year
                                    color: Theme.faint; font.pixelSize: Theme.sizeCaption; font.features: { "tnum": 1 }
                                }
                            }
                        }

                        // une seule zone tactile sur toutes les colonnes : toucher choisit le mois, glisser le doigt
                        // fait défiler les mois (une colonne de 12 mois peut être plus étroite que 44 px)
                        MouseArea {
                            x: zone.gouttiere; width: zone.width - zone.gouttiere; height: zone.height
                            onPressed: (souris) => { zone.forceActiveFocus(); graphes.toucher(Math.floor(souris.x / zone.largeurCol)) }
                            onPositionChanged: (souris) => graphes.toucher(Math.floor(souris.x / zone.largeurCol))
                        }
                        Rectangle {                                    // focus clavier (Tab, puis ← →)
                            anchors.fill: parent; anchors.margins: -4
                            visible: zone.activeFocus
                            color: "transparent"; radius: Theme.radiusSm
                            border.color: Theme.ink; border.width: 1
                        }
                    }
                    Text {
                        visible: budget.evolution.empty
                        Layout.fillWidth: true; Layout.fillHeight: true
                        wrapMode: Text.WordWrap; verticalAlignment: Text.AlignVCenter
                        text: "Aucun revenu ni aucune dépense de " + budget.evolution.range
                              + ". Les graphiques se remplissent avec ce que tu ajoutes dans l'onglet Mois."
                        color: win.dim; font.pixelSize: 13
                    }

                    // ---------------- le mois touché
                    RowLayout {
                        visible: !budget.evolution.empty
                        Layout.fillWidth: true
                        spacing: 12
                        Text {
                            objectName: "detailMois"
                            text: graphes.detail.long
                            color: win.ink; font.pixelSize: Theme.sizeTitle; font.weight: Font.DemiBold
                        }
                        Text {
                            Layout.fillWidth: true; wrapMode: Text.WordWrap
                            horizontalAlignment: Text.AlignRight
                            text: "Touche une colonne pour voir un autre mois"
                            color: Theme.faint; font.pixelSize: Theme.sizeCaption
                        }
                    }
                    RowLayout {
                        visible: !budget.evolution.empty
                        Layout.fillWidth: true
                        spacing: 10
                        StatTile {
                            objectName: "detailRevenus"
                            Layout.fillWidth: true; Layout.preferredWidth: 10
                            label: "Revenus"; value: graphes.detail.income; valueColor: win.mint
                        }
                        StatTile {
                            objectName: "detailDepenses"
                            Layout.fillWidth: true; Layout.preferredWidth: 10
                            label: "Dépenses"; value: graphes.detail.expense
                        }
                        StatTile {
                            objectName: "detailSolde"
                            Layout.fillWidth: true; Layout.preferredWidth: 10
                            label: "Solde"; value: graphes.detail.balance
                            valueColor: graphes.detail.balanceNegative ? win.ember : win.ink
                        }
                    }
                }
            }

            // ---------------- dépenses de la période par catégorie
            Glass {
                Layout.fillWidth: true
                Layout.preferredHeight: repCol.implicitHeight + 36
                ColumnLayout {
                    id: repCol
                    anchors { left: parent.left; right: parent.right; top: parent.top; margins: 18 }
                    spacing: 12
                    Caption { text: "DÉPENSES PAR CATÉGORIE" }
                    Text {
                        objectName: "totalRepartition"
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: budget.repartition.empty ? "Aucune dépense de " + budget.repartition.range + "."
                              : budget.repartition.range + " : " + budget.repartition.total + " en tout, ≈ "
                                + budget.repartition.average + " par mois"
                        color: win.dim; font.pixelSize: 13; font.features: { "tnum": 1 }
                    }
                    // une seule barre, une part par catégorie, dans l'ordre de la légende
                    Row {
                        id: empile
                        visible: !budget.repartition.empty
                        Layout.fillWidth: true
                        Layout.preferredHeight: 12
                        spacing: 2
                        readonly property int n: budget.repartition.categories.length
                        Repeater {
                            model: budget.repartition.categories
                            delegate: Rectangle {
                                required property var modelData
                                width: (empile.width - empile.spacing * (empile.n - 1)) * modelData.fraction
                                height: 12; radius: 3
                                color: modelData.color
                            }
                        }
                    }
                    TextMetrics { id: mesurePart; font.pixelSize: Theme.sizeBody; font.features: { "tnum": 1 }; text: "100\u00a0%" }
                    TextMetrics {
                        id: mesureMontant
                        font.pixelSize: Theme.sizeBody; font.weight: Font.DemiBold; font.features: { "tnum": 1 }
                        text: budget.repartition.categories.length ? budget.repartition.categories[0].amount : ""
                    }
                    GridLayout {
                        visible: !budget.repartition.empty
                        Layout.fillWidth: true
                        columns: repCol.width >= 620 ? 2 : 1
                        columnSpacing: 28; rowSpacing: 2
                        Repeater {
                            model: budget.repartition.categories
                            delegate: RowLayout {
                                required property var modelData
                                objectName: "categorieRepartition"
                                Layout.fillWidth: true; Layout.preferredWidth: 10       // colonnes égales
                                Layout.preferredHeight: 32
                                spacing: 10
                                Accessible.role: Accessible.StaticText
                                Accessible.name: modelData.name + " : " + modelData.amount + ", " + modelData.percent
                                Rectangle { width: 10; height: 10; radius: 5; color: modelData.color }
                                Text {
                                    textFormat: Text.PlainText
                                    text: modelData.name; color: win.ink; font.pixelSize: Theme.sizeBody
                                    Layout.fillWidth: true; elide: Text.ElideRight
                                }
                                Text {
                                    text: modelData.percent; color: win.dim
                                    font.pixelSize: Theme.sizeBody; font.features: { "tnum": 1 }
                                    horizontalAlignment: Text.AlignRight
                                    Layout.preferredWidth: mesurePart.advanceWidth + 6
                                }
                                Text {
                                    text: modelData.amount; color: win.ink
                                    font.pixelSize: Theme.sizeBody; font.weight: Font.DemiBold; font.features: { "tnum": 1 }
                                    horizontalAlignment: Text.AlignRight
                                    Layout.preferredWidth: mesureMontant.advanceWidth + 6
                                }
                            }
                        }
                    }
                }
            }
        }
    } } }

    // ================================================================ fiche (par-dessus la page)
    // Corriger une opération (sens, montant, date, libellé, catégorie, compte) ou un virement (comptes, montant,
    // libellé), la supprimer, ou choisir ce qu'on exporte en CSV. Toucher le fond assombri ferme sans rien changer.
    // Créée à la première ouverture puis gardée, comme les pages ; « ouverte » la suit une fois ses champs prêts.
    Loader {
        id: ficheL
        readonly property bool demandee: win.fiche !== ""
        onDemandeeChanged: if (demandee) active = true
        anchors.fill: parent
        z: 50                                   // sous les messages passagers (Toast, z 100) : les erreurs se voient
        active: false
        visible: demandee
        onLoaded: item.ouverte = Qt.binding(() => win.fiche)
        sourceComponent: Component { Item {
        id: voile
        objectName: "fiche"
        property string ouverte: ""
        readonly property bool export_: ouverte === "export"
        readonly property var d: ouverte !== "" && !export_ ? budget.operationDetail(ouverte) : ({})
        readonly property bool virement: d.transfer === true
        readonly property bool operation: d.transfer === false
        // Focus clavier : à l'ouverture depuis le clavier il va au premier bouton ; ensuite Tab et Maj+Tab font le
        // tour de la fiche (deux bornes invisibles, au début et à la fin) sans passer par la page derrière.
        function entrer() { borneDebut.nextItemInFocusChain(true).forceActiveFocus(Qt.TabFocusReason) }
        function finir() { borneFin.nextItemInFocusChain(false).forceActiveFocus(Qt.BacktabFocusReason) }
        onOuverteChanged: if (ouverte !== "" && win.retourClavier !== null) Qt.callLater(entrer)
        property bool dedans: false             // le focus était déjà dans la fiche (suivreLeFocus) : Maj+Tab au début
        Item {
            id: borneDebut
            activeFocusOnTab: true; Accessible.ignored: true
            onActiveFocusChanged: if (activeFocus) { if (voile.dedans) voile.finir(); else voile.entrer() }
        }
        property bool exportTout: false
        property bool exportVirements: false
        onDChanged: {
            if (!d.id) {                        // supprimée entre-temps : rien à montrer
                if (ouverte !== "" && !export_) win.fiche = ""
                return
            }
            if (d.transfer) {
                vDe.current = d.source; vVers.current = d.dest; vMontant.text = d.amount; vLibelle.text = d.label
            } else {
                fKind.income = d.income         // d'abord le sens : il choisit la liste des catégories
                fCat.current = d.category
                fMontant.text = d.amount; fDate.text = d.date; fLibelle.text = d.label; fCompte.current = d.account
            }
        }
        // Échap ferme la fiche, sauf sur « Supprimer » armé : il ne fait alors que désarmer (ConfirmButton)
        Shortcut {
            sequence: "Escape"
            enabled: voile.visible && !(win.activeFocusItem && win.activeFocusItem.armed === true)
            onActivated: win.fiche = ""
        }

        Rectangle { anchors.fill: parent; color: Theme.alpha(Theme.bg, 0.72) }
        MouseArea { anchors.fill: parent; onClicked: win.fiche = ""; Accessible.name: "Fermer la fiche" }

        Glass {
            id: carteFiche
            anchors.centerIn: parent
            width: Math.min(560, parent.width - 32)
            height: Math.min(parent.height - 32, ficheCol.implicitHeight + 36)
            MouseArea { anchors.fill: parent }  // un toucher dans la carte ne la ferme pas
            Flickable {
                anchors.fill: parent; anchors.margins: 18
                clip: true
                contentWidth: width; contentHeight: ficheCol.implicitHeight
                boundsBehavior: Flickable.StopAtBounds
                ColumnLayout {
                    id: ficheCol
                    width: parent.width
                    spacing: 12
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Caption {
                            Layout.fillWidth: true
                            text: voile.export_ ? "EXPORTER EN CSV" : (voile.virement ? "MODIFIER LE VIREMENT" : "MODIFIER L'OPÉRATION")
                        }
                        Chip { text: "Fermer"; onClicked: win.fiche = ""; Accessible.name: "Fermer sans enregistrer" }
                    }

                    // ---------------- opération
                    KindSwitch { id: fKind; visible: voile.operation; Layout.fillWidth: true }
                    GridLayout {
                        visible: voile.operation
                        Layout.fillWidth: true
                        columns: 2; columnSpacing: 10; rowSpacing: 4
                        Text { text: "Montant"; color: win.dim; font.pixelSize: Theme.sizeCaption }
                        Text { text: "Date"; color: win.dim; font.pixelSize: Theme.sizeCaption }
                        Field {
                            id: fMontant
                            objectName: "ficheMontant"
                            Layout.fillWidth: true
                            placeholderText: "0,00 €"
                            inputMethodHints: Qt.ImhFormattedNumbersOnly
                            Accessible.name: "Montant"
                            onAccepted: enregistrerOp.clicked()
                        }
                        Field {
                            id: fDate
                            objectName: "ficheDate"
                            Layout.preferredWidth: 160
                            placeholderText: "JJ/MM/AAAA"
                            inputMethodHints: Qt.ImhPreferNumbers
                            Accessible.name: "Date"
                            onAccepted: enregistrerOp.clicked()
                        }
                    }
                    Text { visible: voile.operation; text: "Libellé"; color: win.dim; font.pixelSize: Theme.sizeCaption }
                    Field {
                        id: fLibelle
                        visible: voile.operation
                        Layout.fillWidth: true
                        placeholderText: "Libellé (facultatif)"
                        Accessible.name: "Libellé"
                        onAccepted: enregistrerOp.clicked()
                    }
                    CategoryPicker {
                        id: fCat
                        visible: voile.operation
                        Layout.fillWidth: true
                        model: fKind.income ? budget.incomeCategories : budget.expenseCategories
                        onModelChanged: if (!model.some(c => c.name === current)) current = model[0].name
                    }
                    AccountFlow { id: fCompte; visible: voile.operation && win.plusieursComptes; Layout.fillWidth: true }
                    Text {
                        visible: voile.operation && voile.d.fixed === true
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "Créée par une dépense fixe : sa date reste dans le même mois."
                        color: win.dim; font.pixelSize: 13
                    }
                    RowLayout {
                        visible: voile.operation
                        Layout.fillWidth: true
                        spacing: 8
                        ConfirmButton {
                            text: "Supprimer"
                            confirmText: "Toucher encore pour supprimer"
                            leftPadding: 14; rightPadding: 14
                            Accessible.name: "Supprimer l'opération"
                            onConfirmed: { budget.removeOperation(win.fiche); win.fiche = "" }
                        }
                        Item { Layout.fillWidth: true }
                        Chip {
                            id: enregistrerOp
                            objectName: "ficheEnregistrer"
                            text: "Enregistrer"; active: true; accent: win.glacier
                            onClicked: if (budget.updateOperation(win.fiche, fKind.income ? "revenu" : "depense", fMontant.text,
                                                                  fCat.current, fLibelle.text, fDate.text, fCompte.effective))
                                           win.fiche = ""
                        }
                    }

                    // ---------------- virement
                    Text {
                        visible: voile.virement
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "Virement " + (voile.d.when || "") + " : ni dépense ni revenu."
                        color: win.dim; font.pixelSize: 13
                    }
                    AccountFlow { id: vDe; visible: voile.virement; Layout.fillWidth: true; label: "De" }
                    AccountFlow { id: vVers; visible: voile.virement; Layout.fillWidth: true; label: "Vers" }
                    Text { visible: voile.virement; text: "Montant"; color: win.dim; font.pixelSize: Theme.sizeCaption }
                    Field {
                        id: vMontant
                        visible: voile.virement
                        Layout.fillWidth: true
                        placeholderText: "0,00 €"
                        inputMethodHints: Qt.ImhFormattedNumbersOnly
                        Accessible.name: "Montant du virement"
                        onAccepted: enregistrerVir.clicked()
                    }
                    Text { visible: voile.virement; text: "Libellé"; color: win.dim; font.pixelSize: Theme.sizeCaption }
                    Field {
                        id: vLibelle
                        visible: voile.virement
                        Layout.fillWidth: true
                        placeholderText: "Libellé (facultatif)"
                        Accessible.name: "Libellé du virement"
                        onAccepted: enregistrerVir.clicked()
                    }
                    RowLayout {
                        visible: voile.virement
                        Layout.fillWidth: true
                        spacing: 8
                        ConfirmButton {
                            text: "Supprimer"
                            confirmText: "Toucher encore pour supprimer"
                            leftPadding: 14; rightPadding: 14
                            Accessible.name: "Supprimer le virement"
                            onConfirmed: { budget.removeOperation(win.fiche); win.fiche = "" }
                        }
                        Item { Layout.fillWidth: true }
                        Chip {
                            id: enregistrerVir
                            text: "Enregistrer"; active: true; accent: win.glacier
                            onClicked: if (budget.updateTransfer(win.fiche, vDe.effective, vVers.effective, vMontant.text, vLibelle.text))
                                           win.fiche = ""
                        }
                    }

                    // ---------------- export CSV
                    Text {
                        visible: voile.export_
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "Pour LibreOffice ou Excel (point-virgule, virgule décimale), rangé dans Documents. "
                              + "Colonnes : Date, Type, Catégorie, Libellé, Montant (€), Compte."
                        color: win.dim; font.pixelSize: 13
                    }
                    Text { visible: voile.export_; text: "Période"; color: win.dim; font.pixelSize: Theme.sizeCaption }
                    Flow {
                        visible: voile.export_
                        Layout.fillWidth: true
                        spacing: 8
                        Chip {
                            text: "Mois affiché : " + budget.monthLabel.toLowerCase()
                            active: !voile.exportTout
                            onClicked: voile.exportTout = false
                        }
                        Chip { text: "Tout"; active: voile.exportTout; onClicked: voile.exportTout = true; Accessible.name: "Toutes les opérations" }
                    }
                    Text { visible: voile.export_; text: "Virements entre comptes"; color: win.dim; font.pixelSize: Theme.sizeCaption }
                    Flow {
                        visible: voile.export_
                        Layout.fillWidth: true
                        spacing: 8
                        Chip { text: "Sans"; active: !voile.exportVirements; onClicked: voile.exportVirements = false; Accessible.name: "Sans les virements" }
                        Chip { text: "Avec"; active: voile.exportVirements; onClicked: voile.exportVirements = true; Accessible.name: "Avec les virements" }
                    }
                    Text {
                        visible: voile.export_
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: voile.exportVirements
                              ? "Chaque virement donne deux lignes, sortie du compte de départ et entrée du compte d'arrivée : leur somme fait 0, les totaux ne bougent pas."
                              : "Seulement les dépenses et les revenus : les virements ne sont ni l'un ni l'autre."
                        color: Theme.faint; font.pixelSize: Theme.sizeCaption
                    }
                    Chip {
                        visible: voile.export_
                        Layout.alignment: Qt.AlignRight
                        text: "Exporter"; active: true; accent: win.glacier
                        onClicked: if (budget.exportCsv(voile.exportTout ? "tout" : "mois", voile.exportVirements) !== "") win.fiche = ""
                    }
                }
            }
        }
        Item { id: borneFin; activeFocusOnTab: true; Accessible.ignored: true; onActiveFocusChanged: if (activeFocus) voile.entrer() }
    } } }
}
