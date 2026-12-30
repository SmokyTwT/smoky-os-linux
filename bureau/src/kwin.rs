//! Tout ce qui est propre à KWin et aux démons de KDE encore présents, et rien d'autre : la liste des fenêtres, la touche Windows, les
//! affichages de volume et de luminosité, la fermeture des fenêtres. Un autre compositeur fournira `Fenetres` et les deux mêmes fonctions.

use crate::{Bureau, Nouvelle};
use futures_util::StreamExt;
use smithay_client_toolkit::reexports::calloop::channel::Sender;
use smithay_client_toolkit::reexports::client::globals::GlobalList;
use smithay_client_toolkit::reexports::client::{Connection, Dispatch, QueueHandle};
use wayland_protocols_plasma::plasma_window_management::client::org_kde_plasma_window::{self, OrgKdePlasmaWindow};
use wayland_protocols_plasma::plasma_window_management::client::org_kde_plasma_window_management::{self, OrgKdePlasmaWindowManagement};

const ACTIVE: u32 = 1;
const REDUITE: u32 = 2;
const HORS_BARRE: u32 = 0x1000;

pub struct Fenetre {
    objet: OrgKdePlasmaWindow,
    /// identifiant de l'appli, celui de son fichier .desktop en général
    pub appli: String,
    pub titre: String,
    /// x, y, largeur, hauteur sur le bureau
    pub cadre: (i32, i32, i32, i32),
    etat: u32,
}

impl Fenetre {
    pub fn active(&self) -> bool {
        self.etat & ACTIVE != 0
    }
    pub fn reduite(&self) -> bool {
        self.etat & REDUITE != 0
    }
    pub fn activer(&self) {
        self.objet.set_state(ACTIVE | REDUITE, ACTIVE);
    }
    pub fn reduire(&self) {
        self.objet.set_state(REDUITE, REDUITE);
    }
}

/// Fenêtres ouvertes, dites par KWin quand elles changent. KWin réserve ce protocole aux programmes dont le fichier .desktop le demande
/// (/usr/share/applications/smoky-bureau.desktop).
#[derive(Default)]
pub struct Fenetres {
    gestion: Option<OrgKdePlasmaWindowManagement>,
    liste: Vec<Fenetre>,
    pub change: bool,
}

impl Fenetres {
    pub fn new(g: &GlobalList, qh: &QueueHandle<Bureau>) -> Fenetres {
        Fenetres { gestion: g.bind(qh, 13..=16, ()).ok(), ..Default::default() }
    }
    pub fn connues(&self) -> bool {
        self.gestion.is_some()
    }
    /// Celles qui ont leur place dans le dock.
    pub fn liste(&self) -> impl Iterator<Item = &Fenetre> {
        self.liste.iter().filter(|f| f.etat & HORS_BARRE == 0)
    }
}

impl Dispatch<OrgKdePlasmaWindowManagement, ()> for Bureau {
    fn event(b: &mut Self, g: &OrgKdePlasmaWindowManagement, e: org_kde_plasma_window_management::Event, _: &(), _: &Connection, qh: &QueueHandle<Self>) {
        if let org_kde_plasma_window_management::Event::WindowWithUuid { uuid, .. } = e {
            let objet = g.get_window_by_uuid(uuid, qh, ());
            b.fenetres.liste.push(Fenetre { objet, appli: String::new(), titre: String::new(), cadre: (0, 0, 0, 0), etat: HORS_BARRE });
        }
    }
}

impl Dispatch<OrgKdePlasmaWindow, ()> for Bureau {
    fn event(b: &mut Self, o: &OrgKdePlasmaWindow, e: org_kde_plasma_window::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        use org_kde_plasma_window::Event as E;
        let Some(i) = b.fenetres.liste.iter().position(|f| f.objet == *o) else { return };
        let f = &mut b.fenetres.liste[i];
        match e {
            E::TitleChanged { title } => f.titre = crate::avis::propre(&title, 120).replace('\n', " "),
            E::AppIdChanged { app_id } => f.appli = crate::avis::propre(&app_id, 200),
            E::StateChanged { flags } => f.etat = flags,
            E::Geometry { x, y, width, height } => f.cadre = (x, y, width as i32, height as i32),
            E::Unmapped => {
                o.destroy();
                b.fenetres.liste.remove(i);
            }
            _ => return,
        }
        b.fenetres.change = true;
    }
}

pub const LUMINOSITE: &str = "Luminosité";

/// Les démons de KDE (touches de volume : kded6 ; luminosité : powerdevil) appellent plasmashell par ce nom.
struct Osd(Sender<Nouvelle>);

impl Osd {
    fn jauge(&self, nom: &str, pourcent: i32) {
        let _ = self.0.send(Nouvelle::Osd(nom.into(), Some(pourcent.clamp(0, 150) as u32)));
    }
}

