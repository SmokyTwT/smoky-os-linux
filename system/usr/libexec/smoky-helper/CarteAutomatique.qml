// SMOKY Helper, carte « Automatique » : ce que la session fait seule en jeu et en cours (automatique.py, smoky_auto.py).
// Le nom du jeu vient d'un programme : toujours en texte brut.
import QtQuick
import QtQuick.Layouts
import Smoky

Glass {
    id: carte
    objectName: "carteAutomatique"
    readonly property var auto: helper.automatique
    readonly property bool aLEcran: parent !== null && parent.aLEcran === true
    // un instant à l'écran, pas seulement traversé par la mise en page ou par un défilement rapide
    Timer { interval: 150; running: carte.aLEcran; onTriggered: carte.auto.lire() }
    Connections {
        target: Qt.application
        function onStateChanged() { if (Qt.application.state === Qt.ApplicationActive && carte.aLEcran) carte.auto.lire() }
    }

    implicitHeight: colonne.implicitHeight + 38

    component Texte: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: Theme.dim
        font.family: Theme.text
        font.pixelSize: Theme.sizeSmall
    }

    ColumnLayout {
        id: colonne
        x: 20; y: 18
        width: parent.width - 40
        spacing: 10

        Caption { text: "Automatique" }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 2
            Texte {
                objectName: "autoSituation"
                text: carte.auto.titre
                color: Theme.ink
                font.pixelSize: Theme.sizeTitle; font.weight: Font.DemiBold
            }
            Texte { objectName: "autoDetail"; visible: text !== ""; text: carte.auto.detail }
        }
        Texte {
            objectName: "autoErreur"
            visible: text !== ""
            text: carte.auto.erreur
            color: Theme.emberSoft; font.pixelSize: 13
            Accessible.role: Accessible.AlertMessage
            Accessible.name: text
        }

        Chip {
            objectName: "autoJeu"
            Layout.fillWidth: true
            text: "En jeu : " + (active ? "oui" : "non")
            active: carte.auto.jeu
            Accessible.name: "Automatique en jeu"
            Accessible.description: phraseJeu.text
            onClicked: carte.auto.regler("jeu", !active)
        }
        Texte {
            id: phraseJeu
            text: "Notifications en silence ; sauvegarde, synchro et indexation attendent la fin. La batterie basse s'affiche toujours."
        }
        Chip {
            objectName: "autoCours"
            Layout.fillWidth: true
            text: "En cours : " + (active ? "oui" : "non")
            active: carte.auto.cours
            Accessible.name: "Automatique en cours"
            Accessible.description: phraseCours.text
            onClicked: carte.auto.regler("cours", !active)
        }
        Texte {
            id: phraseCours
            text: "Pendant les CM, TD, TP et examens de SMOKY Planner : notifications en silence, sauf le rappel du cours suivant. "
                  + "Sur batterie, sauvegarde et synchro attendent."
        }
        Chip {
            objectName: "autoSon"
            visible: carte.auto.cours
            Layout.fillWidth: true
            text: "Couper le son en cours : " + (active ? "oui" : "non")
            active: carte.auto.son
            Accessible.name: "Couper le son en cours"
            Accessible.description: phraseSon.text
            onClicked: carte.auto.regler("son", !active)
        }
        Texte {
            id: phraseSon
            visible: carte.auto.cours
            text: "Coupé une fois, au début du cours. Si tu le remets, il reste ; à la fin, il revient comme avant."
        }
        Chip {
            objectName: "autoEcran"
            Layout.fillWidth: true
            text: "Sur un vidéoprojecteur : " + (active ? "oui" : "non")
            active: carte.auto.ecran
            Accessible.name: "Silence sur un vidéoprojecteur ou un écran externe"
            Accessible.description: phraseEcran.text
            onClicked: carte.auto.regler("ecran", !active)
        }
        Texte {
            id: phraseEcran
            text: "Notifications en silence si elles s'affichaient sur l'écran externe (seul ou principal), hors mode BEAST. "
                  + "Remises pendant ce temps, elles le restent pour cet écran."
        }
        Texte {
            text: "Puissance : sur secteur et en mode Auto, un jeu passe le processeur en profil performances, quel que soit "
                  + "« En jeu ». Un mode ou un profil d'énergie choisi par toi est gardé. Sur batterie, rien n'est augmenté."
        }
    }
}
