// SMOKY Helper — fenêtre de réglages (charte « Chrome liquide sombre » : noir, verre, accent selon le mode)
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Smoky
import QtQuick.Window

ApplicationWindow {
    id: win
    width: 460
    height: 860
    minimumWidth: 400
    minimumHeight: 600
    visible: true
    title: "SMOKY Helper"
    color: Theme.bg

    readonly property var st: helper.state
    readonly property var hp: st.helper || ({})
    readonly property var bat: st.battery || ({})
    readonly property string mode: st.mode || "—"
    readonly property color accent: mode === "BEAST" ? Theme.ember : mode === "SILENT" ? Theme.glacier : Theme.silver
    readonly property color ink: Theme.ink
    readonly property color dim: Theme.dim
    readonly property bool online: st.mode !== undefined

    // Vrai dès la première image affichée (jamais remis à faux) : la suite de la page se crée alors (v1.17,
    // test tests/helper/test_demarrage.py)
    property bool premiereImage: false
    function creerLaSuite() { premiereImage = true }
    Connections { target: win; enabled: !win.premiereImage; function onFrameSwapped() { Qt.callLater(win.creerLaSuite) } }

    // Focus arrivé au clavier (Tab) : la page défile pour montrer l'élément. Sans effet au toucher et à la souris.
    onActiveFocusItemChanged: Qt.callLater(win.suivreLeFocus)
    function suivreLeFocus() {
        const it = activeFocusItem
        if (!it || it.visualFocus !== true) return
        let f = it.parent
        while (f && f.flickableDirection === undefined) f = f.parent
        if (!f || f.contentHeight <= f.height) return
        const y = it.mapToItem(f.contentItem, 0, 0).y, air = 12
        const voulu = Math.max(y + it.height + air - f.height, Math.min(f.contentY, y - air))
        f.contentY = Math.max(f.originY, Math.min(voulu, f.originY + f.contentHeight - f.height))
    }

    // --ouvrir <carte> (recherche) : la page va jusqu'à la carte, entourée quelques secondes ; rien n'est réglé.
    // Une confirmation en attente (« Débrancher… ») reste à l'écran telle quelle.
    property Item visee: null
    function parmi(racine, test) {
        for (const x of racine.children) { const r = test(x) ? x : parmi(x, test); if (r) return r }
        return null
    }
    function allerALaCarte() {
        const f = page.contentItem
        if (visee) f.contentY = Math.max(0, Math.min(visee.mapToItem(f.contentItem, 0, 0).y - 14, f.contentHeight - f.height))
    }
    Connections {
        target: helper
        function onMontrer(cle) {
            if (win.parmi(win.contentItem, (x) => x.armed === true)) return
            win.creerLaSuite()
            const carte = win.parmi(page.contentItem, (x) => x.cle === cle)
            if (!carte || !carte.visible) { avisCarte.text = "Cette carte n'est pas affichée en ce moment"; avisCarte.montrer(); return }
            win.visee = carte; eteindre.restart()
            Qt.callLater(win.allerALaCarte)
        }
    }
    // cartes tout juste créées ou agrandies : la page prend sa hauteur un peu après
    Connections { target: page.contentItem; enabled: win.visee !== null; function onContentHeightChanged() { Qt.callLater(win.allerALaCarte) } }
    Timer { id: eteindre; interval: 2500; onTriggered: win.visee = null }
    Toast { id: avisCarte }

    // Bouton de la charte, à fond libre : Entrée l'active comme Espace (applis KDE), le lecteur d'écran lit son texte.
    // L'anneau de focus (clavier seulement) se met dans son fond : FocusRing { control: leBouton }
    component Bouton: Button {
        Accessible.role: Accessible.Button
        Accessible.name: contentItem && contentItem.text !== undefined ? contentItem.text : text
        Keys.onReturnPressed: click()
        Keys.onEnterPressed: click()
    }

    // Carte en verre fumé
    component Card: Rectangle {
        default property alias content: inner.data
        property string title: ""
        property string cle: ""         // nom de la carte pour « smoky-helper --ouvrir <carte> »
        Layout.fillWidth: true
        implicitHeight: inner.implicitHeight + 40 + (title ? 22 : 0)
        radius: Theme.radiusLg
        color: Theme.surface
        border.width: win.visee === this ? 2 : 1
        border.color: win.visee === this ? Theme.glacier : Theme.stroke
        Rectangle { // reflet en haut, à l'intérieur des coins arrondis (charte)
            anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: 18; rightMargin: 18; topMargin: 1 }
            height: 1; color: Theme.highlight
        }
        Caption {
            visible: parent.title !== ""
            text: parent.title
            x: 20; y: 18
        }
        ColumnLayout {
            id: inner
            x: 20; y: parent.title ? 42 : 20
            width: parent.width - 40
            spacing: 10
        }
    }

    // Carte écrite dans son propre fichier : elle ne lit ses données qu'une fois à l'écran (aLEcran)
    component CarteAPart: Loader {
        id: aPart
        property string cle: ""
        Layout.fillWidth: true
        Rectangle {
            anchors.fill: parent; z: 1
            visible: win.visee === aPart
            color: "transparent"; radius: Theme.radiusLg
            border.width: 2; border.color: Theme.glacier
        }
        readonly property bool aLEcran: {
            const f = page.contentItem
            // contentY, tailles et y : seulement pour refaire ce calcul quand la page défile ou change
            return f.contentY + f.contentHeight + y + height > 0 && mapToItem(null, 0, 0).y < win.height
        }
    }

    // Boutons segmentés (un seul choix actif)
    // Fenêtre étroite (400 px, demi-écran) : 4 choix passent sur 2 lignes de 2 plutôt que de couper
    // « performances » ou « Silencieux » (audit v0.93) ; au-delà de 104 px par bouton, une seule ligne.
    component Segmented: GridLayout {
        id: seg
        property string titre: ""       // le réglage, pour le lecteur d'écran (« Ventilateurs : Auto, suit le mode »)
        property var options: []        // [{key, label, sub, enabled}]
        property string current: ""
        property bool needsDaemon: true   // false : marche même si smokyd ne répond pas (police, écran)
        signal picked(string key)
        Layout.fillWidth: true
        columns: options.length > 2 && width < options.length * 104 ? 2 : Math.max(1, options.length)
        columnSpacing: 8; rowSpacing: 8
        Repeater {
            // le nombre de choix, pas la liste : elle est recalculée à chaque état de smokyd (toutes les 2 s), et des
            // boutons recréés perdraient le focus du clavier
            model: seg.options.length
            delegate: Bouton {
                id: b
                required property int index
                readonly property var modelData: seg.options[index] || ({})
                readonly property bool active: modelData.key === seg.current
                Layout.fillWidth: true
                Layout.preferredWidth: 1                 // largeurs égales, quel que soit le libellé
                // le texte passe à la ligne au lieu de sortir du bouton (audit v0.93 : « branché en
                // permanence » débordait à 400 px) ; le bouton grandit alors en hauteur
                Layout.preferredHeight: Math.max(modelData.sub ? 58 : Theme.touch, implicitContentHeight + 16)
                leftPadding: 8; rightPadding: 8
                enabled: modelData.enabled !== false && (win.online || !seg.needsDaemon)
                onClicked: seg.picked(modelData.key)
                checked: active                          // lu « coché » par Orca (sans checkable, un clic n'y touche pas)
                Accessible.name: (seg.titre ? seg.titre + " : " : "") + modelData.label + (modelData.sub ? ", " + modelData.sub : "")
                background: Rectangle {
                    radius: Theme.radiusMd
                    color: b.active ? Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.16)
                                    : (b.hovered ? Theme.hover : Theme.raised)
                    border.width: b.active ? 1.5 : 1
                    border.color: b.active ? win.accent : Theme.strokeStrong
                    Behavior on color { ColorAnimation { duration: 180 } }
                    FocusRing { control: b }
                }
                contentItem: Item {
                    implicitHeight: textes.implicitHeight
                    Column {
                        id: textes
                        width: parent.width
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 2
                        Text {
                            width: parent.width; horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.WordWrap; maximumLineCount: 2
                            text: b.modelData.label || ""
                            color: b.enabled ? win.ink : Theme.faint
                            font.pixelSize: 14; font.weight: b.active ? Font.DemiBold : Font.Normal
                        }
                        Text {
                            visible: !!b.modelData.sub
                            width: parent.width; horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.WordWrap; maximumLineCount: 2
                            text: b.modelData.sub || ""
                            color: b.enabled ? win.dim : Theme.faint; font.pixelSize: 12
                        }
                    }
                }
            }
        }
    }

    component Stat: Column {
        property string label
        property string value
        Layout.fillWidth: true
        spacing: 2
        Text { text: parent.label; color: win.dim; font.pixelSize: 12; font.family: Theme.text }
        Text { text: parent.value; color: win.ink; font.pixelSize: 17; font.weight: Font.DemiBold; font.family: Theme.text; font.features: { "tnum": 1 } }
    }

    function fr(x, d) { return Number(x).toFixed(d).replace(".", ",") }
    function hm(m) { return m === null || m === undefined ? "—" : Math.floor(m / 60) + " h " + ("0" + (m % 60)).slice(-2) }
    function has(list, k) { return (list || []).indexOf(k) >= 0 }

    // barre de titre de la charte : nom de l'appli et pastille du mode (glacier SILENT, argent SECTEUR, braise BEAST)
    header: TitleBar {
        title: "Helper"
        Rectangle {
            implicitWidth: pill.implicitWidth + 28; implicitHeight: 28; radius: 14
            color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.12)
            border.color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.55)
            Accessible.name: "Mode " + win.mode
            Behavior on color { ColorAnimation { duration: Theme.slow; easing.type: Easing.BezierSpline; easing.bezierCurve: Theme.easing } }
            Row {
                id: pill
                anchors.centerIn: parent
                spacing: 8
                Rectangle {
                    width: 6; height: 6; radius: 3; color: win.accent
                    anchors.verticalCenter: parent.verticalCenter
                    SequentialAnimation on opacity {
                        // trois battements puis fixe : sans fin, la fenêtre se redessinait en continu pour un point de 6 px
                        running: win.mode === "BEAST"; loops: 3
                        NumberAnimation { to: 0.3; duration: 800 } NumberAnimation { to: 1; duration: 800 }
                    }
                }
                Text { text: win.mode; color: win.ink; font.pixelSize: 11 + 1; font.family: Theme.display; font.letterSpacing: 1.6; font.weight: Font.Medium }
            }
        }
    }

    // Résultat d'une sauvegarde ou d'une restauration (les erreurs restent dans leur carte)
    Toast { text: helper.sauvegarde.avis }

    ScrollView {
        id: page
        anchors.fill: parent
        contentWidth: availableWidth
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

        ColumnLayout {
            width: parent.width
            spacing: 14
            anchors.margins: 18

            Item { Layout.preferredHeight: 4 }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 18; Layout.rightMargin: 18
                spacing: 14

                Card {
                    visible: !win.online
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.WordWrap; color: win.ink; font.pixelSize: 14
                        text: "Le service smokyd ne répond pas.\nVérifie dans un terminal : systemctl status smokyd"
                    }
                }

                // Ce qui a changé depuis la dernière mise à jour lue
                Card {
                    id: nouvCard
                    cle: "nouveautes"
                    objectName: "carteNouveautes"
                    visible: helper.nouveautes.visible === true
                    // Trois points au plus tant qu'on ne demande pas la suite : la batterie et les modes restent en haut
                    // (v1.15 : les 10 points de la v1.14 prenaient la moitié de la fenêtre)
                    readonly property int apercu: 3
                    property bool toutVoir: false
                    readonly property var versions: helper.nouveautes.versions || []
                    readonly property int total: versions.reduce((n, v) => n + v.points.length, 0)
                    function montrees() {
                        if (toutVoir) return versions
                        const out = []
                        let reste = apercu
                        for (let i = 0; i < versions.length && reste > 0; i++) {
                            const points = versions[i].points.slice(0, reste)
                            reste -= points.length
                            out.push({ version: versions[i].version, points: points })
                        }
                        return out
                    }
                    // « Compris » à côté du titre : il reste visible, et à la même place, carte pliée ou dépliée
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Caption { text: "Nouveautés"; Layout.fillWidth: true }
                        Bouton {
                            id: luBtn
                            objectName: "boutonNouveautesLues"
                            Layout.preferredHeight: Theme.touch
                            onClicked: helper.nouveautesLues()
                            background: Rectangle {
                                radius: Theme.radiusMd
                                color: luBtn.hovered ? Theme.hover : Theme.raised
                                border.color: Theme.strokeStrong
                                FocusRing { control: luBtn }
                            }
                            contentItem: Text {
                                text: "Compris"
                                color: win.ink; font.pixelSize: 14
                                leftPadding: 18; rightPadding: 18
                                horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                            }
                        }
                    }
                    Repeater {
                        model: nouvCard.montrees()
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text {
                                text: "Version " + modelData.version
                                color: win.ink; font.pixelSize: 14; font.family: Theme.display; font.weight: Font.DemiBold
                            }
                            Repeater {
                                model: modelData.points
                                Text {
                                    Layout.fillWidth: true
                                    text: "•  " + modelData
                                    wrapMode: Text.WordWrap
                                    color: win.dim; font.pixelSize: 13
                                }
                            }
                        }
                    }
                    Chip {
                        objectName: "boutonToutVoir"
                        visible: nouvCard.total > nouvCard.apercu
                        text: nouvCard.toutVoir ? "Réduire" : "Tout voir (" + nouvCard.total + ")"
                        onClicked: nouvCard.toutVoir = !nouvCard.toutVoir
                    }
                }

                // État en direct
                Card {
                    visible: win.online
                    RowLayout {
                        Layout.fillWidth: true
                        ChromeText {
                            text: (win.bat.percent !== undefined ? win.bat.percent : "—") + "\u00a0%"
                            pixelSize: 42
                        }
                        Column {
                            Layout.leftMargin: 8
                            Text { text: win.st.on_ac ? "Sur secteur" : "Sur batterie"; color: win.ink; font.pixelSize: 14 }
                            Text {
                                text: win.st.on_ac ? (win.hp.charge_limit ? "limite " + win.hp.charge_limit + " %" : "")
                                                   : "≈ " + win.hm(win.bat.minutes_left) + " restantes"
                                color: win.dim; font.pixelSize: 12
                            }
                        }
                        Item { Layout.fillWidth: true }
                    }
                    Rectangle {
                        Layout.fillWidth: true; height: 6; radius: 3; color: Theme.track
                        Rectangle {
                            width: parent.width * Math.max(0, Math.min(1, (win.bat.percent || 0) / 100)); height: 6; radius: 3
                            gradient: Gradient { orientation: Gradient.Horizontal
                                GradientStop { position: 0; color: "#6A6A72" } GradientStop { position: 1; color: win.accent } }
                            Behavior on width { NumberAnimation { duration: 600 } }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true; Layout.topMargin: 4
                        // sur secteur la batterie ne mesure rien (0 W) : ce que tire le processeur (RAPL, smokyd)
                        Stat { label: win.st.on_ac ? "Puissance CPU" : "Consommation"
                               value: win.st.on_ac ? (win.st.cpu_watts !== null && win.st.cpu_watts !== undefined ? win.fr(win.st.cpu_watts, 1) + " W" : "—")
                                                   : (win.bat.watts > 0 ? win.fr(win.bat.watts, 1) + " W" : "—") }
                        Stat { label: "Processeur"; value: win.st.cpu_temp_c !== null && win.st.cpu_temp_c !== undefined ? win.st.cpu_temp_c + " °C" : "—" }
                        Stat { label: "Fréquence"; value: win.st.cpu_mhz ? win.fr(win.st.cpu_mhz / 1000, 1) + " GHz" : "—" }
                    }
                }

                Card {
                    cle: "mode"
                    title: "Mode"
                    visible: win.online
                    Segmented {
                        titre: "Mode"
                        current: win.hp.profile || "auto"
                        options: [
                            { key: "auto", label: "Auto", sub: "selon la prise" },
                            { key: "silent", label: "Silent", sub: "autonomie" },
                            { key: "secteur", label: "Équilibré", sub: "polyvalent" },
                            { key: "beast", label: "Beast", sub: "performances" }
                        ]
                        onPicked: (k) => helper.send("profil " + k)
                    }
                    // v1.12 : un BEAST choisi ne suit pas sur batterie (smokyd le relâche au débranchement)
                    Text {
                        readonly property bool relache: win.st.hint === "beast_released"
                        readonly property bool surBatterie: win.hp.profile === "beast" && win.st.on_ac === false
                                                            && win.st.egpu_enabled !== true
                        visible: relache || surBatterie
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: relache ? "Chargeur débranché : BEAST arrêté pour l'autonomie. Choisis Beast pour le reprendre."
                                      : "BEAST sur batterie : il tient jusqu'au prochain débranchement du chargeur."
                        color: Theme.dim; font.pixelSize: 12
                    }
                }

                Card {
                    cle: "gpu"
                    title: "Carte graphique"
                    visible: win.online
                    Segmented {
                        titre: "Carte graphique"
                        current: win.hp.gpu_target || win.hp.gpu_current || ""
                        options: [
                            { key: "eco", label: "Éco", sub: "3050 Ti coupée", enabled: win.has(win.hp.gpu_supported, "eco") },
                            { key: "standard", label: "Standard", sub: "à la demande", enabled: win.has(win.hp.gpu_supported, "standard") },
                            { key: "ultimate", label: "Ultimate", sub: "MUX", enabled: win.has(win.hp.gpu_supported, "ultimate") },
                            { key: "xg", label: "XG Mobile", sub: win.st.egpu_connected ? "RTX 3080" : "non branché",
                              enabled: win.has(win.hp.gpu_supported, "xg") && win.st.egpu_connected !== false }
                        ]
                        onPicked: (k) => helper.send("gpu " + k)
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        visible: win.hp.gpu_pending_reboot === true
                        Text {
                            Layout.fillWidth: true; wrapMode: Text.WordWrap
                            text: "Changement prêt : il se fera au prochain redémarrage, avant l'écran de connexion."
                            color: win.accent; font.pixelSize: 12
                        }
                        Bouton {
                            id: rebootBtn
                            Layout.preferredHeight: Theme.touch          // était 89 × 28 px : trop petit au doigt
                            Layout.minimumWidth: Theme.touch
                            leftPadding: 14; rightPadding: 14
                            onClicked: helper.reboot()
                            background: Rectangle { radius: Theme.radiusMd; color: rebootBtn.hovered ? Theme.hover : Theme.raised; border.color: win.accent; FocusRing { control: rebootBtn } }
                            contentItem: Text {
                                text: "Redémarrer"; color: win.ink; font.pixelSize: 14
                                horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                            }
                        }
                    }
                    Text {
                        visible: win.st.hint === "xg_detected"
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "XG Mobile branché : choisis « XG Mobile » puis redémarre pour passer en BEAST."
                        color: Theme.emberSoft; font.pixelSize: 12
                    }
                    // Débrancher proprement : jamais ouvrir le verrou du câble quand la RTX 3080 est active
                    ConfirmButton {
                        id: detachBtn
                        readonly property bool active: win.st.egpu_enabled === true && win.hp.gpu_target !== "standard" && win.hp.gpu_target !== "eco"
                        visible: active
                        Layout.fillWidth: true
                        text: "Débrancher le XG Mobile…"
                        confirmText: "Toucher encore : préparer le débranchement"
                        onConfirmed: helper.send("gpu standard")
                    }
                    Text {
                        visible: detachBtn.active
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "N'ouvre pas le verrou du câble tant que la RTX 3080 est active : prépare d'abord le débranchement, puis redémarre."
                        color: win.dim; font.pixelSize: 12
                    }
                    Text {
                        visible: win.st.egpu_enabled === true && win.hp.gpu_target === "standard" && win.hp.gpu_pending_reboot === true
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "Après le redémarrage, tu pourras ouvrir le verrou et débrancher le XG Mobile."
                        color: win.accent; font.pixelSize: 12
                    }
                }

                Card {
                    cle: "ecran"
                    title: "Écran"
                    visible: helper.display.rates.length > 1
                    Segmented {
                        titre: "Écran"
                        objectName: "choixFrequence"
                        needsDaemon: false
                        current: helper.display.auto ? "auto" : String(helper.display.current)
                        options: [{ key: "auto", label: "Auto", sub: "60 batterie · 120 secteur" }].concat(
                                 helper.display.rates.map(r => ({ key: String(r), label: r + " Hz",
                                     sub: r <= 60 ? "économie" : "fluide" })))
                        onPicked: (k) => k === "auto" ? helper.setRefreshAuto() : helper.setRefresh(parseInt(k))
                    }
                }

                // Rétroéclairage du clavier ASUS (v1.15, comme G-Helper) : publié par smokyd quand le noyau
                // donne la LED (sur le Z13, elle reste là même clavier détaché) ; caché sinon, ou si smokyd est plus ancien
                Card {
                    id: clavierCard
                    cle: "clavier"
                    objectName: "carteClavier"
                    readonly property var kb: win.hp.kbd_backlight || null
                    readonly property int max: kb ? kb.max : 0
                    title: "Clavier"
                    visible: win.online && max >= 1 && max <= 3
                    Segmented {
                        titre: "Clavier"
                        objectName: "choixClavier"
                        current: clavierCard.kb ? String(clavierCard.kb.level) : ""
                        options: (clavierCard.max === 1 ? ["Éteint", "Allumé"]
                                  : clavierCard.max === 2 ? ["Éteint", "Faible", "Fort"]
                                  : ["Éteint", "Faible", "Moyen", "Fort"]).map((n, i) => ({ key: String(i), label: n }))
                        onPicked: (k) => helper.send("clavier " + k)
                    }
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "Rétroéclairage du clavier ASUS. Ton choix revient au démarrage."
                        color: win.dim; font.pixelSize: 12
                    }
                }

                Card {
                    cle: "charge"
                    title: "Limite de charge"
                    visible: win.online
                    Segmented {
                        titre: "Limite de charge"
                        current: String(win.hp.charge_limit || 100)
                        options: [
                            { key: "60", label: "60 %", sub: "toujours branché" },
                            { key: "80", label: "80 %", sub: "recommandé" },
                            { key: "100", label: "100 %", sub: "avant un départ" }
                        ]
                        onPicked: (k) => helper.send("charge " + k)
                    }
                }

                // Suite de la page (ventilateurs, police, animations, essais, système) : sous le bas de la fenêtre au
                // lancement, elle est créée juste après la première image, puis gardée. La fenêtre s'affiche plus tôt
                // et rien ne change au défilement. Sans smokyd, ces cartes sont visibles d'emblée : créées tout de suite.
                Loader {
                    id: suiteL
                    objectName: "suiteDeLaPage"
                    Layout.fillWidth: true
                    active: win.premiereImage || !win.online
                    sourceComponent: Component { ColumnLayout {
                spacing: 14

                // En jeu et en cours : ce que la session fait seule (v1.18)
                CarteAPart { source: "CarteAutomatique.qml"; cle: "automatique" }

                // Préréglage de jeu (v1.22) : image, plafond d'images par seconde et latence, au lancement de chaque jeu
                Card {
                    cle: "jeux"
                    title: "Réglage des jeux"
                    Segmented {
                        titre: "Réglage des jeux"
                        objectName: "choixPrereglage"
                        needsDaemon: false
                        current: helper.prereglage
                        options: [
                            { key: "jeu", label: "Le jeu décide", sub: "rien n'est changé" },
                            { key: "qualite", label: "Qualité", sub: "60 images/s, belle image" },
                            { key: "equilibre", label: "Équilibré", sub: "120 images/s" },
                            { key: "perf", label: "Perf max", sub: "latence minimale" }
                        ]
                        onPicked: (k) => helper.reglerPrereglage(k)
                    }
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "Pour les jeux Windows de Steam et d'Epic, au prochain lancement. Les jeux Unreal (Fortnite) changent aussi de niveau de détail. 60 et 120 sont des plafonds : un jeu lourd peut rester en dessous."
                        color: win.dim; font.pixelSize: 12
                    }
                }

                Card {
                    cle: "ventilateurs"
                    title: "Ventilateurs"
                    visible: win.online
                    Segmented {
                        titre: "Ventilateurs"
                        current: win.hp.fans || "auto"
                        options: [
                            { key: "auto", label: "Auto", sub: "suit le mode", enabled: win.hp.fan_curves === true },
                            { key: "silencieux", label: "Silencieux", sub: "cours, lecture", enabled: win.hp.fan_curves === true },
                            { key: "perf", label: "Perf", sub: "jeux, rendu", enabled: win.hp.fan_curves === true },
                            { key: "usine", label: "Usine", sub: "courbe ASUS" }
                        ]
                        onPicked: (k) => helper.send("ventilos " + k)
                    }
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "Auto : discrets sur batterie (arrêtés sous 55 °C), en route dès 50 °C branché, forts en BEAST pour les jeux. Usine revient à la courbe d'ASUS."
                        color: win.dim; font.pixelSize: 12
                    }
                }

                Card {
                    cle: "police"
                    title: "Police du système"
                    Segmented {
                        titre: "Police du système"
                        objectName: "choixPolice"
                        needsDaemon: false
                        current: helper.police
                        options: [
                            { key: "maquette", label: "Maquette", sub: "Inter + Unbounded" },
                            { key: "classique", label: "Classique", sub: "Nunito, plus sobre" }
                        ]
                        onPicked: (k) => helper.setPolice(k)
                    }
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "Menus, fenêtres, barre et applis. Le Terminal garde sa police à chasse fixe. Déconnecte-toi puis reconnecte-toi pour tout redessiner."
                        color: win.dim; font.pixelSize: 12
                    }
                }

                Card {
                    cle: "animations"
                    title: "Animations"
                    Segmented {
                        titre: "Animations"
                        objectName: "choixAnimations"
                        needsDaemon: false
                        current: helper.animations
                        options: [
                            { key: "normales", label: "Normales", sub: "fondus et glissements" },
                            { key: "reduites", label: "Réduites", sub: "tout s'affiche d'un coup" }
                        ]
                        onPicked: (k) => helper.setAnimations(k)
                    }
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "Fenêtres, bureau et applis. Utile si les mouvements te fatiguent les yeux ; économise aussi un peu de batterie."
                        color: win.dim; font.pixelSize: 12
                    }
                }

                // Parcours guidé : ce qu'il reste à essayer sur le PC, marqué OK / problème
                Card {
                    id: essaisCard
                    cle: "essais"
                    objectName: "carteEssais"
                    readonly property int faits: helper.essais.filter(e => e.etat !== "").length
                    visible: helper.essais.length > 0
                    title: "À essayer · " + faits + " / " + helper.essais.length
                    Repeater {
                        model: helper.essais.length          // un essai coché garde le focus du clavier
                        ColumnLayout {
                            id: essai
                            required property int index
                            readonly property var modelData: helper.essais[index] || ({})
                            Layout.fillWidth: true
                            spacing: 6
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Rectangle {   // pastille d'état
                                    width: 10; height: 10; radius: 5
                                    color: essai.modelData.etat === "ok" ? Theme.mint
                                         : essai.modelData.etat === "probleme" ? Theme.ember : "transparent"
                                    border.color: essai.modelData.etat === "" ? Theme.faint : "transparent"
                                    Layout.alignment: Qt.AlignVCenter
                                }
                                Text {
                                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                                    text: essai.modelData.titre
                                    color: essai.modelData.etat === "" ? win.ink : win.dim
                                    font.pixelSize: 14; font.weight: Font.DemiBold
                                }
                                Chip {
                                    objectName: "essaiOk_" + essai.modelData.id
                                    text: "OK"; accent: Theme.mint
                                    Accessible.name: "OK : " + essai.modelData.titre
                                    active: essai.modelData.etat === "ok"
                                    onClicked: helper.marquerEssai(essai.modelData.id, "ok")
                                }
                                Chip {
                                    objectName: "essaiProbleme_" + essai.modelData.id
                                    text: "Problème"; accent: Theme.ember
                                    Accessible.name: "Problème : " + essai.modelData.titre
                                    active: essai.modelData.etat === "probleme"
                                    onClicked: helper.marquerEssai(essai.modelData.id, "probleme")
                                }
                            }
                            Text {
                                visible: essai.modelData.etat === ""
                                Layout.fillWidth: true; Layout.leftMargin: 20; wrapMode: Text.WordWrap
                                text: essai.modelData.comment
                                color: win.dim; font.pixelSize: 12
                            }
                        }
                    }
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: "Tes réponses vont dans le rapport de diagnostic. Touche une seconde fois pour effacer."
                        color: Theme.faint; font.pixelSize: 12
                    }
                }

                Card {
                    id: sysCard
                    cle: "systeme"
                    title: "Système"
                    readonly property var up: helper.update
                    readonly property string st: up.state || ""
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: helper.version
                        color: win.ink; font.pixelSize: 14
                    }
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.WordWrap; textFormat: Text.PlainText
                        text: sysCard.st === "checking" ? (sysCard.up.size ? "Téléchargement en cours : " + sysCard.up.size + " au plus. Tu peux continuer à travailler." : "Recherche et téléchargement en cours…")
                            : sysCard.st === "ready" ? "Mise à jour téléchargée : elle s'installe au prochain redémarrage." + (sysCard.up.watched ? " Si elle ne démarre pas, retour automatique à cette version." : "")
                            : sysCard.st === "up-to-date" ? "À jour · vérifié le " + (sysCard.up.checked || "").slice(0, 16).replace("T", " à ")
                            : sysCard.st === "error" ? "Échec de la vérification : " + (sysCard.up.message || "")
                            : (sysCard.st === "ignored" || sysCard.st === "waiting") ? (sysCard.up.message || "")
                            : "Vérification automatique toutes les 6 h quand le PC est branché."
                        color: sysCard.st === "ready" ? Theme.glacier : (sysCard.st === "error" ? Theme.emberSoft : win.dim)
                        font.pixelSize: 12
                    }
                    // Contrôle du démarrage qui n'a pas pu conclure : dit, sans rien demander
                    Text {
                        visible: (helper.sante.state === "douteux" || helper.sante.state === "erreur") && !!helper.sante.message
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        textFormat: Text.PlainText
                        text: "Contrôle du démarrage : " + (helper.sante.message || "")
                        color: Theme.emberSoft; font.pixelSize: 12
                    }
                    // Retour arrière automatique : la mise à jour n'a pas démarré deux fois de suite
                    ColumnLayout {
                        visible: helper.sante.state === "retour"
                        Layout.fillWidth: true
                        spacing: 8
                        Text {
                            Layout.fillWidth: true; wrapMode: Text.WordWrap
                            text: "La dernière mise à jour n'a pas réussi à démarrer : SMOKY OS est revenu tout seul à la version précédente. Tes fichiers ne sont pas touchés."
                            color: Theme.emberSoft; font.pixelSize: 13
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Repeater {
                                model: [{ k: "garder", t: "Garder cette version" }, { k: "reessayer", t: "Réessayer la mise à jour" }]
                                delegate: Bouton {
                                    id: sb
                                    required property var modelData
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 44
                                    onClicked: helper.send("sante " + modelData.k)
                                    background: Rectangle { radius: Theme.radiusMd; color: sb.hovered ? Theme.hover : Theme.raised; border.color: Theme.strokeStrong; FocusRing { control: sb } }
                                    contentItem: Text {
                                        text: sb.modelData.t; color: win.ink; font.pixelSize: 13; wrapMode: Text.WordWrap
                                        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                                    }
                                }
                            }
                        }
                    }
                    Bouton {
                        id: majBtn
                        Layout.fillWidth: true
                        Layout.preferredHeight: 44
                        enabled: sysCard.st !== "checking"
                        readonly property bool ready: sysCard.st === "ready"
                        onClicked: ready ? helper.reboot() : helper.send("maj")
                        background: Rectangle {
                            radius: Theme.radiusMd
                            color: majBtn.ready ? Theme.alpha(Theme.glacier, 0.12) : (majBtn.hovered ? Theme.hover : Theme.raised)
                            border.color: majBtn.ready ? Theme.glacier : Theme.strokeStrong
                            opacity: majBtn.enabled ? 1 : 0.5
                            FocusRing { control: majBtn }
                        }
                        contentItem: Text {
                            text: majBtn.ready ? "Redémarrer pour installer" : "Chercher une mise à jour"
                            color: win.ink; font.pixelSize: 14
                            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                        }
                    }
                    // Rapport de diagnostic (lecture seule) : à envoyer tel quel pour valider le Z13
                    Bouton {
                        id: diagBtn
                        objectName: "boutonDiagnostic"
                        Layout.fillWidth: true
                        Layout.preferredHeight: 44
                        onClicked: helper.diagnostic()
                        background: Rectangle { radius: Theme.radiusMd; color: diagBtn.hovered ? Theme.hover : Theme.raised; border.color: Theme.strokeStrong; FocusRing { control: diagBtn } }
                        contentItem: Text {
                            text: "Créer un rapport de diagnostic"
                            color: win.ink; font.pixelSize: 14
                            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                        }
                    }
                }

                // Copie locale des cours, du budget, de l'emploi du temps et des réglages (v1.17)
                // Par son nom de fichier : lue après la première image, elle ne retarde pas l'ouverture de la fenêtre.
                CarteAPart { source: "CarteSauvegarde.qml"; cle: "sauvegarde" }

                Text {
                    Layout.fillWidth: true; Layout.topMargin: 2
                    horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
                    text: helper.message !== "" ? helper.message
                          : (win.online ? "Pilote ASUS : " + (win.hp.attributes || "?") : "")
                    color: win.dim; font.pixelSize: 12
                }
                Item { Layout.preferredHeight: 10 }
                } } }
            }
        }
    }
}
