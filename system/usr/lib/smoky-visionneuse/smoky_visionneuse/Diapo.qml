// Une page de PDF entière, au centre. La suivante et la précédente sont déjà dessinées (trois pages en mémoire, jamais
// plus) : la page demandée d'abord, ses voisines une fois qu'elle est prête. En attendant, l'ancienne reste affichée.
import QtQuick
import QtQuick.Controls.Basic

Item {
    id: diapo
    required property int page
    required property int total
    required property var adresse              // page → source de l'image
    property bool noir: false
    property int montree: 0                    // case affichée
    readonly property Image courante: cases.count === 3 ? cases.itemAt(page % 3) : null

    // Tout est posé ici, sans liaison : une image déjà en mémoire est prête pendant l'affectation même de sa source.
    function poser(c) {
        const s = c.rang >= 0 && c.rang < total ? adresse(c.rang) : ""
        if (c.source.toString() !== s) c.source = s
    }
    function suivre() {
        if (cases.count < 3) return
        for (let i = 0; i < 3; i++) {          // la case i prend, parmi page - 1, page et page + 1, celle de reste i par 3
            const c = cases.itemAt(i), rang = page - 1 + ((i - page + 1) % 3 + 3) % 3
            if (c.rang === rang) continue
            c.source = ""                      // jamais l'ancienne image sous le nouveau numéro
            c.rang = rang
            if (i === montree) montree = page % 3
        }
        const c = cases.itemAt(page % 3)
        poser(c)
        if (c.status === Image.Loading) return // les voisines attendent (page illisible : elles viennent quand même)
        montree = page % 3
        for (let i = 0; i < 3; i++) poser(cases.itemAt(i))
    }
    onPageChanged: suivre()
    onAdresseChanged: suivre()                 // autre taille d'écran
    Component.onCompleted: suivre()

    Repeater {
        id: cases
        model: 3
        Image {
            required property int index
            property int rang: -9
            objectName: "case" + index
            anchors.fill: parent
            fillMode: Image.PreserveAspectFit
            mipmap: true                       // la même image sert, réduite, à la vue de présentation du PC
            asynchronous: true
            visible: index === diapo.montree && !diapo.noir
            onStatusChanged: if (status === Image.Ready || status === Image.Error) diapo.suivre()
        }
    }
    BusyIndicator {
        anchors.centerIn: parent
        running: !diapo.noir && diapo.courante !== null && diapo.courante.status === Image.Loading && diapo.montree === diapo.page % 3
        visible: running
    }
}
