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

    // focus venu du clavier sur un bouton de la barre : la barre reste (ou revient) à l'écran, Espace est pour lui
    readonly property bool focusBarre: activeFocusItem !== null && activeFocusItem.parent === boutons
                                       && activeFocusItem.visualFocus === true
    onFocusBarreChanged: if (focusBarre) { chrome = true; hideTimer.stop() }
    onChromeChanged: if (!chrome) photo.forceActiveFocus()      // jamais le focus sur un bouton hors de l'écran

    function toggleChrome() { chrome = !chrome; hideTimer.stop() }
    Timer { id: hideTimer; interval: 3500; onTriggered: if (!win.isPdf && !win.focusBarre) win.chrome = false }
    Component.onCompleted: hideTimer.start()

    // plein écran : on revient à la fenêtre telle qu'elle était (agrandie ou non)
    property int visibiliteAvant: Window.Windowed
    readonly property bool pleinEcran: visibility === Window.FullScreen
    function mettrePleinEcran(oui) {
        if (oui === pleinEcran) return
        if (oui) { visibiliteAvant = visibility; showFullScreen() }
        else if (visibiliteAvant === Window.Maximized) showMaximized()
        else showNormal()
    }

    // ---- diaporama : "" (arrêté), "lecture" ou "pause". L'écran n'est gardé éveillé que pendant la lecture, et
    //      un tour complet l'arrête : une tablette oubliée finit par s'éteindre.
    property string diaporama: ""
    readonly property bool lecture: diaporama === "lecture"
    property int dureePhoto: 5000              // temps d'affichage d'une photo, compté une fois qu'elle est décodée
    property int photosRestantes: 0
    property bool pleinEcranAvant: false
    onLectureChanged: { viewer.garderEcranEveille(lecture); diapoArmer() }
    onIsPdfChanged: if (isPdf) diapoArreter()
    onClosing: diapoArreter()

    function diapoDemarrer() {
        if (isPdf || viewer.photoCount < 2) return
        photo.reset()
        pleinEcranAvant = pleinEcran
        photosRestantes = viewer.photoCount - 1
        diaporama = "lecture"
        chrome = false
        mettrePleinEcran(true)
    }
    function diapoPause() {
        if (!lecture) return
        diaporama = "pause"
        hideTimer.stop()
        chrome = true
        viewer.say("Diaporama en pause : toucher la photo pour reprendre")
    }
    function diapoReprendre() { if (diaporama === "pause") { photo.reset(); diaporama = "lecture"; chrome = false } }
    function diapoArreter() {
        if (diaporama === "") return
        diaporama = ""
        chrome = true
        mettrePleinEcran(pleinEcranAvant)
    }
    function diapoArmer() {
        if (lecture && base.status !== Image.Loading) diapoTimer.restart(); else diapoTimer.stop()
    }
    Timer {                                    // un seul coup par photo : rien ne tourne en pause ni à l'arrêt
        id: diapoTimer; objectName: "diapoTimer"
        interval: win.dureePhoto
        onTriggered: {
            if (win.photosRestantes > 0 && viewer.nextPhoto()) { win.photosRestantes--; return }
            win.diapoArreter()
            viewer.say("Diaporama terminé")
        }
    }
    // une autre fenêtre, ou l'écran verrouillé, prend la main : pause (1 s de grâce pour le passage en plein écran)
    property bool enArrierePlan: Qt.application.state !== Qt.ApplicationActive
    onEnArrierePlanChanged: if (enArrierePlan && lecture) grace.restart(); else grace.stop()
    Timer { id: grace; interval: 1000; onTriggered: win.diapoPause() }

    // ---- clavier : flèches = photo voisine, ou déplacement dans l'image (la page) agrandie
    function fleche(dx, dy) {
        if (isPdf) {
            if (dy !== 0) defilerPdf(dy * 80)
            else if (pages.contentWidth > pages.width + 1)
                pages.contentX = Math.max(0, Math.min(pages.contentWidth - pages.width, pages.contentX + dx * 80))
            else if (dx > 0) viewer.next(); else viewer.prev()
        } else if (photo.agrandie) photo.deplacer(dx * photo.width * 0.15, dy * photo.height * 0.15)
        else if (dx > 0) viewer.next()
        else if (dx < 0) viewer.prev()
    }
    function voisine(pas) { if (isPdf) defilerPdf(pas * pages.height * 0.9); else if (pas > 0) viewer.next(); else viewer.prev() }
    function defilerPdf(dy) { pages.cancelFlick(); pages.contentY += dy; pages.returnToBounds() }
    function pivoter(quarts) { photo.animerRotation = true; viewer.rotateBy(quarts); photo.animerRotation = false }

    Shortcut { sequence: "Right"; onActivated: win.fleche(1, 0) }
    Shortcut { sequence: "Left"; onActivated: win.fleche(-1, 0) }
    Shortcut { sequence: "Down"; enabled: win.isPdf || photo.agrandie; onActivated: win.fleche(0, 1) }
    Shortcut { sequence: "Up"; enabled: win.isPdf || photo.agrandie; onActivated: win.fleche(0, -1) }
    Shortcut { sequence: "PgDown"; onActivated: win.voisine(1) }
    Shortcut { sequences: ["PgUp", "Backspace"]; onActivated: win.voisine(-1) }
    Shortcut {
        sequence: "Space"; enabled: !win.focusBarre
        onActivated: win.lecture ? win.diapoPause() : win.diaporama === "pause" ? win.diapoReprendre() : win.voisine(1)
    }
    Shortcut { sequence: "Home"; enabled: win.isPdf; onActivated: pages.positionViewAtBeginning() }
    Shortcut { sequence: "End"; enabled: win.isPdf; onActivated: pages.positionViewAtEnd() }
    Shortcut { sequences: [StandardKey.ZoomIn, "+", "="]; onActivated: win.isPdf ? win.zoomPdf(1.2) : photo.zoomBy(1.4) }
    Shortcut { sequences: [StandardKey.ZoomOut, "-"]; onActivated: win.isPdf ? win.zoomPdf(1 / 1.2) : photo.zoomBy(1 / 1.4) }
    Shortcut { sequences: ["0", "Ctrl+0"]; onActivated: if (win.isPdf) win.pdfZoom = 1; else photo.animerVers(1, photo.width / 2, photo.height / 2) }
    Shortcut { sequence: "R"; enabled: !win.isPdf; onActivated: win.pivoter(1) }
    Shortcut { sequence: "Shift+R"; enabled: !win.isPdf; onActivated: win.pivoter(-1) }
    Shortcut { sequence: "F5"; enabled: !win.isPdf; onActivated: win.diaporama === "" ? win.diapoDemarrer() : win.diapoArreter() }
    Shortcut { sequence: "F11"; onActivated: win.mettrePleinEcran(!win.pleinEcran) }
    Shortcut {                                 // du plus récent au plus général : rien ne se ferme par surprise
        sequence: "Escape"
        onActivated: {
            if (corbeille.armed) corbeille.armed = false
            else if (win.diaporama !== "") win.diapoArreter()
            else if (win.pleinEcran) win.mettrePleinEcran(false)
            else Qt.quit()
        }
    }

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
        interactive: false        // Flickable garderait le doigt pour lui : impossible de pincer après avoir glissé
        property real scaleF: 1.0
        readonly property bool agrandie: scaleF > 1.01
        property bool animerRotation: false       // vrai le temps d'un « Pivoter » : changer de photo ne tourne pas
        property real glisse: 0                   // décalage de la photo entière pendant un balayage

        // Zoom ancré : le point de l'image pris sous (px, py) y reste. « ancre » le repère en fraction de l'image,
        // « placer » le ramène sous le doigt sans jamais découvrir de vide.
        function ancre(px, py) {
            const l = img.paintedW * scaleF, h = img.paintedH * scaleF
            return Qt.point(Math.max(0, Math.min(1, (contentX + px - (contentWidth - l) / 2) / l)),
                            Math.max(0, Math.min(1, (contentY + py - (contentHeight - h) / 2) / h)))
        }
        function placer(echelle, a, px, py) {
            scaleF = Math.max(1, Math.min(8, echelle))
            const l = img.paintedW * scaleF, h = img.paintedH * scaleF
            contentX = Math.max(0, Math.min(contentWidth - width, (contentWidth - l) / 2 + a.x * l - px))
            contentY = Math.max(0, Math.min(contentHeight - height, (contentHeight - h) / 2 + a.y * h - py))
        }
        function figer() { animZoom.stop(); elan.stop() }          // un nouveau geste reprend la main tout de suite
        function deplacer(dx, dy) {
            figer()
            contentX = Math.max(0, Math.min(contentWidth - width, contentX + dx))
            contentY = Math.max(0, Math.min(contentHeight - height, contentY + dy))
        }
        function zoomAu(f, px, py) { figer(); placer(scaleF * f, ancre(px, py), px, py) }
        function zoomBy(f) { zoomAu(f, width / 2, height / 2) }
        function reset() { figer(); scaleF = 1; contentX = 0; contentY = 0 }
        // élan au lâcher : part à la vitesse du doigt et s'arrête au bord
        function lancer(vx, vy) {
            elanX.to = Math.max(0, Math.min(contentWidth - width, contentX - vx * elan.duree / 3000))
            elanY.to = Math.max(0, Math.min(contentHeight - height, contentY - vy * elan.duree / 3000))
            elan.start()
        }
        ParallelAnimation {
            id: elan
            readonly property int duree: 600
            NumberAnimation { id: elanX; target: photo; property: "contentX"; duration: elan.duree; easing.type: Easing.OutCubic }
            NumberAnimation { id: elanY; target: photo; property: "contentY"; duration: elan.duree; easing.type: Easing.OutCubic }
        }
        onWidthChanged: deplacer(0, 0)            // tablette pivotée, fenêtre redimensionnée : pas de vide au bord
        onHeightChanged: deplacer(0, 0)
        property real echelleAnimee: 1
        property point ancreAnimee
        property point doigtAnime
        onEchelleAnimeeChanged: if (animZoom.running) placer(echelleAnimee, ancreAnimee, doigtAnime.x, doigtAnime.y)
        NumberAnimation {
            id: animZoom
            target: photo; property: "echelleAnimee"; duration: Theme.base; easing.type: Easing.OutCubic
        }
        function animerVers(echelle, px, py) {
            figer()
            ancreAnimee = ancre(px, py); doigtAnime = Qt.point(px, py)
            animZoom.from = scaleF; animZoom.to = echelle
            animZoom.start()
        }
        Connections { target: viewer; function onChanged() { photo.reset(); photo.glisse = 0; win.diapoArmer() } }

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
            x: (photo.contentWidth - width) / 2 + photo.glisse
            y: (photo.contentHeight - height) / 2
            rotation: viewer.rotation
            Accessible.role: Accessible.Graphic
            Accessible.name: viewer.name
            Behavior on rotation {
                enabled: photo.animerRotation
                RotationAnimation { duration: Theme.base; direction: RotationAnimation.Shortest }
            }

            Image {
                id: base
                objectName: "photoBase"
                anchors.fill: parent
                source: !win.isPdf && viewer.docId > 0 ? viewer.sourcePhoto(photo.coteEcran, 1) : ""
                asynchronous: true
                autoTransform: false              // l'orientation EXIF est déjà appliquée au décodage
                smooth: true
                mipmap: true
                onStatusChanged: { if (status === Image.Error) viewer.photoIllisible(); win.diapoArmer() }
                opacity: status === Image.Ready ? 1 : 0        // la photo décodée apparaît en fondu, sans clignoter
                Behavior on opacity { enabled: base.status === Image.Ready; NumberAnimation { duration: Theme.fast } }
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
        // Positions lues dans la scène (la vue remplit la fenêtre) : celles du contenu bougent avec lui → tremblement.
        PinchHandler {
            id: pinch
            target: null
            property real depart: 1
            property point prise                  // point de l'image tenu entre les deux doigts
            function suivre() {
                if (active) photo.placer(depart * activeScale, prise, centroid.scenePosition.x, centroid.scenePosition.y)
            }
            onActiveChanged: if (active) {
                win.diapoPause()
                photo.figer()
                photo.glisse = 0
                depart = photo.scaleF
                prise = photo.ancre(centroid.scenePosition.x, centroid.scenePosition.y)
            }
            onActiveScaleChanged: suivre()
            onCentroidChanged: suivre()           // deux doigts qui se déplacent ensemble : l'image suit
        }
        TapHandler {
            id: touche
            property bool pauseFaite: false       // ce toucher vient de mettre le diaporama en pause
            exclusiveSignals: TapHandler.SingleTap | TapHandler.DoubleTap    // un double toucher n'est pas un toucher
            onPressedChanged: if (pressed) { photo.figer(); pauseFaite = win.lecture || (pauseFaite && tapCount > 0); win.diapoPause() }
            onSingleTapped: {
                if (pauseFaite) pauseFaite = false
                else if (win.diaporama === "pause") win.diapoReprendre()
                else win.toggleChrome()
            }
            onDoubleTapped: (p) => photo.animerVers(photo.agrandie ? 1 : 2.5, p.scenePosition.x, p.scenePosition.y)
        }
        // Un doigt. Image agrandie : elle se déplace. Image entière : elle suit le doigt et, au-delà de 80 px
        // (30 px d'un geste vif), laisse la place à la suivante (vers la gauche) ou à la précédente.
        DragHandler {
            id: doigt
            target: null
            xAxis.enabled: photo.agrandie || viewer.total > 1
            yAxis.enabled: photo.agrandie
            property point dernier                // translation précédente ; prise au seuil du geste : pas de saut
            property point vitesse
            property double instant: 0
            onActiveChanged: if (active) {
                retour.stop(); photo.figer()
                dernier = Qt.point(activeTranslation.x, activeTranslation.y)
            }
            onActiveTranslationChanged: {
                if (!active) return
                const t = activeTranslation
                if (photo.agrandie) photo.deplacer(dernier.x - t.x, dernier.y - t.y)
                else photo.glisse += t.x - dernier.x
                dernier = Qt.point(t.x, t.y)
                vitesse = Qt.point(centroid.velocity.x, centroid.velocity.y)
                instant = Date.now()
            }
            onGrabChanged: (transition, point) => {
                if (transition !== PointerDevice.UngrabExclusive && transition !== PointerDevice.CancelGrabExclusive) return
                // doigt levé, et non second doigt posé (un pincement commence)
                const leve = transition === PointerDevice.UngrabExclusive && point.state === EventPoint.Released
                const elance = leve && Date.now() - instant < 60          // levé en plein mouvement
                const seuil = elance && Math.abs(vitesse.x) > 800 && vitesse.x * photo.glisse > 0 ? 30 : 80
                if (photo.agrandie) { if (elance) photo.lancer(vitesse.x, vitesse.y) }
                else if (leve && photo.glisse < -seuil) viewer.next()
                else if (leve && photo.glisse > seuil) viewer.prev()
                if (photo.glisse !== 0) retour.start()        // geste trop court : la photo revient
            }
        }
        NumberAnimation { id: retour; target: photo; property: "glisse"; to: 0; duration: Theme.fast; easing.type: Easing.OutCubic }
        WheelHandler {
            onWheel: (ev) => photo.zoomAu(Math.pow(1.15, ev.angleDelta.y / 120), point.scenePosition.x, point.scenePosition.y)
        }
        HoverHandler { cursorShape: win.lecture ? Qt.BlankCursor : Qt.ArrowCursor }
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
                Text { textFormat: Text.PlainText; objectName: "libelleLibre"; width: parent.width; text: viewer.name; color: Theme.ink; font.family: Theme.text; font.weight: Font.DemiBold; font.pixelSize: Theme.sizeTitle; elide: Text.ElideMiddle }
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
                // fichier voisin, aussi depuis un PDF : un balayage qui tombe sur un cours n'est plus une impasse
                Chip { visible: viewer.total > 1; text: "‹"; onClicked: viewer.prev(); Accessible.name: "Précédente" }
                Chip { visible: viewer.total > 1; text: "›"; onClicked: viewer.next(); Accessible.name: "Suivante" }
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
                Chip { visible: !win.isPdf; text: "Pivoter"; onClicked: win.pivoter(1) }
                Chip {
                    objectName: "boutonDiaporama"
                    visible: !win.isPdf && viewer.photoCount > 1
                    text: win.diaporama === "pause" ? "Reprendre" : "Diaporama"
                    active: win.diaporama === "pause"
                    onClicked: win.diaporama === "pause" ? win.diapoReprendre() : win.diapoDemarrer()
                }
                Chip { objectName: "boutonArreter"; visible: win.diaporama === "pause"; text: "Arrêter"; onClicked: win.diapoArreter() }
                // commun
                Chip { text: "Dossier"; onClicked: viewer.showInFolder() }
                ConfirmButton {
                    id: corbeille
                    text: "Corbeille"
                    confirmText: "Toucher encore"
                    implicitWidth: armed ? 170 : 110
                    onConfirmed: viewer.trash()
                }
                Chip {
                    text: win.pleinEcran ? "Fenêtre" : "Plein écran"
                    onClicked: win.mettrePleinEcran(!win.pleinEcran)
                }
            }
        }
        // prise exclusive : un toucher sur le fond de la barre ne traverse plus jusqu'à la photo (il masquait la barre)
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: if (win.diaporama === "") hideTimer.restart() }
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
