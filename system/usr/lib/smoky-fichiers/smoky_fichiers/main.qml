// SMOKY FICHIERS — gestionnaire de fichiers tactile (charte « Chrome liquide sombre », module Smoky)
// Toucher = ouvrir ; appui long (ou clic droit, Ctrl+clic) = sélectionner ; barre d'actions en bas.
// Clavier : flèches, Début/Fin, Page haut/bas = se déplacer (avec Maj : étendre la sélection) ; taper le début d'un
// nom = y aller ; Entrée = ouvrir ; Espace = sélectionner ; Suppr = corbeille (annulable, comme à la souris).
// L'anneau de focus n'apparaît qu'au clavier.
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
    function clearSel() { selected = ({}); ancre = "" }
    function selectionner(chemins) {
        var s = {}
        for (var i = 0; i < chemins.length; i++) s[chemins[i]] = true
        selected = s
    }
    function selectAll() { selectionner(files.modele.chemins()) }
    function activate(entry, mouse) {
        if (mouse && (mouse.modifiers & Qt.ControlModifier)) { toggle(entry.path); return }
        if (selecting) toggle(entry.path)
        else files.open(entry.path)
    }
    function firstSelected() { return selCount > 0 ? files.modele.fiche(selectedPaths[0]) : null }

    Connections {
        target: files
        function onChanged() {                  // la sélection ne survit pas à un changement de dossier
            if (win.selecting) {
                const la = files.modele.presents(win.selectedPaths)
                if (la.length !== win.selCount) win.selectionner(la)
            }
            win.recaler()
        }
        function onBusyChanged() { if (!files.searching) win.recaler() }     // fin d'une recherche
    }

    // ---------------------------------------------------------------- clavier dans les fichiers
    // La grille et la liste sont des portées de focus : Tab entre sur l'élément courant, un seul arrêt même pour
    // 5 000 fichiers (seuls les éléments affichés existent). Le courant est retenu par son CHEMIN : il ne bouge pas
    // quand le dossier se rafraîchit, passe au voisin s'il disparaît, et en remontant c'est le dossier d'où l'on vient.
    property string courant: ""                // chemin de l'élément courant
    property int rang: 0                       // son dernier rang, pour prendre le voisin s'il disparaît
    property string lieu: ""                   // dossier (et recherche) montré au dernier recalage
    property string dossier: ""
    property bool clavier: false               // le dernier focus vient-il du clavier ? (anneau visible)
    function vue() { return files.view === "grille" ? grid : list }

    function recaler() {
        const m = files.modele, v = vue(), ici = files.path + "\n" + files.title
        v.forceLayout()
        let i = m.indexDe(courant)
        if (ici !== lieu) {
            if (i < 0) i = m.indexContenant(courant !== "" ? courant : dossier)
            const debut = i < 0
            lieu = ici; dossier = files.path; ancre = ""; tape = ""
            poser(Math.max(0, i))
            if (debut || !clavier || !v.activeFocus) v.positionViewAtBeginning()
        } else if (i >= 0) poser(i)
        else if (files.searching) rang = Math.max(0, v.currentIndex)   // les résultats arrivent encore : attendre
        else poser(rang)
    }
    // l'élément n° i devient le courant ; le focus et l'anneau le suivent s'ils étaient dans les fichiers
    function poser(i) {
        const v = vue()
        i = Math.min(i, v.count - 1)
        const bouge = i !== v.currentIndex || !v.currentItem || !v.currentItem.visualFocus
        v.currentIndex = i
        courant = files.modele.cheminDe(i)
        rang = Math.max(0, i)
        // dossier rafraîchi sans rien changer au courant : ne pas ramener une liste qu'on a fait défiler
        if (i < 0 || !bouge || !v.activeFocus || !clavier) return
        v.positionViewAtIndex(i, ItemView.Contain)
        viser(v.currentItem, Qt.TabFocusReason)
    }
    // déjà en focus, forceActiveFocus ne change pas l'origine (souris, clavier) dont dépend l'anneau : on la donne
    function viser(it, origine) { it.forceActiveFocus(origine); it.focusReason = origine }
    // toucher ou clic : l'élément devient le courant, sans anneau (la recherche en cours de saisie garde le focus)
    function pointer(i) {
        const v = vue()
        clavier = false
        poser(i)
        if (!search.activeFocus && v.currentItem) viser(v.currentItem, Qt.MouseFocusReason)
    }
    // Maj+clic, Maj+flèches : tout ce qui va de l'ancre (l'élément courant au premier Maj) à l'élément n° i, ajouté à
    // ce qui était déjà sélectionné ; revenir vers l'ancre retire donc seulement ce que Maj avait ajouté.
    property string ancre: ""
    property var dejaLa: ({})
    function etendre(i) {
        const m = files.modele
        let a = ancre !== "" ? m.indexDe(ancre) : -1
        if (a < 0) { a = courant !== "" ? m.indexDe(courant) : -1; if (a < 0) a = i; ancre = m.cheminDe(a); dejaLa = selected }
        selectionner(m.presents(Object.keys(dejaLa)).concat(m.entre(a, i)))
    }
    function cliquer(i, entry, mouse) {
        if (mouse.button === Qt.LeftButton && (mouse.modifiers & Qt.ShiftModifier)) { etendre(i); pointer(i); return }
        ancre = ""
        pointer(i)
        if (mouse.button === Qt.RightButton) { if (!selected[entry.path]) toggle(entry.path) }
        else activate(entry, mouse)
    }
    // Lettres tapées dans les fichiers : le premier nom qui commence ainsi, après l'élément courant ; la même lettre
    // répétée passe au suivant. Une seconde sans rien taper, et on recommence un mot. (Aucun raccourci d'une seule lettre.)
    property string tape: ""
    Timer { id: finFrappe; interval: 1000; onTriggered: win.tape = "" }
    function lettre(e) {
        if (e.text.length === 0 || e.text < " " || e.text === "\u007f") return
        e.accepted = true
        const v = vue(), repete = tape !== "" && tape === e.text.toLowerCase().repeat(tape.length)
        tape += e.text.toLowerCase()
        finFrappe.restart()
        const i = Math.max(0, v.currentIndex)
        // d'abord le mot entier (« aa » peut exister), en restant sur place s'il convient encore
        let but = files.modele.commencantPar(tape, tape.length > 1 ? i : i + 1)
        if (but < 0 && repete) but = files.modele.commencantPar(e.text, i + 1)
        if (but < 0) return
        ancre = ""
        clavier = true
        poser(but)
        v.positionViewAtIndex(but, ItemView.Contain)
    }
    // l'anneau est-il à l'écran ? (focus au clavier, et élément pas parti en défilant)
    function designe(v) {
        const it = v.currentItem
        return it !== null && it.visualFocus && it.y + it.height > v.contentY && it.y < v.contentY + v.height
    }
    function touche(e) {
        const v = vue(), grille = v === grid
        if (v.count === 0 || (e.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))) return
        const colonnes = grille ? Math.max(1, Math.floor(v.width / v.cellWidth)) : 1
        const page = colonnes * Math.max(1, Math.floor(v.height / (grille ? v.cellHeight : 54)))
        const i = Math.max(0, v.currentIndex), dernier = v.count - 1
        const maj = (e.modifiers & Qt.ShiftModifier) !== 0
        let but = i, agir = false
        switch (e.key) {
        case Qt.Key_Left: if (!grille) return; but = Math.max(0, i - 1); break
        case Qt.Key_Right: if (!grille) return; but = Math.min(dernier, i + 1); break
        case Qt.Key_Up: but = i >= colonnes ? i - colonnes : i; break
        // dernière rangée incomplète : on y va quand même, sur son dernier élément
        case Qt.Key_Down: but = Math.floor(i / colonnes) < Math.floor(dernier / colonnes) ? Math.min(dernier, i + colonnes) : i; break
        case Qt.Key_PageUp: but = Math.max(i % colonnes, i - page); break
        case Qt.Key_PageDown: but = Math.min(dernier, i + page); break
        case Qt.Key_Home: but = 0; break
        case Qt.Key_End: but = dernier; break
        case Qt.Key_Return: case Qt.Key_Enter: case Qt.Key_Space: agir = true; break
        case Qt.Key_Delete: if (maj) return; agir = true; break      // Maj+Suppr n'est pas « Corbeille » ailleurs
        default: lettre(e); return
        }
        e.accepted = true
        // pas d'anneau à l'écran (focus venu de la souris, retour dans la fenêtre, liste défilée) : la première touche
        // le montre seulement, pour ne jamais ouvrir ni jeter un fichier qu'on ne voit pas désigné
        if (!designe(v)) { clavier = true; poser(i); v.positionViewAtIndex(i, ItemView.Contain); return }
        if (!agir) {
            if (maj) etendre(but); else ancre = ""
            if (but !== i) poser(but)
            return
        }
        if (e.isAutoRepeat) return             // touche gardée enfoncée : une seule ouverture, une seule corbeille
        if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) files.open(courant)
        else if (e.key === Qt.Key_Space) { ancre = ""; toggle(courant) }
        // avec une sélection, c'est le raccourci Suppr qui agit ; dans la corbeille, rien (« Vider » se confirme)
        else if (e.key === Qt.Key_Delete && !files.inTrash && !selecting) files.trash([courant])
    }

    // Focus perdu (bouton qui disparaît ou se grise, barre d'actions refermée) ou pas encore donné (ouverture) :
    // il va aux fichiers, sans anneau s'il ne venait pas du clavier.
    Component.onCompleted: recaler()
    onActiveChanged: if (active) Qt.callLater(rattraper)
    onActiveFocusItemChanged: {
        const it = activeFocusItem
        if (!it) return
        if (it.visualFocus === true) clavier = true
        else if (it.focusReason === Qt.MouseFocusReason) clavier = false
        Qt.callLater(rattraper)
    }
    // boîte ou menu refermé au clavier : Qt rend le focus à l'élément d'avant, on lui rend aussi son anneau
    function rendreAnneau() {
        const it = activeFocusItem
        if (clavier && it && it.visualFocus === false) it.focusReason = Qt.TabFocusReason
    }
    // un bouton caché garde le focus dans Qt : on le lui reprend
    readonly property bool focusCache: activeFocusItem !== null && !activeFocusItem.visible
    onFocusCacheChanged: if (focusCache) Qt.callLater(rattraper)
    onSelectingChanged: {                      // barre d'actions refermée, sans attendre la fin de son fondu
        let it = selecting ? null : activeFocusItem
        while (it && it !== selBar) it = it.parent
        if (it) vue().forceActiveFocus(clavier ? Qt.TabFocusReason : Qt.OtherFocusReason)
    }
    function rattraper() {
        const it = activeFocusItem
        if (it && (it.parent === null || !it.visible || it === contentItem || it === crumbs || it.parent === crumbs.contentItem))
            vue().forceActiveFocus(clavier ? Qt.TabFocusReason : Qt.OtherFocusReason)
    }

    // ---------------------------------------------------------------- raccourcis clavier
    Shortcut { sequence: "Backspace"; enabled: !search.activeFocus; onActivated: files.up() }
    // (pas StandardKey.Back : hors du thème KDE il comprend aussi Retour arrière, et deux raccourcis pour une même
    // touche s'annulent : elle ne faisait plus rien)
    Shortcut { sequences: ["Alt+Left", "Back"]; onActivated: files.back() }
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
    // Propriétés : la sélection, sinon l'élément désigné au clavier, sinon le dossier ouvert
    Shortcut {
        sequences: ["Alt+Return", "Alt+Enter"]
        onActivated: proprietesDlg.montrer(win.selecting ? win.selectedPaths : (win.courant !== "" && win.designe(win.vue()) ? [win.courant] : [files.path]))
    }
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
            Layout.preferredHeight: Theme.touch       // la hauteur de ses puces (40 px les rognait en bas)
            orientation: ListView.Horizontal
            spacing: 4
            clip: true
            keyNavigationEnabled: false         // Tab va de morceau en morceau ; les flèches sont aux fichiers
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
            Keys.onDownPressed: win.vue().forceActiveFocus(Qt.TabFocusReason)      // des mots cherchés aux résultats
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
                onClosed: win.rendreAnneau()
                y: moreBtn.height + 6
                x: moreBtn.width - width
                background: Rectangle { implicitWidth: 240; radius: Theme.radiusMd; color: Theme.raised; border.color: Theme.strokeStrong }
                delegate: LigneMenu {}
                Action { text: "Nouveau dossier…"; onTriggered: newDlg.open() }
                Action { text: files.showHidden ? "Masquer les fichiers cachés" : "Afficher les fichiers cachés"; onTriggered: files.setShowHidden(!files.showHidden) }
                Action { text: "Trier par nom" + (files.sort === "nom" ? "  ✓" : ""); onTriggered: files.setSort("nom") }
                Action { text: "Trier par date" + (files.sort === "date" ? "  ✓" : ""); onTriggered: files.setSort("date") }
                Action { text: "Trier par taille" + (files.sort === "taille" ? "  ✓" : ""); onTriggered: files.setSort("taille") }
                Action { text: "Ajouter ce dossier aux favoris"; onTriggered: files.pin(files.path) }
                Action { text: "Ouvrir un terminal ici"; onTriggered: files.terminalHere(files.path) }
                Action { text: "Propriétés de ce dossier"; onTriggered: proprietesDlg.montrer([files.path]) }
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
                if (!annuler.montre) return
                minuteurAnnuler.restart()
                if (typeof annuler.Accessible.announce === "function")      // comme Toast (Qt 6.8 et plus)
                    annuler.Accessible.announce(files.undoText + ". Ctrl+Z pour annuler.")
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
            // Portée de focus : quand les lignes sont refaites (clé branchée, favori retiré, éjection), le focus
            // revient à la même ligne, sinon à sa voisine.
            FocusScope {
                id: volet
                anchors.fill: parent; anchors.margins: 12
                property string cle: ""
                property bool surBouton: false
                property int rang: 0
                function lignes() { return side.children.filter((x) => x.cle !== undefined) }
                function retenir(ligne, bouton) {
                    cle = ligne.cle; surBouton = bouton; rang = lignes().indexOf(ligne)
                    const y = ligne.y
                    if (y < defile.contentY) defile.contentY = y
                    else if (y + ligne.height > defile.contentY + defile.height) defile.contentY = y + ligne.height - defile.height
                }
                function voisin(ligne, pas) {
                    const l = lignes(), i = l.indexOf(ligne) + pas
                    if (i >= 0 && i < l.length) l[i].forceActiveFocus(Qt.TabFocusReason)
                }
                function retrouver() {
                    const l = lignes()
                    if (win.activeFocusItem !== volet || l.length === 0) return
                    const meme = l.find((x) => x.cle === cle)
                    const b = meme && surBouton ? meme.bouton() : null
                    const but = b ? b : (meme ? meme : l[Math.min(rang, l.length - 1)])
                    but.forceActiveFocus(win.clavier ? Qt.TabFocusReason : Qt.OtherFocusReason)
                }
                Connections { target: files; function onPlacesChanged() { Qt.callLater(volet.retrouver) } }
                Flickable {
                    id: defile
                    anchors.fill: parent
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
                                id: ligneLieu
                                required property var modelData
                                label: modelData.name; icon: modelData.icon; path: modelData.path; pinned: modelData.pin
                                onRepere: (bouton) => volet.retenir(ligneLieu, bouton)
                                onVoisin: (pas) => volet.voisin(ligneLieu, pas)
                            }
                        }
                        Caption { text: "DISQUES"; visible: files.drives.length > 0; Layout.leftMargin: 8; Layout.topMargin: 12; Layout.bottomMargin: 4 }
                        Repeater {
                            model: files.drives
                            delegate: PlaceRow {
                                id: ligneDisque
                                required property var modelData
                                label: modelData.label
                                icon: "image://icone/" + (modelData.fs.indexOf("ntfs") === 0 ? "drive-harddisk" : "drive-removable-media")
                                path: modelData.mountpoint
                                detail: files.ejecting === modelData.dev ? "Éjection…"
                                        : modelData.size + (modelData.readonly ? " · lecture seule" : "") + (modelData.mountpoint === "" ? " · toucher pour ouvrir" : "")
                                drive: modelData
                                onRepere: (bouton) => volet.retenir(ligneDisque, bouton)
                                onVoisin: (pas) => volet.voisin(ligneDisque, pas)
                            }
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
                        textFormat: Text.PlainText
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
                    objectName: "grilleFichiers"
                    visible: files.view === "grille"
                    Layout.fillWidth: true; Layout.fillHeight: true
                    clip: true
                    cellWidth: Math.max(118, Math.floor(width / Math.max(1, Math.floor(width / 128))))
                    cellHeight: 138
                    model: files.modele
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar {}
                    activeFocusOnTab: count > 0
                    keyNavigationEnabled: false            // win.touche s'en charge (anneau, rangée incomplète, pages)
                    highlightFollowsCurrentItem: false
                    Keys.onPressed: (e) => win.touche(e)
                    Accessible.role: Accessible.List
                    Accessible.name: files.title
                    delegate: Control {
                        id: tuile
                        required property var modelData
                        required property int index
                        focusPolicy: Qt.NoFocus            // Tab s'arrête à la grille, pas à chaque tuile
                        onVisualFocusChanged: if (visualFocus) grid.positionViewAtIndex(index, ItemView.Contain)
                        hoverEnabled: false
                        width: grid.cellWidth; height: grid.cellHeight
                        readonly property bool sel: win.selected[modelData.path] === true
                        Rectangle {
                            anchors.fill: parent; anchors.margins: 4
                            radius: Theme.radiusMd
                            color: sel ? Theme.alpha(Theme.glacier, 0.16) : (ma.containsMouse ? Theme.hover : "transparent")
                            border.color: sel ? Theme.glacier : "transparent"
                            border.width: 1.5
                            Behavior on color { ColorAnimation { duration: Theme.fast } }
                            FocusRing { control: tuile; rayon: Theme.radiusMd }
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
                            textFormat: Text.PlainText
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
                                textFormat: Text.PlainText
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
                            onClicked: (mouse) => win.cliquer(index, modelData, mouse)
                            onPressAndHold: { win.ancre = ""; win.pointer(index); win.toggle(modelData.path) }
                        }
                        Accessible.role: Accessible.ListItem
                        Accessible.name: modelData.name
                        Accessible.description: [modelData.kind, modelData.size, modelData.date, modelData.where].filter((x) => x !== "").join(", ")
                        Accessible.focusable: true
                        Accessible.selectable: true
                        Accessible.selected: sel
                        Accessible.onPressAction: win.activate(modelData, null)
                    }
                }

                // ---- liste
                ListView {
                    id: list
                    objectName: "listeFichiers"
                    visible: files.view === "liste"
                    Layout.fillWidth: true; Layout.fillHeight: true
                    clip: true
                    spacing: 2
                    model: files.modele
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar {}
                    activeFocusOnTab: count > 0
                    keyNavigationEnabled: false
                    highlightFollowsCurrentItem: false
                    Keys.onPressed: (e) => win.touche(e)
                    Accessible.role: Accessible.List
                    Accessible.name: files.title
                    delegate: Control {
                        id: ligneFichier
                        required property var modelData
                        required property int index
                        readonly property bool sel: win.selected[modelData.path] === true
                        focusPolicy: Qt.NoFocus
                        onVisualFocusChanged: if (visualFocus) list.positionViewAtIndex(index, ItemView.Contain)
                        hoverEnabled: false
                        width: list.width; height: 52
                        Accessible.role: Accessible.ListItem
                        Accessible.name: modelData.name
                        Accessible.description: [modelData.kind, modelData.size, modelData.date, modelData.where].filter((x) => x !== "").join(", ")
                        Accessible.focusable: true
                        Accessible.selectable: true
                        Accessible.selected: sel
                        Accessible.onPressAction: win.activate(modelData, null)
                        Rectangle {
                            anchors.fill: parent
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
                                    Text { textFormat: Text.PlainText; objectName: "libelleLibre"; width: parent.width; text: modelData.name; color: modelData.hidden ? Theme.dim : Theme.ink; font.pixelSize: 14; elide: Text.ElideMiddle }
                                    Text { textFormat: Text.PlainText; objectName: modelData.where !== "" ? "libelleLibre" : ""; width: parent.width; text: modelData.where !== "" ? modelData.where : modelData.kind; color: Theme.faint; font.pixelSize: 12; elide: Text.ElideMiddle }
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
                                onClicked: (mouse) => win.cliquer(index, modelData, mouse)
                                onPressAndHold: { win.ancre = ""; win.pointer(index); win.toggle(modelData.path) }
                            }
                            FocusRing { control: ligneFichier; rayon: Theme.radiusMd }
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
        readonly property bool dossierSeul: win.selCount === 1 && !files.inTrash && win.firstSelected() !== null && win.firstSelected().dir
        readonly property bool pdfSeul: win.selCount === 1 && !files.inTrash && !dossierSeul && files.annotable(win.selectedPaths[0])
        function annoter() { files.ouvrirAvec(win.selectedPaths[0], "smoky-notes.desktop"); win.clearSel() }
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
                visible: selBar.dossierSeul && !win.narrow          // fenêtre étroite : dans le menu « ⋯ »
                onClicked: { files.pin(win.firstSelected().path); win.clearSel() }
            }
            Chip {
                objectName: "annoter"
                text: "Annoter"
                visible: selBar.pdfSeul && !win.narrow             // fenêtre étroite : dans le menu « ⋯ »
                Accessible.name: "Annoter dans Notes"
                onClicked: selBar.annoter()
            }
            Chip {
                text: "Corbeille"
                visible: !files.inTrash
                accent: Theme.ember
                active: true
                onClicked: { files.trash(win.selectedPaths); win.clearSel() }
            }
            Chip {
                id: autresBtn
                objectName: "autresActions"
                text: "⋯"
                Layout.preferredWidth: 44
                onClicked: autresMenu.open()
                Accessible.name: "Autres actions"
                Menu {
                    id: autresMenu
                    onClosed: win.rendreAnneau()
                    y: -height - 6
                    x: autresBtn.width - width
                    background: Rectangle { implicitWidth: 240; radius: Theme.radiusMd; color: Theme.raised; border.color: Theme.strokeStrong }
                    LigneMenu {
                        objectName: "annoterMenu"
                        text: "Annoter dans Notes"
                        montree: selBar.pdfSeul && win.narrow
                        onTriggered: selBar.annoter()
                    }
                    LigneMenu {
                        text: "Ouvrir avec…"
                        montree: win.selCount === 1 && !files.inTrash && !selBar.dossierSeul
                        onTriggered: avecDlg.montrer(win.selectedPaths[0])
                    }
                    LigneMenu {
                        text: "Ajouter aux favoris"
                        montree: selBar.dossierSeul && win.narrow
                        onTriggered: { files.pin(win.selectedPaths[0]); win.clearSel() }
                    }
                    LigneMenu { text: "Propriétés"; onTriggered: proprietesDlg.montrer(win.selectedPaths) }
                }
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
        onClosed: win.rendreAnneau()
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
        property string depart: ""
        heading: "Renommer"
        action: "Renommer"
        function openFor(entry) { if (!entry) return; target = entry.path; value = entry.brut; depart = value; open() }
        onValidated: (name) => {
            if (name === depart) { close(); return }       // rien de changé : un nom à caractères cachés reste intact
            const avant = win.courant
            if (avant === target)              // l'élément courant change de nom : il reste le courant
                win.courant = target.slice(0, target.lastIndexOf("/") + 1) + name.trim()
            if (files.rename(target, name)) { close(); win.clearSel() } else win.courant = avant
        }
    }

    // ligne de menu : 44 px sous le doigt ; « montree: false » la retire sans laisser de trou
    component LigneMenu: MenuItem {
        id: lm
        property bool montree: true
        implicitHeight: montree ? Theme.touch : 0
        visible: montree
        enabled: montree                       // les flèches du clavier passent par-dessus
        contentItem: Text { text: lm.text; textFormat: Text.PlainText; color: Theme.ink; font.pixelSize: 14; leftPadding: 8; verticalAlignment: Text.AlignVCenter }
        background: Rectangle { radius: Theme.radiusSm; color: lm.highlighted ? Theme.hover : "transparent" }
    }

    // ---------------------------------------------------------------- « Propriétés », « Ouvrir avec », confirmation
    component Boite: Popup {
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(520, win.width - 48)
        onClosed: win.rendreAnneau()
        padding: 22
        background: Rectangle { radius: Theme.radiusLg; color: Theme.surface; border.color: Theme.strokeStrong }
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
    }

    // Lecture seule. La taille d'un dossier se compte dans un fil ; « Arrêter » ou fermer la boîte l'interrompt.
    Boite {
        id: proprietesDlg
        objectName: "proprietes"
        function montrer(chemins) { if (files.proprietes(chemins)) open() }
        onOpened: fermerProp.forceActiveFocus(win.clavier ? Qt.TabFocusReason : Qt.OtherFocusReason)
        onClosed: files.infos.fermer()
        component Ligne: RowLayout {
            id: lp
            property string nom: ""
            property string valeur: ""
            property string copie: ""
            Layout.fillWidth: true
            spacing: 12
            Text { text: lp.nom; textFormat: Text.PlainText; color: Theme.dim; font.pixelSize: 13; Layout.preferredWidth: 150; Layout.alignment: Qt.AlignTop; wrapMode: Text.Wrap }
            Text {
                Layout.fillWidth: true; Layout.alignment: Qt.AlignTop
                text: lp.valeur; textFormat: Text.PlainText; color: Theme.ink; font.pixelSize: 13; wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                Accessible.role: Accessible.StaticText
                Accessible.name: lp.nom + " : " + lp.valeur
            }
            Chip {
                id: copier
                objectName: "copierEmplacement"
                property bool fait: false
                visible: lp.copie !== ""
                Layout.alignment: Qt.AlignTop
                text: fait ? "Copié ✓" : "Copier"
                Accessible.name: fait ? "Copié" : "Copier l'emplacement"
                onClicked: { files.infos.copier(lp.copie); fait = true; retour.restart() }
                Timer { id: retour; interval: 1500; onTriggered: copier.fait = false }
            }
        }
        contentItem: ColumnLayout {
            spacing: 14
            Keys.onUpPressed: lignesProp.contentY = Math.max(0, lignesProp.contentY - 60)
            Keys.onDownPressed: lignesProp.contentY = Math.max(0, Math.min(lignesProp.contentHeight - lignesProp.height, lignesProp.contentY + 60))
            Text {
                objectName: "libelleLibre"                 // nom du fichier : 2 lignes, puis « … »
                Layout.fillWidth: true
                text: files.infos ? files.infos.titre : ""; textFormat: Text.PlainText
                color: Theme.ink; font.family: Theme.display; font.pixelSize: 18
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere; maximumLineCount: 2; elide: Text.ElideRight
                Accessible.role: Accessible.Heading
                Accessible.name: "Propriétés de " + text
            }
            Flickable {
                id: lignesProp
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(colProp.implicitHeight, win.height - 220)
                contentHeight: colProp.implicitHeight
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar {}
                ColumnLayout {
                    id: colProp
                    width: parent.width - 12
                    spacing: 8
                    Ligne { visible: files.infos !== null && files.infos.compte; nom: "Taille"; valeur: files.infos ? files.infos.taille : "" }
                    Ligne { visible: files.infos !== null && files.infos.compte; nom: "Contenu"; valeur: files.infos ? files.infos.contenu : "" }
                    Repeater {
                        model: files.infos ? files.infos.lignes : []
                        delegate: Ligne {
                            required property var modelData
                            nom: modelData.nom; valeur: modelData.valeur; copie: modelData.copie
                        }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                Chip {
                    objectName: "arreterTaille"
                    visible: files.infos !== null && files.infos.calcul
                    text: "Arrêter le calcul"
                    onClicked: { files.infos.arreter(); fermerProp.forceActiveFocus(focusReason) }
                }
                Chip { id: fermerProp; text: "Fermer"; active: true; onClicked: proprietesDlg.close() }
            }
        }
    }

    Boite {
        id: avecDlg
        objectName: "ouvrirAvec"
        property string cible: ""
        property string nom: ""
        property bool toutes: false
        property var applis: []
        function montrer(chemin) { cible = chemin; nom = files.nomVisible(chemin.slice(chemin.lastIndexOf("/") + 1)); charger(false); if (applis.length === 0) charger(true); open() }
        function charger(tout) { toutes = tout; applis = files.applisPour(cible, tout) }
        onOpened: viser()
        function viser() {
            const but = listeApplis.children.find((x) => x.activeFocusOnTab) || annulerAvec
            but.forceActiveFocus(win.clavier ? Qt.TabFocusReason : Qt.OtherFocusReason)
        }
        contentItem: ColumnLayout {
            spacing: 14
            Text {
                objectName: "libelleLibre"
                Layout.fillWidth: true
                text: "Ouvrir « " + avecDlg.nom + " » avec"; textFormat: Text.PlainText
                color: Theme.ink; font.family: Theme.display; font.pixelSize: 18
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere; maximumLineCount: 2; elide: Text.ElideRight
                Accessible.role: Accessible.Heading
                Accessible.name: text
            }
            Text { visible: avecDlg.applis.length === 0; text: "Aucune appli installée"; color: Theme.dim; font.pixelSize: 13 }
            Flickable {
                id: defileApplis
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(listeApplis.implicitHeight, 360, win.height - 220)
                contentHeight: listeApplis.implicitHeight
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar {}
                Column {
                    id: listeApplis
                    width: parent.width - 12
                    Repeater {
                        model: avecDlg.applis
                        delegate: NavItem {                // Tab ou flèches, Entrée ou Espace, anneau au clavier
                            id: ligneAppli
                            required property var modelData
                            width: listeApplis.width
                            text: modelData.name + (modelData.defaut ? "  ·  par défaut" : "")
                            Accessible.role: Accessible.Button
                            onActiveFocusChanged: if (activeFocus) {
                                if (y < defileApplis.contentY) defileApplis.contentY = y
                                else if (y + height > defileApplis.contentY + defileApplis.height) defileApplis.contentY = y + height - defileApplis.height
                            }
                            onClicked: { avecDlg.close(); files.ouvrirAvec(avecDlg.cible, modelData.id); win.clearSel() }
                            contentItem: RowLayout {
                                spacing: 12
                                Image { source: ligneAppli.modelData.icon; Layout.preferredWidth: 24; Layout.preferredHeight: 24; sourceSize: Qt.size(48, 48) }
                                Text { objectName: "libelleLibre"; Layout.fillWidth: true; text: ligneAppli.text; textFormat: Text.PlainText; color: Theme.ink; font.family: Theme.text; font.pixelSize: 14; elide: Text.ElideRight }
                            }
                        }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Chip { visible: !avecDlg.toutes; text: "Toutes les applis"; onClicked: { avecDlg.charger(true); avecDlg.viser() } }
                Item { Layout.fillWidth: true }
                Chip { id: annulerAvec; text: "Annuler"; onClicked: avecDlg.close() }
            }
        }
    }

    // Un programme ne part jamais d'un simple toucher : ce qu'il est, ce qui serait lancé, et « Annuler » en premier.
    Boite {
        id: lancerDlg
        objectName: "confirmerLancement"
        property var demande: ({ nom: "", texte: "", detail: "", bouton: "", genre: "", chemin: "" })
        property bool oui: false
        // Double toucher par habitude : le second tombait sur « Lancer » à peine apparu. Le bouton ne répond qu'ensuite.
        property bool pret: false
        Timer { id: delaiLancer; interval: 700; onTriggered: lancerDlg.pret = true }
        Connections { target: files; function onConfirmationDemandee(d) { lancerDlg.demande = d; lancerDlg.oui = lancerDlg.pret = false; delaiLancer.restart(); lancerDlg.open() } }
        onOpened: annulerLancer.forceActiveFocus(win.clavier ? Qt.TabFocusReason : Qt.OtherFocusReason)
        onClosed: files.confirmer(oui)
        contentItem: ColumnLayout {
            spacing: 14
            Keys.onUpPressed: commande.contentY = Math.max(0, commande.contentY - 40)
            Keys.onDownPressed: commande.contentY = Math.max(0, Math.min(commande.contentHeight - commande.height, commande.contentY + 40))
            Text {
                id: titreLancer
                Layout.fillWidth: true
                // Nom très long : raccourci au milieu, la fin et l'extension toujours lisibles. (Sur plusieurs lignes, Qt
                // coupait la fin sans même un « … » : l'extension d'un programme disparaissait.)
                readonly property var lettres: Array.from(lancerDlg.demande.nom)
                text: "Lancer « " + (lettres.length > 120 ? lettres.slice(0, 80).join("") + " … " + lettres.slice(-36).join("")
                                                          : lancerDlg.demande.nom) + " » ?"; textFormat: Text.PlainText
                color: Theme.ink; font.family: Theme.display; font.pixelSize: 18
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                Accessible.role: Accessible.Heading
                Accessible.name: "Lancer « " + lancerDlg.demande.nom + " » ?"
            }
            Text {
                id: texteLancer
                Layout.fillWidth: true
                text: lancerDlg.demande.texte + " Continue seulement si tu sais d'où il vient."
                      + (commande.visible && commande.longue ? " Commande longue : fais-la défiler jusqu'au bout." : ""); textFormat: Text.PlainText
                color: Theme.silver; font.pixelSize: 14; wrapMode: Text.WordWrap
            }
            Flickable {
                id: commande                         // la commande entière (elle défile, jamais coupée : rien de caché)
                readonly property bool longue: texteCommande.implicitHeight > height
                visible: lancerDlg.demande.detail !== ""
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(texteCommande.implicitHeight, 140, win.height - 230 - titreLancer.implicitHeight)
                contentHeight: texteCommande.implicitHeight
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { policy: commande.longue ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
                Text {
                    id: texteCommande
                    objectName: "commandeALancer"
                    width: parent.width - 12
                    text: lancerDlg.demande.detail; textFormat: Text.PlainText
                    color: Theme.emberSoft; font.family: "monospace"; font.pixelSize: 13
                    wrapMode: Text.WrapAnywhere
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                Chip { id: annulerLancer; text: "Annuler"; Accessible.description: texteLancer.text + " " + lancerDlg.demande.detail; onClicked: lancerDlg.close() }
                Chip {
                    visible: lancerDlg.demande.genre === "programme" && lancerDlg.demande.bouton === "Lancer"
                    text: "Ouvrir avec…"
                    onClicked: { const c = lancerDlg.demande.chemin; lancerDlg.close(); avecDlg.montrer(c) }
                }
                Chip {
                    objectName: "lancerQuandMeme"
                    enabled: lancerDlg.pret
                    libre: true
                    Layout.maximumWidth: 240
                    text: lancerDlg.demande.bouton
                    active: true; accent: Theme.ember
                    onClicked: { lancerDlg.oui = true; lancerDlg.close() }
                }
            }
        }
    }

    // ligne d'emplacement de la colonne de gauche
    // Au clavier : Tab ou flèches haut/bas d'une ligne à l'autre, Entrée ou Espace pour ouvrir, Tab pour aller à son bouton.
    component PlaceRow: Control {
        id: pr
        property string label: ""
        property string icon: ""
        property string path: ""
        property string detail: ""
        property bool pinned: false
        property var drive: null
        readonly property string cle: drive ? drive.dev : path      // retrouve la ligne quand le volet est refait
        readonly property bool here: path !== "" && files.path === path
        signal repere(bool bouton)             // le focus vient d'arriver sur la ligne, ou sur son bouton
        signal voisin(int pas)
        function ouvrir() { if (drive) files.openDrive(drive); else files.go(path) }
        function bouton() { return retirer.visible ? retirer : (ejecteur.visible ? ejecteur : null) }
        Layout.fillWidth: true
        // 44 px au moins ; plus haute si le détail d'un disque passe à la ligne
        implicitHeight: Math.max(44, prCol.implicitHeight + 12)
        focusPolicy: Qt.TabFocus               // au clavier seulement : un clic ne change pas le focus
        hoverEnabled: false
        onActiveFocusChanged: if (activeFocus) repere(false)
        Keys.onUpPressed: voisin(-1)
        Keys.onDownPressed: voisin(1)
        Keys.onPressed: (e) => {
            if (e.key !== Qt.Key_Return && e.key !== Qt.Key_Enter && e.key !== Qt.Key_Space) return
            e.accepted = true
            if (!e.isAutoRepeat) ouvrir()
        }
        Accessible.role: Accessible.Link
        Accessible.name: pr.label
        Accessible.description: pr.detail
        Accessible.focusable: true
        Accessible.checked: here
        Accessible.onPressAction: ouvrir()
        Rectangle {
            anchors.fill: parent
            radius: Theme.radiusSm
            // entrée de navigation de la charte : fond clair + trait glacier à gauche quand on y est
            color: pr.here ? Qt.rgba(1, 1, 1, 0.08) : (pma.containsMouse ? Qt.rgba(1, 1, 1, 0.04) : "transparent")
            Rectangle { visible: pr.here; width: 3; height: parent.height - 16; radius: 1.5; color: Theme.glacier; anchors.verticalCenter: parent.verticalCenter }
            RowLayout {
                anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 8
                spacing: 10
                Image { source: pr.icon; Layout.preferredWidth: 22; Layout.preferredHeight: 22; sourceSize: Qt.size(44, 44) }
                Column {
                    id: prCol
                    Layout.fillWidth: true
                    Text { textFormat: Text.PlainText; objectName: pr.pinned || pr.drive ? "libelleLibre" : ""; width: parent.width; text: pr.label; color: pr.here ? Theme.ink : Theme.silver; font.pixelSize: 14; font.weight: pr.here ? Font.DemiBold : Font.Normal; elide: Text.ElideRight }
                    // taille · lecture seule · toucher pour ouvrir : à la ligne, jamais hors de la ligne du volet
                    // (v0.97 : « 931 Go · lecture seule · toucher pour ouvrir » sortait du volet)
                    Text { textFormat: Text.PlainText; visible: pr.detail !== ""; width: parent.width; text: pr.detail; color: Theme.faint; font.pixelSize: 12
                           wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight }
                }
                // Retirer un favori : toujours là (au doigt, pas de survol) et 44 px sous le doigt
                // (v0.97 : visible seulement au survol de la souris, zone de 28 px)
                BoutonLigne {
                    id: retirer
                    objectName: "retirerFavori"
                    visible: pr.pinned
                    signe: "✕"; taille: 12
                    encre: pma.containsMouse ? Theme.silver : Theme.faint
                    Accessible.name: "Retirer « " + pr.label + " » des favoris"
                    onRepere: pr.repere(true)
                    onChoisi: files.unpin(pr.path)
                }
                // Éjecter un disque ouvert (clé USB, carte microSD, disque externe) avant de le retirer : il est
                // démonté (ce qui reste à écrire est écrit), puis une clé USB est mise hors tension.
                // Toujours visible et 44 px sous le doigt, comme « ✕ » des favoris.
                BoutonLigne {
                    id: ejecteur
                    objectName: "ejecter"
                    readonly property bool enCours: pr.drive !== null && files.ejecting === pr.drive.dev
                    visible: pr.drive !== null && pr.drive.mountpoint !== ""
                    actif: !enCours && !files.busy
                    signe: "⏏"; taille: 18
                    encre: enCours ? Theme.faint : (survol ? Theme.ink : Theme.silver)
                    Accessible.name: (pr.drive && pr.drive.removable ? "Éjecter « " : "Démonter « ") + pr.label + " »"
                    onRepere: pr.repere(true)
                    onChoisi: files.eject(pr.drive)
                }
            }
            FocusRing { control: pr; rayon: Theme.radiusSm }
        }
        MouseArea { id: pma; anchors.fill: parent; hoverEnabled: true; onClicked: pr.ouvrir(); z: -1 }
    }

    // signe de 44 px au bout d'une ligne du volet (« ✕ », « ⏏ ») ; inactif, il garde le focus mais ne fait rien
    component BoutonLigne: Control {
        id: bl
        property string signe: ""
        property int taille: 12
        property color encre: Theme.faint
        property bool actif: true
        readonly property alias survol: bma.containsMouse
        signal repere()
        signal choisi()
        Layout.preferredWidth: Theme.touch; Layout.preferredHeight: Theme.touch; Layout.rightMargin: -8
        focusPolicy: Qt.TabFocus
        hoverEnabled: false
        onActiveFocusChanged: if (activeFocus) repere()
        Keys.onPressed: (e) => {
            if (e.key !== Qt.Key_Return && e.key !== Qt.Key_Enter && e.key !== Qt.Key_Space) return
            e.accepted = true
            if (actif && !e.isAutoRepeat) choisi()
        }
        Accessible.role: Accessible.Button
        Accessible.focusable: true
        Accessible.onPressAction: if (actif) choisi()
        Text { textFormat: Text.PlainText; anchors.centerIn: parent; text: bl.signe; font.pixelSize: bl.taille; color: bl.encre }
        MouseArea { id: bma; anchors.fill: parent; hoverEnabled: true; enabled: bl.actif; onClicked: bl.choisi() }
        FocusRing { control: bl; rayon: Theme.radiusSm }
    }
}
