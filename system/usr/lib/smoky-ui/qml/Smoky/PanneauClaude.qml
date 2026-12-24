// Panneau « Claude » commun aux applis SMOKY (smoky_ui/assistant.py). Tout texte est montré tel quel (PlainText).
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Smoky

ApplicationWindow {
    id: win
    width: 440; height: 680
    minimumWidth: 340; minimumHeight: 420
    title: "Claude · " + assistant.appli
    color: Theme.bg

    function envoyer(q) {
        if (assistant.occupe || q.trim() === "") return
        assistant.demander(q)
        if (assistant.erreur === "") champ.text = ""
    }
    // une page de la conversation, au clavier (le champ garde le focus)
    function defiler(sens) {
        fil.contentY = Math.max(fil.originY, Math.min(fil.contentY + sens * fil.height * 0.8,
                                                     fil.originY + Math.max(0, fil.contentHeight - fil.height)))
        fil.suivre = fil.atYEnd
    }
    Shortcut { sequence: "Escape"; onActivated: win.close() }
    Shortcut { sequence: "PgUp"; onActivated: win.defiler(-1) }
    Shortcut { sequence: "PgDown"; onActivated: win.defiler(1) }
    Connections { target: assistant; function onRendue(question) { if (champ.text === "") champ.text = question } }

    header: TitleBar {
        title: "Claude"
        context: "dans " + assistant.appli
        Chip { objectName: "claudeEffacer"; text: "Effacer"; visible: assistant.echanges.length > 0; onClicked: assistant.effacer() }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space4
        spacing: Theme.space3

        ListView {
            id: fil
            objectName: "claudeFil"
            Layout.fillWidth: true; Layout.fillHeight: true
            clip: true
            spacing: Theme.space3
            model: assistant.echanges.length
            boundsBehavior: Flickable.StopAtBounds
            // la réponse s'écrit : on la suit, sauf si l'utilisateur est remonté lire
            property bool suivre: true
            onMovementEnded: suivre = atYEnd
            onContentHeightChanged: if (suivre) positionViewAtEnd()
            onCountChanged: { suivre = true; positionViewAtEnd() }
            delegate: Rectangle {
                id: bulle
                required property int index
                readonly property var e: assistant.echanges[index] || ({ moi: false, texte: "" })
                width: fil.width - (e.moi ? 40 : 0)
                x: e.moi ? 40 : 0
                implicitHeight: texte.implicitHeight + 24
                radius: Theme.radiusMd
                color: e.moi ? Theme.alpha(Theme.glacier, 0.14) : Theme.surface
                border.color: e.moi ? Theme.alpha(Theme.glacier, 0.4) : Theme.stroke
                TextEdit {
                    id: texte
                    x: 14; y: 12; width: parent.width - 28
                    textFormat: TextEdit.PlainText
                    text: bulle.e.texte !== "" ? bulle.e.texte : "Claude réfléchit…"
                    readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap
                    color: bulle.e.texte !== "" ? Theme.ink : Theme.dim
                    selectionColor: Theme.alpha(Theme.glacier, 0.4)
                    font.family: Theme.text; font.pixelSize: 15
                    Accessible.role: Accessible.StaticText
                    Accessible.name: (bulle.e.moi ? "Toi : " : "Claude : ") + text
                }
            }

            ColumnLayout {
                visible: fil.count === 0
                width: parent.width
                spacing: Theme.space3
                Text {
                    Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText
                    text: assistant.installe ? "Pose une question sur ce que montre " + assistant.appli + "."
                                             : "Pour commencer, connecte ton compte Claude. C'est à faire une seule fois, pour toutes les applis."
                    color: Theme.ink; font.family: Theme.text; font.pixelSize: 16
                }
                Repeater {
                    model: assistant.installe ? ["Résume ce que je vois", "Explique-moi simplement", "Pose-moi des questions pour réviser"] : []
                    delegate: Chip {
                        required property string modelData
                        Layout.fillWidth: true
                        text: modelData
                        onClicked: win.envoyer(modelData)
                    }
                }
            }
        }

        Text {
            objectName: "claudeErreur"
            Layout.fillWidth: true
            visible: text !== ""
            text: assistant.erreur; textFormat: Text.PlainText; wrapMode: Text.Wrap
            color: Theme.emberSoft; font.family: Theme.text; font.pixelSize: 14
            Accessible.role: Accessible.AlertMessage; Accessible.name: text
        }
        Chip {
            objectName: "claudeConnecter"
            Layout.fillWidth: true
            visible: !assistant.installe || assistant.erreur.indexOf("Connecter Claude") >= 0
            text: "Connecter Claude"; active: true
            onClicked: assistant.connecter()
        }
        Chip {
            objectName: "claudeJoindre"
            Layout.fillWidth: true
            text: assistant.joindre ? "Joindre la fenêtre : oui" : "Joindre la fenêtre : non"
            active: assistant.joindre
            onClicked: assistant.joindre = !assistant.joindre
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2
            Field {
                id: champ
                objectName: "claudeChamp"
                Layout.fillWidth: true
                placeholderText: "Ta question"
                focus: true
                maximumLength: 8000
                onAccepted: win.envoyer(text)
            }
            Chip {
                objectName: "claudeEnvoyer"
                text: assistant.occupe ? "Arrêter" : "Envoyer"
                active: !assistant.occupe
                enabled: assistant.occupe || champ.text.trim() !== ""
                onClicked: assistant.occupe ? assistant.arreter() : win.envoyer(champ.text)
            }
        }
        Text {
            Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText
            text: assistant.joindre ? "À l'envoi, ta question, le texte et l'image de la fenêtre partent chez Anthropic, avec ton compte Claude."
                                    : "À l'envoi, seule la conversation part chez Anthropic, avec ton compte Claude."
            color: Theme.dim; font.family: Theme.text; font.pixelSize: 12
        }
    }
}
