// SMOKY VISIONNEUSE — photos et PDF, au doigt (fond noir, barres qui s'effacent au toucher)
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Smoky

ApplicationWindow {
    id: win
    width: 1200
    height: 820
    minimumWidth: 560
    minimumHeight: 420
    visible: true
    title: (viewer.name || "SMOKY VISIONNEUSE") + " — SMOKY VISIONNEUSE"
    color: Theme.bg                            // noir profond de la charte (plus de couleur en dur, v0.97)

    property bool chrome: true                 // barres visibles
    property real pdfZoom: 1.0
    readonly property bool isPdf: viewer.kind === "pdf"

    function toggleChrome() { chrome = !chrome; hideTimer.stop() }
    Timer { id: hideTimer; interval: 3500; onTriggered: if (!win.isPdf) win.chrome = false }
    Component.onCompleted: hideTimer.start()

    Shortcut { sequences: ["Right", "Space", "PgDown"]; enabled: !win.isPdf; onActivated: viewer.next() }
    Shortcut { sequences: ["Left", "Backspace", "PgUp"]; enabled: !win.isPdf; onActivated: viewer.prev() }
    Shortcut { sequences: [StandardKey.ZoomIn]; onActivated: win.isPdf ? win.zoomPdf(1.2) : photo.zoomBy(1.4) }
    Shortcut { sequences: [StandardKey.ZoomOut]; onActivated: win.isPdf ? win.zoomPdf(1 / 1.2) : photo.zoomBy(1 / 1.4) }
    Shortcut { sequence: "R"; enabled: !win.isPdf; onActivated: viewer.rotate() }
    Shortcut { sequence: "F11"; onActivated: win.visibility === Window.FullScreen ? win.showNormal() : win.showFullScreen() }
    Shortcut { sequence: "Escape"; onActivated: win.visibility === Window.FullScreen ? win.showNormal() : Qt.quit() }

    function zoomPdf(f) { pdfZoom = Math.max(0.5, Math.min(4, pdfZoom * f)) }

    // ================================================================ photo
    Flickable {
        id: photo
        objectName: "vuePhoto"
        visible: !win.isPdf
        anchors.fill: parent
        contentWidth: Math.max(width, img.paintedW * scaleF)
        contentHeight: Math.max(height, img.paintedH * scaleF)
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        interactive: scaleF > 1.01
        property real scaleF: 1.0
        function zoomBy(f) { scaleF = Math.max(1, Math.min(8, scaleF * f)) }
        function reset() { scaleF = 1; contentX = 0; contentY = 0 }
        Connections { target: viewer; function onChanged() { photo.reset() } }

        // Photo décodée en fond par app.py (image://photo), orientée selon l'EXIF et réduite à l'écran (v1.13).
        // Deux étages : « base » à la taille de l'écran, puis « detail » plus fin quand on zoome (palier 2, 4 ou 8),
        // chargé une fois le geste fini et libéré au retour à 1. Le grand côté de l'écran sert de carré :
        // pivoter la tablette ne redécode rien.
        readonly property real coteEcran: Math.max(Screen.width, Screen.height) * Screen.devicePixelRatio
        readonly property real palierVoulu: scaleF <= 1.01 ? 1 : Math.min(8, Math.pow(2, Math.ceil(Math.log(scaleF) / Math.LN2 - 0.001)))
        property real palier: 1
        onPalierVouluChanged: if (palierVoulu < palier) palier = palierVoulu; else palierTimer.restart()
        Timer { id: palierTimer; interval: 300; onTriggered: if (!pinch.active) photo.palier = photo.palierVoulu; else restart() }

        Item {
            id: img
            objectName: "photo"
            readonly property bool sideways: viewer.rotation % 180 !== 0
            readonly property real natW: Math.max(1, viewer.photoWidth)
            readonly property real natH: Math.max(1, viewer.photoHeight)
            readonly property real fit: Math.min(photo.width / (sideways ? natH : natW),
                                                 photo.height / (sideways ? natW : natH), 4)
            readonly property real paintedW: (sideways ? natH : natW) * fit
            readonly property real paintedH: (sideways ? natW : natH) * fit
            visible: viewer.photoWidth > 0
            width: (sideways ? paintedH : paintedW) * photo.scaleF
            height: (sideways ? paintedW : paintedH) * photo.scaleF
            x: (photo.contentWidth - width) / 2
            y: (photo.contentHeight - height) / 2
            rotation: viewer.rotation
            Behavior on rotation { RotationAnimation { duration: Theme.base; direction: RotationAnimation.Clockwise } }

            Image {
                id: base
                objectName: "photoBase"
                anchors.fill: parent
                source: !win.isPdf && viewer.docId > 0 ? viewer.sourcePhoto(photo.coteEcran, 1) : ""
                asynchronous: true
                autoTransform: false              // l'orientation EXIF est déjà appliquée au décodage
                smooth: true
                mipmap: true
                onStatusChanged: if (status === Image.Error) viewer.photoIllisible()
            }
            Image {
                id: detail
                objectName: "photoDetail"
                anchors.fill: parent
                readonly property string voulue: !win.isPdf && photo.palier > 1 && viewer.docId > 0
                                                 ? viewer.sourcePhoto(photo.coteEcran, photo.palier) : ""
                source: voulue !== base.source.toString() ? voulue : ""
                visible: status === Image.Ready
                asynchronous: true
                cache: false                      // libéré dès qu'on revient à la vue entière
                autoTransform: false
                smooth: true
            }
        }
        PinchHandler {
            id: pinch
            target: null
            property real start: 1
            onActiveChanged: if (active) start = photo.scaleF
            onActiveScaleChanged: photo.scaleF = Math.max(1, Math.min(8, start * activeScale))
        }
        TapHandler {
            onTapped: win.toggleChrome()
            onDoubleTapped: photo.scaleF > 1.01 ? photo.reset() : photo.zoomBy(2.5)
        }
        // glisser vers la gauche / la droite (sans zoom) = photo suivante / précédente
        DragHandler {
            enabled: photo.scaleF <= 1.01
            target: null
            xAxis.enabled: true; yAxis.enabled: false
            onActiveChanged: if (!active) {
                if (centroid.position.x - centroid.pressPosition.x < -80) viewer.next()
                else if (centroid.position.x - centroid.pressPosition.x > 80) viewer.prev()
            }
        }
        WheelHandler { onWheel: (ev) => photo.zoomBy(ev.angleDelta.y > 0 ? 1.15 : 1 / 1.15) }
    }

    // ================================================================ PDF
    ListView {
        id: pages
        visible: win.isPdf
        anchors.fill: parent
        anchors.topMargin: win.chrome ? bar.height + 8 : 0
        Behavior on anchors.topMargin { NumberAnimation { duration: Theme.fast } }
        clip: true
        spacing: 14
        model: win.isPdf ? viewer.pageCount : 0
        cacheBuffer: Math.max(0, height * 2)
        contentWidth: Math.max(width, pageW + 32)
        flickableDirection: Flickable.AutoFlickIfNeeded
        readonly property real pageW: Math.min(width - 32, 1100) * win.pdfZoom
        readonly property int current: Math.min(viewer.pageCount, Math.max(1, indexAt(width / 2, contentY + height / 3) + 1))
        header: Item { height: 16 }
        footer: Item { height: 40 }
        delegate: Item {
            required property int index
            width: pages.width
            height: pages.pageW * (viewer.pageRatios[index] || 1.414)
            Rectangle {
                x: Math.max(16, (parent.width - width) / 2)
                width: pages.pageW
                height: parent.height
                color: "white"
                radius: 4
                Image {
                    anchors.fill: parent
                    // rendu à la taille réelle de l'écran (net), refait quand le zoom change
                    source: "image://pdf/" + index + "/" + Math.round(pages.pageW * Screen.devicePixelRatio) + "?" + viewer.docId
                    asynchronous: true
                    cache: false
                    fillMode: Image.PreserveAspectFit
                    BusyIndicator { anchors.centerIn: parent; running: parent.status === Image.Loading; visible: running }
                }
            }
        }
        PinchHandler {
            target: null
            property real start: 1
            onActiveChanged: if (active) start = win.pdfZoom
            onActiveScaleChanged: win.pdfZoom = Math.max(0.5, Math.min(4, start * activeScale))
        }
        TapHandler { onDoubleTapped: win.pdfZoom = win.pdfZoom > 1.05 ? 1 : 1.8 }
        ScrollBar.vertical: ScrollBar {}
    }

    // ================================================================ barre du haut
    Rectangle {
        id: bar
        anchors.left: parent.left; anchors.right: parent.right
        height: Math.max(64, grille.implicitHeight + 20)
        y: win.chrome ? 0 : -height
        Behavior on y { NumberAnimation { duration: Theme.base; easing.type: Easing.OutCubic } }
        color: Theme.alpha(Theme.bar, 0.92)
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.stroke }
        // Fenêtre étroite (560 px, demi-écran avec un PDF) : nom et infos sur une ligne, boutons dessous, qui
        // passent à la ligne s'il le faut (v0.97 : « Plein écran » sortait de la fenêtre, infos coupées à 770 px)
        readonly property real largeurBoutons: {
            var l = 0, n = 0
            for (var i = 0; i < boutons.children.length; i++) {
                var c = boutons.children[i]
                if (c.visible && c.width > 0) { l += c.width; n++ }
            }
            return l + Math.max(0, n - 1) * boutons.spacing
        }
        readonly property bool deuxLignes: largeurBoutons + 300 > width - 32
        GridLayout {
            id: grille
            anchors.left: parent.left; anchors.right: parent.right; anchors.leftMargin: 16; anchors.rightMargin: 16
            anchors.verticalCenter: parent.verticalCenter
            columns: bar.deuxLignes ? 1 : 2
            columnSpacing: 8; rowSpacing: 6
            Column {
                Layout.fillWidth: true
                Text { objectName: "libelleLibre"; width: parent.width; text: viewer.name; color: Theme.ink; font.family: Theme.text; font.weight: Font.DemiBold; font.pixelSize: Theme.sizeTitle; elide: Text.ElideMiddle }
                Text {
                    width: parent.width
                    text: (win.isPdf ? "Page " + pages.current + " / " + viewer.pageCount + " · " : (viewer.total > 1 ? (viewer.index + 1) + " / " + viewer.total + " · " : "")) + viewer.info
                    color: Theme.dim; font.pixelSize: 12; wrapMode: Text.WordWrap
                }
            }
            Flow {
                id: boutons
                Layout.fillWidth: bar.deuxLignes
                Layout.preferredWidth: bar.deuxLignes ? -1 : bar.largeurBoutons
                spacing: 8
                // PDF
                Chip { visible: win.isPdf; text: "−"; onClicked: win.zoomPdf(1 / 1.2); Accessible.name: "Dézoomer" }
                Text { visible: win.isPdf; text: Math.round(win.pdfZoom * 100) + " %"; color: Theme.dim; font.pixelSize: 13; width: 50; height: Theme.touch; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                Chip { visible: win.isPdf; text: "+"; onClicked: win.zoomPdf(1.2); Accessible.name: "Zoomer" }
                Field {
                    visible: win.isPdf
                    width: 110
                    placeholderText: "Aller p."
                    inputMethodHints: Qt.ImhDigitsOnly
                    onAccepted: { var n = parseInt(text); if (n >= 1 && n <= viewer.pageCount) pages.positionViewAtIndex(n - 1, ListView.Beginning); text = "" }
                }
                // photo
                Chip { visible: !win.isPdf && viewer.total > 1; text: "‹"; onClicked: viewer.prev(); Accessible.name: "Précédente" }
                Chip { visible: !win.isPdf && viewer.total > 1; text: "›"; onClicked: viewer.next(); Accessible.name: "Suivante" }
                Chip { visible: !win.isPdf; text: "Pivoter"; onClicked: viewer.rotate() }
                // commun
                Chip { text: "Dossier"; onClicked: viewer.showInFolder() }
                ConfirmButton {
                    text: "Corbeille"
                    confirmText: "Toucher encore"
                    implicitWidth: armed ? 170 : 110
                    onConfirmed: viewer.trash()
                }
                Chip {
                    text: win.visibility === Window.FullScreen ? "Fenêtre" : "Plein écran"
                    onClicked: win.visibility === Window.FullScreen ? win.showNormal() : win.showFullScreen()
                }
            }
        }
        TapHandler { onTapped: hideTimer.restart() }
    }

    // message (erreurs, corbeille) : composant partagé, v1.03 (borné à la fenêtre, 2 lignes au plus)
    Toast {
        id: toast; objectName: "toast"; text: viewer.message
        Connections { target: viewer; function onMessageChanged() { toast.montrer() } }
    }

    // rien d'ouvert
    Text {
        visible: viewer.kind === ""
        anchors.centerIn: parent
        text: "Ouvre une photo ou un PDF depuis SMOKY FICHIERS"
        color: Theme.dim; font.family: Theme.display; font.pixelSize: 20
    }
}
