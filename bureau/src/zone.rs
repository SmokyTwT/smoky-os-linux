//! Icônes des applis en fond (« StatusNotifierItem », norme de fait des bureaux Linux) et leurs menus (com.canonical.dbusmenu).
//!
//! La liste est tenue par un gardien, `org.kde.StatusNotifierWatcher` : dans cette session, un module de kded6. S'il est là, la barre se
//! déclare simplement auprès de lui ; elle ne lui dispute jamais le nom. S'il manque depuis dix secondes, elle fait elle-même le gardien.
//!
//! Tout ce qui vient d'une appli est borné et lu à part : une appli muette, bavarde ou trop grosse ne retient que sa propre icône.

use crate::avis::propre;
use futures_util::{Stream, StreamExt};
use std::collections::HashMap;
use std::io::Read;
use std::num::NonZeroUsize;
use std::path::{Path, PathBuf};
use std::pin::Pin;
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::mpsc::{UnboundedReceiver, UnboundedSender, unbounded_channel};
use tokio::sync::watch;
use tokio::task::JoinHandle;
use tokio::time::{Instant, sleep, sleep_until, timeout};
use zbus::fdo::{DBusProxy, RequestNameFlags};
use zbus::message::Header;
use zbus::object_server::SignalEmitter;
use zbus::zvariant::{Type, as_value};
use zbus::{OwnedObjectPath, OwnedVariant, Variant};
use zbus::{Connection, MatchRule, Message, MessageStream};

const GARDIEN: &str = "org.kde.StatusNotifierWatcher";
const CHEMIN_GARDIEN: &str = "/StatusNotifierWatcher";
const ELEMENT: &str = "org.kde.StatusNotifierItem";
const MENU: &str = "com.canonical.dbusmenu";
/// Au-delà, une appli en ouvre en boucle.
const APPLIS_MAX: usize = 32;
const LIGNES_MAX: usize = 100;
const MESSAGE_MAX: usize = 2 << 20;
const FICHIER_MAX: u64 = 1 << 20;
/// Une appli peut s'annoncer avant d'être prête : attendre ne coûte rien, chacune est lue à part.
const PATIENCE: Duration = Duration::from_secs(25);
/// Panneau ouvert : au-delà, « ne répond pas ».
const PATIENCE_MENU: Duration = Duration::from_secs(5);
/// Entre deux lectures d'une même appli : une icône animée ne réveille pas la barre à chaque image.
const REPOS: Duration = Duration::from_secs(1);
const SANS_GARDIEN: Duration = Duration::from_secs(10);

