// SMOKY NAS — synchroniser des dossiers du PC avec un NAS UGREEN (SMB, rclone), style SMOKY.
// Colonne gauche : connexion et partages. Droite : synchros (sauvegarde ou deux sens) et leur état.
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import Smoky

ApplicationWindow {
    id: win
    width: 1100
    height: 720
    minimumWidth: 760
    minimumHeight: 520
    visible: true
    title: "SMOKY NAS"
    color: Theme.bg

    property string choixLocal: ""
    property string choixPartage: ""
    property string choixSens: "sauvegarde"
    Component.onCompleted: if (nas.connecte) nas.rafraichir()     // partages à jour dès l'ouverture

    // ---------------------------------------------------------------- barre du haut
    header: Rectangle {
        height: 64
        color: Theme.bar
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.stroke }
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 16; anchors.rightMargin: 16
            spacing: 10
            Image {
                source: logoUrl; visible: logoUrl !== ""
                Layout.preferredHeight: 48; Layout.preferredWidth: 84
                fillMode: Image.PreserveAspectFit; smooth: true; mipmap: true
            }
            ChromeText { objectName: "nomAppli"; text: "nas"; pixelSize: 34; Layout.alignment: Qt.AlignVCenter; Accessible.name: "nas" }   // nom de l'appli en chrome liquide
            Item { Layout.fillWidth: true }
            Text {
                text: nas.message; color: Theme.dim; font.family: Theme.text; font.pixelSize: Theme.sizeBody
                elide: Text.ElideRight; Layout.maximumWidth: 420
            }
            BusyIndicator { running: nas.occupe; visible: nas.occupe; Layout.preferredHeight: 32; Layout.preferredWidth: 32 }
            Chip {
                objectName: "boutonSync"
                text: "Synchroniser maintenant"; active: true
                enabled: nas.connecte && nas.paires.length > 0 && !nas.occupe
                onClicked: nas.synchroniser()
            }
        }
    }

    RowLayout {
        anchors.fill: parent
        anchors.margins: Theme.space6
        spacing: Theme.space6

        // ============================================================ connexion
        Glass {
            Layout.preferredWidth: 340
            Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent; anchors.margins: Theme.space6
                spacing: Theme.space3
                Caption { text: nas.connecte ? "MON NAS" : "SE CONNECTER AU NAS" }
                Text {
                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                    visible: !nas.connecte
                    text: "Adresse du NAS sur ton réseau (ex. 192.168.1.50) et ton compte UGOS. Le partage SMB doit être activé dans UGOS Pro."
                    color: Theme.dim; font.family: Theme.text; font.pixelSize: Theme.sizeSmall
                }
                Field { id: adr; objectName: "adresse"; Layout.fillWidth: true; placeholderText: "Adresse (IP ou nom)"; text: nas.adresse }
                Field { id: usr; objectName: "utilisateur"; Layout.fillWidth: true; placeholderText: "Utilisateur"; text: nas.utilisateur }
                Field {
                    id: pwd; objectName: "motdepasse"; Layout.fillWidth: true
                    placeholderText: nas.connecte ? "Mot de passe (dans le trousseau)" : "Mot de passe"
                    echoMode: TextInput.Password
                    onAccepted: connecter.clicked()
                }
                Chip {
                    id: connecter
                    Layout.fillWidth: true
                    text: nas.connecte ? "Reconnecter" : "Se connecter"; active: !nas.connecte
                    enabled: !nas.occupe
                    onClicked: { nas.seConnecter(adr.text, usr.text, pwd.text); pwd.text = "" }
                }
                Text {
                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                    text: "Le mot de passe est gardé dans le trousseau chiffré du système, jamais dans un fichier."
                    color: Theme.faint; font.family: Theme.text; font.pixelSize: Theme.sizeSmall
                }
                Rectangle { Layout.fillWidth: true; height: 1; color: Theme.stroke; visible: nas.connecte }
                Caption { text: "PARTAGES"; visible: nas.connecte }
                Flow {
                    Layout.fillWidth: true; spacing: 8; visible: nas.connecte
                    Repeater {
                        model: nas.partages
                        Chip {
                            text: modelData; active: win.choixPartage === modelData
                            onClicked: win.choixPartage = modelData
                        }
                    }
                    Chip { text: "↻"; onClicked: nas.rafraichir(); enabled: !nas.occupe; Accessible.name: "Actualiser les partages" }
                }
                Item { Layout.fillHeight: true }
                RowLayout {
                    Layout.fillWidth: true; spacing: 8; visible: nas.connecte
                    Chip { text: "Parcourir"; Layout.fillWidth: true; onClicked: nas.ouvrirFichiers(); Accessible.name: "Parcourir le NAS dans Fichiers" }
                    Chip { text: "UGOS web"; Layout.fillWidth: true; onClicked: nas.ouvrirWeb(); Accessible.name: "Ouvrir UGOS dans le navigateur" }
                }
                ConfirmButton { visible: nas.connecte; Layout.fillWidth: true; text: "Oublier ce NAS"; onConfirmed: nas.oublier() }
            }
        }

        // ============================================================ synchros
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.space4

            // Proposition d'office : sauvegarder Documents (dont SMOKY Notes), Planner et Budget
            Glass {
                objectName: "propositionSauvegarde"
                visible: nas.connecte && nas.proposition.length > 0
                Layout.fillWidth: true
                Layout.preferredHeight: propo.implicitHeight + 2 * Theme.space6
                ColumnLayout {
                    id: propo
                    anchors.fill: parent; anchors.margins: Theme.space6
                    spacing: Theme.space3
                    Caption { text: "SAUVEGARDER TES DONNÉES SMOKY" }
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        color: Theme.dim; font.pixelSize: 13
                        text: nas.proposition.map(x => x.nom).join(", ")
                              + " : copiés sur le NAS, dans « SMOKY OS », toutes les 15 min sur secteur. "
                              + "Sens unique : rien n'est jamais supprimé sur le PC."
                    }
                    RowLayout {
                        Layout.fillWidth: true; spacing: 8
                        Text {
                            Layout.fillWidth: true; color: Theme.faint; font.pixelSize: 12; wrapMode: Text.WordWrap
                            text: win.choixPartage ? "vers le partage « " + win.choixPartage + " »" : "choisis un partage à gauche"
                        }
                        Chip {
                            objectName: "boutonSauvegarderDonnees"
                            text: "Sauvegarder"; active: true
                            enabled: win.choixPartage !== "" && !nas.occupe
                            onClicked: nas.sauvegarderDonnees(win.choixPartage)
                        }
                    }
                }
            }

            Glass {
                Layout.fillWidth: true
                Layout.preferredHeight: ajout.implicitHeight + 2 * Theme.space6
                enabled: nas.connecte
                opacity: nas.connecte ? 1 : 0.5
                ColumnLayout {
                    id: ajout
                    anchors.fill: parent; anchors.margins: Theme.space6
                    spacing: Theme.space3
                    Caption { text: "NOUVELLE SYNCHRO" }
                    RowLayout {
                        Layout.fillWidth: true; spacing: 8
                        Chip {
                            Layout.fillWidth: true
                            text: win.choixLocal ? "PC : " + win.choixLocal.replace(/^file:\/\//, "") : "Choisir un dossier du PC…"
                            onClicked: dossier.open()
                        }
                        Text { text: "⇄"; color: Theme.dim; font.pixelSize: 20 }
                        Field { id: sousDossier; Layout.preferredWidth: 220; placeholderText: (win.choixPartage || "partage") + " / dossier" }
                    }
                    RowLayout {
                        spacing: 8
                        Chip { text: "Sauvegarde vers le NAS"; active: win.choixSens === "sauvegarde"; onClicked: win.choixSens = "sauvegarde" }
                        Chip { text: "Deux sens"; active: win.choixSens === "deux sens"; onClicked: win.choixSens = "deux sens" }
                        Item { Layout.fillWidth: true }
                        Chip {
                            text: "Ajouter"; active: true
                            enabled: win.choixLocal !== "" && win.choixPartage !== ""
                            onClicked: { nas.ajouterPaire(win.choixLocal, win.choixPartage, sousDossier.text, win.choixSens); sousDossier.text = "" }
                        }
                    }
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        text: win.choixSens === "sauvegarde"
                              ? "Sauvegarde : copie le PC vers le NAS, sans jamais rien supprimer sur le NAS."
                              : "Deux sens : les ajouts, modifications et suppressions vont dans les deux sens."
                        color: Theme.faint; font.family: Theme.text; font.pixelSize: Theme.sizeSmall
                    }
                }
            }

            Caption { text: "MES SYNCHROS · toutes les 15 min quand le NAS est joignable" }
            ListView {
                id: liste
                objectName: "listeSynchros"
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 10
                clip: true
                model: nas.paires
                delegate: Glass {
                    width: liste.width
                    height: 76
                    RowLayout {
                        anchors.fill: parent; anchors.leftMargin: Theme.space4; anchors.rightMargin: Theme.space4
                        spacing: Theme.space3
                        Rectangle {
                            width: 10; height: 10; radius: 5
                            color: modelData.ok === true ? Theme.mint : (modelData.ok === false ? Theme.ember : Theme.faint)
                        }
                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 2
                            Text {
                                Layout.fillWidth: true; elide: Text.ElideMiddle
                                text: modelData.nom + (modelData.sens === "deux sens" ? "  ⇄  " : "  →  ") + modelData.partage + (modelData.dossier ? "/" + modelData.dossier : "")
                                color: Theme.ink; font.family: Theme.text; font.pixelSize: Theme.sizeTitle
                            }
                            Text {
                                Layout.fillWidth: true; elide: Text.ElideRight
                                text: (modelData.retard > 0 ? "aucune synchro réussie depuis " + modelData.retard + " jours · " : "")
                                      + modelData.sens + " · " + modelData.message + (modelData.quand ? " · " + modelData.quand : "")
                                color: (modelData.ok === false || modelData.retard > 0) ? Theme.emberSoft : Theme.dim
                                font.family: Theme.text; font.pixelSize: Theme.sizeSmall
                            }
                        }
                        ConfirmButton { text: "Retirer"; onConfirmed: nas.retirerPaire(modelData.id) }
                    }
                }
                Text {
                    anchors.centerIn: parent; visible: liste.count === 0
                    text: nas.connecte ? "Aucune synchro : choisis un dossier du PC et un partage." : "Connecte-toi à ton NAS pour commencer."
                    color: Theme.faint; font.family: Theme.text; font.pixelSize: Theme.sizeBody
                }
            }
        }
    }

    FolderDialog {
        id: dossier
        title: "Dossier du PC à synchroniser"
        onAccepted: win.choixLocal = selectedFolder.toString()
    }
}
