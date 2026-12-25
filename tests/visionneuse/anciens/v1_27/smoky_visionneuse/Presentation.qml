// Présenter un PDF : une page entière à la fois. Sans écran externe, la page remplit l'écran (un toucher montre les
// commandes). Sur un écran externe, la page y est seule ; le PC garde la page en cours, la suivante et le temps écoulé.
import QtQuick
import QtQuick.Layouts
import QtQuick.Window
import Smoky

FocusScope {
    id: pres
    required property int page
    required property int total
    required property bool noir
    required property bool surExterne          // présenter sur l'écran externe…
    required property var ecran                // … celui-ci ; null tant qu'il est débranché
    signal aller(int pas)
    signal basculerNoir()
    signal finir()

    readonly property bool projete: surExterne && ecran !== null
    readonly property var proportions: viewer.pageRatios
    // surface qui montre la page, en pixels de l'écran : une seule image par page, partagée par les deux fenêtres
    readonly property real surfaceL: projete ? ecran.width * ecran.devicePixelRatio : width * Screen.devicePixelRatio
    readonly property real surfaceH: projete ? ecran.height * ecran.devicePixelRatio : height * Screen.devicePixelRatio
    readonly property var adresse: {
        const l = surfaceL, h = surfaceH, r = proportions, doc = viewer.docId
        return p => "image://pdf/" + p + "/" + Math.max(64, Math.round(Math.min(l, h / (r[p] || 1.414)))) + "?" + doc
    }

    // ---- balayage : un doigt ou le stylet, vers la gauche = page suivante
    component Balayage: DragHandler {
        target: null
        property real dx: 0
        property real dy: 0
        onActiveTranslationChanged: if (active) { dx = activeTranslation.x; dy = activeTranslation.y }
        onActiveChanged: {
            if (active) { dx = 0; dy = 0 }
            else if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy)) pres.aller(dx < 0 ? 1 : -1)
        }
    }
    component Avant: Chip { text: "‹"; enabled: pres.page > 0; Accessible.name: "Page précédente"; onClicked: pres.aller(-1) }
    component Apres: Chip { text: "›"; enabled: pres.page < pres.total - 1; Accessible.name: "Page suivante"; onClicked: pres.aller(1) }
    component Noir: Chip { text: "Écran noir"; active: pres.noir; onClicked: pres.basculerNoir() }

    Rectangle { anchors.fill: parent; color: Theme.bg }

    // ================================================================ un seul écran
    Loader {
        anchors.fill: parent
        active: !pres.surExterne
        sourceComponent: Item {
            id: seul
            property bool commandes: false
            function montrer(oui) { commandes = oui; if (oui) cacher.restart(); else cacher.stop() }
            Timer { id: cacher; interval: 3500; onTriggered: if (panneau.sous) restart(); else seul.commandes = false }
            Diapo { objectName: "diapo"; anchors.fill: parent; page: pres.page; total: pres.total; noir: pres.noir; adresse: pres.adresse }
            HoverHandler { cursorShape: seul.commandes ? Qt.ArrowCursor : Qt.BlankCursor }
            Balayage {}
            TapHandler {
                gesturePolicy: TapHandler.ReleaseWithinBounds
                onTapped: pres.noir ? pres.basculerNoir() : seul.montrer(!seul.commandes)
            }
            Glass {
                id: panneau
                objectName: "commandesPresentation"
                readonly property bool sous: survol.hovered
                visible: seul.commandes
                anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 20 }
                width: rang.implicitWidth + 24; height: rang.implicitHeight + 24
                HoverHandler { id: survol }
                TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: cacher.restart() }
                RowLayout {
                    id: rang
                    anchors.centerIn: parent
                    spacing: 8
                    Avant { onClicked: cacher.restart() }
                    Text {
                        textFormat: Text.PlainText
                        text: (pres.page + 1) + " / " + pres.total
                        color: Theme.ink; font.family: Theme.text; font.pixelSize: Theme.sizeBody; font.features: { "tnum": 1 }
                        horizontalAlignment: Text.AlignHCenter; Layout.minimumWidth: 72
                    }
                    Apres { onClicked: cacher.restart() }
                    Noir { onClicked: seul.montrer(false) }
                    Chip { text: "Terminer"; onClicked: pres.finir() }
                }
            }
        }
    }

    // ================================================================ écran externe : la page seule
    Loader {
        active: pres.projete
        sourceComponent: Window {
            objectName: "projection"
            transientParent: null
            screen: pres.ecran
            // Qt choisit l'écran d'après la place de la fenêtre : sans elle, la projection s'ouvrait sur le PC (vu sous KWin)
            x: pres.ecran.virtualX; y: pres.ecran.virtualY; width: pres.ecran.width; height: pres.ecran.height
            title: "Présentation — SMOKY VISIONNEUSE"
            color: Theme.bg
            visibility: Window.FullScreen
            onClosing: (e) => { e.accepted = false; pres.finir() }
            Item {
                anchors.fill: parent
                Diapo { objectName: "diapo"; anchors.fill: parent; page: pres.page; total: pres.total; noir: pres.noir; adresse: pres.adresse }
                HoverHandler { cursorShape: Qt.BlankCursor }
                Balayage {}
            }
        }
    }

    // ================================================================ écran externe : le PC
    Loader {
        anchors.fill: parent
        active: pres.surExterne
        sourceComponent: Item {
            id: pc
            objectName: "vuePresentateur"
            readonly property bool haut: width < height * 1.1            // tablette en portrait : l'un sous l'autre
            property int minutes: 0
            property date heure: new Date()
            property double debut: Date.now()
            // un réveil par minute, à la minute de la montre
            Timer {
                objectName: "minute"; running: true
                interval: 60000 - Date.now() % 60000 + 50
                onTriggered: { pc.heure = new Date(); pc.minutes = Math.floor((Date.now() - pc.debut) / 60000); interval = 60000 - Date.now() % 60000 + 50; restart() }
            }
            Balayage {}
            GridLayout {
                anchors.fill: parent; anchors.margins: 20
                columns: pc.haut ? 1 : 2
                columnSpacing: 20; rowSpacing: 16
                ColumnLayout {
                    Layout.fillWidth: true; Layout.fillHeight: true
                    Layout.preferredWidth: 2; Layout.preferredHeight: 3
                    spacing: 8
                    Caption { text: "Page " + (pres.page + 1) + " sur " + pres.total }
                    Diapo { objectName: "enCours"; Layout.fillWidth: true; Layout.fillHeight: true; page: pres.page; total: pres.total; adresse: pres.adresse; opacity: pres.noir ? 0.35 : 1 }
                }
                ColumnLayout {
                    Layout.fillWidth: true; Layout.fillHeight: true
                    Layout.preferredWidth: 1; Layout.preferredHeight: 2
                    spacing: 12
                    Caption { text: pres.page < pres.total - 1 ? "Suivante" : "Dernière page" }
                    Image {
                        objectName: "suivante"
                        Layout.fillWidth: true; Layout.fillHeight: true
                        fillMode: Image.PreserveAspectFit; mipmap: true; asynchronous: true
                        source: pres.page < pres.total - 1 ? pres.adresse(pres.page + 1) : ""
                    }
                    Text {
                        textFormat: Text.PlainText
                        objectName: "etatProjection"
                        visible: text !== ""
                        Layout.fillWidth: true
                        text: !pres.projete ? "Écran externe débranché : la page y revient dès qu'il est rebranché." : pres.noir ? "Écran noir : la page est cachée." : ""
                        color: Theme.emberSoft; font.family: Theme.text; font.pixelSize: Theme.sizeBody; wrapMode: Text.WordWrap
                    }
                    RowLayout {
                        spacing: 12
                        StatTile { objectName: "ecoule"; Layout.fillWidth: true; large: true; label: "Temps écoulé"; value: pc.minutes < 60 ? pc.minutes + " min" : Math.floor(pc.minutes / 60) + " h " + String(pc.minutes % 60).padStart(2, "0") }
                        StatTile { Layout.fillWidth: true; large: true; label: "Heure"; value: pc.heure.getHours() + " h " + String(pc.heure.getMinutes()).padStart(2, "0") }
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        Avant { width: 88 }
                        Apres { width: 88 }
                        Noir {}
                        Chip { text: "Terminer"; onClicked: pres.finir() }
                    }
                }
            }
        }
    }
}
