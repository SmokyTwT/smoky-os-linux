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
    onLectureChanged: diapoArmer()
    onIsPdfChanged: if (isPdf) { diapoArreter(); chrome = true } else presArreter()     // un PDF n'a pas de toucher pour rappeler la barre
    onClosing: { diapoArreter(); presArreter(); pages.retenir(); viewer.enregistrerPositions(); viewer.garderEcranEveille(false) }

    // ---- écran gardé éveillé : diaporama, présentation, PDF lu en plein écran. Celui-ci est rendu si une autre fenêtre
    //      (ou le verrouillage) prend la main, et après une heure sans tourner de page : une tablette oubliée s'éteint.
    readonly property bool lectureEntiere: isPdf && viewer.pageCount > 0 && pleinEcran && !enArrierePlan
    readonly property bool eveil: lecture || presentation || (lectureEntiere && !oublie)
    property bool oublie: false
    onEveilChanged: viewer.garderEcranEveille(eveil)
    onLectureEntiereChanged: vivant()
    function vivant() { oublie = false; if (lectureEntiere) oubliTimer.restart(); else oubliTimer.stop() }
    Timer { id: oubliTimer; objectName: "oubliTimer"; interval: 3600000; onTriggered: win.oublie = true }

    // ---- présentation d'un PDF, une page entière à la fois (Presentation.qml), ici ou sur un écran externe
    property bool presentation: false
    property bool surExterne: false
    property bool ecranNoir: false
    property int pagePresentee: 0
    property int pageDepart: 0
    property var ecrans: Qt.application.screens
    readonly property var ecranPC: ecranParmi(ecrans, e => interne(e))
    // en copie d'écran, les deux sont au même endroit : le vidéoprojecteur montrerait la vue du PC, rien n'est proposé
    readonly property var ecranExterne: ecranPC === null ? null
        : ecranParmi(ecrans, e => !interne(e) && (e.virtualX !== ecranPC.virtualX || e.virtualY !== ecranPC.virtualY))
    function interne(e) { return /^(eDP|LVDS|DSI)/.test(e.name) }
    function ecranParmi(liste, accepte) {
        for (let i = 0; i < liste.length; i++) if (accepte(liste[i])) return liste[i]
        return null
    }
    function presDemarrer(externe) {
        if (!isPdf || viewer.pageCount < 1 || presentation) return
        pages.figer()
        pleinEcranAvant = pleinEcran
        pageDepart = pagePresentee = pages.current - 1
        ecranNoir = false
        surExterne = externe && ecranExterne !== null
        if (surExterne && contentItem.Screen.name !== ecranPC.name) {      // la fenêtre était sur le vidéoprojecteur
            if (pleinEcran) showNormal()
            screen = ecranPC
        }
        presentation = true
        mettrePleinEcran(true)
    }
    function presArreter() {
        if (!presentation) return
        presentation = false
        if (pagePresentee !== pageDepart) { pages.haut = { i: pagePresentee, x: 0, y: 0 }; pages.placer(pages.haut, 0, 0) }
        mettrePleinEcran(pleinEcranAvant)
    }
    function presAller(p) { ecranNoir = false; pagePresentee = Math.max(0, Math.min(viewer.pageCount - 1, p)) }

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
        if (presentation) { presAller(pagePresentee + dx + dy); return }
        if (isPdf) {
            if (dy !== 0) defilerPdf(dy * 80)
            else if (pages.contentWidth > pages.width + 1) pages.deplacer(dx * 80, 0)
            else if (dx > 0) viewer.next(); else viewer.prev()
        } else if (photo.agrandie) photo.deplacer(dx * photo.width * 0.15, dy * photo.height * 0.15)
        else if (dx > 0) viewer.next()
        else if (dx < 0) viewer.prev()
    }
    function voisine(pas) { if (presentation) presAller(pagePresentee + pas); else if (isPdf) defilerPdf(pas * pages.height * 0.9); else if (pas > 0) viewer.next(); else viewer.prev() }
    function defilerPdf(dy) { pages.figer(); pages.deplacer(0, dy) }
    function pivoter(quarts) { photo.animerRotation = true; viewer.rotateBy(quarts); photo.animerRotation = false }

    // « ApplicationShortcut » : la télécommande marche aussi quand la fenêtre projetée a la main
    Shortcut { context: Qt.ApplicationShortcut; sequence: "Right"; onActivated: win.fleche(1, 0) }
    Shortcut { context: Qt.ApplicationShortcut; sequence: "Left"; onActivated: win.fleche(-1, 0) }
    Shortcut { context: Qt.ApplicationShortcut; sequence: "Down"; enabled: win.isPdf || photo.agrandie; onActivated: win.fleche(0, 1) }
    Shortcut { context: Qt.ApplicationShortcut; sequence: "Up"; enabled: win.isPdf || photo.agrandie; onActivated: win.fleche(0, -1) }
    Shortcut { context: Qt.ApplicationShortcut; sequence: "PgDown"; onActivated: win.voisine(1) }
    Shortcut { context: Qt.ApplicationShortcut; sequences: ["PgUp", "Backspace"]; onActivated: win.voisine(-1) }
    Shortcut {
        context: Qt.ApplicationShortcut
        sequence: "Space"; enabled: !win.focusBarre
        onActivated: win.lecture ? win.diapoPause() : win.diaporama === "pause" ? win.diapoReprendre() : win.voisine(1)
    }
    Shortcut { context: Qt.ApplicationShortcut; sequence: "Home"; enabled: win.isPdf; onActivated: win.presentation ? win.presAller(0) : pages.positionViewAtBeginning() }
    Shortcut { context: Qt.ApplicationShortcut; sequence: "End"; enabled: win.isPdf; onActivated: win.presentation ? win.presAller(viewer.pageCount - 1) : pages.positionViewAtEnd() }
    Shortcut { enabled: !win.presentation; sequences: [StandardKey.ZoomIn, "+", "="]; onActivated: win.isPdf ? win.zoomPdf(1.2) : photo.zoomBy(1.4) }
    Shortcut { enabled: !win.presentation; sequences: [StandardKey.ZoomOut, "-"]; onActivated: win.isPdf ? win.zoomPdf(1 / 1.2) : photo.zoomBy(1 / 1.4) }
    Shortcut { enabled: !win.presentation; sequences: ["0", "Ctrl+0"]; onActivated: { const v = win.isPdf ? pages : photo; v.animerVers(1, v.width / 2, v.height / 2) } }
    Shortcut { sequence: "R"; enabled: !win.isPdf; onActivated: win.pivoter(1) }
    Shortcut { sequence: "Shift+R"; enabled: !win.isPdf; onActivated: win.pivoter(-1) }
    Shortcut {
        context: Qt.ApplicationShortcut; sequences: ["F5", "Shift+F5"]
        onActivated: win.presentation ? win.presArreter() : win.isPdf ? win.presDemarrer(true)
                     : win.diaporama === "" ? win.diapoDemarrer() : win.diapoArreter()
    }
    // écran noir : une télécommande envoie la touche « . » d'un clavier américain, qui écrit « : » en français
    Shortcut { context: Qt.ApplicationShortcut; enabled: win.presentation; sequences: ["B", ".", ":"]; onActivated: win.ecranNoir = !win.ecranNoir }
    Shortcut { enabled: !win.presentation; sequence: "F11"; onActivated: win.mettrePleinEcran(!win.pleinEcran) }
    Shortcut {                                 // du plus récent au plus général : rien ne se ferme par surprise
        context: Qt.ApplicationShortcut; sequence: "Escape"
        onActivated: {
            if (win.presentation) win.presArreter()
            else if (corbeille.armed) corbeille.armed = false
            else if (win.diaporama !== "") win.diapoArreter()
            else if (win.pleinEcran) win.mettrePleinEcran(false)
            else Qt.quit()
        }
    }

    function zoomPdf(f) { pages.zoomAu(f, pages.width / 2, pages.height / 2) }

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
        objectName: "pagesPdf"
        visible: win.isPdf
        enabled: !win.presentation
        anchors.fill: parent
        anchors.topMargin: win.chrome ? bar.height + 8 : 0
        Behavior on anchors.topMargin { NumberAnimation { duration: Theme.fast } }
        clip: true
        spacing: 14
        model: win.isPdf ? viewer.pageCount : 0
        cacheBuffer: Math.max(0, height * 2)
        contentWidth: Math.max(width, pageW + 32)
        flickableDirection: Flickable.AutoFlickIfNeeded
        interactive: !contact.active     // au doigt, Flickable garderait le contact : impossible de pincer après avoir glissé
        readonly property real pageW: Math.min(width - 32, 1100) * win.pdfZoom
        readonly property int current: Math.min(viewer.pageCount, Math.max(1, indexAt(width / 2, contentY + height / 3) + 1))
        header: Item { height: 16 }
        footer: Item { height: 40 }

        // ---- repère : { i: page, x, y: fractions de cette page } sous le point (px, py) de la vue. « placer » le
        //      ramène à cet endroit. En fraction de page, il reste juste quand le zoom ou la fenêtre change.
        function repere(px, py) {
            let i = -1
            for (const d of [0, spacing, -spacing]) if (i < 0) i = indexAt(width / 2, contentY + py + d)
            if (i < 0) i = contentY + py < height ? 0 : count - 1          // au-dessus de la première page, sous la dernière
            const p = itemAtIndex(i)
            if (!p) return null
            return { i: i, x: (contentX + px - p.marge) / pageW, y: (contentY + py - p.y) / p.height }
        }
        function placer(r, px, py) {
            if (!r || count === 0) return
            forceLayout()
            if (!itemAtIndex(r.i)) positionViewAtIndex(r.i, ListView.Beginning)
            const p = itemAtIndex(r.i)
            if (!p) return
            contentX = borneX(p.marge + r.x * pageW - px)
            contentY = borneY(p.y + r.y * p.height - py)
        }
        function borneX(x) { return Math.max(0, Math.min(contentWidth - width, x)) }
        function borneY(y) { return Math.max(originY, Math.min(originY + contentHeight - height, y)) }
        function figer() { cancelFlick(); animZoomPdf.stop() }
        function deplacer(dx, dy) { contentX = borneX(contentX + dx); contentY = borneY(contentY + dy) }

        // ---- zoom ancré, comme pour les photos
        function zoomer(echelle, r, px, py) {
            enPlace = true
            win.pdfZoom = Math.max(0.5, Math.min(4, echelle))
            placer(r, px, py)
            enPlace = false
            haut = repere(0, 0)
        }
        function zoomAu(f, px, py) { figer(); zoomer(win.pdfZoom * f, repere(px, py), px, py) }
        property real echelleAnimee: 1
        property var ancreAnimee: null
        property point doigtAnime
        onEchelleAnimeeChanged: if (animZoomPdf.running) zoomer(echelleAnimee, ancreAnimee, doigtAnime.x, doigtAnime.y)
        NumberAnimation {
            id: animZoomPdf
            target: pages; property: "echelleAnimee"; duration: Theme.base; easing.type: Easing.OutCubic
        }
        function animerVers(echelle, px, py) {
            figer()
            ancreAnimee = repere(px, py); doigtAnime = Qt.point(px, py)
            animZoomPdf.from = win.pdfZoom; animZoomPdf.to = echelle
            animZoomPdf.start()
        }

        // ---- fenêtre redimensionnée, tablette pivotée : la même ligne reste en haut
        property var haut: null                   // repère du haut de la vue
        property bool enPlace: false              // la mise en page change : les défilements de la liste ne comptent pas
        onPageWChanged: {
            netteTimer.restart()
            if (enPlace || !win.isPdf) return
            enPlace = true
            Qt.callLater(replacer)                // une fois toutes les pages à leur nouvelle taille
        }
        function replacer() { placer(haut, 0, 0); enPlace = false }
        onContentYChanged: if (!enPlace && win.isPdf) { haut = repere(0, 0); positionTimer.restart() }

        // ---- reprise : page et hauteur dans la page, notées après 3 s sans mouvement, au changement de fichier et
        //      à la fermeture (~/.local/state/smoky, jamais dans le PDF)
        property int doc: 0
        function ouvrir() {
            if (doc === viewer.docId) return      // photo pivotée : même document
            doc = viewer.docId
            figer()
            if (!win.isPdf || count === 0) return
            const p = viewer.positionPdf()
            win.pdfZoom = 1
            enPlace = true
            forceLayout()
            positionViewAtBeginning()
            contentX = 0
            if (p.length === 2) {
                placer({ i: p[0], x: 0, y: p[1] }, 0, 0)
                if (p[0] > 0) viewer.say("Reprise à la page " + (p[0] + 1))
            }
            enPlace = false
            haut = repere(0, 0)
        }
        function retenir() { if (win.isPdf && doc === viewer.docId && haut) viewer.noterPositionPdf(haut.i, haut.y) }
        Timer { id: positionTimer; objectName: "positionTimer"; interval: 3000; onTriggered: { win.vivant(); pages.retenir(); viewer.enregistrerPositions() } }
        Connections {
            target: viewer
            function onAvantChangement() { if (win.isPdf) { pages.retenir(); positionTimer.restart() } }
            function onChanged() { Qt.callLater(pages.ouvrir) }
        }
        Component.onCompleted: { largeurNette = pageW; ouvrir() }

        // ---- netteté : les pages s'étirent pendant le geste et sont redessinées à la taille de l'écran une fois
        //      qu'il est fini. Jusqu'à PAGE_MAX pixels de large, la page entière ; au-delà, des carreaux de CARREAU
        //      pixels, seulement là où on regarde (page entière à 400 % sur le Z13 : 171 Mo ; carreaux visibles : 50 Mo).
        readonly property int pageMax: 1600
        readonly property int carreau: 1024
        property real largeurNette: 0             // largeur (logique) pour laquelle les pages sont dessinées
        readonly property int pixels: Math.round(largeurNette * Screen.devicePixelRatio)
        readonly property bool nette: largeurNette === pageW
        Timer {
            id: netteTimer; interval: 200
            onTriggered: if (pincement.active || animZoomPdf.running) restart(); else pages.largeurNette = pages.pageW
        }
        delegate: Item {
            id: feuille
            required property int index
            readonly property real marge: Math.max(16, (width - pages.pageW) / 2)
            width: pages.width
            height: pages.pageW * (viewer.pageRatios[index] || 1.414)
            Rectangle {
                x: feuille.marge
                width: pages.pageW
                height: parent.height
                color: "white"
                radius: 4
                Image {
                    id: entiere
                    anchors.fill: parent
                    source: pages.pixels > 0 && !win.presentation ? "image://pdf/" + feuille.index + "/" + Math.min(pages.pixels, pages.pageMax) + "?" + pages.doc : ""
                    asynchronous: true
                    retainWhileLoading: true       // l'ancien dessin reste jusqu'au nouveau : pas d'éclair blanc
                    cache: false
                    BusyIndicator { anchors.centerIn: parent; running: parent.status === Image.Loading && parent.implicitWidth === 0; visible: running }
                }
                Repeater {
                    id: carreaux
                    readonly property int hauteur: Math.round(pages.pixels * feuille.height / pages.pageW)
                    readonly property int colonnes: Math.ceil(pages.pixels / pages.carreau)
                    model: pages.pixels > pages.pageMax ? colonnes * Math.ceil(hauteur / pages.carreau) : 0
                    Image {
                        required property int index
                        readonly property int px: index % carreaux.colonnes * pages.carreau
                        readonly property int py: Math.floor(index / carreaux.colonnes) * pages.carreau
                        readonly property int pl: Math.min(pages.carreau, pages.pixels - px)
                        readonly property int ph: Math.min(pages.carreau, carreaux.hauteur - py)
                        readonly property real k: pages.pageW / pages.pixels      // suit le geste
                        readonly property real vx: feuille.marge + x - pages.contentX
                        readonly property real vy: feuille.y + y - pages.contentY
                        readonly property bool proche: vx < pages.width + 100 && vx + width > -100
                                                       && vy < pages.height + 200 && vy + height > -200
                        property bool charge: false
                        x: px * k; y: py * k; width: pl * k; height: ph * k
                        // pendant un geste, rien de nouveau n'est dessiné : ce serait à refaire à la fin
                        source: proche && !win.presentation && (pages.nette || charge)
                                ? "image://pdf/" + feuille.index + "/" + pages.pixels + "/" + [px, py, pl, ph].join(",") + "?" + pages.doc : ""
                        onStatusChanged: charge = status === Image.Ready
                        asynchronous: true
                        cache: false
                    }
                }
            }
        }

        // ---- gestes. Positions lues dans la scène, ramenées à la vue (qui commence sous la barre).
        PointHandler { id: contact; acceptedDevices: PointerDevice.TouchScreen }
        PinchHandler {
            id: pincement
            target: null
            property real depart: 1
            property var prise: null              // point de la page tenu entre les deux doigts
            function centre() { return pages.mapFromItem(null, centroid.scenePosition) }
            function suivre() {
                if (!active) return
                const c = centre()
                pages.zoomer(depart * activeScale, prise, c.x, c.y)
            }
            onActiveChanged: if (active) {
                pages.figer()
                const c = centre()
                depart = win.pdfZoom
                prise = pages.repere(c.x, c.y)
            }
            onActiveScaleChanged: suivre()
            onCentroidChanged: suivre()           // deux doigts qui se déplacent ensemble : la page suit
        }
        TapHandler {
            onDoubleTapped: (p) => {
                const c = pages.mapFromItem(null, p.scenePosition)
                pages.animerVers(win.pdfZoom > 1.05 ? 1 : 1.8, c.x, c.y)
            }
        }
        DragHandler {
            id: glisser
            acceptedDevices: PointerDevice.TouchScreen      // souris, stylet et pavé tactile : la liste s'en charge
            target: null
            xAxis.enabled: pages.contentWidth > pages.width + 1
            property point dernier                // translation précédente ; prise au seuil du geste : pas de saut
            property point vitesse
            property double instant: 0
            onActiveChanged: if (active) dernier = Qt.point(activeTranslation.x, activeTranslation.y)
            onActiveTranslationChanged: {
                if (!active) return
                const t = activeTranslation
                pages.deplacer(dernier.x - t.x, dernier.y - t.y)
                dernier = Qt.point(t.x, t.y)
                vitesse = Qt.point(centroid.velocity.x, centroid.velocity.y)
                instant = Date.now()
            }
            onGrabChanged: (transition, point) => {       // doigt levé en plein mouvement : élan de la liste
                if (transition === PointerDevice.UngrabExclusive && point.state === EventPoint.Released && Date.now() - instant < 60)
                    pages.flick(xAxis.enabled ? vitesse.x : 0, vitesse.y)
            }
        }
        WheelHandler {
            acceptedModifiers: Qt.ControlModifier
            onWheel: (ev) => {
                const c = pages.mapFromItem(null, point.scenePosition)
                pages.zoomAu(Math.pow(1.15, ev.angleDelta.y / 120), c.x, c.y)
            }
        }
        ScrollBar.vertical: ScrollBar {}
    }

    // ================================================================ barre du haut
    Rectangle {
        id: bar
        Regard { id: regard }
        anchors.left: parent.left; anchors.right: parent.right
        height: Math.max(64, grille.implicitHeight + 20)
        y: win.chrome ? 0 : -height
        enabled: !win.presentation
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
                    onAccepted: { var n = parseInt(text); if (n >= 1 && n <= viewer.pageCount) { pages.figer(); pages.positionViewAtIndex(n - 1, ListView.Beginning) }; text = "" }
                }
                Chip {
                    objectName: "boutonPresenter"
                    visible: win.isPdf && viewer.pageCount > 0
                    text: win.ecranExterne ? "Présenter sur l'écran externe" : "Présenter"
                    onClicked: win.presDemarrer(true)
                }
                Chip { visible: win.isPdf && viewer.pageCount > 0 && win.ecranExterne !== null; text: "Présenter ici"; onClicked: win.presDemarrer(false) }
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
                Chip { objectName: "boutonClaude"; visible: regard.branche; text: "✦ Claude"; onClicked: regard.ouvrir(); Accessible.name: "Demander à Claude" }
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

    Loader {
        anchors.fill: parent
        active: win.presentation
        focus: active
        onLoaded: item.forceActiveFocus()
        sourceComponent: Presentation {
            page: win.pagePresentee; total: viewer.pageCount; noir: win.ecranNoir
            surExterne: win.surExterne; ecran: win.ecranExterne
            onAller: (pas) => win.presAller(win.pagePresentee + pas)
            onBasculerNoir: win.ecranNoir = !win.ecranNoir
            onFinir: Qt.callLater(win.presArreter)           // jamais détruit depuis son propre bouton
        }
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
