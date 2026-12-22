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
    // Fenêtre étroite (demi-écran du Z13, ~770 px) : colonne de gauche plus étroite et formulaire « Nouvelle
    // synchro » sur plusieurs lignes (v0.97 : à 760 px, « Ajouter », « Retirer » et le dossier sortaient de la fenêtre)
    readonly property bool narrow: width < 1000
    Component.onCompleted: if (nas.connecte) nas.rafraichir()     // partages à jour dès l'ouverture

    // ---------------------------------------------------------------- barre du haut
    // barre de titre de la charte « Chrome liquide sombre »
    header: TitleBar {
        title: "NAS"
        Text {
            textFormat: Text.PlainText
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

    // La page défile quand la fenêtre est trop basse (jusqu'à 520 px, ou clavier tactile ouvert) : la liste des
    // synchros n'avait plus de hauteur, « Parcourir » et « Oublier ce NAS » sortaient de la fenêtre.
    Flickable {
        id: page
        objectName: "page"
        anchors.fill: parent
        anchors.margins: Theme.space6
        clip: true
        contentWidth: width
        contentHeight: Math.max(height, colonnes.implicitHeight)
        boundsBehavior: Flickable.StopAtBounds
    RowLayout {
        id: colonnes
        width: page.width; height: page.contentHeight
        spacing: Theme.space6

        // ============================================================ connexion
        Glass {
            Layout.preferredWidth: win.narrow ? 300 : 340
            Layout.fillHeight: true
            implicitHeight: connexion.implicitHeight + 2 * Theme.space6
            ColumnLayout {
                id: connexion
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
                    placeholderText: nas.connecte ? "Mot de passe (enregistré)" : "Mot de passe"   // le texte dessous dit où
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
                        textFormat: Text.PlainText
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                        color: Theme.dim; font.pixelSize: 13
                        text: nas.proposition.map(x => x.nom).join(", ")
                              + " : copiés sur le NAS, dans « SMOKY OS », toutes les 15 min sur secteur. "
                              + "Sens unique : rien n'est jamais supprimé sur le PC."
                    }
                    RowLayout {
                        Layout.fillWidth: true; spacing: 8
                        Text {
                            textFormat: Text.PlainText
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
                    GridLayout {
                        Layout.fillWidth: true; columnSpacing: 8; rowSpacing: 8
                        columns: win.narrow ? 1 : 3
                        Chip {
                            Layout.fillWidth: true
                            libre: win.choixLocal !== ""             // chemin choisi : peut s'élider
                            text: win.choixLocal ? "PC : " + win.choixLocal.replace(/^file:\/\//, "") : "Choisir un dossier du PC…"
                            onClicked: dossier.open()
                        }
                        Text { visible: !win.narrow; text: "⇄"; color: Theme.dim; font.pixelSize: 20 }
                        Field {
                            id: sousDossier
                            Layout.preferredWidth: win.narrow ? -1 : 220; Layout.fillWidth: win.narrow
                            placeholderText: (win.choixPartage || "partage").replace(/</g, "‹") + " / dossier"   // un champ n'a pas de textFormat
                        }
                    }
                    GridLayout {
                        Layout.fillWidth: true; columnSpacing: 8; rowSpacing: 8
                        columns: win.narrow ? 2 : 4
                        Chip { text: "Sauvegarde vers le NAS"; active: win.choixSens === "sauvegarde"; onClicked: win.choixSens = "sauvegarde" }
                        Chip { text: "Deux sens"; active: win.choixSens === "deux sens"; onClicked: win.choixSens = "deux sens" }
                        Item { visible: !win.narrow; Layout.fillWidth: true }
                        Chip {
                            Layout.columnSpan: win.narrow ? 2 : 1; Layout.fillWidth: win.narrow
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

            Caption { text: "MES SYNCHROS · toutes les 15 min quand le NAS est joignable"; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            ListView {
                id: liste
                objectName: "listeSynchros"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 120                // au moins une synchro
                spacing: 10
                clip: true
                model: nas.paires
                delegate: Glass {
                    width: liste.width
                    // hauteur selon le texte : le message d'erreur passe à la ligne au lieu d'être coupé (v0.97)
                    height: Math.max(76, etatSynchro.implicitHeight + 24)
                    RowLayout {
                        id: etatSynchro
                        anchors.fill: parent; anchors.leftMargin: Theme.space4; anchors.rightMargin: Theme.space4
                        spacing: Theme.space3
                        Rectangle {
                            width: 10; height: 10; radius: 5
                            color: modelData.ok === true ? Theme.mint : (modelData.ok === false ? Theme.ember : Theme.faint)
                        }
                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 2
                            Text {
                                textFormat: Text.PlainText
                                objectName: "libelleLibre"          // dossiers choisis : élidés au milieu
                                Layout.fillWidth: true; elide: Text.ElideMiddle
                                text: modelData.nom + (modelData.sens === "deux sens" ? "  ⇄  " : "  →  ") + modelData.partage + (modelData.dossier ? "/" + modelData.dossier : "")
                                color: Theme.ink; font.family: Theme.text; font.pixelSize: Theme.sizeTitle
                            }
                            // état (jamais coupé) puis message de rclone (2 lignes au plus) : v0.97, l'heure et la
                            // fin de l'erreur étaient coupées par « … »
                            Text {
                                Layout.fillWidth: true; wrapMode: Text.WordWrap
                                text: (modelData.retard > 0 ? "aucune synchro réussie depuis " + modelData.retard + " jours · " : "")
                                      + modelData.sens + (modelData.quand ? " · " + modelData.quand : "")
                                color: (modelData.ok === false || modelData.retard > 0) ? Theme.emberSoft : Theme.dim
                                font.family: Theme.text; font.pixelSize: Theme.sizeSmall
                            }
                            Text {
                                textFormat: Text.PlainText
                                objectName: "libelleLibre"          // message d'outil externe, longueur quelconque
                                visible: text !== ""
                                Layout.fillWidth: true; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                                text: modelData.message
                                color: modelData.ok === false ? Theme.emberSoft : Theme.dim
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
    } }

    FolderDialog {
        id: dossier
        title: "Dossier du PC à synchroniser"
        onAccepted: win.choixLocal = selectedFolder.toString()
    }
}
