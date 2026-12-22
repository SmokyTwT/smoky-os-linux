// Message passager (charte « Chrome liquide sombre ») : pilule de verre en bas au centre, qui flotte au-dessus du
// contenu sans jamais le pousser (v1.02 : remplace les pieds de fenêtre de 30 px, souvent vides, de Budget et
// Fichiers, qui coupaient la navigation latérale). Visible 3,5 s ; « garder » la laisse affichée (copie en cours).
// Usage : Toast { text: appli.message }  et, pour remontrer un message identique, appeler montrer().
// Accessibilité : rôle d'alerte, et chaque message montré est annoncé (poli) par le lecteur d'écran.
import QtQuick

Rectangle {
    id: toast
    property string text: ""
    property bool garder: false
    property int duree: 3500

    function montrer() {
        if (toast.text === "") return
        toast.opacity = 1
        minuteur.restart()
        // lecteur d'écran : le message est lu sans voler le focus (Qt 6.8 et plus ; sans effet sans lecteur)
        if (typeof toast.Accessible.announce === "function") toast.Accessible.announce(toast.text, Accessible.Polite)
    }

    anchors.horizontalCenter: parent ? parent.horizontalCenter : undefined
    anchors.bottom: parent ? parent.bottom : undefined
    anchors.bottomMargin: Theme.space6
    z: 100
    width: Math.min(texte.implicitWidth + 2 * Theme.space5, (parent ? parent.width : 480) - 2 * Theme.space6)
    height: Math.max(40, texte.implicitHeight + Theme.space4)
    radius: height / 2
    color: Theme.hover
    border.color: Theme.strokeStrong
    opacity: 0
    visible: opacity > 0
    Accessible.role: Accessible.AlertMessage
    Accessible.name: toast.text

    Text {
        textFormat: Text.PlainText
        id: texte
        anchors.centerIn: parent
        width: Math.min(implicitWidth, toast.width - 2 * Theme.space5)
        text: toast.text
        color: Theme.ink
        font.family: Theme.text
        font.pixelSize: 13
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        maximumLineCount: 2
        elide: Text.ElideRight
    }

    onTextChanged: if (text === "") opacity = 0; else montrer()    // message effacé : fondu, jamais de pilule vide
    onGarderChanged: if (garder) { opacity = 1 } else { minuteur.restart() }

    Timer {
        id: minuteur
        interval: toast.duree
        onTriggered: if (!toast.garder) toast.opacity = 0
    }
    Behavior on opacity { NumberAnimation { duration: Theme.base; easing.type: Easing.OutCubic } }
}
