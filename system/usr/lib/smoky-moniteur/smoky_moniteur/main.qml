// SMOKY Moniteur : ce que fait le Z13 en ce moment, style SMOKY.
// Ligne du haut : 4 grands chiffres en chrome (processeur, mémoire, énergie, chaleur) avec leur courbe sur 2 min.
// Dessous : cartes graphiques (la RTX endormie ou réveillée), capteurs, pilotage de smokyd, programmes les plus actifs.
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Smoky

ApplicationWindow {
    id: win
    width: 1180
    height: 760
    minimumWidth: 760          // demi-écran du Z13 (768 px) : à 820, la fenêtre ne pouvait pas s'y ranger (v0.97)
    minimumHeight: 560
    visible: true
    title: "SMOKY Moniteur"
    color: Theme.bg

    readonly property var d: moniteur.donnees
    readonly property bool beast: d.mode === "BEAST"
    readonly property color accent: beast ? Theme.ember : Theme.glacier

    function go(n) { return n === undefined || n === null ? "" : (n / 1073741824).toFixed(1).replace(".", ",") + " Go" }
    function chiffre(v, dec) { return v === undefined || v === null ? "—" : Number(v).toFixed(dec || 0).replace(".", ",") }
    function watts(v, dec) { return v === undefined || v === null ? "—" : chiffre(v, dec) + " W" }
    function couleurChaleur(t) { return t >= 90 ? Theme.ember : (t >= 75 ? Theme.amber : Theme.mint) }
    // v1.16 : les listes (cartes, capteurs, programmes) ont pour modèle leur NOMBRE de lignes, pas le tableau relu
    // chaque seconde : les lignes restent créées et seuls leurs textes changent (avant : toutes recréées chaque seconde).
    function ligneDe(tableau, i) { return (tableau || [])[i] || ({}) }

    // ---------------------------------------------------------------- courbe sur 2 minutes
    // v1.16 : redessinée seulement si les points changent (historique plein et constant : watts à 0 sur secteur…)
    component Courbe: Canvas {
        id: cb
        property var valeurs: []
        property real maxi: 100
        property color teinte: win.accent
        property var dessines: []
        onValeursChanged: {
            const v = valeurs || [], a = dessines
            if (v.length === a.length && v.every((x, i) => x === a[i])) return
            dessines = v
            requestPaint()
        }
        onMaxiChanged: requestPaint()
        onTeinteChanged: requestPaint()
        onPaint: {
            const c = getContext("2d")
            c.reset()
            const v = dessines || []
            if (v.length < 2) return
            const m = Math.max(maxi, Math.max.apply(null, v))
            const pas = width / 119
            const x0 = width - (v.length - 1) * pas
            c.beginPath()
            for (let i = 0; i < v.length; i++) {
                const x = x0 + i * pas, y = height - 2 - (height - 4) * v[i] / m
                if (i === 0) c.moveTo(x, y); else c.lineTo(x, y)
            }
            c.lineWidth = 2
            c.lineJoin = "round"
            const g = c.createLinearGradient(0, 0, 0, height)
            g.addColorStop(0, "#FFFFFF"); g.addColorStop(0.5, teinte); g.addColorStop(1, "#62656D")
            c.strokeStyle = g
            c.stroke()
            c.lineTo(width, height); c.lineTo(x0, height); c.closePath()
            const f = c.createLinearGradient(0, 0, 0, height)
            f.addColorStop(0, Qt.rgba(teinte.r, teinte.g, teinte.b, 0.22)); f.addColorStop(1, Qt.rgba(teinte.r, teinte.g, teinte.b, 0))
            c.fillStyle = f
            c.fill()
        }
    }

    // ---------------------------------------------------------------- grande tuile chiffrée
    component Tuile: Glass {
        id: t
        property string titre
        property string valeur
        property string unite
        property string detail
        property var histo: []
        property real maxi: 100
        property color teinte: win.accent
        Layout.fillWidth: true
        Layout.preferredHeight: 190
        ColumnLayout {
            anchors.fill: parent; anchors.margins: Theme.space4
            spacing: 2
            // passe à la ligne si la tuile est étroite (v0.97 : « ÉNERGIE · BATTERIE » débordait sur la tuile voisine)
            Caption { text: t.titre; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            RowLayout {
                spacing: 6
                ChromeText { objectName: "valeur"; text: t.valeur; pixelSize: 48; warm: win.beast; Accessible.name: t.titre + " " + t.valeur + " " + t.unite }
                Text { text: t.unite; color: Theme.dim; font.family: Theme.display; font.pixelSize: 18; Layout.alignment: Qt.AlignBottom; Layout.bottomMargin: 8 }
            }
            // passe à la ligne (v0.97 : « 58 % · 5 h 10 restantes · limite 60 % » était coupé sous 1180 px)
            Text { textFormat: Text.PlainText; text: t.detail; color: Theme.dim; font.family: Theme.text; font.pixelSize: Theme.sizeSmall; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            Courbe { Layout.fillWidth: true; Layout.fillHeight: true; valeurs: t.histo; maxi: t.maxi; teinte: t.teinte }
        }
    }

    // ---------------------------------------------------------------- barre du haut
    // barre de titre de la charte « Chrome liquide sombre »
    header: TitleBar {
        title: "Moniteur"
        Rectangle {
            visible: d.mode !== undefined && d.mode !== ""
            radius: 14; height: 28; width: modeTxt.implicitWidth + 24
            color: Theme.alpha(win.accent, 0.12); border.color: Theme.alpha(win.accent, 0.5)
            Text { id: modeTxt; anchors.centerIn: parent; text: d.mode || ""; color: win.accent; font.family: Theme.display; font.pixelSize: 13; font.letterSpacing: 2; font.weight: Font.DemiBold }
        }
        Text {
            objectName: "alimentation"
            text: d.secteur ? "⚡ secteur" : "batterie"
            color: Theme.dim; font.family: Theme.text; font.pixelSize: Theme.sizeBody
        }
    }

    // La page défile quand la fenêtre est trop basse (jusqu'à 560 px, ou clavier tactile ouvert) : le disque et la
    // santé de la batterie sortaient de « Capteurs », la liste des programmes n'avait plus de hauteur.
    Flickable {
        id: page
        objectName: "page"
        anchors.fill: parent
        anchors.margins: Theme.space6
        clip: true
        contentWidth: width
        contentHeight: Math.max(height, colonnes.implicitHeight)
        boundsBehavior: Flickable.StopAtBounds
    ColumnLayout {
        id: colonnes
        width: page.width; height: page.contentHeight
        spacing: Theme.space4

        // ============================================================ chiffres
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space4
            Tuile {
                objectName: "tuileCpu"
                titre: "PROCESSEUR"
                valeur: chiffre(d.cpu ? d.cpu.total : null); unite: "%"
                detail: d.cpu && d.cpu.mhz ? (d.cpu.mhz / 1000).toFixed(1).replace(".", ",") + " GHz · " + d.cpu.coeurs.length + " cœurs" : ""
                histo: d.histo ? d.histo.cpu : []
            }
            Tuile {
                objectName: "tuileMemoire"
                titre: "MÉMOIRE"
                valeur: chiffre(d.memoire ? d.memoire.pourcent : null); unite: "%"
                detail: d.memoire ? go(d.memoire.utilise) + " sur " + go(d.memoire.total) : ""
                histo: d.histo ? d.histo.memoire : []
            }
            Tuile {
                objectName: "tuileEnergie"
                titre: d.secteur ? "ÉNERGIE · SECTEUR" : "ÉNERGIE · BATTERIE"
                valeur: d.batterie && d.batterie.watts !== null ? chiffre(d.batterie.watts, 1) : "—"; unite: "W"
                detail: d.batterie ? d.batterie.pourcent + " %" + (d.batterie.reste ? " · " + d.batterie.reste + (d.batterie.etat === "Charging" ? " avant la fin de charge" : " restantes") : "")
                                     + (d.batterie.limite && d.batterie.limite < 100 ? " · limite " + d.batterie.limite + " %" : "") : "pas de batterie"
                histo: d.histo ? d.histo.watts : []
                maxi: 20
                teinte: Theme.mint
            }
            Tuile {
                objectName: "tuileChaleur"
                titre: "CHALEUR"
                valeur: chiffre(d.chaleur); unite: "°C"
                detail: d.capteurs && d.capteurs.temperatures.length ? "le plus chaud : " + d.capteurs.temperatures[0].nom : ""
                histo: d.histo ? d.histo.chaleur : []
                teinte: couleurChaleur(d.chaleur || 0)
            }
        }

        // ============================================================ détails
        RowLayout {
            id: details
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.space4

            ColumnLayout {
                Layout.fillWidth: false
                Layout.preferredWidth: 360
                Layout.maximumWidth: 360
                Layout.fillHeight: true
                spacing: Theme.space4

                Glass {
                    Layout.fillWidth: true
                    Layout.preferredHeight: gpuCol.implicitHeight + 2 * Theme.space4
                    ColumnLayout {
                        id: gpuCol
                        anchors.fill: parent; anchors.margins: Theme.space4
                        spacing: Theme.space2
                        Caption { text: "CARTES GRAPHIQUES" }
                        Repeater {
                            model: (d.cartes || []).length
                            RowLayout {
                                objectName: "carte"
                                readonly property var ligne: win.ligneDe(d.cartes, index)
                                Layout.fillWidth: true; spacing: 10
                                Rectangle {
                                    width: 10; height: 10; radius: 5
                                    color: ligne.eveillee ? (ligne.nom.indexOf("RTX") >= 0 ? Theme.ember : Theme.mint) : Theme.faint
                                }
                                Text { textFormat: Text.PlainText; text: ligne.nom; color: Theme.ink; font.family: Theme.text; font.pixelSize: Theme.sizeBody; Layout.fillWidth: true }
                                Text {
                                    textFormat: Text.PlainText
                                    objectName: "detailCarte"
                                    color: Theme.dim; font.family: Theme.text; font.pixelSize: Theme.sizeSmall
                                    font.features: { "tnum": 1 }
                                    text: !ligne.eveillee ? "endormie · 0 W"
                                          : ligne.charge !== undefined && ligne.charge !== null ? ligne.charge + " %"
                                            + (ligne.degres ? " · " + ligne.degres + " °C" : "")
                                            + (ligne.watts !== undefined && ligne.watts !== null ? " · " + chiffre(ligne.watts, 1) + " W" : "")
                                          : ligne.mhz ? ligne.mhz + " MHz" : "active"
                                }
                            }
                        }
                        Text {
                            Layout.fillWidth: true; wrapMode: Text.WordWrap
                            visible: (d.cartes || []).some(c => c.nom.indexOf("RTX") >= 0 && !c.eveillee)
                            text: "La RTX dort tant qu'aucun jeu ne la demande : le Moniteur ne la réveille jamais."
                            color: Theme.faint; font.family: Theme.text; font.pixelSize: Theme.sizeSmall
                        }
                        // v1.13 : la RTX s'endort ≈ 15 s après la dernière question ; au repos, on ne la relit que
                        // toutes les 30 s (avant : chaque seconde, ce qui la gardait éveillée tant que la fenêtre était ouverte)
                        Text {
                            objectName: "noteRtxRepos"
                            Layout.fillWidth: true; wrapMode: Text.WordWrap
                            visible: (d.cartes || []).some(c => c.nom.indexOf("RTX") >= 0 && c.eveillee && c.repos)
                            text: "La RTX est éveillée mais au repos : relue toutes les 30 s seulement, pour qu'elle puisse se rendormir."
                            color: Theme.faint; font.family: Theme.text; font.pixelSize: Theme.sizeSmall
                        }
                    }
                }

                Glass {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    implicitHeight: capteursCol.implicitHeight + 2 * Theme.space4
                    ColumnLayout {
                        id: capteursCol
                        anchors.fill: parent; anchors.margins: Theme.space4
                        spacing: Theme.space2
                        Caption { text: "CAPTEURS" }
                        Repeater {
                            model: d.capteurs ? d.capteurs.temperatures.length : 0
                            RowLayout {
                                Layout.fillWidth: true
                                readonly property var ligne: win.ligneDe(d.capteurs.temperatures, index)
                                Text { textFormat: Text.PlainText; text: ligne.nom; color: Theme.ink; font.family: Theme.text; font.pixelSize: Theme.sizeBody; Layout.fillWidth: true }
                                Text { textFormat: Text.PlainText; text: ligne.degres + " °C"; color: couleurChaleur(ligne.degres); font.family: Theme.display; font.pixelSize: Theme.sizeBody; font.features: ({ "tnum": 1 }) }
                            }
                        }
                        Repeater {
                            model: d.capteurs ? d.capteurs.ventilateurs.length : 0
                            RowLayout {
                                Layout.fillWidth: true
                                readonly property var ligne: win.ligneDe(d.capteurs.ventilateurs, index)
                                Text { textFormat: Text.PlainText; text: ligne.nom; color: Theme.ink; font.family: Theme.text; font.pixelSize: Theme.sizeBody; Layout.fillWidth: true }
                                Text { textFormat: Text.PlainText; text: ligne.trmin > 0 ? ligne.trmin + " tr/min" : "à l'arrêt"; color: Theme.dim; font.family: Theme.display; font.pixelSize: Theme.sizeBody; font.features: ({ "tnum": 1 }) }
                            }
                        }
                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.stroke }
                        RowLayout {
                            Layout.fillWidth: true
                            Text { text: "Disque"; color: Theme.ink; font.family: Theme.text; font.pixelSize: Theme.sizeBody; Layout.fillWidth: true }
                            Text { text: d.disque ? go(d.disque.utilise) + " / " + go(d.disque.total) : ""; color: Theme.dim; font.family: Theme.display; font.pixelSize: Theme.sizeBody; font.features: ({ "tnum": 1 }) }
                        }
                        Rectangle {
                            Layout.fillWidth: true; height: 6; radius: 3; color: Theme.track
                            Rectangle { height: parent.height; radius: 3; width: parent.width * (d.disque ? d.disque.pourcent : 0) / 100; color: win.accent }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            visible: !!(d.batterie && d.batterie.sante)
                            Text { text: "Santé de la batterie"; color: Theme.ink; font.family: Theme.text; font.pixelSize: Theme.sizeBody; Layout.fillWidth: true }
                            Text { text: d.batterie && d.batterie.sante ? d.batterie.sante + " %" : ""; color: Theme.dim; font.family: Theme.display; font.pixelSize: Theme.sizeBody; font.features: ({ "tnum": 1 }) }
                        }
                        Item { Layout.fillHeight: true }
                    }
                }
            }

            // ======================================================== smokyd (v1.13)
            // Ce que smokyd publie dans /run/smoky/state.json (déjà relu pour le mode : aucune mesure en plus).
            // Colonne de droite : la liste des programmes rétrécit (elle coupe proprement), jusqu'à trois lignes.
            ColumnLayout {
                id: droite
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: Theme.space4

                Glass {
                    id: carteSd
                    objectName: "carteSmokyd"
                    Layout.fillWidth: true
                    Layout.preferredHeight: sdCol.implicitHeight + 2 * Theme.space4
                    readonly property var sd: d.smokyd || ({})
                    ColumnLayout {
                        id: sdCol
                        anchors.fill: parent; anchors.margins: Theme.space4
                        spacing: Theme.space2
                        Caption { text: "PILOTAGE · SMOKYD"; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                        readonly property var lignesSd: [
                            { nom: "Mode", valeur: !carteSd.sd.present ? "—"
                                  : (carteSd.sd.mode || "—") + (carteSd.sd.choisi === true ? " · choisi dans Helper"
                                  : carteSd.sd.choisi === false ? " · automatique" : "") },
                            { nom: "Puissance du processeur", valeur: win.watts(carteSd.sd.cpu_watts, 1) },
                            { nom: "Limite longue (PL1)", valeur: win.watts(carteSd.sd.cpu_pl1_w, 0) }
                        ]
                        Repeater {
                            model: 3
                            RowLayout {
                                objectName: "ligneSmokyd"
                                readonly property var ligne: sdCol.lignesSd[index]
                                Layout.fillWidth: true
                                spacing: Theme.space3
                                Text { textFormat: Text.PlainText; text: ligne.nom; color: Theme.ink; font.family: Theme.text; font.pixelSize: Theme.sizeBody; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                                Text { textFormat: Text.PlainText; text: ligne.valeur; color: Theme.dim; font.family: Theme.display; font.pixelSize: Theme.sizeBody; font.features: ({ "tnum": 1 }); horizontalAlignment: Text.AlignRight }
                            }
                        }
                        Text {
                            objectName: "smokydAbsent"
                            visible: !(d.smokyd && d.smokyd.present)
                            Layout.fillWidth: true; wrapMode: Text.WordWrap
                            text: "smokyd ne répond pas : mode et puissance inconnus."
                            color: Theme.faint; font.family: Theme.text; font.pixelSize: Theme.sizeSmall
                        }
                        // avis de smokyd (ex. v1.12 : BEAST arrêté sur batterie) : titre court, détail en dessous
                        RowLayout {
                            objectName: "avisSmokyd"
                            visible: !!(d.smokyd && d.smokyd.avis_titre)
                            Layout.fillWidth: true
                            Layout.topMargin: Theme.space1
                            spacing: Theme.space3
                            Rectangle {
                                Layout.preferredWidth: 3; Layout.fillHeight: true; radius: 1.5
                                color: d.smokyd && d.smokyd.avis_alerte ? Theme.ember : Theme.glacier
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Text {
                                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                                    text: d.smokyd ? d.smokyd.avis_titre || "" : ""
                                    color: d.smokyd && d.smokyd.avis_alerte ? Theme.ember : Theme.glacier
                                    font.family: Theme.text; font.pixelSize: Theme.sizeBody; font.weight: Font.DemiBold
                                }
                                Text {
                                    textFormat: Text.PlainText
                                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                                    visible: text !== ""
                                    text: d.smokyd ? d.smokyd.avis_message || "" : ""
                                    color: Theme.dim; font.family: Theme.text; font.pixelSize: Theme.sizeSmall
                                }
                            }
                        }
                    }
                }

                // ======================================================== programmes
                Glass {
                    id: carteProgrammes
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    implicitHeight: programmesCol.implicitHeight + 2 * Theme.space4
                    ColumnLayout {
                        id: programmesCol
                        anchors.fill: parent; anchors.margins: Theme.space4
                        spacing: Theme.space2
                        // Titre sur sa ligne, en-têtes de colonnes en dessous (v0.97 : les trois titres en capitales se
                        // chevauchaient sous 1180 px, « PROCESSEUR » ne tenait pas dans sa colonne de 110 px)
                        Caption { text: "PROGRAMMES LES PLUS ACTIFS"; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                        RowLayout {
                            Layout.fillWidth: true
                            Item { Layout.fillWidth: true }
                            Text { text: "Processeur"; color: Theme.dim; font.family: Theme.text; font.pixelSize: Theme.sizeSmall; Layout.preferredWidth: 110; horizontalAlignment: Text.AlignRight }
                            Text { text: "Mémoire"; color: Theme.dim; font.family: Theme.text; font.pixelSize: Theme.sizeSmall; Layout.preferredWidth: 90; horizontalAlignment: Text.AlignRight }
                        }
                        // liste sans une ligne entière à l'écran (fenêtre basse, page pas descendue jusqu'à elle) :
                        // programmes relus toutes les 3 s seulement
                        Binding { target: moniteur; property: "processusVus"; value: liste.montree >= 40 }
                        ListView {
                            id: liste
                            objectName: "listeProcessus"
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.minimumHeight: 120
                            readonly property real haut: details.y + droite.y + carteProgrammes.y + programmesCol.y + y
                            readonly property real montree: Math.min(haut + height, page.contentY + page.height)
                                                            - Math.max(haut, page.contentY)
                            clip: true
                            interactive: false
                            model: (d.processus || []).length
                            delegate: Item {
                                width: liste.width
                                height: 40
                                readonly property var ligne: win.ligneDe(d.processus, index)
                                Rectangle {
                                    anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter
                                    height: 30; radius: 10
                                    width: Math.max(0, parent.width - 200) * Math.min(1, ligne.cpu / 100)
                                    color: Theme.alpha(win.accent, 0.10)
                                }
                                RowLayout {
                                    anchors.fill: parent; anchors.leftMargin: 10
                                    Text { textFormat: Text.PlainText; objectName: "libelleLibre"; text: ligne.nom; color: Theme.ink; font.family: Theme.text; font.pixelSize: Theme.sizeBody; elide: Text.ElideRight; Layout.fillWidth: true }
                                    Text { text: chiffre(ligne.cpu, 1) + " %"; color: ligne.cpu >= 50 ? Theme.amber : Theme.dim; font.family: Theme.display; font.pixelSize: Theme.sizeBody; font.features: ({ "tnum": 1 }); Layout.preferredWidth: 110; horizontalAlignment: Text.AlignRight }
                                    Text { text: ligne.memoire >= 1073741824 ? go(ligne.memoire) : Math.round(ligne.memoire / 1048576) + " Mo"; color: Theme.dim; font.family: Theme.display; font.pixelSize: Theme.sizeBody; font.features: ({ "tnum": 1 }); Layout.preferredWidth: 90; horizontalAlignment: Text.AlignRight }
                                }
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            text: "Mesuré chaque seconde (programmes : toutes les 2 s), en pause quand la fenêtre est cachée · watts moyennés sur 10 s"; wrapMode: Text.WordWrap
                            color: Theme.faint; font.family: Theme.text; font.pixelSize: Theme.sizeSmall
                        }
                    }
                }
            }
        }
    } }
}
