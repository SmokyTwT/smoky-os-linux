// SMOKY FICHIERS — gestionnaire de fichiers tactile (charte « Chrome liquide sombre », module Smoky)
// Toucher = ouvrir ; appui long (ou clic droit, Ctrl+clic) = sélectionner ; barre d'actions en bas.
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Smoky

ApplicationWindow {
    id: win
    width: 1200
    height: 780
    minimumWidth: 720
    minimumHeight: 480
    visible: true
    title: files.title + " — SMOKY FICHIERS"
    color: Theme.bg

    property var selected: ({})                // chemin → true
    readonly property var selectedPaths: Object.keys(selected)
    readonly property int selCount: selectedPaths.length
    readonly property bool selecting: selCount > 0
    readonly property bool narrow: width < 940

    function toggle(path) {
        var s = Object.assign({}, selected)
        if (s[path]) delete s[path]; else s[path] = true
        selected = s
    }
    function clearSel() { selected = ({}) }
    function selectAll() {
        var s = {}
        for (var i = 0; i < files.entries.length; i++) s[files.entries[i].path] = true
        selected = s
    }
    function activate(entry, mouse) {
        if (mouse && (mouse.modifiers & Qt.ControlModifier)) { toggle(entry.path); return }
        if (selecting) toggle(entry.path)
        else files.open(entry.path)
    }
    function firstSelected() {
        for (var i = 0; i < files.entries.length; i++)
            if (selected[files.entries[i].path]) return files.entries[i]
        return null
    }

    Connections {
        target: files
        function onChanged() {                  // la sélection ne survit pas à un changement de dossier
            var keep = {}
            for (var i = 0; i < files.entries.length; i++)
                if (win.selected[files.entries[i].path]) keep[files.entries[i].path] = true
            win.selected = keep
        }
    }

    // ---------------------------------------------------------------- raccourcis clavier
    Shortcut { sequence: "Backspace"; enabled: !search.activeFocus; onActivated: files.up() }
    Shortcut { sequences: [StandardKey.Back]; onActivated: files.back() }
    Shortcut { sequences: [StandardKey.Forward]; onActivated: files.forward() }
    Shortcut { sequence: "Ctrl+H"; onActivated: files.setShowHidden(!files.showHidden) }
    Shortcut { sequences: [StandardKey.Find]; onActivated: search.forceActiveFocus() }
    Shortcut { sequences: [StandardKey.SelectAll]; enabled: !search.activeFocus; onActivated: win.selectAll() }
    Shortcut { sequences: [StandardKey.Copy]; enabled: win.selecting && !search.activeFocus; onActivated: files.copy(win.selectedPaths) }
    Shortcut { sequences: [StandardKey.Cut]; enabled: win.selecting && !search.activeFocus; onActivated: files.cut(win.selectedPaths) }
    Shortcut { sequences: [StandardKey.Paste]; enabled: files.clipboardCount > 0 && !search.activeFocus; onActivated: files.paste() }
    Shortcut { sequences: [StandardKey.Delete]; enabled: win.selecting && !files.inTrash; onActivated: { files.trash(win.selectedPaths); win.clearSel() } }
    Shortcut { sequence: "F2"; enabled: win.selCount === 1; onActivated: renameDlg.openFor(win.firstSelected()) }
    Shortcut { sequence: "Escape"; onActivated: { if (search.text !== "") { search.text = ""; files.search("") } else win.clearSel() } }
    Shortcut { sequence: "Ctrl+Shift+N"; onActivated: newDlg.open() }
    Shortcut { sequences: [StandardKey.Refresh]; onActivated: files.refresh() }
    Shortcut { sequences: [StandardKey.Undo]; enabled: annuler.montre && !search.activeFocus; onActivated: annuler.annuler() }

    // ---------------------------------------------------------------- barre du haut
    // barre de titre de la charte « Chrome liquide sombre »
    header: TitleBar {
        title: "Fichiers"
        actionsFill: true
        Chip { text: "‹"; Layout.preferredWidth: 44; enabled: files.canBack; onClicked: files.back(); Accessible.name: "Précédent" }
        Chip { text: "›"; Layout.preferredWidth: 44; enabled: files.canForward; onClicked: files.forward(); Accessible.name: "Suivant" }
        Chip { text: "↑"; Layout.preferredWidth: 44; onClicked: files.up(); Accessible.name: "Dossier parent" }

        // fil d'Ariane : chaque morceau du chemin se touche
        ListView {
            id: crumbs
            Layout.fillWidth: true
            Layout.preferredHeight: 40
            orientation: ListView.Horizontal
            spacing: 4
            clip: true
            model: files.crumbs
            // le dossier courant (dernier morceau) toujours en vue, aussi quand la largeur change
            onCountChanged: positionViewAtEnd()
            onWidthChanged: positionViewAtEnd()
            onContentWidthChanged: positionViewAtEnd()
            delegate: Row {
                required property var modelData
                required property int index
                spacing: 4
                Text { visible: index > 0; text: "/"; color: Theme.faint; font.pixelSize: 15; anchors.verticalCenter: parent.verticalCenter }
                Chip {
                    // nom de dossier : jamais plus large que le fil d'Ariane (v0.97 : le dossier courant,
                    // plus large que lui, restait coupé à gauche à 770 px), « … » à la place
                    libre: true
                    width: Math.min(implicitWidth, crumbs.width - (index > 0 ? 16 : 0))
                    text: modelData.name
                    active: index === crumbs.count - 1
                    implicitHeight: Theme.touch
                    onClicked: files.go(modelData.path)
                }
            }
        }

        Field {
            id: search
            Layout.preferredWidth: win.narrow ? 160 : 240
            placeholderText: "Rechercher ici…"
            // recherche pendant la frappe (fil de fond, jamais bloquante) : chaque frappe arrête la précédente
            onAccepted: { frappe.stop(); files.search(text) }
            onTextChanged: if (text === "") { frappe.stop(); files.search("") } else frappe.restart()
            Timer { id: frappe; interval: 350; onTriggered: files.search(search.text) }
        }
        Chip { text: files.view === "grille" ? "Liste" : "Grille"; onClicked: files.setView(files.view === "grille" ? "liste" : "grille") }
        Chip {
            id: moreBtn
            text: "⋯"
            Layout.preferredWidth: 44
            onClicked: moreMenu.open()
            Accessible.name: "Plus d'options"
            Menu {
                id: moreMenu
                y: moreBtn.height + 6
                x: moreBtn.width - width
                background: Rectangle { implicitWidth: 240; radius: Theme.radiusMd; color: Theme.raised; border.color: Theme.strokeStrong }
                delegate: MenuItem {
                    id: mi
                    implicitHeight: 40
                    contentItem: Text { text: mi.text; color: Theme.ink; font.pixelSize: 14; leftPadding: 8; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { radius: Theme.radiusSm; color: mi.highlighted ? Theme.hover : "transparent" }
                }
                Action { text: "Nouveau dossier…"; onTriggered: newDlg.open() }
                Action { text: files.showHidden ? "Masquer les fichiers cachés" : "Afficher les fichiers cachés"; onTriggered: files.setShowHidden(!files.showHidden) }
                Action { text: "Trier par nom" + (files.sort === "nom" ? "  ✓" : ""); onTriggered: files.setSort("nom") }
                Action { text: "Trier par date" + (files.sort === "date" ? "  ✓" : ""); onTriggered: files.setSort("date") }
                Action { text: "Trier par taille" + (files.sort === "taille" ? "  ✓" : ""); onTriggered: files.setSort("taille") }
                Action { text: "Ajouter ce dossier aux favoris"; onTriggered: files.pin(files.path) }
                Action { text: "Ouvrir un terminal ici"; onTriggered: files.terminalHere(files.path) }
            }
        }
    }

    // messages et opération en cours (copie, ouverture ou éjection d'un disque, recherche) : pilule flottante, qui
    // reste affichée tant que l'opération dure ; plus de pied de 30 px (v1.02)
    Toast {
        id: toast
        objectName: "toast"
        text: files.busyText !== "" ? files.busyText : files.message
        garder: files.busyText !== ""
        Connections { target: files; function onMessageChanged() { toast.montrer() } }
    }

    // « N éléments mis à la corbeille · Annuler » : même pilule de verre que Toast, avec un bouton (44 px), pendant
    // 6 s. Annuler remet exactement ce qui vient d'être jeté (corbeille freedesktop, jamais d'écrasement).
    // Disparaît au message suivant ou dès qu'une nouvelle sélection occupe le bas de la fenêtre.
    Rectangle {
        id: annuler
        objectName: "annulerCorbeille"
        property bool montre: false
        function annuler() { montre = false; files.undoTrash() }
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Theme.space6
        z: 101
        // bouton à 8 px du bord, coins concentriques (puce 16 + 8 ≈ 22) : rien ne touche le liseré de la pilule
        width: Math.min(rangAnnuler.implicitWidth + Theme.space5 + Theme.space2, parent.width - 2 * Theme.space6)
        height: Theme.touch + 2 * Theme.space2
        radius: Theme.radiusLg
        color: Theme.hover
        border.color: Theme.strokeStrong
        opacity: montre && !win.selecting ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.base; easing.type: Easing.OutCubic } }
        Accessible.role: Accessible.AlertMessage
        Accessible.name: files.undoText
        RowLayout {
            id: rangAnnuler
            anchors.verticalCenter: parent.verticalCenter
            anchors.left: parent.left; anchors.leftMargin: Theme.space5
            anchors.right: parent.right; anchors.rightMargin: Theme.space2
            spacing: Theme.space3
            Text {
                Layout.fillWidth: true
                text: files.undoText
                color: Theme.ink; font.family: Theme.text; font.pixelSize: 13
                elide: Text.ElideRight
            }
            Chip { text: "Annuler"; active: true; onClicked: annuler.annuler() }
        }
        Timer { id: minuteurAnnuler; interval: 6000; onTriggered: annuler.montre = false }
        Connections {
            target: files
            function onTrashUndoChanged() {
                annuler.montre = files.undoCount > 0
                if (annuler.montre) minuteurAnnuler.restart()
            }
            function onMessageChanged() { annuler.montre = false }
        }
    }

    // ---------------------------------------------------------------- contenu
    RowLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 16

        // ---- colonne des emplacements
        Glass {
            Layout.preferredWidth: win.narrow ? 190 : 230
            Layout.fillHeight: true
            visible: win.width > 760
            Flickable {
                anchors.fill: parent; anchors.margins: 12
                contentHeight: side.implicitHeight
                clip: true
                ColumnLayout {
                    id: side
                    width: parent.width
                    spacing: 4
                    Caption { text: "EMPLACEMENTS"; Layout.leftMargin: 8; Layout.bottomMargin: 4 }
                    Repeater {
                        model: files.places
                        delegate: PlaceRow {
                            required property var modelData
                            label: modelData.name; icon: modelData.icon; path: modelData.path; pinned: modelData.pin
                        }
                    }
                    Caption { text: "DISQUES"; visible: files.drives.length > 0; Layout.leftMargin: 8; Layout.topMargin: 12; Layout.bottomMargin: 4 }
                    Repeater {
                        model: files.drives
                        delegate: PlaceRow {
                            required property var modelData
                            label: modelData.label
                            icon: "image://icone/" + (modelData.fs.indexOf("ntfs") === 0 ? "drive-harddisk" : "drive-removable-media")
                            path: modelData.mountpoint
                            detail: files.ejecting === modelData.dev ? "Éjection…"
                                    : modelData.size + (modelData.readonly ? " · lecture seule" : "") + (modelData.mountpoint === "" ? " · toucher pour ouvrir" : "")
                            drive: modelData
                        }
                    }
                }
            }
        }

        // ---- dossier courant
        Glass {
            Layout.fillWidth: true
            Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 18
                spacing: 12

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12
                    Text {
                        objectName: "libelleLibre"              // nom du dossier
                        text: files.title
                        color: Theme.ink; font.family: Theme.display; font.pixelSize: 24; font.weight: Font.Medium
                        elide: Text.ElideRight; Layout.fillWidth: true
                    }
                    Text { text: files.count + " élément" + (files.count > 1 ? "s" : ""); color: Theme.dim; font.pixelSize: 13 }
                    Chip {
                        visible: files.clipboardCount > 0 && !files.inTrash
                        text: (files.clipboardMove ? "Déplacer ici" : "Coller ici") + " (" + files.clipboardCount + ")"
                        active: true
                        enabled: !files.busy
                        onClicked: files.paste()
                    }
                    ConfirmButton {
                        visible: files.inTrash && files.count > 0
                        text: "Vider la corbeille"
                        confirmText: "Toucher encore : supprimer définitivement"
                        implicitWidth: 230
                        onConfirmed: files.emptyTrash()
                    }
                }

                // ---- grille
                GridView {
                    id: grid
                    visible: files.view === "grille"
                    Layout.fillWidth: true; Layout.fillHeight: true
                    clip: true
                    cellWidth: Math.max(118, Math.floor(width / Math.max(1, Math.floor(width / 128))))
                    cellHeight: 138
                    model: files.entries
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar {}
                    delegate: Item {
                        required property var modelData
                        width: grid.cellWidth; height: grid.cellHeight
                        readonly property bool sel: win.selected[modelData.path] === true
                        Rectangle {
                            anchors.fill: parent; anchors.margins: 4
                            radius: Theme.radiusMd
                            color: sel ? Theme.alpha(Theme.glacier, 0.16) : (ma.containsMouse ? Theme.hover : "transparent")
                            border.color: sel ? Theme.glacier : "transparent"
                            border.width: 1.5
                            Behavior on color { ColorAnimation { duration: Theme.fast } }
                        }
                        Item {
                            id: tile
                            width: 72; height: 72
                            anchors.horizontalCenter: parent.horizontalCenter
                            y: 12
                            Image {
                                id: thumb
                                anchors.fill: parent
                                source: modelData.thumb
                                visible: status === Image.Ready
                                sourceSize: Qt.size(144, 144)
                                fillMode: Image.PreserveAspectCrop
                                asynchronous: true
                                layer.enabled: true
                            }
                            Image {
                                anchors.centerIn: parent
                                width: 60; height: 60
                                visible: thumb.status !== Image.Ready
                                source: modelData.icon
                                sourceSize: Qt.size(120, 120)
                                asynchronous: true
                            }
                            Rectangle {   // pastille de sélection
                                visible: win.selecting
                                width: 22; height: 22; radius: 11
                                anchors.right: parent.right; anchors.top: parent.top; anchors.margins: -4
                                color: sel ? Theme.glacier : Theme.alpha(Theme.bg, 0.5)
                                border.color: sel ? Theme.glacier : Theme.alpha(Theme.ink, 0.6)
                                Text { anchors.centerIn: parent; text: sel ? "✓" : ""; color: Theme.bg; font.pixelSize: 13; font.bold: true }
                            }
                        }
                        // Nom sur 2 lignes. Qt n'élide pas au milieu un texte de plusieurs lignes : il le coupait sans
                        // « … » (« …semestre d'automne.xls », v0.97). Coupé aux mots s'il tient en 2 lignes, sinon
                        // élidé au milieu par TextMetrics : l'extension reste lisible.
                        Text {
                            id: nomTuile
                            anchors.top: tile.bottom; anchors.topMargin: 8
                            anchors.left: parent.left; anchors.right: parent.right; anchors.margins: 8
                            readonly property bool tient: sonde.lineCount <= 2
                            text: tient ? modelData.name : court.elidedText
                            color: modelData.hidden ? Theme.dim : Theme.ink
                            font.pixelSize: 13
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: tient ? Text.WrapAtWordBoundaryOrAnywhere : Text.WrapAnywhere
                            maximumLineCount: 2
                            elide: Text.ElideRight
                            Text {
                                id: sonde; visible: false; width: parent.width; font: parent.font
                                text: modelData.name; wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                            }
                            TextMetrics {
                                id: court; font: nomTuile.font; text: modelData.name
                                elide: Text.ElideMiddle; elideWidth: 2 * nomTuile.width - 2 * font.pixelSize
                            }
                        }
                        MouseArea {
                            id: ma
                            anchors.fill: parent
                            hoverEnabled: true
                            acceptedButtons: Qt.LeftButton | Qt.RightButton
                            pressAndHoldInterval: 450
                            onClicked: (mouse) => {
                                if (mouse.button === Qt.RightButton) { if (!sel) win.toggle(modelData.path) }
                                else win.activate(modelData, mouse)
                            }
                            onPressAndHold: win.toggle(modelData.path)
                        }
                        Accessible.role: Accessible.ListItem
                        Accessible.name: modelData.name
                        Accessible.selected: sel
                    }
                }

                // ---- liste
                ListView {
                    id: list
                    visible: files.view === "liste"
                    Layout.fillWidth: true; Layout.fillHeight: true
                    clip: true
                    spacing: 2
                    model: files.entries
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar {}
                    delegate: Rectangle {
                        required property var modelData
                        readonly property bool sel: win.selected[modelData.path] === true
                        width: list.width; height: 52
                        radius: Theme.radiusMd
                        color: sel ? Theme.alpha(Theme.glacier, 0.16) : (lma.containsMouse ? Theme.hover : "transparent")
                        border.color: sel ? Theme.glacier : "transparent"
                        RowLayout {
                            anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 14
                            spacing: 12
                            Image {
                                Layout.preferredWidth: 32; Layout.preferredHeight: 32
                                source: modelData.thumb !== "" ? modelData.thumb : modelData.icon
                                sourceSize: Qt.size(64, 64)
                                fillMode: Image.PreserveAspectCrop
                                asynchronous: true
                            }
                            Column {
                                Layout.fillWidth: true
                                // nom et dossier du fichier : élidés au milieu, l'extension reste visible
                                Text { objectName: "libelleLibre"; width: parent.width; text: modelData.name; color: modelData.hidden ? Theme.dim : Theme.ink; font.pixelSize: 14; elide: Text.ElideMiddle }
                                Text { objectName: modelData.where !== "" ? "libelleLibre" : ""; width: parent.width; text: modelData.where !== "" ? modelData.where : modelData.kind; color: Theme.faint; font.pixelSize: 12; elide: Text.ElideMiddle }
                            }
                            Text { text: modelData.size; color: Theme.dim; font.pixelSize: 13; Layout.preferredWidth: 80; horizontalAlignment: Text.AlignRight }
                            Text { text: modelData.date; color: Theme.dim; font.pixelSize: 13; Layout.preferredWidth: 130; horizontalAlignment: Text.AlignRight; visible: !win.narrow }
                        }
                        MouseArea {
                            id: lma
                            anchors.fill: parent
                            hoverEnabled: true
                            acceptedButtons: Qt.LeftButton | Qt.RightButton
                            pressAndHoldInterval: 450
                            onClicked: (mouse) => {
                                if (mouse.button === Qt.RightButton) { if (!sel) win.toggle(modelData.path) }
                                else win.activate(modelData, mouse)
                            }
                            onPressAndHold: win.toggle(modelData.path)
                        }
                    }
                }

                // ---- dossier vide
                ColumnLayout {
                    visible: files.count === 0
                    Layout.fillWidth: true; Layout.fillHeight: true
                    spacing: 6
                    Item { Layout.fillHeight: true }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: files.searching ? "Recherche en cours…"
                              : files.inTrash ? "La corbeille est vide" : (search.text !== "" ? "Aucun résultat" : "Ce dossier est vide")
                        color: Theme.dim; font.family: Theme.display; font.pixelSize: 20
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        visible: !files.inTrash && search.text === ""
                        text: "⋯ → Nouveau dossier, ou colle des fichiers ici"
                        color: Theme.faint; font.pixelSize: 13
                    }
                    Item { Layout.fillHeight: true }
                }
            }
        }
    }

    // ---------------------------------------------------------------- barre d'actions (sélection)
    Rectangle {
        id: selBar
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: win.selecting ? 24 : 4
        opacity: win.selecting ? 1 : 0
        visible: opacity > 0
        Behavior on anchors.bottomMargin { NumberAnimation { duration: Theme.base; easing.type: Easing.OutCubic } }
        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
        width: Math.min(parent.width - 32, barRow.implicitWidth + 28)
        height: 64
        radius: Theme.radiusXl
        color: Theme.alpha(Theme.raised, 0.97)
        border.color: Theme.strokeStrong
        RowLayout {
            id: barRow
            anchors.centerIn: parent
            spacing: 8
            Text {
                text: win.selCount + " sélectionné" + (win.selCount > 1 ? "s" : "")
                color: Theme.ink; font.family: Theme.display; font.pixelSize: 15
                Layout.rightMargin: 6
            }
            Chip { text: "Tout"; onClicked: win.selectAll() }
            Chip { text: "Restaurer"; visible: files.inTrash; onClicked: { files.restore(win.selectedPaths); win.clearSel() } }
            Chip { text: "Copier"; visible: !files.inTrash; onClicked: { files.copy(win.selectedPaths); win.clearSel() } }
            Chip { text: "Couper"; visible: !files.inTrash; onClicked: { files.cut(win.selectedPaths); win.clearSel() } }
            Chip { text: "Renommer"; visible: win.selCount === 1 && !files.inTrash; onClicked: renameDlg.openFor(win.firstSelected()) }
            Chip {
                text: "Favori"
                visible: win.selCount === 1 && !files.inTrash && win.firstSelected() !== null && win.firstSelected().dir
                onClicked: { files.pin(win.firstSelected().path); win.clearSel() }
            }
            Chip {
                text: "Corbeille"
                visible: !files.inTrash
                accent: Theme.ember
                active: true
                onClicked: { files.trash(win.selectedPaths); win.clearSel() }
            }
            Chip { text: "✕"; Layout.preferredWidth: 44; onClicked: win.clearSel(); Accessible.name: "Annuler la sélection" }
        }
    }

    // ---------------------------------------------------------------- boîtes « nom »
    component NameDialog: Popup {
        id: dlg
        property string heading: ""
        property string action: "Valider"
        property alias value: nameField.text
        signal validated(string name)
        modal: true
        anchors.centerIn: Overlay.overlay
        width: 420
        padding: 22
        onOpened: { nameField.forceActiveFocus(); nameField.selectAll() }
        background: Rectangle { radius: Theme.radiusLg; color: Theme.surface; border.color: Theme.strokeStrong }
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
        contentItem: ColumnLayout {
            spacing: 14
            Text { text: dlg.heading; color: Theme.ink; font.family: Theme.display; font.pixelSize: 18 }
            Field { id: nameField; Layout.fillWidth: true; onAccepted: dlg.validated(text) }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                Chip { text: "Annuler"; onClicked: dlg.close() }
                Chip { text: dlg.action; active: true; onClicked: dlg.validated(nameField.text) }
            }
        }
    }

    NameDialog {
        id: newDlg
        heading: "Nouveau dossier"
        action: "Créer"
        onAboutToShow: value = "Nouveau dossier"
        onValidated: (name) => { if (files.newFolder(name)) close() }
    }
    NameDialog {
        id: renameDlg
        property string target: ""
        heading: "Renommer"
        action: "Renommer"
        function openFor(entry) { if (!entry) return; target = entry.path; value = entry.name; open() }
        onValidated: (name) => { if (files.rename(target, name)) { close(); win.clearSel() } }
    }

    // ligne d'emplacement de la colonne de gauche
    component PlaceRow: Rectangle {
        id: pr
        property string label: ""
        property string icon: ""
        property string path: ""
        property string detail: ""
        property bool pinned: false
        property var drive: null
        readonly property bool here: path !== "" && files.path === path
        Layout.fillWidth: true
        // 44 px au moins ; plus haute si le détail d'un disque passe à la ligne
        implicitHeight: Math.max(44, prCol.implicitHeight + 12)
        radius: Theme.radiusSm
        // entrée de navigation de la charte : fond clair + trait glacier à gauche quand on y est
        color: here ? Qt.rgba(1, 1, 1, 0.08) : (pma.containsMouse ? Qt.rgba(1, 1, 1, 0.04) : "transparent")
        Accessible.checked: here
        Rectangle { visible: pr.here; width: 3; height: parent.height - 16; radius: 1.5; color: Theme.glacier; anchors.verticalCenter: parent.verticalCenter }
        RowLayout {
            anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 8
            spacing: 10
            Image { source: pr.icon; Layout.preferredWidth: 22; Layout.preferredHeight: 22; sourceSize: Qt.size(44, 44) }
            Column {
                id: prCol
                Layout.fillWidth: true
                Text { objectName: pr.pinned || pr.drive ? "libelleLibre" : ""; width: parent.width; text: pr.label; color: pr.here ? Theme.ink : Theme.silver; font.pixelSize: 14; font.weight: pr.here ? Font.DemiBold : Font.Normal; elide: Text.ElideRight }
                // taille · lecture seule · toucher pour ouvrir : à la ligne, jamais hors de la ligne du volet
                // (v0.97 : « 931 Go · lecture seule · toucher pour ouvrir » sortait du volet)
                Text { visible: pr.detail !== ""; width: parent.width; text: pr.detail; color: Theme.faint; font.pixelSize: 12
                       wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight }
            }
            // Retirer un favori : toujours là (au doigt, pas de survol) et 44 px sous le doigt
            // (v0.97 : visible seulement au survol de la souris, zone de 28 px)
            Item {
                objectName: "retirerFavori"
                visible: pr.pinned
                Layout.preferredWidth: Theme.touch; Layout.preferredHeight: Theme.touch; Layout.rightMargin: -8
                Accessible.role: Accessible.Button; Accessible.name: "Retirer « " + pr.label + " » des favoris"
                Text {
                    anchors.centerIn: parent
                    text: "✕"; color: pma.containsMouse ? Theme.silver : Theme.faint; font.pixelSize: 12
                }
                MouseArea { anchors.fill: parent; onClicked: files.unpin(pr.path) }
            }
            // Éjecter un disque ouvert (clé USB, carte microSD, disque externe) avant de le retirer : il est
            // démonté (ce qui reste à écrire est écrit), puis une clé USB est mise hors tension.
            // Toujours visible et 44 px sous le doigt, comme « ✕ » des favoris.
            Item {
                objectName: "ejecter"
                readonly property bool enCours: pr.drive !== null && files.ejecting === pr.drive.dev
                visible: pr.drive !== null && pr.drive.mountpoint !== ""
                Layout.preferredWidth: Theme.touch; Layout.preferredHeight: Theme.touch; Layout.rightMargin: -8
                Accessible.role: Accessible.Button
                Accessible.name: (pr.drive && pr.drive.removable ? "Éjecter « " : "Démonter « ") + pr.label + " »"
                Text {
                    anchors.centerIn: parent
                    text: "⏏"; font.pixelSize: 18
                    color: parent.enCours ? Theme.faint : (ema.containsMouse ? Theme.ink : Theme.silver)
                }
                MouseArea { id: ema; anchors.fill: parent; hoverEnabled: true; enabled: !parent.enCours && !files.busy; onClicked: files.eject(pr.drive) }
            }
        }
        MouseArea { id: pma; anchors.fill: parent; hoverEnabled: true; onClicked: pr.drive ? files.openDrive(pr.drive) : files.go(pr.path); z: -1 }
        Accessible.role: Accessible.Link
        Accessible.name: pr.label
    }
}
