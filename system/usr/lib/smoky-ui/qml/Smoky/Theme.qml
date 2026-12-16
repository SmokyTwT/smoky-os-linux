// SMOKY — jetons de design partagés par toutes les applis SMOKY (une seule source de vérité).
// Changer une valeur ici change Helper, Notes (couleurs), Planner, Campus et Budget.
pragma Singleton
import QtQuick

QtObject {
    // ---- couleurs de la maquette : noir fumé, verre ; trois accents porteurs de sens
    readonly property color bg: "#050506"          // fond des fenêtres
    readonly property color bar: "#0E0E11"         // barres (en-tête, pied)
    readonly property color surface: "#0F0F12"     // panneaux de verre
    readonly property color raised: "#141418"      // champs, puces, lignes
    readonly property color hover: "#1A1A20"
    readonly property color stroke: "#1E1E24"      // contour des panneaux
    readonly property color strokeStrong: "#24242B"
    readonly property color track: "#1C1C22"       // fond des barres de progression
    readonly property color ink: "#F2F2F4"         // texte principal
    readonly property color dim: "#9A9AA2"         // texte secondaire (contraste ≥ 4,5:1 sur surface)
    readonly property color faint: "#82828A"       // indications, textes d'exemple (≥ 4,5:1 même sur hover)
    readonly property color glacier: "#9FB8FF"     // bleu SILENT de la maquette : sélection, information
    readonly property color ember: "#FF6A45"       // BEAST, action destructive, alerte
    readonly property color emberSoft: "#FF8A6B"   // texte d'alerte lisible
    readonly property color mint: "#6FD3A0"        // revenus, succès
    readonly property color amber: "#F0B46E"
    readonly property color dangerFill: "#2A1712"  // fond d'une action à confirmer

    // ---- typo de la maquette : Unbounded pour les titres et grands chiffres (composant ChromeText),
    //      Inter pour le texte
    readonly property string liquid: "Unbounded"             // titres : comme la maquette (v0.73)
    // Suit la police système (Helper → Apparence → Police) : l'appli SMOKY ou Plasma a déjà réglé sa
    // police par défaut. Maquette (défaut) → Inter + Unbounded ; classique → Nunito + Fredoka ;
    // fumée / liquide → leur police partout.
    readonly property string systemFamily: Qt.application.font.family
    readonly property bool liquidSystem: systemFamily === "Smoky Liquide Texte" || systemFamily === "Smoky Fumée Texte"
    readonly property bool classique: systemFamily === "Nunito"
    readonly property string display: liquidSystem ? systemFamily : (classique ? "Fredoka" : "Unbounded")
    readonly property string text: liquidSystem ? systemFamily : (classique ? "Nunito" : "Inter")
    readonly property int sizeCaption: 12
    readonly property int sizeSmall: 12
    readonly property int sizeBody: 14
    readonly property int sizeTitle: 17
    readonly property int sizeDisplay: 44

    // ---- formes et espacements (grille de 4 px)
    readonly property int radiusSm: 12
    readonly property int radiusMd: 14
    readonly property int radiusLg: 22
    readonly property int radiusXl: 30
    readonly property int space1: 4
    readonly property int space2: 8
    readonly property int space3: 12
    readonly property int space4: 16
    readonly property int space6: 24
    readonly property int touch: 44                // hauteur minimale d'une cible tactile

    // ---- mouvement
    readonly property int fast: 150
    readonly property int base: 250
    readonly property int confirmDelay: 4000       // délai avant qu'une action « à confirmer » se désarme

    function alpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }
}
