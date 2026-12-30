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

    // Contenu du cours et échéances : la liste n'est refaite que si elle change ; elle reste alors où elle était, et
    // le bouton qui avait le focus le retrouve (reconnu par sa clé), avec ou sans anneau comme avant.
    readonly property var locaux: campus.locaux
    readonly property var nouvelles: campus.nouvelles
    function parmi(racine, test) {
        for (const x of racine.children) { const r = test(x) ? x : parmi(x, test); if (r) return r }
        return null
    }
    function suivre(liste, neuf, sujet) {
        const signature = JSON.stringify(neuf)
        if (signature === liste.signature && sujet === liste.sujet) return
        const garder = sujet === liste.sujet, it = activeFocusItem
        const focus = garder && it && it.cle !== undefined && parmi(liste.contentItem, (x) => x === it) ? it : null
        const cle = focus ? focus.cle : "", raison = focus ? focus.focusReason : Qt.OtherFocusReason
        let i = -1, ecart = 0
        if (garder && !liste.atYBeginning) {
            i = liste.indexAt(1, liste.contentY)
            if (i < 0) i = liste.indexAt(1, liste.contentY + liste.spacing)      // entre deux blocs
            if (i >= 0) ecart = liste.contentY - liste.itemAtIndex(i).y
        }
        liste.signature = signature; liste.sujet = sujet
        liste.model = neuf
        liste.forceLayout()
        if (i >= 0 && liste.count > 0) {
            liste.positionViewAtIndex(Math.min(i, liste.count - 1), ListView.Beginning)
            if (i < liste.count) liste.contentY += ecart
            liste.returnToBounds()
        }
        if (cle === "") return
        // le même bouton ; grisé ou parti : un autre de la même échéance ou activité, sinon le premier affiché
        const libre = (x) => x.cle !== undefined && x.enabled && x.visible
        const but = parmi(liste.contentItem, (x) => libre(x) && x.cle === cle)
            || parmi(liste.contentItem, (x) => libre(x) && x.cle.split(" ")[0] === cle.split(" ")[0])
            || parmi(liste.contentItem, libre)
        if (but) { but.forceActiveFocus(raison); but.focusReason = raison }
    }
    function suivreTout() { suivre(secList, campus.sections, campus.course); suivre(asgList, campus.echeances, "") }
    Component.onCompleted: suivreTout()
    Connections { target: campus; function onChanged() { win.suivreTout() } }

    // --ouvrir (recherche) : le cours, ou l'échéance entourée quelques secondes
    property var viser: null            // [liste, rang, où] : placée dès que la liste a sa hauteur (au lancement, après)
    function placer() { if (viser && viser[0].height > 0) { viser[0].positionViewAtIndex(viser[1], viser[2]); viser = null } }
    Connections { target: win.viser ? win.viser[0] : null; function onHeightChanged() { Qt.callLater(win.placer) } }
    Connections {
        target: campus
        function onMontrerCours() {
            win.asgOpen = false
            win.viser = [courseList, campus.courses.findIndex((c) => c.id === campus.course), ListView.Contain]
            Qt.callLater(win.placer)
        }
        function onMontrerEcheance(rang, cle) {
            win.asgOpen = true
            asgList.visee = cle; eteindre.restart()
            win.viser = [asgList, rang, ListView.Center]
            Qt.callLater(win.placer)
        }
    }
    Timer { id: eteindre; interval: 2500; onTriggered: asgList.visee = "" }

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
        Text { textFormat: Text.PlainText; visible: !win.narrow; text: campus.user; color: win.dim; font.pixelSize: 13; font.family: Theme.text }
        Chip {
            objectName: "boutonARendre"
            visible: win.narrow; active: win.asgOpen
            text: campus.aFaire > 0 ? "À rendre · " + campus.aFaire : "À rendre"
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
                        objectName: "listeCours"
                        // Clavier : Tab entre sur un seul cours (celui qui est ouvert au départ), flèches, Début et
                        // Fin pour se déplacer, Entrée ou Espace pour ouvrir. Le cours désigné est retenu par son
                        // numéro : une mise à jour de la Moodle ne le fait pas perdre.
                        activeFocusOnTab: count > 0
                        keyNavigationEnabled: false
                        highlightFollowsCurrentItem: false
                        Accessible.role: Accessible.PageTabList
                        Accessible.name: "Mes cours"
                        property var vise: null
                        property bool clavier: false
                        function recaler() {
                            const ids = campus.courses.map((c) => c.id)
                            const i = ids.indexOf(vise)
                            aller(i >= 0 ? i : Math.max(0, ids.indexOf(campus.course)))
                        }
                        function aller(i) {
                            const l = campus.courses
                            if (l.length === 0) return
                            i = Math.max(0, Math.min(i, l.length - 1))
                            currentIndex = i
                            if (!activeFocus) return
                            vise = l[i].id
                            positionViewAtIndex(i, ItemView.Contain)
                            const origine = clavier ? Qt.TabFocusReason : Qt.OtherFocusReason
                            currentItem.forceActiveFocus(origine)
                            currentItem.focusReason = origine
                        }
                        Component.onCompleted: recaler()
                        onModelChanged: recaler()
                        onActiveFocusChanged: if (!activeFocus) vise = null      // le prochain Tab repart du cours ouvert
                        Connections {
                            target: campus
                            function onChanged() { if (!courseList.activeFocus) courseList.recaler() }
                        }
                        Keys.onPressed: (e) => {
                            let but = currentIndex
                            switch (e.key) {
                            case Qt.Key_Up: but--; break
                            case Qt.Key_Down: but++; break
                            case Qt.Key_Home: but = 0; break
                            case Qt.Key_End: but = count - 1; break
                            case Qt.Key_Return: case Qt.Key_Enter: case Qt.Key_Space: break
                            default: return
                            }
                            e.accepted = true
                            clavier = true
                            // anneau pas encore visible (retour dans la fenêtre) : la première touche le montre seulement
                            if (!currentItem || !currentItem.visualFocus) aller(currentIndex)
                            else if (but !== currentIndex) aller(but)
                            else if (!e.isAutoRepeat && e.key !== Qt.Key_Up && e.key !== Qt.Key_Down
                                     && e.key !== Qt.Key_Home && e.key !== Qt.Key_End) campus.openCourse(campus.courses[but].id)
                        }
                        delegate: Control {
                            id: cours
                            required property var modelData
                            required property int index
                            readonly property bool ouvert: modelData.id === campus.course
                            width: courseList.width; height: 58
                            focusPolicy: Qt.NoFocus          // Tab s'arrête à la liste, pas à chaque cours
                            hoverEnabled: false
                            onVisualFocusChanged: if (visualFocus) {
                                courseList.clavier = true
                                courseList.positionViewAtIndex(index, ItemView.Contain)
                            }
                            Accessible.role: Accessible.PageTab; Accessible.name: modelData.name; Accessible.description: modelData.short
                            Accessible.focusable: true; Accessible.selected: ouvert; Accessible.checked: ouvert
                            Accessible.onPressAction: campus.openCourse(modelData.id)
                            Rectangle {                      // comme une entrée de navigation de la charte
                                anchors.fill: parent
                                radius: Theme.radiusSm
                                // blanc à 8 % / 4 % comme avant, mais par les jetons : Theme.highlight est le blanc du reflet du verre
                                color: cours.ouvert ? Theme.alpha(Theme.highlight, 0.08) : (ma.containsMouse ? Theme.alpha(Theme.highlight, 0.04) : "transparent")
                                Rectangle { visible: cours.ouvert; width: 3; height: parent.height - 18; radius: 1.5; color: Theme.glacier; anchors.verticalCenter: parent.verticalCenter }
                                Column {
                                    anchors.verticalCenter: parent.verticalCenter; x: 12; width: parent.width - 24; spacing: 2
                                    // noms des cours : données de la Moodle, ils peuvent s'élider (nom complet au survol du titre)
                                    Text { textFormat: Text.PlainText; objectName: "libelleLibre"; width: parent.width; text: cours.modelData.name; color: cours.ouvert ? win.ink : Theme.silver; font.pixelSize: 14; font.weight: cours.ouvert ? Font.DemiBold : Font.Normal; elide: Text.ElideRight }
                                    Text { textFormat: Text.PlainText; objectName: "libelleLibre"; width: parent.width; text: cours.modelData.short; color: win.dim; font.pixelSize: 12; elide: Text.ElideRight }
                                }
                                FocusRing { control: cours; rayon: Theme.radiusSm }
                            }
                            MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; onClicked: campus.openCourse(cours.modelData.id) }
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
                    RowLayout {
                        Layout.fillWidth: true; spacing: 12
                        Text {
                            textFormat: Text.PlainText
                            objectName: "libelleLibre"              // nom donné par la Moodle : 2 lignes, puis « … »
                            text: campus.courseName; color: win.ink; font.pixelSize: 20; font.weight: Font.DemiBold
                            Layout.fillWidth: true; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                        }
                        // v1.12 : tout le cours hors ligne (2 fichiers à la fois, reprise, annulable) ;
                        // pendant le téléchargement, la puce montre la progression et sert à annuler
                        Chip {
                            objectName: "toutTelecharger"
                            Layout.alignment: Qt.AlignTop
                            visible: campus.dlActive || campus.offlineTotal > 0
                            readonly property bool complet: campus.offlineLocal >= campus.offlineTotal
                            text: campus.dlActive ? "Annuler · " + campus.dlText
                                : (complet ? "Hors ligne ✓" : "Tout télécharger")
                            active: campus.dlActive || !complet
                            accent: campus.dlActive ? Theme.amber : Theme.glacier
                            enabled: campus.dlActive || !complet
                            Accessible.name: campus.dlActive ? "Annuler le téléchargement du cours (" + campus.dlText + ")"
                                : (complet ? "Tous les fichiers du cours sont hors ligne" : "Télécharger tous les fichiers du cours")
                            onClicked: campus.dlActive ? campus.cancelDownload() : campus.downloadCourse()
                        }
                    }
                    ListView {
                        id: secList
                        objectName: "listeContenu"
                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 14
                        property string signature: ""
                        property var sujet: null       // le cours montré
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
                                                textFormat: Text.PlainText
                                                objectName: "libelleLibre"      // nom de l'activité (Moodle) : 2 lignes, puis « … »
                                                text: itemBox.modelData.name; color: win.ink; font.pixelSize: 14; Layout.fillWidth: true
                                                wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                                            }
                                            Text { textFormat: Text.PlainText; text: itemBox.modelData.type; color: win.dim; font.pixelSize: 12 }
                                            Chip {
                                                visible: itemBox.modelData.url !== "" && itemBox.modelData.files.length === 0
                                                readonly property string cle: itemBox.modelData.id + " lien"
                                                text: "Ouvrir"; implicitHeight: Theme.touch
                                                Accessible.name: "Ouvrir : " + itemBox.modelData.name
                                                onClicked: campus.openLink(itemBox.modelData.url)
                                            }
                                        }
                                        Repeater {
                                            model: itemBox.modelData.files
                                            delegate: RowLayout {
                                                id: fichier
                                                required property var modelData
                                                readonly property bool local: win.locaux[modelData.path] === true
                                                readonly property bool nouvelle: win.nouvelles[modelData.path] === true
                                                Layout.fillWidth: true
                                                ColumnLayout {
                                                    Layout.fillWidth: true; spacing: 0
                                                    Text { textFormat: Text.PlainText; objectName: "libelleLibre"; text: "▸ " + modelData.name; color: win.dim; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideMiddle }
                                                    // sous le nom : deux boutons sur la ligne ne lui laissent pas de place
                                                    Text { visible: fichier.nouvelle; text: "nouvelle version"; color: win.glacier; font.pixelSize: 12; Layout.leftMargin: 13 }
                                                }
                                                Text { text: modelData.size; color: Theme.faint; font.pixelSize: 12 }
                                                Text { visible: fichier.local && !fichier.nouvelle; text: "hors ligne ✓"; color: win.glacier; font.pixelSize: 12 }
                                                Chip {
                                                    id: ouvrir
                                                    readonly property string cle: itemBox.modelData.id + " " + modelData.url
                                                    text: fichier.local ? "Ouvrir" : "Télécharger"; implicitHeight: Theme.touch
                                                    active: !fichier.local
                                                    Accessible.name: text + " : " + modelData.name
                                                    onClicked: campus.openFile(modelData.url, modelData.name)
                                                }
                                                // remplacé par l'enseignant depuis le téléchargement : l'ancien reste ouvrable
                                                Chip {
                                                    visible: fichier.nouvelle
                                                    readonly property string cle: itemBox.modelData.id + " maj " + modelData.url
                                                    text: "Télécharger"; implicitHeight: Theme.touch
                                                    active: true
                                                    Accessible.name: "Télécharger la nouvelle version : " + modelData.name
                                                    onVisibleChanged: if (!visible && activeFocus) {      // fait : le focus reste sur la ligne
                                                        const origine = focusReason
                                                        ouvrir.forceActiveFocus(origine); ouvrir.focusReason = origine
                                                    }
                                                    onClicked: campus.updateFile(modelData.url)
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
                                    Text { textFormat: Text.PlainText; objectName: modelData.total ? "" : "libelleLibre"; text: modelData.name; color: modelData.total ? win.ink : win.dim; font.pixelSize: 13; font.weight: modelData.total ? Font.DemiBold : Font.Normal; Layout.fillWidth: true; elide: Text.ElideRight }
                                    Text { textFormat: Text.PlainText; text: modelData.grade + (modelData.max ? " / " + modelData.max : ""); color: win.ink; font.pixelSize: 14; font.weight: Font.DemiBold }
                                }
                            }
                        }
                    }
                }
            }

            // Échéances (v1.12) : devoirs avec leur état (rendu, brouillon non envoyé, à rendre, en retard) et
            // activités datées du calendrier Moodle, regroupés par date ; copie hors ligne echeances.json.
            Glass {
                objectName: "colonneARendre"
                visible: !win.narrow || win.asgOpen
                Layout.fillWidth: win.narrow
                Layout.preferredWidth: 300; Layout.maximumWidth: win.narrow ? 100000 : 300; Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 16; spacing: 8
                    Label2 { text: "ÉCHÉANCES" }
                    ListView {
                        id: asgList
                        objectName: "listeEcheances"
                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 6
                        property string signature: ""
                        property var sujet: ""
                        property string visee: ""
                        ScrollBar.vertical: ScrollBar { width: 8 }
                        delegate: Column {
                            id: ech
                            required property var modelData
                            width: asgList.width - 10
                            spacing: 6
                            readonly property bool peutPlanifier: modelData.genre === "devoir" && modelData.etat !== "rendu" && modelData.etat !== "sans_depot"
                            // couleur de l'état : jetons de la charte uniquement
                            readonly property color teinte: modelData.late ? Theme.ember
                                : (modelData.etat === "rendu" ? Theme.mint
                                : (modelData.etat === "brouillon" ? Theme.amber
                                : (modelData.etat === "a_rendre" || modelData.etat === "a_faire" ? Theme.glacier : Theme.faint)))
                            Item {                       // titre du groupe (« En retard · 1 », « Demain · 2 »…)
                                visible: ech.modelData.premier
                                width: parent.width; height: visible ? groupeTitre.implicitHeight + 10 : 0
                                Label2 {
                                    id: groupeTitre
                                    objectName: "groupeEcheances"
                                    anchors.bottom: parent.bottom; anchors.bottomMargin: 2
                                    width: parent.width; wrapMode: Text.WordWrap
                                    accent: ech.modelData.groupe === "En retard" ? Theme.emberSoft : Theme.dim
                                    text: ech.modelData.groupe.toUpperCase() + " · " + ech.modelData.nbGroupe
                                }
                            }
                            Rectangle {
                                width: parent.width; height: asgCol.implicitHeight + 20; radius: Theme.radiusMd; color: Theme.raised
                                border.width: visee ? 2 : 1
                                readonly property bool visee: asgList.visee === ech.modelData.genre + " " + ech.modelData.id
                                border.color: visee ? Theme.glacier : ech.modelData.late ? Theme.alpha(Theme.ember, 0.6)
                                    : (ech.modelData.etat === "brouillon" ? Theme.alpha(Theme.amber, 0.5)
                                    : (ech.modelData.soon && ech.modelData.etat !== "rendu" ? Theme.alpha(Theme.amber, 0.35) : "transparent"))
                                ColumnLayout {
                                    id: asgCol
                                    x: 12; y: 10; width: parent.width - 24; spacing: 6
                                    Text { textFormat: Text.PlainText; objectName: "libelleLibre"; text: ech.modelData.name; color: win.ink; font.pixelSize: 14; Layout.fillWidth: true; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight }
                                    Text { textFormat: Text.PlainText; objectName: "libelleLibre"; text: ech.modelData.course; color: win.dim; font.pixelSize: 12; Layout.fillWidth: true; elide: Text.ElideRight; visible: text !== "" }
                                    // état, date et note, puis les boutons : sur une ligne quand la colonne est large
                                    // (volet « À rendre » ouvert en grand), l'un sous l'autre dans la colonne de 300 px
                                    GridLayout {
                                        Layout.fillWidth: true
                                        columns: asgCol.width >= 460 ? 2 : 1
                                        columnSpacing: 8; rowSpacing: 6
                                        Flow {                   // une ligne si la place suffit, sinon plusieurs
                                            id: etatFlow
                                            Layout.fillWidth: true; spacing: 8
                                            Rectangle {
                                                objectName: "etatEcheance"
                                                width: etatRow.implicitWidth + 18; height: 26; radius: 13
                                                color: Theme.alpha(ech.teinte, 0.12); border.color: Theme.alpha(ech.teinte, 0.55)
                                                Accessible.role: Accessible.StaticText; Accessible.name: ech.modelData.etatTexte
                                                Row {
                                                    id: etatRow; anchors.centerIn: parent; spacing: 6
                                                    Rectangle { width: 6; height: 6; radius: 3; color: ech.teinte; anchors.verticalCenter: parent.verticalCenter }
                                                    Text { text: ech.modelData.etatTexte; color: win.ink; font.pixelSize: 12; font.family: Theme.text }
                                                }
                                            }
                                            Text {
                                                height: 26; verticalAlignment: Text.AlignVCenter
                                                text: ech.modelData.due; font.pixelSize: 12; font.features: { "tnum": 1 }
                                                color: ech.modelData.late ? Theme.emberSoft : (ech.modelData.soon ? Theme.amber : win.dim)
                                            }
                                            Text {
                                                textFormat: Text.PlainText
                                                objectName: "noteEcheance"
                                                visible: ech.modelData.note !== ""
                                                width: Math.min(implicitWidth, etatFlow.width); wrapMode: Text.WordWrap
                                                height: Math.max(26, implicitHeight); verticalAlignment: Text.AlignVCenter
                                                text: "Note : " + ech.modelData.note
                                                color: win.ink; font.pixelSize: 13; font.weight: Font.DemiBold; font.features: { "tnum": 1 }
                                            }
                                        }
                                        RowLayout {
                                            Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                                            spacing: 8
                                            // (pas « ouvrirBtn.visible » : un enfant d'un parent caché se lit toujours caché)
                                            visible: ech.modelData.url !== "" || ech.peutPlanifier
                                            Chip {
                                                id: ouvrirBtn
                                                readonly property string cle: ech.modelData.genre + ech.modelData.id + " lien"
                                                visible: ech.modelData.url !== ""
                                                text: "Ouvrir"; implicitHeight: Theme.touch
                                                Accessible.name: "Ouvrir dans Moodle : " + ech.modelData.name
                                                onClicked: campus.openLink(ech.modelData.url)
                                            }
                                            Chip {
                                                id: plannerBtn
                                                readonly property string cle: ech.modelData.genre + ech.modelData.id + " planner"
                                                visible: ech.peutPlanifier
                                                implicitHeight: Theme.touch
                                                text: ech.modelData.planned ? "Dans Planner ✓" : "→ Planner"
                                                active: !ech.modelData.planned
                                                enabled: !ech.modelData.planned
                                                onClicked: campus.addToPlanner(ech.modelData.id)
                                            }
                                        }
                                    }
                                }
                            }
                        }
                        Text {
                            anchors.centerIn: parent; width: parent.width - 24; visible: asgList.count === 0
                            horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
                            text: "Aucune échéance : rien à rendre pour le moment"; color: win.dim; font.pixelSize: 13
                        }
                    }
                }
            }
        }
    }

    // ---------------------------------------------------------------- message (composant partagé, v1.03)
    Toast {
        id: toast; objectName: "toast"; text: campus.message; duree: 4000
        Connections { target: campus; function onMessageChanged() { toast.montrer() } }
    }
}