#[zbus::interface(name = "org.kde.osdService")]
impl Osd {
    #[zbus(name = "volumeChanged")]
    fn volume(&self, percent: i32, _maximum_percent: i32) {
        self.jauge("Volume", percent);
    }
    #[zbus(name = "microphoneVolumeChanged")]
    fn micro(&self, percent: i32) {
        self.jauge("Micro", percent);
    }
    #[zbus(name = "brightnessChanged")]
    fn luminosite(&self, percent: i32) {
        self.jauge(LUMINOSITE, percent);
    }
    #[zbus(name = "screenBrightnessChanged")]
    fn luminosite_ecran(&self, percent: i32, _id: String, _nom: String, _priorite: i32, _ecran: (i32, i32, i32, i32)) {
        self.jauge(LUMINOSITE, percent);
    }
    #[zbus(name = "keyboardBrightnessChanged")]
    fn clavier(&self, percent: i32) {
        self.jauge("Clavier", percent);
    }
    #[zbus(name = "showText")]
    fn texte(&self, _icone: String, texte: String) {
        let _ = self.0.send(Nouvelle::Osd(crate::avis::propre(&texte, 60).replace('\n', " "), None));
    }
}

#[zbus::proxy(interface = "org.kde.KGlobalAccel", default_service = "org.kde.kglobalaccel", default_path = "/kglobalaccel")]
trait Raccourcis {
    #[zbus(name = "doRegister")]
    fn inscrire(&self, action: &[&str]) -> zbus::Result<()>;
    #[zbus(name = "allActionsForComponent")]
    fn actions(&self, action: &[&str]) -> zbus::Result<Vec<Vec<String>>>;
    #[zbus(name = "shortcutKeys")]
    fn lire(&self, action: &[&str]) -> zbus::Result<Vec<(Vec<i32>,)>>;
    #[zbus(name = "setShortcutKeys")]
    fn touches(&self, action: &[&str], touches: &[(Vec<i32>,)], drapeaux: u32) -> zbus::Result<Vec<(Vec<i32>,)>>;
}

#[zbus::proxy(interface = "org.kde.kglobalaccel.Component", default_service = "org.kde.kglobalaccel", default_path = "/component/plasmashell")]
trait Composant {
    #[zbus(signal, name = "globalShortcutPressed")]
    fn presse(&self, composant: String, action: String, quand: i64) -> zbus::Result<()>;
}

/// Le raccourci « ouvrir le lanceur » de Plasma. L'entrée déjà enregistrée est reprise telle quelle, noms et touches compris : le
/// fichier de réglages des raccourcis ne change pas. Compte sans cette entrée (jamais ouvert dans Plasma) : pas de touche, le logo ouvre.
const COMPOSANT: &str = "plasmashell";
const LANCEUR: &str = "activate application launcher";
const PRESSE_PAPIERS: &str = "show-on-mouse-pos";
/// « présent », sans toucher aux touches enregistrées
const PRESENT: u32 = 2;

pub async fn servir(bus: &zbus::Connection, dire: &Sender<Nouvelle>) -> zbus::Result<()> {
    bus.object_server().at("/org/kde/osdService", Osd(dire.clone())).await?;
    bus.request_name("org.kde.plasmashell").await?;
    let r = RaccourcisProxy::new(bus).await?;
    // Meta+V de Plasma ; selon les versions, l'historique est inscrit à l'un ou à l'autre de ces noms
    for composant in [COMPOSANT, "klipper"] {
        match reprendre(bus, &r, composant, PRESSE_PAPIERS, dire, || Nouvelle::MenuCopies).await {
            Ok(true) => break,
            Ok(false) => {}
            Err(e) => eprintln!("SMOKY bureau : raccourci du presse-papiers : {e}"),
        }
    }
    if !reprendre(bus, &r, COMPOSANT, LANCEUR, dire, || Nouvelle::Menu).await? {
        eprintln!("SMOKY bureau : touche Windows non enregistrée par Plasma, laissée libre");
    }
    Ok(())
}

/// Faux : Plasma n'a jamais enregistré ce raccourci sur ce compte.
async fn reprendre(bus: &zbus::Connection, r: &RaccourcisProxy<'_>, composant: &str, voulue: &'static str, dire: &Sender<Nouvelle>, nouvelle: fn() -> Nouvelle) -> zbus::Result<bool> {
    let connues = r.actions(&[composant, "", "", ""]).await?;
    let Some(action) = connues.iter().find(|a| a.len() == 4 && a[1] == voulue) else { return Ok(false) };
    let action: Vec<&str> = action.iter().map(String::as_str).collect();
    let touches = r.lire(&action).await?;
    r.inscrire(&action).await?;
    r.touches(&action, &touches, PRESENT).await?;
    let mut appuis = ComposantProxy::builder(bus).path(format!("/component/{composant}")).build().await?.receive_presse().await?;
    let dire = dire.clone();
    tokio::spawn(async move {
        while let Some(a) = appuis.next().await {
            if a.args().is_ok_and(|a| a.action == voulue) {
                let _ = dire.send(nouvelle());
            }
        }
    });
    Ok(true)
}

/// Chaque fenêtre est priée de se fermer, et peut demander d'enregistrer. Faux : l'une d'elles est restée ouverte.
pub async fn fermer_les_fenetres(bus: &zbus::Connection) -> bool {
    match bus.call_method(Some("org.kde.KWin"), "/Session", Some("org.kde.KWin.Session"), "closeWaylandWindows", &()).await {
        Ok(r) => r.body().deserialize().unwrap_or(false),
        Err(e) => {
            eprintln!("SMOKY bureau : fermeture des fenêtres : {e}");
            false
        }
    }
}
