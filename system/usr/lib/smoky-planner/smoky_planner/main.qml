// SMOKY PLANNER — emploi du temps étudiant (charte « Chrome liquide sombre », pensé pour le tactile)
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Smoky
import QtQuick.Dialogs

ApplicationWindow {
    id: win
    width: 1180
    height: 820
    minimumWidth: 760          // demi-écran du Z13 : 768 px ; à 720, « Importer » sortait de la fenêtre (v0.97)
    minimumHeight: 560
    visible: true
    title: "SMOKY PLANNER"
    color: Theme.bg

    // Lus une seule fois par changement, puis gardés : chaque « planner.xxx » reparcourt tout l'emploi du temps
    readonly property var partiel: planner.nextExam
    readonly property var prochain: planner.nextClass
    readonly property var conflits: planner.conflicts
    readonly property var heures: planner.hours

    readonly property color ink: Theme.ink
    readonly property color dim: Theme.dim
    readonly property color line: Theme.track
    readonly property color glacier: Theme.glacier
    readonly property int hourH: 64
    readonly property bool narrow: width < 980
    // Fenêtre étroite (demi-écran du Z13, ~770 px) : la semaine prend toute la largeur et le panneau
    // « Prochain cours / Devoirs » s'ouvre à sa place avec le bouton « Devoirs » (v0.89).
    property bool panelOpen: false
    readonly property bool showGrid: !narrow || !panelOpen
    readonly property bool showPanel: !narrow || panelOpen
    // Une fiche est ouverte : ce qui est derrière ne réagit plus au toucher. À la souris ou au pavé tactile, un clic
    // dans une liste ou un texte défilant de la fiche traversait jusqu'à la grille et ouvrait « Nouveau cours » (v1.15).
    readonly property bool fiche: ouverte(detailsL) || ouverte(editorL) || ouverte(importerL) || ouverte(choixCoursL)
                                  || ouverte(editeurDevoirL) || ouverte(choixRappelL)

    // ---------------------------------------------------------------- petites briques
    component TimeStepper: RowLayout {
        id: ts
        property int minutes: 480
        property string label: ""
        spacing: 6
        Text { text: ts.label; color: win.dim; font.pixelSize: 13; Layout.preferredWidth: 46 }
        Chip { text: "−"; Layout.preferredWidth: 44; onClicked: ts.minutes = Math.max(0, ts.minutes - 15) }
        Text {
            text: planner.hm(ts.minutes); color: win.ink; font.pixelSize: 20; font.weight: Font.DemiBold
            horizontalAlignment: Text.AlignHCenter; Layout.preferredWidth: 72
        }
        Chip { text: "+"; Layout.preferredWidth: 44; onClicked: ts.minutes = Math.min(23 * 60 + 45, ts.minutes + 15) }
    }

    // ---------------------------------------------------------------- barre du haut
    // barre de titre de la charte : nom, semaine affichée, puis actions
    header: TitleBar {
        title: "Planner"
        // fenêtre étroite : plus de place pour la semaine ici, le mois s'affiche dans le coin de la grille
        context: win.narrow ? "" : (planner.view === "jour" && planner.days.length > 0
                 ? planner.days[planner.dayIndex].label + " · " + planner.weekLabel : planner.weekLabel)
        Chip { text: "‹"; Layout.preferredWidth: 44; onClicked: planner.prev(); Accessible.name: "Précédent" }
        Chip { text: "›"; Layout.preferredWidth: 44; onClicked: planner.next(); Accessible.name: "Suivant" }
        Chip { text: "Aujourd'hui"; onClicked: planner.today() }
        Chip { text: "Semaine"; active: win.showGrid && planner.view === "semaine"; onClicked: { win.panelOpen = false; planner.setView("semaine") } }
        Chip { text: "Jour"; active: win.showGrid && planner.view === "jour"; onClicked: { win.panelOpen = false; planner.setView("jour") } }
        Chip {
            objectName: "boutonDevoirs"
            text: "Devoirs"; visible: win.narrow; active: win.panelOpen
            onClicked: win.panelOpen = !win.panelOpen
        }
        Chip { text: "+ Cours"; accent: win.glacier; active: true; onClicked: win.surgir(editorL).openNew(planner.todayIndex >= 0 ? planner.todayIndex : 0, 8 * 60) }
        Chip { text: "Importer"; onClicked: win.surgir(importerL).open() }
    }

    RowLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 16

        // ---------------------------------------------------------------- grille horaire
        Glass {
            visible: win.showGrid
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredWidth: 800
            clip: true

            readonly property var shownDays: planner.view === "jour" ? [planner.days[planner.dayIndex]] : planner.days

            // Coin au-dessus des heures : mois et année de la semaine affichée (fenêtre étroite)
            Column {
                objectName: "coinMois"
                visible: win.narrow
                x: 0; width: 56; anchors.top: parent.top; anchors.topMargin: 10
                Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: planner.monthShort
                       color: win.ink; font.pixelSize: 13; font.weight: Font.DemiBold }
                Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: planner.weekYear
                       color: win.dim; font.pixelSize: 11; font.features: { "tnum": 1 } }
            }

            // En-têtes des jours
            Row {
                id: dayHeader
                x: 56; y: 0
                width: parent.width - 56
                height: 52
                Repeater {
                    model: parent.parent.shownDays
                    delegate: Item {
                        required property var modelData
                        width: dayHeader.width / Math.max(1, dayHeader.parent.shownDays.length)
                        height: 52
                        Rectangle {
                            anchors.centerIn: parent
                            width: dayText.implicitWidth + 24; height: 32; radius: 16
                            color: modelData && modelData.today ? Qt.rgba(0.62, 0.72, 1, 0.16) : "transparent"
                            border.color: modelData && modelData.today ? win.glacier : "transparent"
                        }
                        Text {
                            textFormat: Text.PlainText
                            id: dayText
                            anchors.centerIn: parent
                            text: modelData ? modelData.label : ""
                            color: modelData && modelData.today ? win.ink : win.dim
                            font.pixelSize: 14; font.weight: Font.DemiBold
                        }
                        TapHandler { enabled: !win.fiche; onTapped: { planner.selectDay(modelData.index); planner.setView("jour") } }
                    }
                }
            }
            Rectangle { y: 52; width: parent.width; height: 1; color: win.line }

            Flickable {
                id: grid
                anchors { left: parent.left; right: parent.right; top: parent.top; bottom: parent.bottom; topMargin: 53 }
                contentHeight: win.heures.length * win.hourH
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { width: 8 }
                readonly property int firstHour: win.heures.length ? win.heures[0] : 8
                readonly property real colW: (width - 56) / Math.max(1, parent.shownDays.length)
                Component.onCompleted: contentY = Math.max(0, (planner.scrollMinutes / 60 - firstHour) * win.hourH)

                // Lignes des heures
                Repeater {
                    model: win.heures
                    delegate: Item {
                        required property int modelData
                        required property int index
                        y: index * win.hourH
                        width: grid.width; height: win.hourH
                        Text {
                            textFormat: Text.PlainText
                            text: (modelData < 10 ? "0" : "") + modelData + ":00"
                            color: Theme.faint; font.pixelSize: 12
                            x: 10; y: -7
                            visible: index > 0
                        }
                        Rectangle { x: 56; width: parent.width - 56; height: 1; color: win.line }
                    }
                }
                // Séparations des jours
                Repeater {
                    model: grid.parent.shownDays.length
                    delegate: Rectangle {
                        required property int index
                        x: 56 + index * grid.colW; width: 1; height: grid.contentHeight; color: win.line
                    }
                }
                // Toucher une case vide : nouveau cours à cette heure
                TapHandler {
                    enabled: !win.fiche
                    onTapped: (ev) => {
                        const p = ev.position
                        if (p.x < 56) return
                        // Le toucher arrive aussi ici quand il est posé sur un cours : sa fiche suffit (v1.15 : « Nouveau
                        // cours » s'ouvrait en même temps que la fiche)
                        for (let i = 0; i < seances.count; i++) {
                            const c = seances.itemAt(i)
                            if (c && c.visible && c.contains(c.mapFromItem(grid.contentItem, p))) return
                        }
                        const col = Math.floor((p.x - 56) / grid.colW)
                        const dayIdx = planner.view === "jour" ? planner.dayIndex : col
                        const mins = Math.round(((p.y) / win.hourH + grid.firstHour) * 4) * 15
                        win.surgir(editorL).openNew(dayIdx, Math.min(mins, 22 * 60))
                    }
                }
                // Cours. Des cours qui se chevauchent sont posés côte à côte (couloirs, v1.12) : avant, le dernier
                // recouvrait les autres. Chaque couloir garde au moins 60 px (cible ≥ 44 px, quelques lettres lisibles) ;
                // s'il n'y a pas la place (semaine étroite), les derniers couloirs passent dans la fiche du cours et
                // « +N » le signale. La vue Jour a toujours la place.
                Repeater {
                    id: seances
                    model: planner.events
                    delegate: Rectangle {
                        id: ev
                        objectName: "seance"
                        required property var modelData
                        readonly property int col: planner.view === "jour" ? (modelData.day === planner.dayIndex ? 0 : -1) : modelData.day
                        readonly property int place: Math.max(1, Math.floor((grid.colW - 4) / 64))
                        readonly property int couloirs: Math.min(modelData.lanes, place)
                        readonly property real pas: (grid.colW - 4) / couloirs
                        readonly property int caches: modelData.lane === couloirs - 1
                                                      ? modelData.others.filter(o => o.lane >= couloirs).length : 0
                        readonly property bool serre: width < 96
                        visible: col >= 0 && col < grid.parent.shownDays.length && modelData.lane < couloirs
                        x: 56 + col * grid.colW + 4 + modelData.lane * pas
                        y: (modelData.start / 60 - grid.firstHour) * win.hourH + 2
                        width: pas - 4
                        height: Math.max(26, (modelData.end - modelData.start) / 60 * win.hourH - 4)
                        radius: Theme.radiusMd
                        color: Qt.rgba(Qt.color(modelData.color).r, Qt.color(modelData.color).g, Qt.color(modelData.color).b, 0.14)
                        border.color: Qt.rgba(Qt.color(modelData.color).r, Qt.color(modelData.color).g, Qt.color(modelData.color).b, 0.65)
                        border.width: 1
                        Accessible.role: Accessible.Button
                        Accessible.name: modelData.title + (modelData.conflict ? ", en même temps qu'un autre cours" : "")
                        Rectangle { visible: !ev.serre; width: 4; height: parent.height - 16; radius: 2; x: 6; anchors.verticalCenter: parent.verticalCenter; color: modelData.color }
                        // Pastille braise : ce cours en chevauche un autre (la fiche dit lequel). Couloir étroit : posée
                        // sur le coin, comme un badge, pour laisser toute la largeur au titre.
                        Rectangle {
                            visible: ev.modelData.conflict
                            width: 8; height: 8; radius: 4; color: Theme.ember
                            border.color: Theme.bg; border.width: ev.serre ? 1 : 0
                            x: parent.width - (ev.serre ? 7 : 14); y: ev.serre ? -1 : 8
                        }
                        Column {
                            x: ev.serre ? 6 : 16; y: 6
                            width: parent.width - x - (ev.serre ? 4 : 6)
                            spacing: 2
                            clip: true
                            // Salle et enseignant : textes de l'emploi du temps, ils peuvent s'élider (« libelleLibre ») ;
                            // l'horaire, jamais (v0.97 : « 09:45 – 11:15 · D1… ») : s'il ne tient pas dans un couloir
                            // étroit, il n'est pas affiché (il est dans la fiche). L'intitulé est coupé par win.couperTitre :
                            // aux limites de mots seulement, élidé « … » s'il ne tient pas (jamais « Révisio/ns »).
                            Text {
                                id: titreCours
                                objectName: "titreCours"
                                width: parent.width; color: win.ink
                                font.pixelSize: ev.serre ? 12 : 13; font.weight: Font.DemiBold
                                wrapMode: Text.NoWrap; textFormat: Text.PlainText
                                // couloir étroit : le titre descend sur toute la hauteur du cours
                                readonly property int lignesMax: ev.serre ? Math.max(1, Math.floor((ev.height - 12) / mesure.height))
                                                                          : (ev.height > 70 ? 2 : 1)
                                // la pastille braise (en haut à droite) ne gêne que la première ligne
                                text: win.couperTitre(mesure, ev.modelData.title, width - 1, lignesMax,
                                                      width - 1 - (ev.modelData.conflict && !ev.serre ? 12 : 0))
                                FontMetrics { id: mesure; font: titreCours.font }
                            }
                            Row {
                                width: parent.width; visible: ev.height > 44 && !ev.serre && horaire.implicitWidth <= width
                                Text { id: horaire; text: ev.modelData.time; color: win.dim; font.pixelSize: 12 }
                                Text {
                                    textFormat: Text.PlainText
                                    objectName: "libelleLibre"
                                    width: Math.max(0, parent.width - horaire.width); visible: ev.modelData.room !== ""
                                    text: " · " + ev.modelData.room; color: win.dim; font.pixelSize: 12; elide: Text.ElideRight
                                }
                            }
                            Text {
                                textFormat: Text.PlainText
                                objectName: "libelleLibre"
                                width: parent.width; visible: ev.height > 84 && !ev.serre && ev.modelData.teacher !== ""
                                text: ev.modelData.teacher; color: win.dim; font.pixelSize: 12; elide: Text.ElideRight
                            }
                        }
                        // « +N » : cours en même temps qui n'ont pas de place dans cette colonne
                        Rectangle {
                            objectName: "coursCaches"
                            visible: ev.caches > 0
                            anchors { right: parent.right; bottom: parent.bottom; margins: 4 }
                            width: plus.implicitWidth + 12; height: 20; radius: 10
                            color: Theme.dangerFill; border.color: Theme.ember
                            Text { id: plus; anchors.centerIn: parent; text: "+" + ev.caches; color: Theme.emberSoft; font.pixelSize: 12; font.weight: Font.DemiBold }
                        }
                        TapHandler { enabled: !win.fiche; onTapped: win.surgir(detailsL).show(ev.modelData) }
                    }
                }
                // Ligne « maintenant »
                Rectangle {
                    readonly property int col: planner.view === "jour" ? (planner.todayIndex === planner.dayIndex ? 0 : -1) : planner.todayIndex
                    visible: col >= 0 && planner.nowMinutes / 60 >= grid.firstHour
                    x: 56 + col * grid.colW
                    y: (planner.nowMinutes / 60 - grid.firstHour) * win.hourH
                    width: grid.colW; height: 2; color: Theme.ember
                    Rectangle { width: 10; height: 10; radius: 5; color: Theme.ember; x: -5; y: -4 }
                }
            }
        }

        // ---------------------------------------------------------------- colonne de droite
        // Elle défile quand la fenêtre est trop basse (jusqu'à 560 px, ou clavier tactile ouvert) : la liste des devoirs
        // n'avait plus de hauteur, « Ajouter » sortait de la fenêtre.
        Flickable {
            id: volet
            objectName: "panneauDroite"
            visible: win.showPanel
            Layout.preferredWidth: win.narrow ? -1 : 320
            Layout.maximumWidth: win.narrow ? -1 : 320
            Layout.fillWidth: win.narrow
            Layout.fillHeight: true
            clip: true
            contentWidth: width
            contentHeight: Math.max(height, voletCol.implicitHeight)
            boundsBehavior: Flickable.StopAtBounds
            // Le clavier tactile rétrécit la fenêtre pendant qu'on écrit : le champ du devoir reste à l'écran
            function montrerSaisie() {
                if (!hwTitle.activeFocus) return
                const y = hwTitle.mapToItem(voletCol, 0, 0).y
                contentY = Math.max(0, Math.min(y, Math.max(contentY, y + hwTitle.height - height)))
            }
            onHeightChanged: Qt.callLater(montrerSaisie)
        ColumnLayout {
            id: voletCol
            width: volet.width; height: volet.contentHeight
            spacing: 16

            // Prochain partiel : bandeau braise avec compte à rebours (rappels J-7, J-3, veille, matin)
            Rectangle {
                objectName: "prochainPartiel"
                visible: win.partiel.valid === true
                Layout.fillWidth: true
                implicitHeight: examCol.implicitHeight + 28
                radius: Theme.radiusLg
                color: Theme.dangerFill
                border.color: win.partiel.days <= 3 ? Theme.ember : Theme.alpha(Theme.ember, 0.35)
                border.width: win.partiel.days <= 3 ? 1.5 : 1
                RowLayout {
                    id: examCol
                    x: 16; y: 14; width: parent.width - 32
                    spacing: 14
                    Text {
                        text: win.partiel.count || ""
                        color: Theme.emberSoft; font.family: Theme.display; font.weight: Font.DemiBold
                        font.pixelSize: (win.partiel.days || 0) <= 1 ? 20 : 28
                        Layout.alignment: Qt.AlignVCenter
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Text { text: "PROCHAIN PARTIEL"; color: Theme.emberSoft; font.pixelSize: 12; font.family: Theme.display; font.letterSpacing: 2; font.weight: Font.DemiBold }
                        Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.WordWrap; text: win.partiel.title || ""; color: win.ink; font.pixelSize: 15; font.weight: Font.DemiBold }
                        Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.WordWrap; color: Theme.emberSoft; font.pixelSize: 12
                               text: (win.partiel.when || "") + (win.partiel.room ? " · " + win.partiel.room : "") }
                    }
                }
            }

            // Cours en même temps dans les 14 prochains jours : un toucher ouvre ce jour, cours côte à côte (v1.12)
            Glass {
                id: carteConflits
                objectName: "conflits"
                readonly property var premier: win.conflits.length > 0 ? win.conflits[0] : ({})
                visible: win.conflits.length > 0
                Layout.fillWidth: true
                implicitHeight: conflitCol.implicitHeight + 32
                border.color: Theme.alpha(Theme.ember, 0.5)
                Accessible.role: Accessible.Button
                Accessible.name: "Voir les cours en même temps"
                ColumnLayout {
                    id: conflitCol
                    x: 18; y: 16; width: parent.width - 36
                    spacing: 4
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Rectangle { width: 8; height: 8; radius: 4; color: Theme.ember; Layout.alignment: Qt.AlignVCenter }
                        Text {
                            Layout.fillWidth: true; wrapMode: Text.WordWrap
                            text: "EN MÊME TEMPS"; color: Theme.emberSoft; font.pixelSize: 12; font.family: Theme.display
                            font.letterSpacing: 2; font.weight: Font.DemiBold
                        }
                    }
                    Text { Layout.fillWidth: true; wrapMode: Text.WordWrap; text: carteConflits.premier.when || ""
                           color: win.ink; font.pixelSize: 14; font.weight: Font.DemiBold; font.features: { "tnum": 1 } }
                    Text {
                        textFormat: Text.PlainText
                        objectName: "libelleLibre"              // intitulés de l'emploi du temps : peuvent s'élider
                        Layout.fillWidth: true; wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight
                        text: (carteConflits.premier.titles || []).join(" · "); color: win.dim; font.pixelSize: 13
                    }
                    Text {
                        visible: win.conflits.length > 1
                        Layout.fillWidth: true; wrapMode: Text.WordWrap; color: win.dim; font.pixelSize: 12
                        text: win.conflits.length === 2 ? "et 1 autre chevauchement dans les 14 jours"
                              : "et " + (win.conflits.length - 1) + " autres chevauchements dans les 14 jours"
                    }
                }
                TapHandler { enabled: !win.fiche; onTapped: { win.panelOpen = false; planner.goTo(carteConflits.premier.date) } }
            }

            Glass {
                Layout.fillWidth: true
                implicitHeight: nextCol.implicitHeight + 36
                ColumnLayout {
                    id: nextCol
                    x: 18; y: 18; width: parent.width - 36
                    spacing: 6
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Text { text: "PROCHAIN COURS"; color: win.dim; font.pixelSize: 12; font.family: Theme.display; font.letterSpacing: 2; font.weight: Font.DemiBold
                               Layout.fillWidth: true; wrapMode: Text.WordWrap }
                        // Délai du rappel avant un cours, au choix (v1.15)
                        Chip {
                            objectName: "boutonRappel"
                            leftPadding: 10; rightPadding: 10        // « PROCHAIN COURS » tient sur une ligne à côté
                            text: planner.reminderMinutes > 0 ? "Rappel " + planner.reminderMinutes + " min" : "Sans rappel"
                            onClicked: win.choisirRappel()
                            Accessible.name: "Rappel avant un cours"
                        }
                    }
                    Text {
                        textFormat: Text.PlainText
                        visible: win.prochain.valid === true
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: win.prochain.title || ""; color: win.ink; font.pixelSize: 18; font.weight: Font.DemiBold
                    }
                    Text {
                        textFormat: Text.PlainText
                        visible: win.prochain.valid === true
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: (win.prochain.when || "") + (win.prochain.room ? " · " + win.prochain.room : "")
                        color: win.prochain.color || win.glacier; font.pixelSize: 13
                    }
                    Text {
                        visible: win.prochain.valid !== true
                        text: "Rien de prévu dans les 7 prochains jours"; color: win.dim; font.pixelSize: 13
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                    }
                }
            }

            Glass {
                Layout.fillWidth: true
                Layout.fillHeight: true
                implicitHeight: devoirsCol.implicitHeight + 36
                ColumnLayout {
                    id: devoirsCol
                    anchors.fill: parent
                    anchors.margins: 18
                    spacing: 10
                    Text { text: "DEVOIRS"; color: win.dim; font.pixelSize: 12; font.family: Theme.display; font.letterSpacing: 2; font.weight: Font.DemiBold }
                    ListView {
                        id: hwList
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.minimumHeight: 118               // deux devoirs
                        clip: true
                        spacing: 6
                        interactive: contentHeight > height     // tout est visible : le doigt fait défiler la colonne
                        boundsBehavior: Flickable.StopAtBounds
                        // planner.homework est relu chaque minute : lignes gardées s'il n'a pas changé, et sinon même
                        // position (la liste remontait en haut)
                        // lus : passés à JSON.stringify, « planner.homework » serait recalculé en entier à chaque valeur (226 fois)
                        readonly property var lus: planner.homework
                        property string devoirs: JSON.stringify(lus)
                        onDevoirsChanged: {
                            const y = contentY
                            model = JSON.parse(devoirs)
                            forceLayout()
                            contentY = Math.max(0, Math.min(y, contentHeight - height))
                        }
                        delegate: Rectangle {
                            required property var modelData
                            property alias suppression: supprimer
                            width: hwList.width; height: 56; radius: Theme.radiusMd
                            color: Theme.raised
                            RowLayout {
                                anchors.fill: parent; anchors.leftMargin: 1; anchors.rightMargin: 6
                                spacing: 1
                                // Case à cocher : 26 px dessinés, 44 px sous le doigt (v0.97 : la zone faisait 26 × 26)
                                Item {
                                    Layout.preferredWidth: Theme.touch; Layout.preferredHeight: Theme.touch
                                    Accessible.role: Accessible.CheckBox; Accessible.name: "Devoir fait"
                                    Rectangle {
                                        anchors.centerIn: parent; width: 26; height: 26; radius: 8
                                        color: modelData.done ? win.glacier : "transparent"
                                        border.color: modelData.late ? Theme.ember : Theme.strokeStrong; border.width: 1.5
                                        Text { anchors.centerIn: parent; text: "✓"; visible: modelData.done; color: Theme.bg; font.pixelSize: 15; font.bold: true }
                                    }
                                    TapHandler { enabled: !win.fiche; onTapped: planner.toggleHomework(modelData.id) }
                                }
                                // Toucher le devoir ouvre sa modification (v1.15), comme un cours de la grille ouvre sa fiche
                                Item {
                                    objectName: "modifierDevoir"
                                    Layout.fillWidth: true; Layout.fillHeight: true
                                    Accessible.role: Accessible.Button
                                    Accessible.name: "Modifier le devoir : " + modelData.title
                                    TapHandler { enabled: !win.fiche; onTapped: win.surgir(editeurDevoirL).ouvrir(modelData.id) }
                                    Text {
                                        id: ouvrirDevoir
                                        anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter }
                                        text: "›"; color: win.dim; font.pixelSize: 18
                                    }
                                    Column {
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: Math.max(0, ouvrirDevoir.x - 4)
                                        Text {
                                            textFormat: Text.PlainText
                                            objectName: "libelleLibre"          // saisi par l'utilisateur : peut s'élider
                                            width: parent.width; text: modelData.title; elide: Text.ElideRight
                                            color: modelData.done ? Theme.faint : win.ink; font.pixelSize: 14
                                            font.strikeout: modelData.done
                                        }
                                        // Le cours peut s'élider, l'échéance jamais (v0.97 : « TP Électronique numérique · j… »)
                                        Row {
                                            width: parent.width
                                            Text {
                                                textFormat: Text.PlainText
                                                objectName: "libelleLibre"
                                                width: Math.min(implicitWidth, Math.max(0, parent.width - echeance.width))
                                                text: modelData.course
                                                elide: Text.ElideRight
                                                color: modelData.late ? Theme.ember : win.dim; font.pixelSize: 12
                                            }
                                            Text {
                                                id: echeance; text: (modelData.course && modelData.due ? " · " : "") + modelData.due
                                                color: modelData.late ? Theme.ember : win.dim; font.pixelSize: 12
                                            }
                                        }
                                    }
                                }
                                // Supprimer : un toucher arme (« Supprimer ? »), un second dans les 4 s supprime (v1.12 :
                                // le « × » supprimait au premier toucher, sans retour possible)
                                ConfirmButton {
                                    id: supprimer
                                    objectName: "supprimerDevoir"
                                    text: "×"; confirmText: "Supprimer ?"
                                    implicitWidth: Math.max(Theme.touch, implicitContentWidth + 24)
                                    Layout.alignment: Qt.AlignVCenter
                                    onConfirmed: planner.deleteHomework(modelData.id)
                                    Accessible.name: "Supprimer le devoir"
                                }
                            }
                        }
                        Text {
                            anchors.centerIn: parent; visible: hwList.count === 0
                            text: "Aucun devoir en attente"; color: win.dim; font.pixelSize: 13
                        }
                    }
                    Field { id: hwTitle; Layout.fillWidth: true; placeholderText: "Nouveau devoir…"; onAccepted: hwAdd.clicked()
                            onActiveFocusChanged: volet.montrerSaisie() }
                    // Cours du devoir (facultatif) : choisi dans l'emploi du temps (v1.12)
                    Chip {
                        id: hwCours
                        objectName: "coursDevoir"
                        property string cours: ""
                        Layout.fillWidth: true
                        libre: cours !== ""
                        text: cours !== "" ? cours : "Cours : aucun (facultatif)"
                        active: cours !== ""
                        onClicked: win.choisirCours()
                        Accessible.name: "Cours du devoir"
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        property int dueDays: 1
                        id: dueRow
                        Chip { text: "−"; Layout.preferredWidth: Theme.touch; onClicked: dueRow.dueDays = Math.max(0, dueRow.dueDays - 1) }
                        Text { text: "pour " + planner.dueLabel(dueRow.dueDays); color: win.dim; font.pixelSize: 13; Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter }
                        Chip { text: "+"; Layout.preferredWidth: Theme.touch; onClicked: dueRow.dueDays += 1 }
                        Chip {
                            id: hwAdd; text: "Ajouter"; active: true
                            onClicked: {
                                if (hwTitle.text.trim() === "") return
                                planner.addHomework(hwTitle.text, hwCours.cours, planner.dueIn(dueRow.dueDays))
                                hwTitle.text = ""; hwCours.cours = ""
                            }
                        }
                    }
                }
            }
        } }
    }

    // Coupe un intitulé en lignes aux limites de mots seulement (règle « aucun texte coupé ») : un mot plus large que
    // la colonne est élidé « … », et quand tout ne tient pas en `maxLignes`, la dernière ligne garde des mots entiers
    // suivis de « … » (un seul mot trop long : début du mot puis « … »). fm : FontMetrics de la police affichée.
    // `premiere` : largeur de la première ligne si elle est plus courte (pastille), sinon `largeur`.
    function couperTitre(fm, texte, largeur, maxLignes, premiere) {
        const mots = String(texte).split(/\s+/).filter(m => m.length > 0)
        const place = n => (n === 0 && premiere !== undefined) ? Math.min(premiere, largeur) : largeur
        if (place(0) <= 0 || mots.length === 0) return ""
        const lignes = []
        let i = 0
        while (i < mots.length && lignes.length < maxLignes) {
            const l = place(lignes.length)
            let ligne = mots[i++]
            if (fm.advanceWidth(ligne) > l) {
                lignes.push(fm.elidedText(ligne, Qt.ElideRight, l))
                continue
            }
            while (i < mots.length && fm.advanceWidth(ligne + " " + mots[i]) <= l)
                ligne += " " + mots[i++]
            lignes.push(ligne)
        }
        if (i < mots.length) {
            const n = lignes.length - 1, l = place(n)
            if (!lignes[n].endsWith("…")) {
                const morceaux = lignes[n].split(" ")
                while (morceaux.length > 1 && fm.advanceWidth(morceaux.join(" ") + "…") > l)
                    morceaux.pop()
                const fin = morceaux.join(" ") + "…"
                lignes[n] = fm.advanceWidth(fin) <= l ? fin
                    : fm.elidedText(morceaux[0] + " " + mots.slice(i).join(" "), Qt.ElideRight, l)
            }
        }
        return lignes.join("\n")
    }

    // Mode capture des tests : premier devoir prêt à être supprimé (« Supprimer ? »)
    function armerSuppression() {
        const d = hwList.itemAtIndex(0)
        if (d) d.suppression.armed = true
    }

    // Mode capture des tests : fiche du premier cours qui a des notes, premier devoir à modifier, délais de rappel
    function ficheNotes() {
        const tous = planner.events
        for (let i = 0; i < tous.length; i++)
            if (tous[i].notes.trim() !== "") { surgir(detailsL).show(tous[i]); return }
    }
    function modifierDevoir() { if (planner.homework.length > 0) surgir(editeurDevoirL).ouvrir(planner.homework[0].id) }
    function choisirRappel() { surgir(choixRappelL).open() }

    // Mode capture des tests : fiche du premier cours qui en chevauche d'autres
    function ficheConflit() {
        const tous = planner.events
        for (let i = 0; i < tous.length; i++)
            if (tous[i].conflict) { surgir(detailsL).show(tous[i]); return }
    }

    // Fenêtres surgissantes (fiche, ajout, devoir, rappel, cours d'un devoir, import) créées à leur première ouverture,
    // puis gardées : au lancement, elles coûtaient ≈ 23 ms de processeur et ≈ 3 Mo sans être vues (mesuré en v1.16 ;
    // test tests/planner/test_demarrage.py). Même aspect et mêmes états qu'avant une fois ouvertes.
    function surgir(chargeur) { chargeur.active = true; return chargeur.item }
    function ouverte(chargeur) { return chargeur.item !== null && chargeur.item.visible }
    // --ouvrir (recherche) : fiche de la prochaine séance, ou devoir. Une fiche de cours ne se lit qu'elle : elle cède la
    // place ; toute autre fenêtre surgissante, un devoir à moitié tapé ou une suppression à confirmer reste intact.
    function arme(racine) { for (const x of racine.children) if (x.armed === true || arme(x)) return true; return false }
    Connections {
        target: planner
        function onMontrer(genre, id) {
            const lue = win.ouverte(detailsL)
            if ((win.fiche && !lue) || hwTitle.text.trim() !== "" || hwCours.cours !== "" || win.arme(win.contentItem)) {
                planner.say("Saisie en cours : rien d'autre n'a été ouvert"); return
            }
            if (id === "") { planner.say(genre === "devoir" ? "Ce devoir n'existe plus" : "Ce cours n'existe plus"); return }
            if (lue) detailsL.item.close()
            if (genre === "devoir") { win.surgir(editeurDevoirL).ouvrir(id); return }
            const jour = planner.allerSeance(id), ev = planner.events.find((e) => e.id === id && e.date === jour)
            if (ev) win.surgir(detailsL).show(ev)
        }
    }
    function choisirCours() { surgir(choixCoursL).ouvrir(hwCours) }    // aussi appelée par le mode capture

    // ---------------------------------------------------------------- message en bas (composant partagé, v1.03)
    Toast {
        id: toast; objectName: "toast"; text: planner.message
        Connections { target: planner; function onMessageChanged() { toast.montrer() } }
    }

    // ---------------------------------------------------------------- fiche d'un cours
    Loader { id: detailsL; active: false; sourceComponent: Component { Popup {
        id: details
        focus: true                          // Échap ferme celle-ci, pas celle du dessous
        property var ev: ({})
        onEvChanged: notesCours.contentY = 0
        function show(e) { ev = e; open() }
        // fiche d'un autre cours de la semaine affichée (liste « En même temps »)
        function showKey(id, day) {
            const tous = planner.events
            for (let i = 0; i < tous.length; i++)
                if (tous[i].id === id && tous[i].date === day) { ev = tous[i]; return }
        }
        anchors.centerIn: Overlay.overlay
        width: Math.min(460, win.width - 40)
        height: Math.min(implicitHeight, win.height - 40)      // fenêtre basse : ce sont les notes qui rétrécissent
        modal: true
        padding: 22
        background: Glass { border.color: Theme.strokeStrong }
        Overlay.modal: Rectangle { color: "#AA000000" }
        contentItem: ColumnLayout {
            spacing: 10
            RowLayout {
                spacing: 10
                Rectangle { width: 10; height: 10; radius: 5; color: details.ev.color || win.glacier }
                Text { text: details.ev.kind || ""; color: details.ev.color || win.glacier; font.pixelSize: 12; font.family: Theme.display; font.letterSpacing: 2; font.weight: Font.DemiBold }
                Text { visible: details.ev.imported === true; text: "· importé"; color: win.dim; font.pixelSize: 12 }
            }
            Text { textFormat: Text.PlainText; text: details.ev.title || ""; color: win.ink; font.pixelSize: 22; font.weight: Font.DemiBold; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            Text { text: details.ev.time || ""; color: win.ink; font.pixelSize: 15 }
            Text { textFormat: Text.PlainText; visible: !!details.ev.room; text: "Salle : " + (details.ev.room || ""); color: win.dim; font.pixelSize: 14 }
            Text { textFormat: Text.PlainText; visible: !!details.ev.teacher; text: "Enseignant : " + (details.ev.teacher || ""); color: win.dim; font.pixelSize: 14 }
            Text { visible: details.ev.recurring === true; text: "Toutes les semaines"; color: win.dim; font.pixelSize: 13 }
            // Notes du cours (description de l'emploi du temps ADE), v1.15 : texte brut (rien n'est interprété, un lien
            // reste du texte et ne s'ouvre pas) ; un long texte défile dans son cadre.
            Text {
                visible: notesCours.visible
                Layout.topMargin: 6
                text: "NOTES"; color: win.dim; font.pixelSize: 12; font.family: Theme.display
                font.letterSpacing: 2; font.weight: Font.DemiBold
            }
            Flickable {
                id: notesCours
                objectName: "notesCours"
                readonly property string texte: (details.ev.notes || "").trim()
                visible: texte !== ""
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: Math.min(notesTexte.implicitHeight, 60)
                implicitHeight: Math.min(notesTexte.implicitHeight, 200)
                contentHeight: notesTexte.implicitHeight
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                // barre toujours visible quand il y a une suite : sans elle, rien ne dit que le texte continue
                ScrollBar.vertical: ScrollBar {
                    width: 8
                    policy: notesCours.contentHeight > notesCours.height + 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                }
                Text {
                    id: notesTexte
                    width: notesCours.width - 16
                    text: notesCours.texte
                    textFormat: Text.PlainText; wrapMode: Text.Wrap
                    color: win.ink; font.pixelSize: 14
                }
            }
            // Cours en même temps : un toucher ouvre leur fiche (seul accès quand la semaine n'a pas la place)
            Text {
                visible: (details.ev.others || []).length > 0
                Layout.topMargin: 6
                text: "EN MÊME TEMPS"; color: Theme.emberSoft; font.pixelSize: 12; font.family: Theme.display
                font.letterSpacing: 2; font.weight: Font.DemiBold
            }
            Repeater {
                model: details.ev.others || []
                delegate: Rectangle {
                    objectName: "autreCours"
                    required property var modelData
                    Layout.fillWidth: true
                    implicitHeight: Theme.touch
                    radius: Theme.radiusSm
                    color: Theme.raised
                    border.color: Theme.alpha(Theme.ember, 0.5)
                    Accessible.role: Accessible.Button
                    Accessible.name: modelData.title
                    RowLayout {
                        anchors { fill: parent; leftMargin: 12; rightMargin: 12 }
                        spacing: 10
                        Text { text: modelData.time; color: win.dim; font.pixelSize: 13; font.features: { "tnum": 1 } }
                        Text {
                            textFormat: Text.PlainText
                            objectName: "libelleLibre"
                            Layout.fillWidth: true; elide: Text.ElideRight
                            text: modelData.title; color: win.ink; font.pixelSize: 14
                        }
                        Text { text: "›"; color: win.dim; font.pixelSize: 18 }
                    }
                    TapHandler { onTapped: details.showKey(modelData.id, modelData.date) }
                }
            }
            RowLayout {
                Layout.topMargin: 8
                spacing: 8
                Chip { text: "Modifier"; active: true; onClicked: { details.close(); win.surgir(editorL).openEdit(details.ev) } }
                Chip {
                    text: details.ev.recurring ? "Supprimer ce jour" : "Supprimer"
                    accent: Theme.ember
                    onClicked: { planner.deleteSession(details.ev.id, details.ev.date, true); details.close() }
                }
                Chip {
                    visible: details.ev.recurring === true
                    text: "Toutes"; accent: Theme.ember
                    onClicked: { planner.deleteSession(details.ev.id, details.ev.date, false); details.close() }
                }
                Item { Layout.fillWidth: true }
                Chip { text: "Fermer"; onClicked: details.close() }
            }
            Text {
                visible: details.ev.imported === true
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: "Cours importé : une modification sera remplacée à la prochaine mise à jour de l'emploi du temps."
                color: Theme.faint; font.pixelSize: 12
            }
        }
    } } }

    // ---------------------------------------------------------------- ajout / modification
    Loader { id: editorL; active: false; sourceComponent: Component { Popup {
        id: editor
        focus: true                          // Échap ferme celle-ci, pas celle du dessous
        property string sid: ""
        property int dayIdx: 0
        property string kind: "CM"
        property int weeks: 0
        function openNew(day, minutes) {
            sid = ""; dayIdx = Math.max(0, day); kind = "Autre"; weeks = 0
            titleF.text = ""; roomF.text = ""; teacherF.text = ""
            startT.minutes = minutes; endT.minutes = Math.min(minutes + 120, 23 * 60 + 45)
            open(); titleF.forceActiveFocus()
        }
        function openEdit(ev) {
            const s = planner.sessionInfo(ev.id)
            if (s.id === undefined) return
            sid = s.id; dayIdx = ev.day; kind = s.kind; weeks = s.weeks
            titleF.text = s.title; roomF.text = s.room; teacherF.text = s.teacher
            startT.minutes = s.start; endT.minutes = s.end
            open()
        }
        anchors.centerIn: Overlay.overlay
        width: Math.min(560, win.width - 40)
        modal: true
        padding: 22
        background: Glass { border.color: Theme.strokeStrong }
        Overlay.modal: Rectangle { color: "#AA000000" }
        contentItem: ColumnLayout {
            spacing: 12
            Text { text: editor.sid ? "Modifier le cours" : "Nouveau cours"; color: win.ink; font.pixelSize: 20; font.weight: Font.DemiBold }
            Field { id: titleF; Layout.fillWidth: true; placeholderText: "Nom du cours (ex. TD Allemand)" }
            Flow {
                Layout.fillWidth: true; spacing: 8
                Repeater {
                    model: planner.kinds
                    delegate: Chip {
                        required property var modelData
                        text: modelData.key; accent: modelData.color
                        active: editor.kind === modelData.key
                        onClicked: editor.kind = modelData.key
                    }
                }
            }
            Flow {
                Layout.fillWidth: true; spacing: 8
                Repeater {
                    model: 7
                    delegate: Chip {
                        required property int index
                        visible: index < Math.max(6, planner.dayCount)
                        text: ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"][index]
                        active: editor.dayIdx === index
                        onClicked: editor.dayIdx = index
                    }
                }
            }
            TimeStepper { id: startT; label: "Début" }
            TimeStepper { id: endT; label: "Fin" }
            RowLayout {
                Layout.fillWidth: true; spacing: 8
                Field { id: roomF; Layout.fillWidth: true; placeholderText: "Salle" }
                Field { id: teacherF; Layout.fillWidth: true; placeholderText: "Enseignant" }
            }
            RowLayout {
                spacing: 6
                Text { text: "Répéter"; color: win.dim; font.pixelSize: 13; Layout.preferredWidth: 60 }
                Chip { text: "−"; Layout.preferredWidth: 44; onClicked: editor.weeks = Math.max(0, editor.weeks - 1) }
                Text {
                    Layout.preferredWidth: 220; horizontalAlignment: Text.AlignHCenter
                    text: editor.weeks === 0 ? "une seule fois"
                          : "chaque semaine jusqu'au " + planner.untilFor(editor.sid, editor.dayIdx, editor.weeks)
                    color: win.ink; font.pixelSize: 14
                }
                Chip { text: "+"; Layout.preferredWidth: 44; onClicked: editor.weeks += 1 }
            }
            RowLayout {
                Layout.topMargin: 6
                Item { Layout.fillWidth: true }
                Chip { text: "Annuler"; onClicked: editor.close() }
                Chip {
                    text: "Enregistrer"; active: true
                    onClicked: {
                        // cours existant : semaine de sa première séance, pas la semaine affichée (v1.12)
                        const iso = planner.dateFor(editor.sid, editor.dayIdx)
                        if (planner.saveSession({ id: editor.sid, title: titleF.text, kind: editor.kind, date: iso,
                                                  start: startT.minutes, end: endT.minutes, room: roomF.text,
                                                  teacher: teacherF.text, weeks: editor.weeks }))
                            editor.close()
                    }
                }
            }
        }
    } } }

    // ---------------------------------------------------------------- modification d'un devoir (v1.15)
    Loader { id: editeurDevoirL; active: false; sourceComponent: Component { Popup {
        id: editeurDevoir
        focus: true                          // Échap ferme celle-ci, pas celle du dessous
        objectName: "editeurDevoir"
        property string hid: ""
        property string jour: ""             // « 2026-12-16 », vide = sans date
        function ouvrir(id) {
            const d = planner.homeworkInfo(id)
            if (d.id === undefined) return
            hid = d.id; jour = d.due
            devoirTitre.text = d.title; devoirTitre.cursorPosition = 0; devoirCours.cours = d.course
            open()
        }
        anchors.centerIn: Overlay.overlay
        width: Math.min(460, win.width - 40)
        modal: true
        padding: 22
        background: Glass { border.color: Theme.strokeStrong }
        Overlay.modal: Rectangle { color: "#AA000000" }
        contentItem: ColumnLayout {
            spacing: 12
            Text { text: "Modifier le devoir"; color: win.ink; font.pixelSize: 20; font.weight: Font.DemiBold }
            Field {
                id: devoirTitre; objectName: "devoirTitre"
                Layout.fillWidth: true; placeholderText: "Devoir"; onAccepted: devoirOk.clicked()
            }
            Chip {
                id: devoirCours
                objectName: "devoirCours"
                property string cours: ""
                Layout.fillWidth: true
                libre: cours !== ""
                text: cours !== "" ? cours : "Cours : aucun (facultatif)"
                active: cours !== ""
                onClicked: win.surgir(choixCoursL).ouvrir(devoirCours)
                Accessible.name: "Cours du devoir"
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Chip { text: "−7 j"; onClicked: editeurDevoir.jour = planner.shiftDate(editeurDevoir.jour, -7); Accessible.name: "Une semaine plus tôt" }
                Chip { text: "−1 j"; onClicked: editeurDevoir.jour = planner.shiftDate(editeurDevoir.jour, -1); Accessible.name: "Un jour plus tôt" }
                Text {
                    objectName: "devoirDate"
                    Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
                    text: (editeurDevoir.jour !== "" ? "pour " : "") + planner.dateLabel(editeurDevoir.jour)
                    color: win.ink; font.pixelSize: 15; font.weight: Font.DemiBold
                }
                Chip { objectName: "devoirPlus1"; text: "+1 j"; onClicked: editeurDevoir.jour = planner.shiftDate(editeurDevoir.jour, 1); Accessible.name: "Un jour plus tard" }
                Chip { objectName: "devoirPlus7"; text: "+7 j"; onClicked: editeurDevoir.jour = planner.shiftDate(editeurDevoir.jour, 7); Accessible.name: "Une semaine plus tard" }
            }
            RowLayout {
                Layout.topMargin: 6
                spacing: 8
                Chip { text: "Sans date"; active: editeurDevoir.jour === ""; onClicked: editeurDevoir.jour = "" }
                Item { Layout.fillWidth: true }
                Chip { text: "Annuler"; onClicked: editeurDevoir.close() }
                Chip {
                    id: devoirOk
                    objectName: "devoirEnregistrer"
                    text: "Enregistrer"; active: true
                    onClicked: if (planner.updateHomework(editeurDevoir.hid, devoirTitre.text, devoirCours.cours, editeurDevoir.jour))
                                   editeurDevoir.close()
                }
            }
        }
    } } }

    // ---------------------------------------------------------------- délai du rappel avant un cours (v1.15)
    Loader { id: choixRappelL; active: false; sourceComponent: Component { Popup {
        id: choixRappel
        focus: true                          // Échap ferme celle-ci, pas celle du dessous
        objectName: "choixRappel"
        anchors.centerIn: Overlay.overlay
        width: Math.min(400, win.width - 40)
        modal: true
        padding: 22
        background: Glass { border.color: Theme.strokeStrong }
        Overlay.modal: Rectangle { color: "#AA000000" }
        contentItem: ColumnLayout {
            spacing: 12
            Text { text: "Rappel avant un cours"; color: win.ink; font.pixelSize: 20; font.weight: Font.DemiBold }
            GridLayout {
                Layout.fillWidth: true
                columns: 3; columnSpacing: 8; rowSpacing: 8
                Repeater {
                    model: planner.reminderChoices
                    delegate: Chip {
                        required property int modelData
                        objectName: "delaiRappel"
                        Layout.fillWidth: true; Layout.preferredWidth: 1
                        text: modelData > 0 ? modelData + " min" : "Aucun"
                        active: planner.reminderMinutes === modelData
                        onClicked: { planner.setReminder(modelData); choixRappel.close() }
                    }
                }
            }
            Text {
                Layout.fillWidth: true; wrapMode: Text.WordWrap; color: win.dim; font.pixelSize: 13
                text: "Le compte à rebours des partiels et les devoirs du lendemain restent annoncés."
            }
            RowLayout {
                Item { Layout.fillWidth: true }
                Chip { text: "Fermer"; onClicked: choixRappel.close() }
            }
        }
    } } }

    // ---------------------------------------------------------------- cours d'un devoir
    Loader { id: choixCoursL; active: false; sourceComponent: Component { Popup {
        id: choixCours
        focus: true                          // Échap ferme celle-ci, pas celle du dessous
        objectName: "choixCours"
        property Item cible: hwCours         // puce qui reçoit le cours : nouveau devoir, ou devoir en modification
        function ouvrir(puce) { cible = puce; open() }
        anchors.centerIn: Overlay.overlay
        width: Math.min(460, win.width - 40)
        height: Math.min(implicitHeight, win.height - 80)
        modal: true
        padding: 22
        background: Glass { border.color: Theme.strokeStrong }
        Overlay.modal: Rectangle { color: "#AA000000" }
        contentItem: ColumnLayout {
            spacing: 10
            Text { text: "Cours du devoir"; color: win.ink; font.pixelSize: 20; font.weight: Font.DemiBold }
            Text {
                Layout.fillWidth: true; wrapMode: Text.WordWrap; color: win.dim; font.pixelSize: 13
                text: planner.courses.length > 0 ? "Les cours des 30 prochains jours d'abord."
                                                 : "Aucun cours dans l'emploi du temps : ajoute ou importe tes cours."
            }
            ListView {
                id: listeCours
                Layout.fillWidth: true
                Layout.fillHeight: true
                implicitHeight: contentHeight
                clip: true
                spacing: 6
                model: [""].concat(planner.courses)
                ScrollBar.vertical: ScrollBar { width: 8 }
                delegate: Rectangle {
                    objectName: "coursPropose"
                    required property var modelData
                    width: listeCours.width; height: Theme.touch
                    radius: Theme.radiusSm
                    color: choixCours.cible.cours === modelData ? Theme.alpha(Theme.glacier, 0.16) : Theme.raised
                    border.color: choixCours.cible.cours === modelData ? Theme.glacier : Theme.stroke
                    Accessible.role: Accessible.Button
                    Accessible.name: modelData !== "" ? modelData : "Aucun cours"
                    Text {
                        textFormat: Text.PlainText
                        objectName: "libelleLibre"
                        anchors { fill: parent; leftMargin: 14; rightMargin: 14 }
                        verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight
                        text: modelData !== "" ? modelData : "Aucun cours"
                        color: modelData !== "" ? win.ink : win.dim; font.pixelSize: 14
                    }
                    TapHandler { onTapped: { choixCours.cible.cours = modelData; choixCours.close() } }
                }
            }
            RowLayout {
                Item { Layout.fillWidth: true }
                Chip { text: "Fermer"; onClicked: choixCours.close() }
            }
        }
    } } }

    // ---------------------------------------------------------------- import d'emploi du temps
    FileDialog {
        id: icsFile
        title: "Choisir un fichier .ics"
        nameFilters: ["Calendrier (*.ics)"]
        onAccepted: { planner.importFile(selectedFile.toString()); importerL.item.close() }   // ouvert depuis l'import
    }

    Loader { id: importerL; active: false; sourceComponent: Component { Popup {
        id: importer
        focus: true                          // Échap ferme celle-ci, pas celle du dessous
        anchors.centerIn: Overlay.overlay
        width: Math.min(620, win.width - 40)
        modal: true
        padding: 22
        background: Glass { border.color: Theme.strokeStrong }
        Overlay.modal: Rectangle { color: "#AA000000" }
        contentItem: ColumnLayout {
            spacing: 12
            Text { text: "Importer un emploi du temps"; color: win.ink; font.pixelSize: 20; font.weight: Font.DemiBold }
            Text {
                Layout.fillWidth: true; wrapMode: Text.WordWrap; color: win.dim; font.pixelSize: 13
                text: "Colle l'adresse .ics de ton emploi du temps (ADE : « Exporter l'agenda », Google Agenda : « Adresse secrète au format iCal »). Elle est relue à l'ouverture et toutes les 12 h ; un changement de salle ou d'horaire est signalé."
            }
            Field { id: urlF; Layout.fillWidth: true; placeholderText: "https://…/calendar.ics" }
            Field { id: nameF; Layout.fillWidth: true; placeholderText: "Nom (ex. Emploi du temps L1)" }
            RowLayout {
                spacing: 8
                Chip { text: "Importer le lien"; active: true; onClicked: { planner.importUrl(urlF.text, nameF.text); importer.close() } }
                Chip { text: "Choisir un fichier .ics…"; onClicked: icsFile.open() }
                Item { Layout.fillWidth: true }
                Chip { text: "Fermer"; onClicked: importer.close() }
            }
            Repeater {
                model: planner.sources
                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    Text { textFormat: Text.PlainText; text: modelData.name; color: win.ink; font.pixelSize: 14; Layout.fillWidth: true; elide: Text.ElideRight }
                    Text { textFormat: Text.PlainText; text: modelData.url === "" ? "sans adresse, n'est plus mis à jour" : modelData.last ? "mis à jour le " + modelData.last : ""; color: win.dim; font.pixelSize: 12 }
                }
            }
            RowLayout {
                visible: planner.campusLast !== ""
                Layout.fillWidth: true
                Text { text: "Devoirs de SMOKY CAMPUS"; color: win.ink; font.pixelSize: 14; Layout.fillWidth: true; elide: Text.ElideRight }
                Text { textFormat: Text.PlainText; text: "mis à jour le " + planner.campusLast; color: win.dim; font.pixelSize: 12 }
            }
            Chip {
                visible: planner.sources.length > 0
                text: "Tout mettre à jour maintenant"
                onClicked: planner.refreshSources()
            }
        }
    } } }
}
