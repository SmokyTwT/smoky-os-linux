// Ce que montre la fenêtre, pour Claude (smoky_ui/assistant.py) : son texte visible et son image, seulement quand une
// question est envoyée avec « Joindre la fenêtre ». Un champ de mot de passe n'est jamais lu. Sans « claude » dans le
// contexte (appli non branchée, tests), ce composant ne fait rien.
import QtQuick

Item {
    id: regard
    readonly property var claude_: typeof claude !== "undefined" ? claude : null
    readonly property bool branche: claude_ !== null
    visible: false

    function ouvrir() { if (branche) claude_.ouvrir() }

    function lire(item, sortie, profondeur) {
        if (!item || !item.visible || item.opacity === 0 || profondeur > 60 || sortie.length > 1500) return
        const cache = item.echoMode !== undefined && item.echoMode !== TextInput.Normal
        if (cache) return
        // un bouton et son libellé portent le même texte : écrit une fois
        if (typeof item.text === "string" && item.text.trim() !== "" && sortie[sortie.length - 1] !== item.text) sortie.push(item.text)
        for (const e of item.children) lire(e, sortie, profondeur + 1)
    }

    Connections {
        target: regard.claude_
        function onRegarder() {
            const w = regard.Window.window
            if (!w) return
            const lignes = []
            regard.lire(w.contentItem, lignes, 0)
            regard.claude_.vu(lignes.join("\n"), w)
        }
    }
    Connections {
        target: regard.branche ? regard.Window.window : null
        function onClosing() { regard.claude_.fermer() }
    }
}
