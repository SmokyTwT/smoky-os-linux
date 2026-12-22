// Titre de section en capitales espacées (« AJOUTER », « PAR CATÉGORIE ») : Unbounded 500, 13 px, comme
// « ÉNERGIE » du bureau. accent : teinte facultative (glacier en SILENT, braise en BEAST).
import QtQuick

Text {
    textFormat: Text.PlainText
    property color accent: Theme.dim
    color: accent
    font.family: Theme.display
    font.pixelSize: Theme.sizeSection
    font.letterSpacing: 1.6
    font.weight: Font.Medium
    font.capitalization: Font.AllUppercase
    Accessible.role: Accessible.Heading   // lecteur d'écran : titre de section, lu dans sa casse d'origine
    Accessible.name: text
}
