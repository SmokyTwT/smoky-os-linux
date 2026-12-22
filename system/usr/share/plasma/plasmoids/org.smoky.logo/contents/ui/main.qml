// Logo SMOKY de la barre du haut, comme la maquette : « smoky » en Unbounded Bold 15 px, rempli du
// dégradé argent de la maquette (blanc → gris → blanc → gris foncé → clair, à 100°). Un clic ouvre le menu des
// applications (le lanceur placé au début du dock), comme le logo Pomme d'un Mac.
// Couleurs : jetons de Theme seulement (l'ancien gris 9A9AA2 de la palette « Chrome Smoke » est devenu Theme.faint).
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as P5Support
import Smoky

PlasmoidItem {
    id: root
    preferredRepresentation: compactRepresentation
    toolTipMainText: "SMOKY OS"
    toolTipSubText: "Applications"

    // dégradé argent de la maquette (blanc → gris → blanc → gris foncé → argent), en jetons de Theme
    readonly property var argent: [[0.00, Qt.lighter(Theme.ink, 1.05)], [0.30, Theme.faint], [0.52, Theme.ink],
                                   [0.78, Qt.darker(Theme.faint, 1.5)], [1.00, Theme.silver]]

    // même commande avec qdbus6 (Fedora) ou qdbus : ouvre/ferme le lanceur d'applications
    readonly property string ouvrir: "for q in qdbus6 qdbus-qt6 qdbus; do command -v $q >/dev/null && exec $q org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.activateLauncherMenu; done"

    P5Support.DataSource {
        id: exec
        engine: "executable"
        onNewData: (src) => disconnectSource(src)
    }

    // Plasma 6 récent n'affiche plus la petite vue d'un widget sans vue complète (barre vide sur le Z13,
    // 18 déc.) : la même vue sert aux deux.
    compactRepresentation: vue
    fullRepresentation: vue

    Component {
        id: vue
        MouseArea {
            id: zone
            objectName: "logoSmoky"
            hoverEnabled: true
            Layout.minimumWidth: mot.implicitWidth + 14
            Layout.preferredWidth: mot.implicitWidth + 14
            Layout.fillHeight: true
            onClicked: exec.connectSource("sh -c '" + root.ouvrir + "'")

            TextMetrics { id: mesure; font.family: "Unbounded"; font.weight: Font.Bold; font.pixelSize: 15; text: "smoky" }
            Canvas {                              // Context2D : marche partout, sans shader
                id: mot
                objectName: "motSmoky"
                anchors.centerIn: parent
                readonly property real implicitW: Math.ceil(mesure.advanceWidth) + 2
                width: implicitW; height: 22
                implicitWidth: implicitW
                scale: zone.pressed ? 0.94 : (zone.containsMouse ? 1.04 : 1.0)
                Behavior on scale { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                onPaint: {
                    var ctx = getContext("2d")
                    ctx.reset()
                    ctx.font = "bold 15px \"Unbounded\""
                    var g = ctx.createLinearGradient(0, 0, width, height * 0.18)      // 100° comme la maquette
                    for (var i = 0; i < root.argent.length; i++)
                        g.addColorStop(root.argent[i][0], String(root.argent[i][1]))
                    ctx.fillStyle = g
                    ctx.fillText("smoky", 1, 16)
                }
                Component.onCompleted: requestPaint()
            }
        }
    }
}