#[derive(Debug, Clone, PartialEq)]
pub enum Dessin {
    /// largeur, hauteur, rouge vert bleu opacité
    Points(u32, u32, Arc<Vec<u8>>),
    Png(Arc<Vec<u8>>),
    Svg(Arc<Vec<u8>>),
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct Element {
    pub cle: u32,
    pub nom: String,
    pub dessin: Option<Dessin>,
    /// tracé d'une seule couleur, à teinter
    pub symbole: bool,
    pub attention: bool,
    /// rien à signaler : dans la liste, pas dans la barre
    pub passif: bool,
    /// « Ouvrir » a un sens : l'appli n'est pas qu'un menu
    pub ouvrable: bool,
    pub menu: String,
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct Ligne {
    pub id: i32,
    pub texte: String,
    pub actif: bool,
    pub trait_: bool,
    /// None : pas une case
    pub coche: Option<bool>,
    pub sous_menu: bool,
}

#[derive(Debug)]
pub enum Dite {
    Liste(Vec<Element>),
    /// appli, sous-menu demandé (0 : le menu), lignes ; None : pas de réponse
    Menu(u32, i32, Option<Vec<Ligne>>),
    Muette(String),
}

pub enum Ordre {
    Ouvrir { cle: u32, jeton: String },
    Menu { cle: u32, parent: i32 },
    Choisir { cle: u32, id: i32, jeton: String },
}

type Dire = Arc<dyn Fn(Dite) + Send + Sync>;

// ---- lecture d'une appli

/// Une propriété du type attendu ; tout le reste (absente, autre type, trop grosse, trop lente) vaut « absente ».
async fn lire<T>(bus: &Connection, service: &str, chemin: &str, nom: &str) -> Option<T>
where
    T: Type + for<'a> serde::Deserialize<'a>,
{
    let r = bus.call_method(Some(service), chemin, Some("org.freedesktop.DBus.Properties"), "Get", &(ELEMENT, nom)).await.ok()?;
    if r.data().len() > MESSAGE_MAX {
        return None;
    }
    let corps = r.body();
    corps.deserialize::<as_value::Deserialize<'_, T>>().ok().map(|v| v.0)
}

type Images = Vec<(i32, i32, Vec<u8>)>;

/// La plus petite image d'au moins 32 points, sinon la plus grande ; opacité d'abord dans la norme, à la fin ici.
fn choisir(images: Images) -> Option<Dessin> {
    let bonne = |i: &(i32, i32, Vec<u8>)| (1..=512).contains(&i.0) && (1..=512).contains(&i.1) && i.2.len() == i.0 as usize * i.1 as usize * 4;
    let (l, h, mut p) = images.into_iter().filter(bonne).min_by_key(|i| if i.0 >= 32 { i.0 } else { 10_000 - i.0 })?;
    p.chunks_exact_mut(4).for_each(|c| c.rotate_left(1));
    Some(Dessin::Points(l as u32, h as u32, Arc::new(p)))
}

/// Fichiers possibles pour un nom d'icône, le dossier de l'appli d'abord.
fn candidats(donnees: &[PathBuf], dossier: &str, nom: &str) -> Vec<PathBuf> {
    if Path::new(nom).is_absolute() {
        return vec![nom.into()];
    }
    if nom.is_empty() || nom.len() > 200 || nom.contains('/') {
        return Vec::new();
    }
    const TAILLES: [&str; 6] = ["scalable", "32x32", "48x48", "24x24", "22x22", "64x64"];
    let mut v = Vec::new();
    let mut deux = |d: PathBuf| v.extend(["svg", "png"].map(|x| d.join(format!("{nom}.{x}"))));
    if Path::new(dossier).is_absolute() {
        deux(dossier.into());
        for t in TAILLES {
            ["apps", "status"].iter().for_each(|g| deux(Path::new(dossier).join("hicolor").join(t).join(g)));
        }
    }
    for b in donnees.iter().map(|d| d.join("icons")) {
        deux(b.join("Smoky/apps/scalable"));
        ["breeze-dark/status/22", "breeze-dark/status/24", "breeze-dark/apps/22"].iter().for_each(|d| deux(b.join(d)));
        for t in TAILLES {
            ["apps", "status"].iter().for_each(|g| deux(b.join("hicolor").join(t).join(g)));
        }
    }
    v.extend(donnees.iter().filter_map(|d| Some(d.parent()?.join("share/pixmaps").join(format!("{nom}.png")))));
    v
}

/// Un PNG d'au plus 512 points de côté, ou un SVG non compressé : ce qui se décode vite et sans surprise de mémoire.
fn image(octets: Vec<u8>) -> Option<Dessin> {
    if octets.starts_with(b"\x89PNG\r\n\x1a\n") {
        let cote = |i: usize| octets.get(i..i + 4).map(|b| u32::from_be_bytes([b[0], b[1], b[2], b[3]]));
        return (matches!(cote(16), Some(1..=512)) && matches!(cote(20), Some(1..=512))).then(|| Dessin::Png(Arc::new(octets)));
    }
    let svg = octets.len() <= 256 << 10 && std::str::from_utf8(&octets).is_ok_and(|t| t.contains("<svg"));
    svg.then(|| Dessin::Svg(Arc::new(octets)))
}

fn lire_fichier(p: &Path) -> Option<Dessin> {
    if !std::fs::metadata(p).is_ok_and(|m| m.is_file() && m.len() <= FICHIER_MAX) {
        return None;
    }
    let mut v = Vec::new();
    std::fs::File::open(p).ok()?.take(FICHIER_MAX).read_to_end(&mut v).ok()?;
    image(v)
}

async fn dessin(bus: &Connection, s: &str, c: &str, prefixe: &str, dossier: &str) -> (Option<Dessin>, bool) {
    let nom: String = lire(bus, s, c, &format!("{prefixe}IconName")).await.unwrap_or_default();
    if !nom.is_empty() {
        let (n, dossier) = (nom.clone(), dossier.to_string());
        // à part : un dossier réseau qui ne répond plus ne retient que cette icône
        let lu = tokio::task::spawn_blocking(move || candidats(&crate::applis::donnees(), &dossier, &n).iter().find_map(|p| lire_fichier(p)));
        if let Ok(Some(d)) = lu.await {
            let symbole = nom.ends_with("-symbolic") && matches!(d, Dessin::Svg(_));
            return (Some(d), symbole);
        }
    }
    (lire::<Images>(bus, s, c, &format!("{prefixe}IconPixmap")).await.and_then(choisir), false)
}

/// None : l'appli ne répond pas (encore).
async fn lire_element(bus: &Connection, cle: u32, s: &str, c: &str) -> Option<Element> {
    let texte = async |n: &str| lire::<String>(bus, s, c, n).await.map(|t| propre(&t, 60).replace('\n', " ")).filter(|t| !t.is_empty());
    let etat = lire::<String>(bus, s, c, "Status").await?;
    let dossier: String = lire(bus, s, c, "IconThemePath").await.unwrap_or_default();
    let attention = etat == "NeedsAttention";
    let (mut d, mut symbole) = if attention { dessin(bus, s, c, "Attention", &dossier).await } else { (None, false) };
    if d.is_none() {
        (d, symbole) = dessin(bus, s, c, "", &dossier).await;
    }
    let nom = match texte("Title").await {
        Some(t) => t,
        None => texte("Id").await.unwrap_or_else(|| "Appli".into()),
    };
    // chemin d'objet selon la norme, texte chez quelques applis ; « /NO_DBUSMENU » : KDE dit ainsi « pas de menu »
    let menu = match lire::<OwnedObjectPath>(bus, s, c, "Menu").await {
        Some(m) => m.to_string(),
        None => lire::<String>(bus, s, c, "Menu").await.unwrap_or_default(),
    };
    // les applis qui n'ont qu'un menu (libappindicator : Steam…) le disent rarement par ItemIsMenu, mais n'ont pas « Activate »
    let decrit = bus.call_method(Some(s), c, Some("org.freedesktop.DBus.Introspectable"), "Introspect", &()).await.ok();
    let sans_ouvrir = decrit.filter(|r| r.data().len() <= MESSAGE_MAX).and_then(|r| r.body().deserialize::<String>().ok())
        .is_some_and(|x| x.contains(ELEMENT) && !x.contains("\"Activate\""));
    Some(Element {
        cle, nom, dessin: d, symbole, attention, passif: etat == "Passive",
        ouvrable: !sans_ouvrir && !lire::<bool>(bus, s, c, "ItemIsMenu").await.unwrap_or(false),
        menu: if menu.len() > 1 && menu != "/NO_DBUSMENU" { menu } else { String::new() },
    })
}

// ---- menus

/// « _Quitter » → « Quitter », « a__b » → « a_b ».
fn sans_souligne(t: &str) -> String {
    let mut o = String::new();
    let mut c = t.chars();
    while let Some(x) = c.next() {
        if x != '_' { o.push(x) } else { o.extend(c.next()) }
    }
    o
}

type Proprietes = HashMap<String, OwnedVariant>;
type Noeud = (i32, Proprietes, Vec<OwnedVariant>);
type Enfants<'a> = Vec<as_value::Deserialize<'a, Noeud>>;

fn ligne(id: i32, p: &Proprietes) -> Option<Ligne> {
    let texte = |c: &str| p.get(c).and_then(|v| <&str>::try_from(v).ok()).unwrap_or("");
    let vrai = |c: &str| p.get(c).and_then(|v| bool::try_from(v).ok()).unwrap_or(true);
    if !vrai("visible") {
        return None;
    }
    if texte("type") == "separator" {
        return Some(Ligne { id, trait_: true, ..Default::default() });
    }
    let coche = p.get("toggle-state").and_then(|v| i32::try_from(v).ok()) == Some(1);
    let l = Ligne {
        id, texte: propre(&sans_souligne(&propre(texte("label"), 200)), 80).replace('\n', " "), actif: vrai("enabled"), trait_: false,
        coche: (!texte("toggle-type").is_empty()).then_some(coche), sous_menu: texte("children-display") == "submenu",
    };
    (!l.texte.is_empty()).then_some(l)
}

/// Ni trait au début ou à la fin, ni deux de suite.
fn ranger(v: impl Iterator<Item = Ligne>) -> Vec<Ligne> {
    let mut o: Vec<Ligne> = Vec::new();
    for l in v.take(LIGNES_MAX) {
        if !(l.trait_ && o.last().is_none_or(|x| x.trait_)) {
            o.push(l);
        }
    }
    o.pop_if(|l| l.trait_);
    o
}

async fn lire_menu(bus: &Connection, s: &str, chemin: &str, parent: i32) -> Option<Vec<Ligne>> {
    // beaucoup d'applis remplissent leur menu à ce moment-là ; celles qui ne le proposent pas répondent une erreur
    let _ = bus.call_method(Some(s), chemin, Some(MENU), "AboutToShow", &parent).await;
    // sans les images du menu : seulement ce qui s'affiche
    let voulu: &[&str] = &["type", "label", "enabled", "visible", "toggle-type", "toggle-state", "children-display"];
    let r = bus.call_method(Some(s), chemin, Some(MENU), "GetLayout", &(parent, 1i32, voulu)).await.ok()?;
    if r.data().len() > MESSAGE_MAX {
        return None;
    }
    let corps = r.body();
    let (_, (_, _, enfants)): (u32, (i32, Proprietes, Enfants<'_>)) = corps.deserialize().ok()?;
    Some(ranger(enfants.iter().filter_map(|e| ligne(e.0.0, &e.0.1))))
}

// ---- gardien de secours

struct Gardien {
    applis: Vec<(String, String)>,
    /// adresse de chaque appli : sa disparition retire l'icône
    adresses: Vec<String>,
    hotes: usize,
}

impl Gardien {
    fn noms(&self) -> Vec<String> {
        self.applis.iter().map(|(s, c)| format!("{s}{c}")).collect()
    }
}

#[zbus::interface(name = "org.kde.StatusNotifierWatcher")]
impl Gardien {
    async fn register_status_notifier_item(&mut self, service: String, #[zbus(header)] h: Header<'_>, #[zbus(signal_emitter)] e: SignalEmitter<'_>) {
        let adresse = h.sender().map(|s| s.to_string()).unwrap_or_default();
        let i = if service.starts_with('/') { (adresse.clone(), service) } else { (service, "/StatusNotifierItem".to_string()) };
        if self.applis.len() >= APPLIS_MAX || i.0.len() + i.1.len() > 512 || self.applis.contains(&i) {
            return;
        }
        let nom = format!("{}{}", i.0, i.1);
        self.applis.push(i);
        self.adresses.push(adresse);
        let _ = Self::status_notifier_item_registered(&e, &nom).await;
        let _ = self.registered_status_notifier_items_changed(&e).await;
    }

    async fn register_status_notifier_host(&mut self, _service: String, #[zbus(signal_emitter)] e: SignalEmitter<'_>) {
        self.hotes += 1;
        let _ = Self::status_notifier_host_registered(&e).await;
    }

    #[zbus(property)]
    fn registered_status_notifier_items(&self) -> Vec<String> {
        self.noms()
    }
    #[zbus(property)]
    fn is_status_notifier_host_registered(&self) -> bool {
        self.hotes > 0
    }
    #[zbus(property)]
    fn protocol_version(&self) -> i32 {
        0
    }
    #[zbus(signal)]
    async fn status_notifier_item_registered(e: &SignalEmitter<'_>, service: &str) -> zbus::Result<()>;
    #[zbus(signal)]
    async fn status_notifier_item_unregistered(e: &SignalEmitter<'_>, service: &str) -> zbus::Result<()>;
    #[zbus(signal)]
    async fn status_notifier_host_registered(e: &SignalEmitter<'_>) -> zbus::Result<()>;
}

/// Vrai : le nom était libre, la barre garde la liste.
async fn garder(bus: &Connection) -> zbus::Result<bool> {
    bus.object_server().at(CHEMIN_GARDIEN, Gardien { applis: Vec::new(), adresses: Vec::new(), hotes: 0 }).await?;
    match bus.request_name_with_flags(GARDIEN, RequestNameFlags::DO_NOT_QUEUE).await {
        Ok(_) => Ok(true),
        // kded6 est arrivé entre-temps : c'est lui
        Err(zbus::Error::NameTaken) => {
            bus.object_server().remove::<Gardien, _>(CHEMIN_GARDIEN).await?;
            Ok(false)
        }
        Err(e) => Err(e),
    }
}

async fn oublier(bus: &Connection, adresse: &str) {
    let Ok(g) = bus.object_server().interface::<_, Gardien>(CHEMIN_GARDIEN).await else { return };
    let mut x = g.get_mut().await;
    let partis: Vec<usize> = (0..x.applis.len()).rev().filter(|i| x.adresses[*i] == adresse || x.applis[*i].0 == adresse).collect();
    for i in partis {
        x.adresses.remove(i);
        let (s, c) = x.applis.remove(i);
        let _ = Gardien::status_notifier_item_unregistered(g.signal_emitter(), &format!("{s}{c}")).await;
    }
}

// ---- suivi

struct Suivie {
    cle: u32,
    nom: String,
    service: String,
    chemin: String,
    /// adresse sur le bus : celle que portent ses signaux
    adresse: String,
    element: Option<Element>,
    changee: watch::Sender<()>,
    lecture: JoinHandle<()>,
}

impl Drop for Suivie {
    fn drop(&mut self) {
        self.lecture.abort();
    }
}

struct Zone {
    bus: Connection,
    dire: Dire,
    applis: Vec<Suivie>,
    lu: UnboundedSender<(u32, Element)>,
}

impl Zone {
    /// « service/chemin » ; le chemin manque chez de vieux gardiens.
    async fn ajouter(&mut self, nom: String) {
        if self.applis.len() >= APPLIS_MAX || nom.len() > 512 || self.applis.iter().any(|a| a.nom == nom) {
            return;
        }
        let (service, chemin) = nom.find('/').map_or((nom.clone(), "/StatusNotifierItem".into()), |i| (nom[..i].to_string(), nom[i..].to_string()));
        let Ok(n) = zbus::names::BusName::try_from(service.clone()) else { return };
        let Ok(p) = DBusProxy::new(&self.bus).await else { return };
        let Ok(adresse) = p.get_name_owner(n).await else { return };
        let cle = crate::bus::numero();
        let (changee, mut voir) = watch::channel(());
        let (bus, lu, s, c) = (self.bus.clone(), self.lu.clone(), service.clone(), chemin.clone());
        let lecture = tokio::spawn(async move {
            loop {
                if let Ok(Some(e)) = timeout(PATIENCE, lire_element(&bus, cle, &s, &c)).await {
                    let _ = lu.send((cle, e));
                }
                sleep(REPOS).await;
                // dort jusqu'au prochain signal de l'appli ; plusieurs signaux n'en font qu'un
                if voir.changed().await.is_err() {
                    return;
                }
            }
        });
        self.applis.push(Suivie { cle, nom, service, chemin, adresse: adresse.to_string(), element: None, changee, lecture });
    }

    fn publier(&self) {
        (self.dire)(Dite::Liste(self.applis.iter().filter_map(|a| a.element.clone()).collect()));
    }

    fn retirer(&mut self, garder: impl Fn(&Suivie) -> bool) {
        let avant = self.applis.len();
        self.applis.retain(garder);
        if self.applis.len() != avant {
            self.publier();
        }
    }

    async fn reprendre(&mut self, hote: &str) {
        if !matches!(timeout(PATIENCE, self.recenser(hote)).await, Ok(Ok(()))) {
            eprintln!("SMOKY bureau : icônes des applis : le gardien ne répond pas");
        }
    }

    /// Demande au gardien la liste du moment.
    async fn recenser(&mut self, hote: &str) -> zbus::Result<()> {
        self.applis.clear();
        let g = |m| self.bus.call_method(Some(GARDIEN), CHEMIN_GARDIEN, Some(GARDIEN), m, &hote);
        g("RegisterStatusNotifierHost").await?;
        let r = self.bus.call_method(Some(GARDIEN), CHEMIN_GARDIEN, Some("org.freedesktop.DBus.Properties"), "Get", &(GARDIEN, "RegisteredStatusNotifierItems")).await?;
        let liste = r.body().deserialize::<as_value::Deserialize<'_, Vec<String>>>()?.0;
        for n in liste {
            self.ajouter(n).await;
        }
        self.publier();
        Ok(())
    }

    /// À part : une appli bloquée ne retient ni les autres ni la barre.
    fn agir(&self, o: Ordre) {
        let (Ordre::Ouvrir { cle, .. } | Ordre::Menu { cle, .. } | Ordre::Choisir { cle, .. }) = &o;
        let Some((a, e)) = self.applis.iter().find(|a| a.cle == *cle).and_then(|a| Some((a, a.element.clone()?))) else { return };
        let (bus, dire, s, c) = (self.bus.clone(), self.dire.clone(), a.service.clone(), a.chemin.clone());
        tokio::spawn(async move {
            let fait = timeout(PATIENCE_MENU, async {
                match &o {
                    Ordre::Menu { cle, parent } => {
                        let l = if e.menu.is_empty() { Some(Vec::new()) } else { lire_menu(&bus, &s, &e.menu, *parent).await };
                        dire(Dite::Menu(*cle, *parent, l));
                        true
                    }
                    Ordre::Ouvrir { jeton, .. } => {
                        donner(&bus, &s, &c, jeton).await;
                        bus.call_method(Some(s.as_str()), c.as_str(), Some(ELEMENT), "Activate", &(0i32, 0i32)).await.is_ok()
                    }
                    Ordre::Choisir { id, jeton, .. } => {
                        donner(&bus, &s, &c, jeton).await;
                        bus.call_method(Some(s.as_str()), e.menu.as_str(), Some(MENU), "Event", &(*id, "clicked", Variant::from(0i32), 0u32)).await.is_ok()
                    }
                }
            }).await;
            match (fait, o) {
                (Ok(true), _) => {}
                (_, Ordre::Menu { cle, parent }) => dire(Dite::Menu(cle, parent, None)),
                _ => dire(Dite::Muette(e.nom)),
            }
        });
    }
}

/// Wayland : sans ce jeton, la fenêtre de l'appli ne peut pas passer devant. Les applis qui ne le connaissent pas répondent une erreur.
async fn donner(bus: &Connection, s: &str, c: &str, jeton: &str) {
    if !jeton.is_empty() {
        let _ = bus.call_method(Some(s), c, Some(ELEMENT), "ProvideXdgActivationToken", &jeton).await;
    }
}

type Flux = Pin<Box<dyn Stream<Item = Message> + Send>>;

async fn ecouter(bus: &Connection, interface: &str) -> zbus::Result<Flux> {
    let regle = MatchRule::builder().msg_type(zbus::message::Type::Signal).interface(interface.to_string()).build()?.to_owned();
    Ok(MessageStream::for_match_rule(regle, bus, NonZeroUsize::new(64)).await?.filter_map(|m| std::future::ready(m.ok())).boxed())
}

pub async fn suivre(bus: Connection, dire: Dire, mut ordres: UnboundedReceiver<Ordre>, patience: Option<Duration>) -> zbus::Result<()> {
    let hote = format!("org.kde.StatusNotifierHost-{}", std::process::id());
    let _ = bus.request_name(hote.as_str()).await;
    let dbus = DBusProxy::new(&bus).await?;
    let mut departs = dbus.receive_name_owner_changed_with_args(&[(2, "")]).await?;
    let mut noms = dbus.receive_name_owner_changed_with_args(&[(0, GARDIEN)]).await?;
    let mut gardien = ecouter(&bus, GARDIEN).await?;
    let mut signaux = ecouter(&bus, ELEMENT).await?;
    let (lu, mut lues) = unbounded_channel();
    let mut z = Zone { bus: bus.clone(), dire, applis: Vec::new(), lu };
    let patience = patience.unwrap_or(SANS_GARDIEN);
    let present = dbus.name_has_owner(GARDIEN.try_into()?).await?;
    let mut secours = (!present).then(|| Instant::now() + patience);
    if present {
        z.reprendre(&hote).await;
    }
    loop {
        tokio::select! {
            Some(o) = ordres.recv() => z.agir(o),
            Some((cle, e)) = lues.recv() => {
                if let Some(a) = z.applis.iter_mut().find(|a| a.cle == cle) && a.element.as_ref() != Some(&e) {
                    a.element = Some(e);
                    z.publier();
                }
            }
            Some(m) = signaux.next() => {
                let h = m.header();
                let (qui, ou) = (h.sender().map(|s| s.as_str()), h.path().map(|p| p.as_str()));
                for a in z.applis.iter().filter(|a| Some(a.adresse.as_str()) == qui && Some(a.chemin.as_str()) == ou) {
                    a.changee.send_replace(());
                }
            }
            Some(m) = gardien.next() => {
                let Ok(nom) = m.body().deserialize::<String>() else { continue };
                match m.header().member().map(|m| m.as_str()) {
                    Some("StatusNotifierItemRegistered") => z.ajouter(nom).await,
                    Some("StatusNotifierItemUnregistered") => z.retirer(|a| a.nom != nom),
                    _ => {}
                }
            }
            Some(n) = noms.next() => {
                let Ok(n) = n.args() else { continue };
                if n.new_owner().is_none() {
                    z.retirer(|_| false);
                    secours = Some(Instant::now() + patience);
                } else {
                    secours = None;
                    z.reprendre(&hote).await;
                }
            }
            Some(n) = departs.next() => {
                // le gardien le dit aussi ; ici, même s'il l'oublie
                let Ok(n) = n.args() else { continue };
                let nom = n.name().as_str();
                oublier(&bus, nom).await;
                z.retirer(|a| a.adresse != nom && a.service != nom);
            }
            _ = sleep_until(secours.unwrap_or_else(Instant::now)), if secours.is_some() => {
                secours = None;
                if garder(&bus).await? {
                    eprintln!("SMOKY bureau : kded6 ne garde pas les icônes des applis, la barre s'en charge");
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::essais::{Bus, attendre, dans_un_fil};

    /// Fausse appli en fond, à la façon de Steam (`complete` : sait aussi s'ouvrir).
    struct Appli {
        titre: String,
        etat: String,
        fait: UnboundedSender<String>,
        muette: bool,
    }

    #[zbus::interface(name = "org.kde.StatusNotifierItem")]
    impl Appli {
        #[zbus(property)]
        async fn status(&self) -> String {
            if self.muette {
                std::future::pending::<()>().await;
            }
            self.etat.clone()
        }
        #[zbus(property)]
        fn title(&self) -> String {
            self.titre.clone()
        }
        #[zbus(property)]
        fn icon_pixmap(&self) -> Vec<(i32, i32, Vec<u8>)> {
            vec![(16, 16, vec![9; 1024]), (32, 32, [255, 1, 2, 3].repeat(1024)), (100_000, 1, vec![0; 4]), (64, 64, vec![7; 64 * 64 * 4])]
        }
        #[zbus(property)]
        fn menu(&self) -> OwnedObjectPath {
            OwnedObjectPath::try_from("/Menu").unwrap()
        }
        fn provide_xdg_activation_token(&self, jeton: String) {
            let _ = self.fait.send(format!("jeton {jeton}"));
        }
        fn activate(&self, _x: i32, _y: i32) {
            let _ = self.fait.send("ouvrir".into());
        }
        #[zbus(signal)]
        async fn new_status(e: &SignalEmitter<'_>, etat: &str) -> zbus::Result<()>;
    }

    struct Menu(UnboundedSender<String>);
    type N = (i32, HashMap<String, Variant<'static>>, Vec<Variant<'static>>);

    #[zbus::interface(name = "com.canonical.dbusmenu")]
    impl Menu {
        fn get_layout(&self, parent: i32, _profondeur: i32, _voulu: Vec<String>) -> (u32, N) {
            let p = |v: Vec<(&str, Variant<'static>)>| v.into_iter().map(|(c, v)| (c.to_string(), v)).collect::<HashMap<_, _>>();
            let e = |id: i32, v| Variant::from((id, p(v), Vec::<Variant<'static>>::new()));
            let trait_ = |id| e(id, vec![("type", "separator".into())]);
            let enfants = if parent == 2 {
                vec![e(21, vec![("label", "En _ligne".into()), ("toggle-type", "radio".into()), ("toggle-state", 1i32.into())])]
            } else {
                vec![trait_(9), e(1, vec![("label", "_Bibliothèque\n<b>".into())]), e(2, vec![("label", "Statut".into()), ("children-display", "submenu".into())]),
                     trait_(3), trait_(4), e(5, vec![("label", "Cachée".into()), ("visible", false.into())]), e(6, vec![("label", "Grisée".into()), ("enabled", false.into())]),
                     e(7, vec![("label", "Quitter".into())]), trait_(8)]
            };
            (1, (parent, HashMap::new(), enfants))
        }
        fn event(&self, id: i32, quoi: String, _donnee: Variant<'_>, _quand: u32) {
            let _ = self.0.send(format!("{quoi} {id}"));
        }
    }

    async fn appli(b: &Bus, titre: &str, muette: bool, fait: &UnboundedSender<String>) -> Connection {
        let c = b.relier().await;
        c.object_server().at("/Icone", Appli { titre: titre.into(), etat: "Active".into(), fait: fait.clone(), muette }).await.unwrap();
        c.object_server().at("/Menu", Menu(fait.clone())).await.unwrap();
        c
    }

    async fn inscrire(c: &Connection) {
        c.call_method(Some(GARDIEN), CHEMIN_GARDIEN, Some(GARDIEN), "RegisterStatusNotifierItem", &"/Icone").await.unwrap();
    }

    fn noms(d: &Dite) -> Option<Vec<String>> {
        if let Dite::Liste(l) = d { Some(l.iter().map(|e| e.nom.clone()).collect()) } else { None }
    }

    #[test]
    fn icones_menus_et_applis_muettes() {
        let b = Bus::new();
        dans_un_fil(async {
            // le gardien est déjà là, comme kded6 : la barre ne prend pas son nom
            let kded = b.relier().await;
            assert!(garder(&kded).await.unwrap());
            let (fait, mut faits) = unbounded_channel();
            let avant = appli(&b, "Avant\nla barre", false, &fait).await;
            inscrire(&avant).await;
            let (dire, mut dites) = unbounded_channel();
            let (ordres, o) = unbounded_channel();
            let barre = b.relier().await;
            tokio::spawn(suivre(barre.clone(), Arc::new(move |d| { let _ = dire.send(d); }), o, Some(Duration::ZERO)));
            let e = attendre(&mut dites, |d| if let Dite::Liste(l) = d { l.first().cloned() } else { None }).await;
            assert_eq!((e.nom.as_str(), e.ouvrable, e.passif, e.attention), ("Avant la barre", true, false, false));
            assert_eq!(e.dessin, Some(Dessin::Points(32, 32, Arc::new([1, 2, 3, 255].repeat(1024)))));

            // une appli qui ne répond jamais n'empêche pas la suivante d'arriver
            let muette = appli(&b, "Muette", true, &fait).await;
            inscrire(&muette).await;
            let steam = appli(&b, "Steam", false, &fait).await;
            inscrire(&steam).await;
            attendre(&mut dites, |d| (noms(d)? == ["Avant la barre", "Steam"]).then_some(())).await;

            ordres.send(Ordre::Menu { cle: e.cle, parent: 0 }).unwrap();
            let l = attendre(&mut dites, |d| if let Dite::Menu(_, 0, l) = d { l.clone() } else { None }).await;
            assert_eq!(l.iter().map(|l| (l.id, l.texte.as_str(), l.actif, l.trait_, l.sous_menu)).collect::<Vec<_>>(),
                       [(1, "Bibliothèque <b>", true, false, false), (2, "Statut", true, false, true), (3, "", false, true, false), (6, "Grisée", false, false, false), (7, "Quitter", true, false, false)]);
            ordres.send(Ordre::Menu { cle: e.cle, parent: 2 }).unwrap();
            let l = attendre(&mut dites, |d| if let Dite::Menu(_, 2, l) = d { l.clone() } else { None }).await;
            assert_eq!((l[0].texte.as_str(), l[0].coche), ("En ligne", Some(true)));

            ordres.send(Ordre::Choisir { cle: e.cle, id: 7, jeton: String::new() }).unwrap();
            assert_eq!(attendre(&mut faits, |f| Some(f.clone())).await, "clicked 7");
            ordres.send(Ordre::Ouvrir { cle: e.cle, jeton: "abc".into() }).unwrap();
            assert_eq!(attendre(&mut faits, |f| Some(f.clone())).await, "jeton abc");
            assert_eq!(attendre(&mut faits, |f| Some(f.clone())).await, "ouvrir");

            // changement d'état, puis départ
            let i = avant.object_server().interface::<_, Appli>("/Icone").await.unwrap();
            i.get_mut().await.etat = "NeedsAttention".into();
            Appli::new_status(i.signal_emitter(), "NeedsAttention").await.unwrap();
            attendre(&mut dites, |d| if let Dite::Liste(l) = d { l.iter().any(|e| e.attention).then_some(()) } else { None }).await;
            avant.close().await.unwrap();
            attendre(&mut dites, |d| (noms(d)? == ["Steam"]).then_some(())).await;

            // kded6 s'arrête : la barre prend le relais, les applis se présentent de nouveau
            kded.close().await.unwrap();
            attendre(&mut dites, |d| noms(d)?.is_empty().then_some(())).await;
            let dbus = DBusProxy::new(&steam).await.unwrap();
            while !dbus.name_has_owner(GARDIEN.try_into().unwrap()).await.unwrap() {
                sleep(Duration::from_millis(20)).await;
            }
            inscrire(&steam).await;
            attendre(&mut dites, |d| (noms(d)? == ["Steam"]).then_some(())).await;
            steam.close().await.unwrap();
            attendre(&mut dites, |d| noms(d)?.is_empty().then_some(())).await;
        });
    }

    #[test]
    fn images_bornees() {
        assert_eq!(choisir(vec![(0, 5, vec![]), (-1, 4, vec![]), (2, 2, vec![0; 3])]), None);
        assert_eq!(choisir(vec![(1, 1, vec![4, 1, 2, 3])]), Some(Dessin::Points(1, 1, Arc::new(vec![1, 2, 3, 4]))));
        let png = |l: u32| [b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR".to_vec(), l.to_be_bytes().to_vec(), 16u32.to_be_bytes().to_vec()].concat();
        assert!(image(png(64)).is_some() && image(png(50_000)).is_none() && image(png(64)[..18].to_vec()).is_none());
        assert!(image(b"<svg/>".to_vec()).is_some() && image(vec![0x1f, 0x8b, 8]).is_none());
        assert!(candidats(&[], "", "../../etc/passwd").is_empty());
        assert_eq!(candidats(&[], "/opt/jeu", "x")[0], Path::new("/opt/jeu/x.svg"));
        assert!(lire_fichier(Path::new("/dev/zero")).is_none());
        assert_eq!(sans_souligne("_Quitter a__b _"), "Quitter a_b ");
    }
}
