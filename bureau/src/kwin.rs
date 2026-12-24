//! Tout ce qui est propre à KWin et aux démons de KDE encore présents, et rien d'autre : la touche Windows, les affichages de volume et de
//! luminosité, la fermeture des fenêtres. Un autre compositeur fournira les trois mêmes fonctions.

use crate::Nouvelle;
use futures_util::StreamExt;
use smithay_client_toolkit::reexports::calloop::channel::Sender;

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
        self.jauge("Luminosité", percent);
    }
    #[zbus(name = "screenBrightnessChanged")]
    fn luminosite_ecran(&self, percent: i32, _id: String, _nom: String, _priorite: i32, _ecran: (i32, i32, i32, i32)) {
        self.jauge("Luminosité", percent);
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
    #[zbus(name = "setShortcutKeys")]
    fn touches(&self, action: &[&str], touches: &[(Vec<i32>,)], drapeaux: u32) -> zbus::Result<Vec<(Vec<i32>,)>>;
}

#[zbus::proxy(interface = "org.kde.kglobalaccel.Component", default_service = "org.kde.kglobalaccel", default_path = "/component/plasmashell")]
trait Composant {
    #[zbus(signal, name = "globalShortcutPressed")]
    fn presse(&self, composant: String, action: String, quand: i64) -> zbus::Result<()>;
}

/// Le raccourci « ouvrir le lanceur » de Plasma, avec son identifiant : celui choisi par l'utilisateur est repris tel quel, et rien ne
/// change pour lui dans la session Plasma.
const LANCEUR: [&str; 4] = ["plasmashell", "activate application launcher", "Plasma", "Ouvrir le lanceur"];
const WINDOWS: i32 = 0x1000_0000;
const ALT_F1: i32 = 0x0800_0000 | 0x0100_0030;
const PRESENT: u32 = 2;
const D_ORIGINE: u32 = 8;

pub async fn servir(bus: &zbus::Connection, dire: &Sender<Nouvelle>) -> zbus::Result<()> {
    bus.object_server().at("/org/kde/osdService", Osd(dire.clone())).await?;
    bus.request_name("org.kde.plasmashell").await?;
    let r = RaccourcisProxy::new(bus).await?;
    r.inscrire(&LANCEUR).await?;
    let touches = [(vec![WINDOWS, 0, 0, 0],), (vec![ALT_F1, 0, 0, 0],)];
    r.touches(&LANCEUR, &touches, PRESENT | D_ORIGINE).await?;
    r.touches(&LANCEUR, &touches, PRESENT).await?;
    let mut appuis = ComposantProxy::new(bus).await?.receive_presse().await?;
    let dire = dire.clone();
    tokio::spawn(async move {
        while let Some(a) = appuis.next().await {
            if a.args().is_ok_and(|a| a.action == LANCEUR[1]) {
                let _ = dire.send(Nouvelle::Menu);
            }
        }
    });
    Ok(())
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
