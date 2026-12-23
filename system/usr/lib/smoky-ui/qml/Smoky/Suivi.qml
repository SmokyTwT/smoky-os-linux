// Lecture d'un état par un widget Plasma, QUAND il change (autonomie) : une seule commande « smokyctl suivre » dort
// jusqu'à ce qu'il y ait du nouveau, se termine, et est relancée avec le jeton reçu. Remplace les « cat » et les
// scripts Python relancés toutes les 5 à 30 s, écran éteint et session verrouillée compris.
// Widgets seulement (module plasma5support) : les applis SMOKY ne l'utilisent pas.
import QtQuick
import org.kde.plasma.plasma5support as P5Support

Item {
    id: suivi
    objectName: "suivi"
    visible: false
    property string sujet: ""          // « » : état de smokyd ; « planner » : emploi du temps
    property string options: ""        // « --top » : avec les applis les plus gourmandes
    property bool verrouille: false    // session verrouillée : mesures en pause, le mode et le chargeur suivent toujours
    signal recu(var donnees)           // objet JSON ; null : illisible ou commande absente

    property string jeton: "-"
    property string source: ""         // commande en cours
    property int tour: 0
    property real depart: 0

    function lancer() {
        if (source !== "") commande.disconnectSource(source)
        encore.stop()
        tour += 1                      // une source au même nom rendrait l'ancien résultat sans relancer la commande
        depart = Date.now()
        source = "smokyctl suivre " + (sujet !== "" ? sujet + " " : "") + jeton + " " + tour
                 + (options !== "" ? " " + options : "") + (verrouille ? " --pause" : "")
        commande.connectSource(source)
    }
    function repondu(data) {
        var sortie = String(data["stdout"] || ""), fin = sortie.indexOf("\n"), d = null
        source = ""
        if (fin > 0 && (data["exit code"] || 0) === 0) {
            jeton = sortie.substring(0, fin)
            try { d = JSON.parse(sortie.substring(fin + 1)) } catch (e) { }
        }
        recu(d)
        // jamais plus d'une commande par seconde ; commande absente ou en échec : nouvel essai toutes les 5 s
        encore.interval = fin > 0 ? Math.max(1, 1000 - (Date.now() - depart)) : 5000
        encore.restart()
    }
    onVerrouilleChanged: {
        if (!verrouille) jeton = "-"   // déverrouillé : tout est relu tout de suite
        lancer()
    }

    P5Support.DataSource {
        id: commande
        engine: "executable"
        onNewData: function (s, data) {
            disconnectSource(s)
            if (s === suivi.source) suivi.repondu(data)
        }
    }
    Timer { id: encore; interval: 1; running: true; onTriggered: suivi.lancer() }   // premier départ : widget prêt

    // à part : si une version de Plasma n'a pas ce module, seule la pause au verrouillage est perdue
    Loader {
        source: "Verrou.qml"
        onLoaded: item.change.connect(function (actif) { suivi.verrouille = actif })
    }
}
