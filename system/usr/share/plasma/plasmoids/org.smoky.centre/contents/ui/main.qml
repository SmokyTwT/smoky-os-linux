// Centre de contrôle SMOKY (maquette) : bouton de la barre du haut + panneau de verre.
// Tuiles Wi-Fi / Bluetooth / Mode / Écran / Rotation / Son, volume, luminosité, limite de charge, XG Mobile.
// Lecture et réglages : /usr/libexec/smoky/centre (sans droits administrateur) et smokyctl.
// Au doigt (Z13 en tablette) : toute zone touchable fait au moins 44 × 44 px (Theme.touch), rien ne dépend
// du survol, aucun texte coupé, couleurs de Theme seulement (tests/plasma).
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
    property string note: ""
    property bool noteErreur: false
    property string pendingCharge: ""   // limite touchée, montrée tout de suite (smokyd n'est relu que toutes les 5 s)
    readonly property bool beast: st.mode === "BEAST"
    readonly property var hp: st.helper ? st.helper : ({})
    readonly property color accent: beast ? Theme.ember : Theme.glacier
    readonly property string chargeAffichee: pendingCharge !== "" ? pendingCharge
                                             : (hp.charge_limit !== undefined ? String(hp.charge_limit) : "")
    readonly property string centre: "/usr/libexec/smoky/centre "

    function run(cmd) { actions.connectSource(cmd); refresh.restart() }
    function setCharge(v) { pendingCharge = v; run("smokyctl charge " + v); chargeSettle.restart() }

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
        onNewData: function (s, data) { try { root.st = JSON.parse(data["stdout"]) } catch (e) { } }
    }
    // nmcli, bluetoothctl, kscreen-doctor, wpctl : seulement panneau ouvert
    P5Support.DataSource {
        id: etat
        objectName: "etatCentre"
        engine: "executable"
        connectedSources: root.expanded ? [root.centre + "etat"] : []
        interval: 3000
        onNewData: function (s, data) { try { root.cc = JSON.parse(data["stdout"]) } catch (e) { } }
    }
    P5Support.DataSource {
        id: actions
        engine: "executable"
        onNewData: function (s, data) {
            var out = (data["stdout"] || "").trim()
            if (out.indexOf("err") === 0) { root.note = out.substring(4); root.noteErreur = true }
            else if (root.noteErreur) root.note = ""
            disconnectSource(s)
        }
    }
    Timer {     // relire l'état juste après une action
        id: refresh; interval: 700
        onTriggered: { etat.disconnectSource(root.centre + "etat"); if (root.expanded) etat.connectSource(root.centre + "etat") }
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
    }

    // ---------------------------------------------------------------- tuile (62 px de haut, deux par rangée)
    component Tile: Rectangle {
        id: tile
        property string title: ""
        property string detail: ""
        property string aide: ""         // ce que fait le toucher (lecteur d'écran)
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
            Text { textFormat: Text.PlainText; width: parent.width; text: tile.detail; color: tile.on ? tile.tint : Theme.dim; font.family: Theme.text; font.pixelSize: 12; elide: Text.ElideRight }
        }
        MouseArea { id: tileArea; anchors.fill: parent; onClicked: tile.tapped() }
        Accessible.role: Accessible.Button
        Accessible.name: tile.title + " : " + tile.detail
        Accessible.description: tile.aide
    }

    // ---------------------------------------------------------------- glissière (son, luminosité)
    // La piste fait 22 px ; la zone touchable, 44 px de haut (11 px de marge dessus et dessous), à côté de la
    // piste et non dedans : la piste coupe ce qui la dépasse (clip), le toucher y compris.
    component Glissiere: Rectangle {
        id: gl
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
                Timer { id: reset; interval: 1500; onTriggered: gl.attente = -1 }
            }
        }
        Accessible.role: Accessible.Slider
        Accessible.name: gl.titre + " " + Math.round(gl.pct) + " %"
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
                    detail: !w.present ? "…" : (w.on ? (w.ssid || "aucun réseau") : "désactivé")
                    aide: "Toucher pour " + (w.on ? "couper" : "allumer") + " le Wi-Fi"
                    onTapped: if (w.present) root.run(root.centre + "wifi " + (w.on ? "off" : "on"))
                }
                Tile {
                    title: "Bluetooth"
                    readonly property var b: root.cc.bt || ({})
                    on: b.on === true
                    detail: !b.present ? "…" : (b.on ? (b.device || "aucun appareil") : "désactivé")
                    aide: "Toucher pour " + (b.on ? "couper" : "allumer") + " le Bluetooth"
                    onTapped: if (b.present) root.run(root.centre + "bt " + (b.on ? "off" : "on"))
                }
                Tile {
                    title: "Mode"
                    on: true
                    tint: root.accent
                    detail: root.st.mode || "—"
                    aide: "Toucher pour ouvrir SMOKY Helper"
                    onTapped: { root.run("smoky-helper"); root.expanded = false }
                }
                Tile {
                    title: "Écran"
                    readonly property var s: root.cc.screen || ({})
                    on: s.present === true && s.hz >= 100
                    detail: !s.present ? "…" : s.hz + " Hz · " + (s.hz >= 100 ? "fluide" : "économie")
                    aide: "Toucher pour passer entre 60 et 120 Hz"
                    onTapped: {
                        if (!s.present || !s.rates || s.rates.length < 2) return
                        var target = s.hz >= 100 ? s.rates[0] : s.rates[s.rates.length - 1]
                        root.run(root.centre + "hz " + target)
                    }
                }
                Tile {
                    // le Z13 ne signale pas le mode tablette : la rotation automatique ne marche pas, d'où ce bouton.
                    // Le détail ne dit que l'orientation (« … · toucher pour tourner » était coupé, audit du 22 déc.).
                    title: "Rotation"
                    readonly property var s: root.cc.screen || ({})
                    detail: !s.present ? "…" : (s.orientation || "paysage")
                    aide: "Toucher pour tourner l'écran d'un quart de tour"
                    onTapped: if (s.present) root.run(root.centre + "tourner")
                }
                Tile {
                    // couper / rendre le son d'un toucher, sans perdre le volume réglé
                    title: "Son"
                    readonly property var so: root.cc.sound || ({})
                    on: so.present === true && !so.muted
                    detail: !so.present ? "…" : (so.muted ? "coupé" : (so.pct || 0) + " %")
                    aide: "Toucher pour " + (so.muted ? "rendre" : "couper") + " le son"
                    onTapped: if (so.present) root.run(root.centre + "muet " + (so.muted ? "off" : "on"))
                }
            }

            Glissiere {
                visible: (root.cc.sound || {}).present === true
                titre: "Volume"
                etat: (root.cc.sound || {}).muted && attente < 0 ? " · coupé" : ""
                nomPiste: "pisteSon"
                valeur: (root.cc.sound || {}).muted ? 0 : ((root.cc.sound || {}).pct || 0)
                onGlisse: (v) => actions.connectSource(root.centre + "son " + v)
                onLache: (v) => root.run(root.centre + "son " + v)
            }

            Glissiere {
                visible: (root.cc.brightness || {}).present === true
                titre: "Luminosité"
                nomPiste: "pisteLum"
                minimum: 5                       // jamais un écran noir
                valeur: (root.cc.brightness || {}).pct || 0
                onGlisse: (v) => actions.connectSource(root.centre + "lum " + v)
                onLache: (v) => root.run(root.centre + "lum " + v)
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
                onConfirmed: {
                    root.run("smokyctl gpu standard")
                    root.note = "Redémarre, puis ouvre le verrou du câble"; root.noteErreur = false
                }
            }
            Text {
                visible: !root.beast && root.st.on_ac === false
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: "Sur batterie : " + (root.hp.gpu_current === "eco" ? "dGPU coupé" : "dGPU à la demande")
                      + ", écran à " + (((root.cc.screen || {}).hz || 0) >= 100 ? "120 Hz" : "60 Hz") + "."
                color: Theme.faint; font.family: Theme.text; font.pixelSize: 12; lineHeight: 1.3
            }
            Text {
                textFormat: Text.PlainText
                visible: root.note !== ""
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: root.note
                color: root.noteErreur ? Theme.emberSoft : Theme.glacier; font.family: Theme.text; font.pixelSize: 12
            }
        }
    }
}
