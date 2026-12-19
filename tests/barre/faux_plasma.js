// Faux moteur de script Plasma (panels, widgets, config) pour tester les scripts « updates » de SMOKY.
// Entrée : JSON de l'état (argv[2]) ; un ou plusieurs scripts (argv[3]…), exécutés dans l'ordre ;
// sortie : état final en JSON.
const fs = require("fs");
const etat = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
let nextId = 100;
const conteneurs = {};
function Widget(type, id, conf) {
    this.type = type; this.id = id || nextId++; this.conf = conf || {}; this.groupe = "General"; this.retire = false;
    this.readConfig = function (k, d) { const g = this.conf[this.groupe] || {}; return k in g ? g[k] : d; };
    this.writeConfig = function (k, v) { (this.conf[this.groupe] = this.conf[this.groupe] || {})[k] = v; };
    Object.defineProperty(this, "currentConfigGroup", { set: function (g) { this.groupe = g.join("/"); } });
    this.remove = function () { this.retire = true; };
}
function Panneau(p) {
    this.location = p.location; this.height = p.height || 30; this._w = p.widgets.map(w => new Widget(w.type, w.id, w.conf));
    this.conf = {}; this.groupe = "General";
    this.widgets = function () { return this._w.filter(w => !w.retire); };
    this.addWidget = function (type) {
        if ((etat.inconnus || []).indexOf(type) >= 0) return null;
        const w = new Widget(type);
        if (type === "org.kde.plasma.systemtray" && !etat.zoneDansLaBarre) { const c = new Widget("tray-containment"); conteneurs[c.id] = c; w.conf.General = { SystrayContainmentId: c.id }; }
        this._w.push(w); return w;
    };
    this.writeConfig = function (k, v) { (this.conf[this.groupe] = this.conf[this.groupe] || {})[k] = v; };
    Object.defineProperty(this, "currentConfigGroup", { set: function (g) { this.groupe = g.join("/"); } });
}
const ps = etat.panels.map(p => new Panneau(p));
for (const p of ps) for (const w of p._w) if (w.type === "org.kde.plasma.systemtray" && !etat.zoneDansLaBarre) {
    const c = new Widget("tray-containment"); conteneurs[c.id] = c; w.conf.General = Object.assign({ SystrayContainmentId: c.id }, w.conf.General || {});
}
global.panels = () => ps;
global.desktopById = id => conteneurs[id] || null;
global.print = m => console.error(m);
for (const s of process.argv.slice(3)) eval(fs.readFileSync(s, "utf8"));
const out = ps.map(p => ({ location: p.location, height: p.height, order: (p.conf.General || {}).AppletOrder,
    widgets: p.widgets().map(w => ({ id: w.id, type: w.type, conf: w.conf,
        // Plasma récent (zoneDansLaBarre) : la zone est le widget lui-même, ses réglages sont les siens
        tray: w.type !== "org.kde.plasma.systemtray" ? undefined
            : ((w.conf.General || {}).SystrayContainmentId ? conteneurs[w.conf.General.SystrayContainmentId].conf : w.conf) })) }));
console.log(JSON.stringify(out));
