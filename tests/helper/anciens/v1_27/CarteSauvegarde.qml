// SMOKY Helper, carte « Sauvegarde » : copie locale des données des applis (commande smoky-sauvegarde, sauvegarde.py).
// Noms de clés, de dossiers et de cahiers : venus de l'extérieur, donc toujours en texte brut.
import QtQuick
import QtQuick.Layouts
import Smoky

Glass {
    id: carte
    objectName: "carteSauvegarde"
    readonly property var sauvegarde: helper.sauvegarde
    // l'état n'est lu qu'une fois la carte à l'écran (calculé par le Loader de main.qml) : rien de plus au démarrage
    readonly property bool aLEcran: parent !== null && parent.aLEcran === true
    readonly property var e: sauvegarde.etat
    readonly property var vue: sauvegarde.apercu
    readonly property string occupe: sauvegarde.occupe
    readonly property bool libre: occupe === "" && e.pret === true
    readonly property var archives: e.sauvegardes || []
    property bool choix: false              // liste des sauvegardes ouverte
    property bool toutes: false
    property bool details: false
    // un instant à l'écran, pas seulement traversé par la mise en page ou par un défilement rapide
    Timer { interval: 150; running: carte.aLEcran; onTriggered: carte.sauvegarde.lire() }
    Connections { target: carte.sauvegarde; function onRestauree() { carte.choix = false } }
    // Clé branchée ou retirée pendant qu'on était ailleurs : relu au retour dans la fenêtre
    Connections {
        target: Qt.application
        function onStateChanged() { if (Qt.application.state === Qt.ApplicationActive && carte.aLEcran) carte.sauvegarde.lire() }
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

        Caption { text: "Sauvegarde" }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 2
            Texte {
                objectName: "sauvegardeTitre"
                text: carte.e.pret ? carte.e.titre : carte.sauvegarde.erreur !== "" ? "Indisponible" : "Lecture…"
                color: carte.e.pret && carte.e.retard ? Theme.amber : Theme.ink
                font.pixelSize: Theme.sizeTitle; font.weight: Font.DemiBold
            }
            Texte { visible: text !== ""; text: carte.e.detail || "" }
            Texte { visible: carte.e.pret === true; text: "Dans " + (carte.e.dossier || "") }
        }
        Texte {
            objectName: "sauvegardeProbleme"
            visible: text !== ""
            text: carte.sauvegarde.erreur !== "" ? carte.sauvegarde.erreur : (carte.e.probleme || "")
            color: Theme.emberSoft; font.pixelSize: 13
            Accessible.role: Accessible.AlertMessage
            Accessible.name: text
        }
        // Après une restauration : ce que la sauvegarde ne contient pas, gardé à l'écran quelques jours
        ColumnLayout {
            visible: (carte.e.rappels || []).length > 0
            Layout.fillWidth: true
            spacing: 4
            Texte { text: "Restauration faite. Il te reste à :"; color: Theme.ink; font.pixelSize: 13 }
            Repeater {
                model: carte.e.rappels || []
                Texte { required property var modelData; objectName: "sauvegardeRappel"; text: "•  " + modelData; font.pixelSize: 13 }
            }
        }

        Chip {
            objectName: "sauvegarderMaintenant"
            Layout.fillWidth: true
            text: carte.occupe === "faire" ? "Sauvegarde en cours…" : "Sauvegarder maintenant"
            enabled: carte.libre
            onClicked: carte.sauvegarde.faire()
        }

        // Restauration annulable (ou interrompue) : en deux touchers, comme tout ce qui remplace des fichiers
        ConfirmButton {
            objectName: "annulerRestauration"
            Layout.fillWidth: true
            implicitHeight: Math.max(Theme.touch, implicitContentHeight + 16)
            visible: (carte.e.annuler || "") !== ""
            enabled: carte.libre
            text: carte.occupe === "annuler" ? "Annulation en cours…" : (carte.e.annuler || "")
            confirmText: "Toucher encore : remettre les fichiers d'avant"
            onConfirmed: carte.sauvegarde.annuler()
        }

        Texte { text: "Où sauvegarder"; color: Theme.ink; font.pixelSize: Theme.sizeBody; Layout.topMargin: 4 }
        Flow {
            Layout.fillWidth: true
            spacing: 8
            Chip {
                objectName: "sauvegardeIci"
                text: "Ce PC"
                active: carte.e.defaut === true
                enabled: carte.libre
                Accessible.name: "Sauvegarder sur : ce PC, dossier Documents"
                onClicked: carte.sauvegarde.choisir("")
            }
            Repeater {
                model: carte.e.cles || []
                Chip {
                    required property var modelData
                    objectName: "sauvegardeCle"
                    text: modelData.nom
                    libre: true
                    width: Math.min(implicitWidth, colonne.width)
                    active: carte.e.cle === modelData.nom
                    enabled: carte.libre
                    Accessible.name: "Sauvegarder sur : " + modelData.nom
                    onClicked: carte.sauvegarde.choisir(modelData.chemin)
                }
            }
            Chip {
                objectName: "sauvegardeAutreDossier"
                text: "Autre dossier…"
                active: carte.e.pret === true && !carte.e.defaut && carte.e.cle === ""
                enabled: carte.libre
                Accessible.name: "Sauvegarder dans un autre dossier"
                onClicked: { choixDossier.active = true; choixDossier.item.open() }
            }
        }
        Texte {
            text: carte.e.cle ? "Laisse la clé branchée jusqu'à la fin de la copie."
                : carte.e.defaut === false ? "Si ce dossier est sur ce PC, il ne protège pas d'une panne de son disque."
                : "Même disque que tes fichiers : protège d'une fausse manœuvre, pas d'une panne. Une clé USB ou une carte "
                  + "microSD est plus sûre : branche-la et ouvre-la dans Fichiers, elle s'affichera ici."
        }
        Loader {
            id: choixDossier
            active: false
            visible: false
            source: "ChoixDossier.qml"
        }
        Connections {
            target: choixDossier.item
            function onAccepted() { carte.sauvegarde.choisir(choixDossier.item.selectedFolder.toString()) }
        }

        Chip {
            objectName: "sauvegardeAuto"
            Layout.fillWidth: true
            text: "Sauvegarder chaque jour : " + (carte.e.auto ? "oui" : "non")
            active: carte.e.auto === true
            enabled: carte.libre
            Accessible.name: "Sauvegarde automatique chaque jour"
            onClicked: carte.sauvegarde.automatique(!carte.e.auto)
        }
        Texte {
            text: "Seulement si un fichier a changé, si la clé est là et si la batterie n'est pas basse. "
                  + "Les " + (carte.e.garder || 10) + " dernières sauvegardes sont gardées."
        }

        MesDocuments {
            Layout.fillWidth: true
            visible: carte.e.pret === true
            sauvegarde: carte.sauvegarde
            libre: carte.libre
        }

        // Restaurer : choisir une sauvegarde, voir ce qui changerait, puis confirmer
        Chip {
            objectName: "ouvrirRestauration"
            Layout.fillWidth: true
            visible: carte.archives.length > 0
            text: carte.choix ? "Fermer la restauration" : "Restaurer les applis…"
            enabled: carte.occupe === ""
            Accessible.name: carte.choix ? "Fermer la restauration" : "Restaurer une sauvegarde"
            onClicked: { carte.choix = !carte.choix; if (!carte.choix) carte.sauvegarde.fermerApercu() }
        }
        ColumnLayout {
            visible: carte.choix && carte.archives.length > 0
            Layout.fillWidth: true
            spacing: 6
            Repeater {
                model: carte.toutes ? carte.archives : carte.archives.slice(0, 3)
                ColumnLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: 2
                    Chip {
                        objectName: "sauvegardeDatee"
                        Layout.fillWidth: true
                        text: modelData.date
                        libre: true
                        active: carte.vue.nom === modelData.nom
                        enabled: carte.libre && modelData.bonne
                        Accessible.name: "Voir la sauvegarde du " + modelData.date + ", " + modelData.nom.slice(-10, -4)
                        onClicked: carte.sauvegarde.voir(modelData.nom)
                    }
                    Texte { text: modelData.detail; horizontalAlignment: Text.AlignHCenter; color: modelData.bonne ? Theme.dim : Theme.emberSoft }
                }
            }
            Chip {
                visible: carte.archives.length > 3
                Layout.fillWidth: true
                text: carte.toutes ? "Seulement les 3 dernières" : "Toutes les sauvegardes (" + carte.archives.length + ")"
                onClicked: carte.toutes = !carte.toutes
            }
        }
        ColumnLayout {
            id: apercu
            objectName: "sauvegardeApercu"
            visible: carte.choix && carte.archives.length > 0 && carte.vue.nom !== undefined
            Layout.fillWidth: true
            spacing: 6
            Texte {
                text: carte.vue.change ? "Ce qui changerait avec la sauvegarde du " + carte.vue.date : "Tout est déjà comme dans cette sauvegarde."
                color: Theme.ink; font.pixelSize: Theme.sizeBody
            }
            Repeater {
                model: carte.vue.change ? carte.vue.lignes : []
                Texte { required property var modelData; text: "•  " + modelData; font.pixelSize: 13 }
            }
            Texte { visible: (carte.vue.rappels || []).length > 0; text: "Ensuite, il restera à faire :" }
            Repeater {
                model: carte.vue.rappels || []
                Texte { required property var modelData; text: "•  " + modelData; font.pixelSize: 13 }
            }
            Texte {
                visible: carte.vue.change > 0
                text: "L'état actuel est mis de côté : tu pourras annuler."
            }
            Texte {
                visible: (carte.vue.ouvertes || []).length > 0
                text: "Ferme d'abord : " + (carte.vue.ouvertes || []).join(", ")
                color: Theme.emberSoft; font.pixelSize: 13
            }
            Chip {
                objectName: "revoirApercu"
                visible: (carte.vue.ouvertes || []).length > 0
                Layout.fillWidth: true
                text: "C'est fermé, continuer"
                enabled: carte.libre
                onClicked: carte.sauvegarde.voir(carte.vue.nom)
            }
            ConfirmButton {
                objectName: "restaurerSauvegarde"
                Layout.fillWidth: true
                visible: carte.vue.change > 0 && (carte.vue.ouvertes || []).length === 0
                enabled: carte.libre
                text: carte.occupe === "restaurer" ? "Restauration en cours…" : "Restaurer cette sauvegarde"
                confirmText: "Toucher encore : remplacer les fichiers"
                onConfirmed: carte.sauvegarde.restaurer(carte.vue.nom)
            }
        }

        Texte {
            objectName: "sauvegardeNonChiffree"
            text: "L'archive n'est pas chiffrée : toute personne qui l'a peut la lire. Aucun mot de passe ni jeton n'y entre."
            color: Theme.ink
        }
        Chip {
            objectName: "sauvegardeExclus"
            Layout.fillWidth: true
            text: carte.details ? "Masquer le détail" : "Ce qui n'y est pas"
            enabled: carte.e.pret === true
            Accessible.name: carte.details ? "Masquer ce qui n'est pas sauvegardé" : "Voir ce qui n'est pas sauvegardé"
            onClicked: carte.details = !carte.details
        }
        Repeater {
            model: carte.details ? (carte.e.exclus || []) : []
            Texte { required property var modelData; text: "•  " + modelData }
        }
    }
}
