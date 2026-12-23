// Faux SignalWatcher de Plasma : le test appelle lui-même dbusActiveChanged (session verrouillée ou non).
import QtQuick
QtObject { property string service; property string path; property string iface; property bool enabled: true }
