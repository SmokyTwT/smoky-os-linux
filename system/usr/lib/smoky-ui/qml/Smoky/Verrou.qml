// Session verrouillée ou non : signal de kscreenlocker sur le bus de session (aucune commande lancée, aucune question).
import QtQuick
import org.kde.plasma.workspace.dbus as DBus

Item {
    id: verrou
    signal change(bool actif)
    DBus.SignalWatcher {
        service: "org.freedesktop.ScreenSaver"
        path: "/ScreenSaver"
        iface: "org.freedesktop.ScreenSaver"
        function dbusActiveChanged(actif) { verrou.change(actif === true) }
    }
}
