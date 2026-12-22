// SMOKY — jetons de design partagés par toutes les applis SMOKY (une seule source de vérité).
// Changer une valeur ici change Helper, Notes (couleurs), Planner, Campus, Budget, Fichiers, NAS, Visionneuse, Moniteur.
pragma Singleton
import QtQuick

QtObject {
    // ---- charte « Chrome liquide sombre » (v0.88) : noir profond, verre dépoli, argent ; trois accents
    //      porteurs de sens. Contraste du texte ≥ 4,5:1 sur tous les fonds (vérifié par tests/ui).
    readonly property color bg: "#070709"          // fond des fenêtres
    readonly property color bar: "#0E0F12"         // barre de titre
    readonly property color surface: "#111216"     // panneaux
    readonly property color raised: "#1A1C22"      // tuiles, champs, puces
    readonly property color hover: "#22252D"
    readonly property color stroke: "#24262D"      // contour des panneaux (≈ blanc 12 % sur surface)
    readonly property color strokeStrong: "#33363E"
    readonly property color track: "#1F2127"       // fond des barres de progression
    readonly property color highlight: Qt.rgba(1, 1, 1, 0.16)   // reflet en haut du verre
    readonly property color glass: Qt.rgba(20 / 255, 22 / 255, 28 / 255, 0.62)   // verre dépoli (barre, dock, menus)
    readonly property color ink: "#F2F2F4"         // texte principal (15:1 sur raised)
    readonly property color silver: "#D1D5DB"      // argent : progression, icônes, valeurs secondaires
    readonly property color dim: "#A4A8B2"         // texte secondaire (7:1 sur raised)
    readonly property color faint: "#8E95A2"       // indications, textes d'exemple (≥ 5:1 même au survol)
    readonly property color glacier: "#9FB8FF"     // SILENT, sélection, information
    readonly property color ember: "#FF6A45"       // BEAST, action destructive, alerte
    readonly property color emberSoft: "#FF8A6B"   // texte d'alerte lisible
    readonly property color mint: "#6FD3A0"        // revenus, succès
    readonly property color amber: "#F0B46E"
    readonly property color dangerFill: "#2A1712"  // fond d'une action à confirmer

    // ---- typo de la maquette : Unbounded pour les titres et grands chiffres (composant ChromeText),
    //      Inter pour le texte
    readonly property string liquid: "Unbounded"             // titres : comme la maquette (v0.73)
    // Suit la police système (Helper → Apparence → Police) : maquette (défaut) → Inter + Unbounded ;
    // classique → Nunito partout.
    readonly property string systemFamily: Qt.application.font.family
    readonly property bool classique: systemFamily === "Nunito"
    readonly property string display: classique ? "Nunito" : "Unbounded"
    readonly property string text: classique ? "Nunito" : "Inter"
    readonly property int sizeCaption: 12          // légendes, unités
    readonly property int sizeSmall: 12
    readonly property int sizeBody: 14             // texte courant (Inter 400)
    readonly property int sizeTitle: 17            // titres de carte, valeurs (Inter 600)
    readonly property int sizeSection: 13          // titres de section en capitales (Unbounded 500, espacées)
    readonly property int sizeDisplay: 44          // grands chiffres (Unbounded 300)
    readonly property int sizeAppName: 15          // nom de l'appli dans la barre de titre (Unbounded 500)

    // ---- formes et espacements (grille de 4 px) — rayons de la charte : 12 / 16 / 22 / 26
    readonly property int radiusSm: 12             // puces, tuiles
    readonly property int radiusMd: 16             // boutons, champs, cartes internes
    readonly property int radiusLg: 22             // panneaux, fenêtres
    readonly property int radiusXl: 26             // dock, grands panneaux flottants
    readonly property int space1: 4
    readonly property int space2: 8
    readonly property int space3: 12
    readonly property int space4: 16
    readonly property int space5: 20
    readonly property int space6: 24
    readonly property int touch: 44                // hauteur minimale d'une cible tactile
    readonly property int titleBar: 44             // barre de titre des applis
    readonly property int navWidth: 168            // navigation latérale

    // ---- mouvement : courbe de la charte cubic-bezier(0.22, 1, 0.36, 1)
    readonly property int fast: 150                // survol, appui
    readonly property int base: 250                // changement de page, apparition
    readonly property int slow: 900                // transition SILENT ↔ BEAST
    readonly property var easing: [0.22, 1, 0.36, 1, 1, 1]   // pour Easing.BezierSpline
    readonly property int confirmDelay: 4000       // délai avant qu'une action « à confirmer » se désarme

    function alpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }

    // ---- accessibilité (lecteur d'écran Orca) : un bouton qui n'affiche qu'un signe (« ‹ », « + ») est lu par son
    //      nom en toutes lettres. L'appli peut toujours donner un nom plus précis (Accessible.name: "Mois suivant").
    readonly property var symboles: ({
        "‹": "Précédent", "›": "Suivant", "←": "Précédent", "→": "Suivant", "↑": "Monter", "↓": "Descendre",
        "−": "Moins", "-": "Moins", "+": "Plus", "×": "Supprimer", "✕": "Fermer", "↻": "Actualiser",
        "⋯": "Plus d'actions", "…": "Plus d'actions", "☰": "Menu", "✓": "Valider"
    })
    function nomAccessible(t) {
        const s = (t || "").trim()
        return symboles[s] !== undefined ? symboles[s] : (t || "")
    }
}
