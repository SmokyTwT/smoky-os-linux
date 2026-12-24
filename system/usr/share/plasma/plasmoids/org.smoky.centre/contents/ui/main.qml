// Centre de contrôle SMOKY (maquette) : bouton de la barre du haut + panneau de verre.
// Tuiles Wi-Fi / Bluetooth / Mode / Écran / Rotation / Son, volume, luminosité, limite de charge, XG Mobile.
// Lecture et réglages : « smokyctl centre » (dans la session, sans droits administrateur : smokyd/src/centre.rs) et smokyctl.
// Au doigt (Z13 en tablette) : toute zone touchable fait au moins 44 × 44 px (Theme.touch), rien ne dépend
// du survol, aucun texte coupé, couleurs de Theme seulement (tests/plasma).
// Une action à la fois par tuile : « en cours… » jusqu'à ce que l'état relu ait changé, sinon « échec, réessaie » et la
// raison en bas du panneau (tests/plasma/test_centre_actions.py, avec des commandes lentes, absentes ou en erreur).
import QtQuick
import QtQuick.Layouts
import QtQuick.Shapes
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as P5Support
import Smoky

PlasmoidItem {
    id: root

    property var st: ({})          // smokyd
    property var cc: ({})          // centre etat
    property bool ccLu: false      // une première réponse est arrivée : « … » laisse la place à une valeur ou à une raison
    property bool stLu: false
    property var enCours: ({})     // action en cours : clé de tuile → { cmd, suivante, avant, reussi, relu, relectures, depuis }
    property var echecs: ({})      // clé de tuile → true : dernier essai raté (oublié au toucher suivant et à la réouverture)
    property int lecture: 0        // numéro de la dernière relecture demandée après une action
    property string note: ""
    property bool noteErreur: false
    property bool noteGardee: false     // reste à la réouverture du panneau (marche à suivre après un redémarrage)
    property string pendingCharge: ""   // limite touchée, montrée tout de suite (smokyd n'est relu que toutes les 5 s)
    readonly property bool beast: st.mode === "BEAST"
    readonly property var hp: st.helper ? st.helper : ({})
    readonly property color accent: beast ? Theme.ember : Theme.glacier
    readonly property string chargeAffichee: pendingCharge !== "" ? pendingCharge
                                             : (hp.charge_limit !== undefined ? String(hp.charge_limit) : "")
    readonly property string centre: "smokyctl centre "

    // ---------------------------------------------------------------- actions
    readonly property var valeurs: ["son", "lum", "charge"]     // réglages d'une valeur : le dernier choix gagne
    readonly property var noms: ({ wifi: "Wi-Fi", bt: "Bluetooth", hz: "Écran", tourner: "Rotation", muet: "Son", son: "Volume",
                                   lum: "Luminosité", charge: "Limite de charge", xg: "Retrait du XG Mobile", helper: "SMOKY Helper" })

    // ce qui doit changer quand l'action a réussi (undefined : rien à vérifier)
    function valeurLue(cle) {
        var c = root.cc
        return cle === "wifi" ? (c.wifi || {}).on : cle === "bt" ? (c.bt || {}).on : cle === "hz" ? (c.screen || {}).hz
             : cle === "tourner" ? (c.screen || {}).rotation : cle === "muet" ? (c.sound || {}).muted : undefined
    }
    function poser(table, cle, valeur) {      // nouvelle table : les tuiles suivent
        var t = Object.assign({}, root[table])
        if (valeur === undefined) delete t[cle]
        else t[cle] = valeur
        root[table] = t
    }
    function dire(message, erreur, gardee) {
        root.note = message
        root.noteErreur = erreur
        root.noteGardee = gardee === true
    }
    // Lance cmd pour cette tuile. Une commande tourne déjà : ignoré, ou gardé pour la suite si c'est une valeur.
    function lancer(cle, cmd, reussi) {
        var e = root.enCours[cle], valeur = root.valeurs.indexOf(cle) >= 0
        if (e && (!valeur || !e.relu)) {
            if (valeur) e.suivante = cmd
            return
        }
        root.poser("echecs", cle, undefined)
        if (!root.noteGardee) root.dire("", false)
        root.poser("enCours", cle, { cmd: cmd, suivante: "", avant: root.valeurLue(cle), reussi: reussi, relu: false,
                                     relectures: 0, depuis: Date.now() })
        actions.connectSource(cmd)
    }
    function finir(cle, erreur) {
        root.poser("enCours", cle, undefined)
        if (!erreur) return
        root.poser("echecs", cle, true)
        root.dire(erreur, true)
        if (cle === "charge") root.pendingCharge = ""        // la limite montrée redevient la vraie
    }
    function repondu(cmd, data) {
        var cle = Object.keys(root.enCours).find(function (k) { return root.enCours[k].cmd === cmd && !root.enCours[k].relu })
        if (cle === undefined) return
        var e = root.enCours[cle], code = data["exit code"] || 0
        var sortie = String(data["stdout"] || "").trim(), refus = String(data["stderr"] || "").trim()
        if (e.suivante !== "" && e.suivante !== cmd) {       // la glissière a bougé depuis : seule la dernière valeur compte
            var suite = e.suivante
            root.poser("enCours", cle, undefined)
            root.lancer(cle, suite, e.reussi)
        } else if (sortie.indexOf("err ") === 0) {           // « centre » : phrase complète, à montrer telle quelle
            root.finir(cle, sortie.substring(4))
        } else if (code !== 0) {                             // smokyctl : la raison est sur la sortie d'erreur
            root.finir(cle, root.noms[cle] + " : " + (code === 127 || refus === "" ? "la commande n'a pas marché" : refus))
        } else {
            if (e.reussi) e.reussi()
            if (e.avant === undefined && cle !== "son" && cle !== "lum") { root.finir(cle, ""); return }
            e.relu = true
            e.depuis = Date.now()
            root.relire()
        }
    }
    // Relit l'état tout de suite. Le numéro (commentaire pour le shell) en fait une source neuve : reconnecter la même
    // source rendait l'ancien résultat sans relancer la commande (dataengine.cpp), donc l'état d'avant l'action.
    function relire() {
        root.lecture += 1
        relecture.connectSource(root.centre + "etat #" + root.lecture)
    }
    function recevoir(data) {
        try { root.cc = JSON.parse(data["stdout"]) } catch (e) { }       // illisible : on garde le dernier état connu
        root.ccLu = true
    }
    function verifier() {
        var encore = false
        Object.keys(root.enCours).forEach(function (cle) {
            var e = root.enCours[cle]
            if (!e.relu) return
            if (e.avant === undefined || root.valeurLue(cle) !== e.avant) {
                root.finir(cle, "")
                if (cle === "hz") root.direFrequence()
            }
            else if (++e.relectures < 3) encore = true       // le Bluetooth met une à deux secondes à s'allumer
            else root.finir(cle, root.noms[cle] + " : rien n'a changé")
        })
        if (encore) encoreUneFois.restart()
    }
    function direFrequence() {
        var s = root.cc.screen || {}
        if (s.provisoire)
            root.dire("Écran à " + s.hz + " Hz jusqu'au prochain " + (s.secteur ? "débranchement" : "branchement")
                      + " du chargeur, puis " + (s.auto === false ? "ton choix de SMOKY Helper" : "automatique"), false)
    }
    function setCharge(v) {
        root.pendingCharge = v
        chargeSettle.restart()
        root.lancer("charge", "smokyctl charge " + v, function () { chargeSettle.restart() })
    }
    // Deuxième ligne d'une tuile : action en cours ou ratée, sinon ce que l'appareil dit de lui-même
    function detailDe(cle, objet, texte) {
        if (root.enCours[cle]) return "en cours…"
        if (root.echecs[cle]) return "échec, réessaie"
        if (objet && objet.present) return texte
        return root.ccLu ? ((objet || {}).raison || "indisponible") : "…"
    }
    // Toucher d'une tuile : agit, ou dit pourquoi il n'y a rien à faire
    function toucher(cle, objet, cmd) {
        if (objet && objet.present) root.lancer(cle, root.centre + cmd)
        else if (root.ccLu) root.dire(root.noms[cle] + " : " + ((objet || {}).raison || "indisponible") + ", rien à régler ici", true)
    }
    onExpandedChanged: if (expanded) {
        root.echecs = ({})
        if (!root.noteGardee) root.dire("", false)
    }

    preferredRepresentation: compactRepresentation
    toolTipMainText: "Centre de contrôle"
    toolTipSubText: "Wi-Fi, Bluetooth, mode, écran, son, luminosité"

    // smokyd et l'état réseau / écran ne servent qu'au panneau : rien n'est lu tant qu'il est fermé
    // (le bouton de la barre n'affiche aucune mesure ; avant, un « cat » toutes les 5 s pour rien)
    P5Support.DataSource {
        objectName: "etatSmokyd"
        engine: "executable"
        connectedSources: root.expanded ? ["cat /run/smoky/state.json"] : []
        interval: 5000                 // smokyd n'écrit son état que toutes les quelques secondes
        onNewData: function (s, data) {
            try { root.st = JSON.parse(data["stdout"]) } catch (e) { root.st = ({}) }      // moteur SMOKY arrêté : on le dit
            root.stLu = true
        }
    }
    // nmcli, bluetoothctl, kscreen-doctor, wpctl : seulement panneau ouvert
    P5Support.DataSource {
        objectName: "etatCentre"
        engine: "executable"
        connectedSources: root.expanded ? [root.centre + "etat"] : []
        interval: 3000
        // pendant une action, seule la relecture qui la suit compte (celle-ci a pu commencer avant)
        onNewData: function (s, data) { if (Object.keys(root.enCours).length === 0) root.recevoir(data) }
    }
    P5Support.DataSource {
        id: actions
        engine: "executable"
        onNewData: function (s, data) { disconnectSource(s); root.repondu(s, data) }
    }
    P5Support.DataSource {
        id: relecture
        engine: "executable"
        onNewData: function (s, data) {
            disconnectSource(s)
            if (s !== root.centre + "etat #" + root.lecture) return      // une relecture plus récente est partie
            root.recevoir(data)
            root.verifier()
        }
    }
    Timer { id: encoreUneFois; interval: 900; onTriggered: root.relire() }
    Timer {     // garde-fou, seulement pendant une action : aucune tuile ne reste « en cours »
        interval: 1000; repeat: true
        running: Object.keys(root.enCours).length > 0
        onTriggered: Object.keys(root.enCours).forEach(function (cle) {
            var e = root.enCours[cle]
            if (Date.now() - e.depuis < 25000) return
            actions.disconnectSource(e.cmd)
            root.finir(cle, root.noms[cle] + " : pas de réponse, réessaie")
        })
    }
    Timer { id: chargeSettle; interval: 6000; onTriggered: root.pendingCharge = "" }

    // ---------------------------------------------------------------- bouton de la barre
    compactRepresentation: Item {
        objectName: "boutonCentre"
        readonly property int largeur: Theme.touch      // la barre fait 38 px de haut : toute sa hauteur, 44 de large
        Layout.minimumWidth: largeur
        Layout.preferredWidth: largeur
        Layout.maximumWidth: largeur
        Layout.fillHeight: true
        Rectangle {
            anchors.centerIn: parent
            width: 30; height: 26; radius: 8
            color: Theme.alpha(Theme.ink, root.expanded || btn.pressed ? 0.16 : (btn.containsMouse ? 0.11 : 0.06))
            border.color: Theme.alpha(Theme.ink, 0.12)
            Shape {
                anchors.centerIn: parent
                width: 16; height: 16
                scale: 16 / 24
                ShapePath {
                    strokeColor: Theme.ink; strokeWidth: 1.8; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                    PathSvg { path: "M4 7h10M18 7h2M4 17h2M10 17h10M16 4v6M8 14v6" }
                }
            }
        }
        MouseArea { id: btn; anchors.fill: parent; hoverEnabled: true; onClicked: root.expanded = !root.expanded }
        Accessible.role: Accessible.Button
        Accessible.name: "Centre de contrôle"
        Accessible.onPressAction: root.expanded = !root.expanded
    }

    // ---------------------------------------------------------------- tuile (62 px de haut, deux par rangée)
    component Tile: Rectangle {
        id: tile
        property string title: ""
        property string detail: ""
        property string aide: ""         // ce que fait le toucher (lecteur d'écran)
        property bool rate: false        // dernier essai raté
        property bool on: false
        property color tint: Theme.glacier
        signal tapped()
        Layout.fillWidth: true; Layout.preferredWidth: 10
        implicitHeight: 62
        radius: 14
        color: on ? Theme.alpha(tint, tileArea.pressed ? 0.24 : 0.14) : Theme.alpha(Theme.ink, tileArea.pressed ? 0.14 : 0.08)
        border.color: on ? Theme.alpha(tint, 0.45) : "transparent"
        Behavior on color { ColorAnimation { duration: Theme.fast } }
        Column {
            anchors.verticalCenter: parent.verticalCenter; x: 12; width: parent.width - 20; spacing: 2
            Text { textFormat: Text.PlainText; width: parent.width; text: tile.title; color: Theme.ink; font.family: Theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; elide: Text.ElideRight }
            Text { textFormat: Text.PlainText; width: parent.width; text: tile.detail; color: tile.rate ? Theme.emberSoft : (tile.on ? tile.tint : Theme.dim); font.family: Theme.text; font.pixelSize: 12; elide: Text.ElideRight }
        }
        MouseArea { id: tileArea; anchors.fill: parent; onClicked: tile.tapped() }
        Accessible.role: Accessible.Button
        Accessible.name: tile.title + " : " + tile.detail
        Accessible.description: tile.aide
        Accessible.onPressAction: tile.tapped()
    }

    // ---------------------------------------------------------------- glissière (son, luminosité)
    // La piste fait 22 px ; la zone touchable, 44 px de haut (11 px de marge dessus et dessous), à côté de la
    // piste et non dedans : la piste coupe ce qui la dépasse (clip), le toucher y compris.
    component Glissiere: Rectangle {
        id: gl
        property string cle: ""
        property string titre: ""
        property string etat: ""
        property string nomPiste: ""
        property real valeur: 0           // % lu (centre etat)
        property int minimum: 0
        property real attente: -1         // % sous le doigt, gardé 1,5 s après le lâcher
        readonly property real pct: attente >= 0 ? attente : valeur
        signal glisse(int pct)           // pendant le geste (au plus toutes les 120 ms)
        signal lache(int pct)            // à la fin du geste ou d'un simple toucher
        Layout.fillWidth: true
        implicitHeight: colGl.implicitHeight + 20
        radius: 14
        color: Theme.alpha(Theme.ink, 0.06)
        ColumnLayout {
            id: colGl
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.leftMargin: 12; anchors.rightMargin: 12; anchors.topMargin: 10
            spacing: 0
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                text: gl.titre + gl.etat
                color: Theme.dim; font.family: Theme.text; font.pixelSize: 12; elide: Text.ElideRight
            }
            Item {
                Layout.fillWidth: true
                implicitHeight: Theme.touch
                Rectangle {
                    id: piste
                    objectName: gl.nomPiste
                    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                    height: 22; radius: 11
                    color: Theme.alpha(Theme.ink, 0.08); clip: true
                    Rectangle {
                        width: Math.max(22, parent.width * gl.pct / 100); height: parent.height; radius: 11
                        gradient: Gradient { orientation: Gradient.Horizontal
                            GradientStop { position: 0; color: Theme.faint } GradientStop { position: 1; color: Theme.ink } }
                    }
                }
                MouseArea {
                    anchors.fill: parent
                    preventStealing: true
                    function setAt(x) { gl.attente = Math.round(Math.max(gl.minimum, Math.min(100, x / width * 100))) }
                    onPressed: (m) => { reset.stop(); setAt(m.x) }
                    onPositionChanged: (m) => { setAt(m.x); applique.restart() }
                    onReleased: { applique.stop(); gl.lache(gl.attente); reset.restart() }
                }
                Timer { id: applique; interval: 120; onTriggered: gl.glisse(gl.attente) }
                Timer { id: reset; interval: 1500; onTriggered: { if (root.enCours[gl.cle]) restart(); else gl.attente = -1 } }
            }
        }
        Accessible.role: Accessible.Slider
        Accessible.name: gl.titre + " " + Math.round(gl.pct) + " %"
        function pas(d) { attente = Math.round(Math.max(minimum, Math.min(100, pct + d))); lache(attente); reset.restart() }
        Accessible.onIncreaseAction: gl.pas(5)
        Accessible.onDecreaseAction: gl.pas(-5)
    }

    // ---------------------------------------------------------------- panneau
    fullRepresentation: Item {
        Layout.minimumWidth: 340
        Layout.preferredWidth: 340
        Layout.preferredHeight: col.implicitHeight + 32
        Layout.minimumHeight: col.implicitHeight + 32

        ColumnLayout {
            id: col
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.margins: 16
            spacing: 12

            GridLayout {
                Layout.fillWidth: true
                columns: 2; columnSpacing: 10; rowSpacing: 10
                Tile {
                    title: "Wi-Fi"
                    readonly property var w: root.cc.wifi || ({})
                    on: w.on === true
                    rate: root.echecs.wifi === true
                    detail: root.detailDe("wifi", w, w.on ? (w.ssid || "aucun réseau") : "désactivé")
                    aide: "Toucher pour " + (w.on ? "couper" : "allumer") + " le Wi-Fi"
                    onTapped: root.toucher("wifi", w, "wifi " + (w.on ? "off" : "on"))
                }
                Tile {
                    title: "Bluetooth"
                    readonly property var b: root.cc.bt || ({})
                    on: b.on === true
                    rate: root.echecs.bt === true
                    detail: root.detailDe("bt", b, b.on ? (b.device || "aucun appareil") : "désactivé")
                    aide: "Toucher pour " + (b.on ? "couper" : "allumer") + " le Bluetooth"
                    onTapped: root.toucher("bt", b, "bt " + (b.on ? "off" : "on"))
                }
                Tile {
                    title: "Mode"
                    on: true
                    tint: root.accent
                    rate: root.echecs.helper === true
                    detail: root.st.mode || (root.stLu ? "indisponible" : "—")
                    aide: "Toucher pour ouvrir SMOKY Helper"
                    onTapped: root.lancer("helper", root.centre + "helper", function () { root.expanded = false })
                }
                Tile {
                    title: "Écran"
                    readonly property var s: root.cc.screen || ({})
                    readonly property bool deux: (s.rates || []).length > 1
                    on: s.present === true && s.hz >= 100
                    rate: root.echecs.hz === true
                    // choisi ici : tenu tant que le chargeur ne change pas (smoky-notify remet ensuite l'automatique)
                    detail: root.detailDe("hz", s, s.hz + " Hz" + (!deux ? " · fixe"
                                          : s.provisoire ? (s.secteur ? " avec chargeur" : " sans chargeur")
                                          : s.hz >= 100 ? " · fluide" : " · économie"))
                    aide: (s.provisoire ? "Choisi jusqu'au prochain " + (s.secteur ? "débranchement" : "branchement")
                                          + " du chargeur. " : "") + "Toucher pour passer entre 60 et 120 Hz"
                    onTapped: {
                        if (s.present && !deux) root.dire("Écran : une seule fréquence possible, " + s.hz + " Hz", false)
                        else root.toucher("hz", s, "hz " + (deux ? (s.hz >= 100 ? s.rates[0] : s.rates[s.rates.length - 1]) : ""))
                    }
                }
                Tile {
                    // le Z13 ne signale pas le mode tablette : la rotation automatique ne marche pas, d'où ce bouton.
                    // Le détail ne dit que l'orientation (« … · toucher pour tourner » était coupé, audit du 22 déc.).
                    title: "Rotation"
                    readonly property var s: root.cc.screen || ({})
                    rate: root.echecs.tourner === true
                    detail: root.detailDe("tourner", s, s.orientation || "paysage")
                    aide: "Toucher pour tourner l'écran d'un quart de tour"
                    onTapped: root.toucher("tourner", s, "tourner")
                }
                Tile {
                    // couper / rendre le son d'un toucher, sans perdre le volume réglé
                    title: "Son"
                    readonly property var so: root.cc.sound || ({})
                    on: so.present === true && !so.muted
                    rate: root.echecs.muet === true
                    detail: root.detailDe("muet", so, so.muted ? "coupé" : (so.pct || 0) + " %")
                    aide: "Toucher pour " + (so.muted ? "rendre" : "couper") + " le son"
                    onTapped: root.toucher("muet", so, "muet " + (so.muted ? "off" : "on"))
                }
            }

            Glissiere {
                visible: (root.cc.sound || {}).present === true
                cle: "son"
                titre: "Volume"
                etat: (root.cc.sound || {}).muted && attente < 0 ? " · coupé" : ""
                nomPiste: "pisteSon"
                valeur: (root.cc.sound || {}).muted ? 0 : ((root.cc.sound || {}).pct || 0)
                onGlisse: (v) => root.lancer("son", root.centre + "son " + v)
                onLache: (v) => root.lancer("son", root.centre + "son " + v)
            }

            Glissiere {
                visible: (root.cc.brightness || {}).present === true
                cle: "lum"
                titre: "Luminosité"
                nomPiste: "pisteLum"
                minimum: 5                       // jamais un écran noir
                valeur: (root.cc.brightness || {}).pct || 0
                onGlisse: (v) => root.lancer("lum", root.centre + "lum " + v)
                onLache: (v) => root.lancer("lum", root.centre + "lum " + v)
            }

            // limite de charge : trois boutons de 44 px
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: colCharge.implicitHeight + 22
                radius: 14
                color: Theme.alpha(Theme.ink, 0.06)
                ColumnLayout {
                    id: colCharge
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    anchors.leftMargin: 12; anchors.rightMargin: 12; anchors.topMargin: 10
                    spacing: 8
                    Text { text: "Limite de charge"; color: Theme.dim; font.family: Theme.text; font.pixelSize: 12 }
                    RowLayout {
                        Layout.fillWidth: true; spacing: 6
                        Repeater {
                            model: ["60", "80", "100"]
                            delegate: Rectangle {
                                required property string modelData
                                readonly property bool on: root.chargeAffichee === modelData
                                Layout.fillWidth: true; Layout.preferredWidth: 10
                                implicitHeight: Theme.touch; radius: 12
                                color: on ? Theme.alpha(Theme.glacier, 0.18) : Theme.alpha(Theme.ink, chg.pressed ? 0.14 : 0.06)
                                border.color: on ? Theme.glacier : Theme.alpha(Theme.ink, 0.10)
                                Behavior on color { ColorAnimation { duration: Theme.fast } }
                                Text { textFormat: Text.PlainText; anchors.centerIn: parent; text: modelData + " %"; color: Theme.ink; font.family: Theme.text; font.pixelSize: 13; font.weight: on ? Font.Bold : Font.Normal }
                                MouseArea { id: chg; anchors.fill: parent; onClicked: root.setCharge(modelData) }
                                Accessible.role: Accessible.RadioButton
                                Accessible.name: "Limite de charge " + modelData + " %"
                                Accessible.checked: on
                                Accessible.onPressAction: root.setCharge(modelData)
                            }
                        }
                    }
                }
            }

            // XG Mobile : retrait sûr (BEAST) — jamais ouvrir le verrou quand la RTX 3080 est active
            ConfirmButton {
                visible: root.beast
                Layout.fillWidth: true
                text: "Retirer le XG Mobile en sécurité"
                confirmText: "Toucher encore : repasser sur la 3050 Ti au redémarrage"
                // « ouvre le verrou » seulement une fois la demande acceptée
                onConfirmed: root.lancer("xg", "smokyctl gpu standard",
                                         function () { root.dire("Redémarre, puis ouvre le verrou du câble", false, true) })
            }
            Text {
                visible: !root.beast && root.st.on_ac === false
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: "Sur batterie : " + (root.hp.gpu_current === "eco" ? "carte RTX coupée" : "carte RTX à la demande")
                      + ((root.cc.screen || {}).hz ? ", écran à " + root.cc.screen.hz + " Hz"
                         + (root.cc.screen.auto === false && root.cc.screen.hz >= 100 && !root.cc.screen.provisoire
                            ? " (choisi dans SMOKY Helper)" : "") + "." : ".")
                color: Theme.faint; font.family: Theme.text; font.pixelSize: 12; lineHeight: 1.3
            }
            Text {
                textFormat: Text.PlainText
                visible: root.note !== ""
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: root.note
                Accessible.role: Accessible.AlertMessage
                Accessible.name: root.note
                color: root.noteErreur ? Theme.emberSoft : Theme.glacier; font.family: Theme.text; font.pixelSize: 12
            }
        }
    }
}
