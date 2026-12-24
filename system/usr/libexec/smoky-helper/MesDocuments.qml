// SMOKY Helper, carte « Sauvegarde », partie « Mes documents » (v1.25) : Documents, Images et Bureau copiés sur une clé à
// chaque sauvegarde, et retour d'un fichier (commande « smoky-sauvegarde documents », sauvegarde.py).
// Noms de fichiers et de dossiers : toujours en texte brut.
import QtQuick
import QtQuick.Layouts
import Smoky

ColumnLayout {
    id: partie
    required property var sauvegarde
    property bool libre: false
    readonly property var docs: sauvegarde.etat.documents || ({ choix: [] })
    readonly property var mesure: sauvegarde.mesure
    readonly property string occupe: sauvegarde.occupe
    readonly property bool prets: (mesure.dossiers || []).length > 0
    property bool ouvert: false
    property bool recherche: false
    spacing: 10

    component Texte: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: Theme.dim
        font.family: Theme.text
        font.pixelSize: Theme.sizeSmall
    }

    Texte { text: "Mes documents"; color: Theme.ink; font.pixelSize: Theme.sizeBody; Layout.topMargin: 4 }
    Texte {
        objectName: "documentsTitre"
        text: partie.docs.titre || "Documents, Images et Bureau ne sont pas encore sauvegardés."
        color: partie.docs.retard ? Theme.amber : Theme.dim
    }
    Texte {
        objectName: "documentsProbleme"
        visible: text !== ""
        text: partie.docs.probleme || ""
        color: Theme.emberSoft; font.pixelSize: 13
        Accessible.role: Accessible.AlertMessage
        Accessible.name: text
    }
    Chip {
        objectName: "documentsChoisir"
        Layout.fillWidth: true
        text: partie.occupe === "mesure" ? "Calcul de la taille…" : partie.ouvert ? "Fermer le choix" : "Choisir les dossiers"
        enabled: partie.libre
        Accessible.name: partie.ouvert ? "Fermer le choix des dossiers" : "Choisir les dossiers à sauvegarder"
        onClicked: { partie.ouvert = !partie.ouvert; if (partie.ouvert) partie.sauvegarde.mesurer() }
    }
    ColumnLayout {
        visible: partie.ouvert && partie.prets
        Layout.fillWidth: true
        spacing: 6
        Repeater {
            model: partie.mesure.dossiers || []
            ColumnLayout {
                id: ligne
                required property var modelData
                readonly property bool choisi: partie.docs.choix.indexOf(modelData.cle) >= 0
                Layout.fillWidth: true
                spacing: 2
                Chip {
                    objectName: "documentsDossier"
                    Layout.fillWidth: true
                    text: ligne.modelData.nom + (ligne.choisi ? " : oui" : " : non")
                    active: ligne.choisi
                    enabled: partie.libre && ligne.modelData.present
                    Accessible.name: "Sauvegarder le dossier " + ligne.modelData.nom
                    onClicked: partie.sauvegarde.basculer(ligne.modelData.cle)
                }
                Texte { objectName: "documentsTaille"; text: ligne.modelData.detail; horizontalAlignment: Text.AlignHCenter }
            }
        }
        Texte {
            objectName: "documentsPlace"
            visible: text !== ""
            text: partie.mesure.place || ""
            color: partie.mesure.manque ? Theme.amber : Theme.dim
        }
        Texte {
            text: "Copiés avec « Sauvegarder maintenant ». La première copie peut être longue : tu peux fermer cette fenêtre. "
                  + "Ensuite, seuls les fichiers modifiés sont copiés ; les anciennes versions restent 90 jours. La copie n'est "
                  + "pas chiffrée : garde la clé chez toi."
        }
        Texte { visible: (partie.mesure.laisses || []).length > 0; text: "Laissés de côté :"; color: Theme.ink }
        Repeater {
            model: partie.mesure.laisses || []
            Texte { required property var modelData; text: "•  " + modelData }
        }
        Texte { text: "Jamais copiés :"; color: Theme.ink }
        Repeater {
            model: partie.mesure.exclus || []
            Texte { required property var modelData; text: "•  " + modelData }
        }
    }

    Chip {
        objectName: "documentsRetrouver"
        Layout.fillWidth: true
        visible: partie.docs.faits === true
        text: partie.recherche ? "Fermer la recherche" : "Retrouver un fichier…"
        enabled: partie.occupe === ""
        Accessible.name: partie.recherche ? "Fermer la recherche" : "Retrouver un fichier sauvegardé"
        onClicked: partie.recherche = !partie.recherche
    }
    ColumnLayout {
        visible: partie.recherche && partie.docs.faits === true
        Layout.fillWidth: true
        spacing: 6
        Field {
            id: mot
            objectName: "documentsMot"
            Layout.fillWidth: true
            placeholderText: "Nom du fichier"
            enabled: partie.libre
            onAccepted: partie.sauvegarde.chercher(text)
        }
        Chip {
            objectName: "documentsChercher"
            Layout.fillWidth: true
            text: partie.occupe === "chercher" ? "Recherche…" : "Chercher dans la copie"
            enabled: partie.libre && mot.text.trim() !== ""
            onClicked: partie.sauvegarde.chercher(mot.text)
        }
        Texte { objectName: "documentsResultat"; visible: text !== ""; text: partie.sauvegarde.trouves.titre || "" }
        Repeater {
            model: partie.sauvegarde.trouves.fichiers || []
            ColumnLayout {
                id: trouve
                required property var modelData
                Layout.fillWidth: true
                spacing: 2
                Chip {
                    objectName: "documentsTrouve"
                    Layout.fillWidth: true
                    text: trouve.modelData.nom
                    libre: true
                    enabled: partie.libre
                    Accessible.name: "Remettre " + trouve.modelData.nom + ", " + trouve.modelData.detail
                    onClicked: partie.sauvegarde.remettre(trouve.modelData.ref, trouve.modelData.copie)
                }
                Texte { text: trouve.modelData.detail; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WrapAnywhere }
            }
        }
        Texte { text: "Touche un fichier pour le remettre à sa place. Celui du PC n'est jamais remplacé : s'il est différent, la copie est posée à côté." }
        ConfirmButton {
            objectName: "documentsTout"
            Layout.fillWidth: true
            implicitHeight: Math.max(Theme.touch, implicitContentHeight + 16)
            enabled: partie.libre
            text: partie.occupe === "tout" ? "Retour des fichiers en cours…" : "PC neuf : remettre tout ce qui manque"
            confirmText: "Toucher encore : remettre les fichiers absents"
            onConfirmed: partie.sauvegarde.toutRemettre()
        }
    }
}
