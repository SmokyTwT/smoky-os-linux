// Fenêtre « XG Mobile détecté » : remplace la notification, plus visible et dans le style SMOKY.
// Étapes : question → (enregistrement) → prêt à redémarrer, ou erreur.
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Window
import Smoky

Window {
    id: win
    objectName: "fenetreXG"
    width: 520; height: 310
    minimumWidth: 420; minimumHeight: 290
    visible: true
    color: "transparent"
    flags: Qt.Dialog | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    title: "XG Mobile détecté"

    // "question" | "travail" | "pret" | "erreur" (mis à jour par xg.etape)
    readonly property string etape: xg ? xg.etape : "question"

    Rectangle {
        id: panneau
        anchors.fill: parent
        radius: Theme.radiusLg
        color: Theme.surface
        border.color: Theme.stroke
        // lueur braise en haut, comme le fond « Smoky Braise »
        Rectangle {
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 1 }
            height: parent.height * 0.55; radius: Theme.radiusLg
            gradient: Gradient {
                GradientStop { position: 0; color: "#33FF6A45" }
                GradientStop { position: 1; color: "#00FF6A45" }
            }
        }
        MouseArea { // déplacer la fenêtre sans barre de titre
            anchors.fill: parent
            onPressed: win.startSystemMove()
        }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 28
            spacing: 12

            Text {
                text: "XG MOBILE"
                color: Theme.emberSoft; font.family: Theme.display; font.pixelSize: 12
                font.letterSpacing: 3; font.weight: Font.DemiBold
            }
            ChromeText {
                text: win.etape === "pret" ? "Prêt pour BEAST" : (win.etape === "erreur" ? "BEAST impossible" : "RTX 3080 branchée")
                pixelSize: win.width < 496 ? 30 : 38       // « RTX 3080 branchée » sortait de la fenêtre à sa largeur minimale
                warm: true
            }
            Text {
                objectName: "texteXG"
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: Theme.ink; font.family: Theme.text; font.pixelSize: Theme.sizeBody
                lineHeight: 1.15
                text: win.etape === "pret"
                      ? "Enregistre ton travail, puis redémarre : la RTX 3080 s'active avant l'écran de connexion."
                      : win.etape === "erreur" ? xg.erreur
                      : win.etape === "travail" ? "Enregistrement du mode XG Mobile…"
                      : "Passer en BEAST ? Le bureau passe en braise, profil performances, écran à 120 Hz. "
                        + "La carte graphique s'active au prochain redémarrage."
            }
            Item { Layout.fillHeight: true }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Button {
                    id: secondaire
                    objectName: "boutonPlusTard"
                    Layout.fillWidth: true; Layout.preferredHeight: Theme.touch
                    text: win.etape === "erreur" ? "Fermer" : "Plus tard"
                    enabled: win.etape !== "travail"
                    onClicked: xg.fermer()
                    background: Rectangle {
                        radius: Theme.radiusMd
                        color: secondaire.hovered ? Theme.hover : Theme.raised
                        border.color: secondaire.visualFocus ? Theme.ink : Theme.strokeStrong
                        opacity: secondaire.enabled ? 1 : 0.45
                    }
                    contentItem: Text {
                        text: secondaire.text; color: Theme.ink
                        font.family: Theme.text; font.pixelSize: Theme.sizeBody
                        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                    }
                }
                Button {
                    id: principal
                    objectName: "boutonBeast"
                    visible: win.etape !== "erreur"
                    Layout.fillWidth: true; Layout.preferredHeight: Theme.touch
                    text: win.etape === "pret" ? "Redémarrer maintenant" : "Passer en BEAST"
                    enabled: win.etape !== "travail"
                    focus: true
                    onClicked: win.etape === "pret" ? xg.redemarrer() : xg.beast()
                    background: Rectangle {
                        radius: Theme.radiusMd
                        color: principal.hovered ? Theme.alpha(Theme.ember, 0.22) : Theme.dangerFill
                        border.color: Theme.ember; border.width: 1.5
                        opacity: principal.enabled ? 1 : 0.45
                    }
                    contentItem: Text {
                        text: principal.text; color: Theme.emberSoft
                        font.family: Theme.text; font.pixelSize: Theme.sizeBody; font.weight: Font.DemiBold
                        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                    }
                }
            }
        }
    }
    Shortcut { sequence: "Escape"; enabled: win.etape !== "travail"; onActivated: xg.fermer() }
}
