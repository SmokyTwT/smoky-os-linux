//! Réseaux Wi-Fi, par NetworkManager. Tout vit le temps du panneau : connexion au bus, écoute, recherche des réseaux.
//!
//! Le mot de passe va à NetworkManager par D-Bus et nulle part ailleurs : ni journal, ni fichier, ni ligne de commande. Comme Plasma, il est
//! déclaré « gardé par la session » : NetworkManager le confie au trousseau par l'agent de kded6 et ne l'écrit pas dans son propre fichier.

use crate::avis::propre;
use futures_util::StreamExt;
use std::collections::HashMap;
use std::num::NonZeroUsize;
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::mpsc::UnboundedReceiver;
use tokio::time::{Instant, sleep_until, timeout};
use zbus::fdo::ObjectManagerProxy;
use zbus::{OwnedObjectPath, OwnedVariant, Variant};
use zbus::{Connection, MatchRule, MessageStream};

const NM: &str = "org.freedesktop.NetworkManager";
const RACINE: &str = "/org/freedesktop/NetworkManager";
const RESEAUX_MAX: usize = 60;
const RECHERCHE: Duration = Duration::from_secs(20);
/// Les puissances changent souvent : une lecture au plus par seconde.
const REGROUPER: Duration = Duration::from_secs(1);
const PATIENCE: Duration = Duration::from_secs(10);
const CONNEXION: Duration = Duration::from_secs(90);

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Securite {
    Libre,
    /// chiffré sans mot de passe (« Enhanced Open »)
    Owe,
    Psk,
    /// WPA3 seulement
    Sae,
    /// identifiant et mot de passe (eduroam)
    Entreprise,
    /// WEP : NetworkManager ne le propose plus
    Ancienne,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Reseau {
    pub ssid: Vec<u8>,
    pub nom: String,
    /// 0 à 100
    pub force: u8,
    pub securite: Securite,
    pub connecte: bool,
    pub en_cours: bool,
    pub connu: bool,
    profil: Option<OwnedObjectPath>,
    point: OwnedObjectPath,
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct Vue {
    /// une carte Wi-Fi existe
    pub carte: bool,
    pub actif: bool,
    /// coupé par un interrupteur du PC
    pub bloque: bool,
    pub reseaux: Vec<Reseau>,
}

/// Mot de passe en transit : jamais affichable, même dans un message d'erreur.
pub struct Secret(pub String);

pub enum Ordre {
    Ouvrir,
    Fermer,
    Allumer(bool),
    Connecter(Vec<u8>, Securite, Option<Secret>),
    Deconnecter,
}

#[derive(Debug, PartialEq)]
pub enum Dite {
    /// None : NetworkManager ne répond pas
    Vue(Option<Vue>),
    /// demande partie, le résultat suivra
    Commence(String),
    Echec(String),
}

pub type Dire = Arc<dyn Fn(Dite) + Send + Sync>;
type Interfaces = HashMap<zbus::names::OwnedInterfaceName, HashMap<String, OwnedVariant>>;
type Objets = HashMap<OwnedObjectPath, Interfaces>;
type Reglages = HashMap<String, HashMap<String, OwnedVariant>>;

/// Pour les captures.
pub fn exemple(nom: &str, force: u8, securite: Securite, connecte: bool, connu: bool) -> Reseau {
    Reseau { ssid: nom.into(), nom: nom.into(), force, securite, connecte, en_cours: false, connu, profil: None, point: OwnedObjectPath::default() }
}

/// Ce que la norme annonce dans `WpaFlags` et `RsnFlags`.
fn securite(drapeaux: u32, wpa: u32, rsn: u32) -> Securite {
    let tout = wpa | rsn;
    match () {
        _ if tout & 0x100 != 0 => Securite::Psk,
        _ if tout & 0x400 != 0 => Securite::Sae,
        _ if tout & (0x200 | 0x2000) != 0 => Securite::Entreprise,
        _ if tout & 0x800 != 0 => Securite::Owe,
        _ if tout == 0 && drapeaux & 1 != 0 => Securite::Ancienne,
        _ => Securite::Libre, // 0x1000 (« transition ») : ouvert aussi
    }
}

fn securite_du_profil(gestion: &str) -> Securite {
    match gestion {
        "" => Securite::Libre,
        "wpa-psk" => Securite::Psk,
        "sae" => Securite::Sae,
        "owe" => Securite::Owe,
        "none" => Securite::Ancienne,
        _ => Securite::Entreprise,
    }
}

/// Un profil enregistré peut servir pour ce point d'accès : même famille, WPA2 et WPA3 à mot de passe confondus.
fn compatible(profil: Securite, point: Securite) -> bool {
    use Securite::*;
    profil == point || matches!((profil, point), (Psk, Sae) | (Sae, Psk) | (Libre, Owe) | (Owe, Libre))
}

struct Objet<'a>(&'a Interfaces, &'static str);

impl Objet<'_> {
    fn valeur(&self, p: &str) -> Option<&OwnedVariant> {
        self.0.iter().find(|(n, _)| n.as_str() == self.1)?.1.get(p)
    }
    fn lire<T: TryFrom<OwnedVariant>>(&self, p: &str) -> Option<T> {
        T::try_from(self.valeur(p)?.try_clone().ok()?).ok()
    }
    fn vrai(&self, p: &str) -> bool {
        self.lire(p).unwrap_or(false)
    }
}

#[derive(Default)]
struct Lecture {
    vue: Vue,
    carte: Option<OwnedObjectPath>,
}

type Profils = HashMap<OwnedObjectPath, (Vec<u8>, Securite)>;

/// Carte Wi-Fi gérée, et ses profils utilisables ici.
fn carte(o: &Objets) -> Option<(&OwnedObjectPath, &Interfaces)> {
    const SANS_FIL: &str = "org.freedesktop.NetworkManager.Device.Wireless";
    o.iter().filter(|(_, i)| i.keys().any(|k| k.as_str() == SANS_FIL)).min_by_key(|(p, _)| p.as_str())
}

fn vue(o: &Objets, profils: &Profils) -> Lecture {
    let Some(general) = o.iter().find(|(p, _)| p.as_str() == RACINE).map(|(_, i)| Objet(i, NM)) else { return Lecture::default() };
    let Some((chemin, i)) = carte(o) else { return Lecture::default() };
    let (sans_fil, appareil) = (Objet(i, "org.freedesktop.NetworkManager.Device.Wireless"), Objet(i, "org.freedesktop.NetworkManager.Device"));
    let actif_ici: Option<OwnedObjectPath> = sans_fil.lire("ActiveAccessPoint");
    let etat: u32 = appareil.lire("State").unwrap_or(0);
    let points: Vec<OwnedObjectPath> = sans_fil.lire::<Vec<OwnedObjectPath>>("AccessPoints").unwrap_or_default();
    let mut v: Vec<Reseau> = Vec::new();
    for p in points {
        let Some(a) = o.get(&p).map(|i| Objet(i, "org.freedesktop.NetworkManager.AccessPoint")) else { continue };
        let ssid: Vec<u8> = a.lire("Ssid").unwrap_or_default();
        let nom = propre(&String::from_utf8_lossy(&ssid), 40).replace('\n', " ");
        if nom.is_empty() || ssid.len() > 32 {
            continue; // réseau caché : par les Paramètres
        }
        let n = |c| a.lire::<u32>(c).unwrap_or(0);
        let ici = actif_ici.as_ref() == Some(&p);
        let securite = securite(n("Flags"), n("WpaFlags"), n("RsnFlags"));
        let profil = profils.iter().filter(|(_, (s, q))| *s == ssid && compatible(*q, securite)).map(|(c, _)| c.clone()).min_by(|a, b| a.as_str().cmp(b.as_str()));
        let r = Reseau {
            nom, force: a.lire::<u8>("Strength").unwrap_or(0).min(100), securite, connecte: ici && etat == 100, en_cours: ici && (40..100).contains(&etat),
            connu: profil.is_some(), profil, point: p, ssid,
        };
        // plusieurs bornes du même réseau : une ligne, la borne utilisée ou la plus forte
        match v.iter_mut().find(|x| x.ssid == r.ssid && x.securite == r.securite) {
            Some(x) if ici || (r.force > x.force && !x.connecte && !x.en_cours) => *x = r,
            Some(_) => {}
            None => v.push(r),
        }
    }
    v.sort_by(|a, b| (b.connecte || b.en_cours, b.connu, b.force / 25).cmp(&(a.connecte || a.en_cours, a.connu, a.force / 25)).then_with(|| a.nom.cmp(&b.nom)));
    v.truncate(RESEAUX_MAX);
    let bloque = general.lire::<bool>("WirelessHardwareEnabled") == Some(false);
    let actif = general.vrai("WirelessEnabled") && !bloque;
    Lecture { vue: Vue { carte: true, actif, bloque, reseaux: if actif { v } else { Vec::new() } }, carte: Some(chemin.clone()) }
}

/// Mot de passe que NetworkManager accepterait.
pub fn recevable(s: Securite, passe: &str) -> bool {
    match s {
        Securite::Psk => (8..=63).contains(&passe.len()) || (passe.len() == 64 && passe.bytes().all(|c| c.is_ascii_hexdigit())),
        Securite::Sae => (1..=127).contains(&passe.len()),
        _ => passe.is_empty(),
    }
}

/// Profil d'un nouveau réseau ; le reste (adresse automatique…) est rempli par NetworkManager.
fn reglages<'a>(ssid: &'a [u8], nom: &'a str, s: Securite, passe: Option<&'a Secret>) -> HashMap<&'a str, HashMap<&'a str, Variant<'a>>> {
    let mut r = HashMap::from([
        ("connection", HashMap::from([("id", Variant::from(nom)), ("type", "802-11-wireless".into())])),
        ("802-11-wireless", HashMap::from([("ssid", Variant::from(ssid)), ("mode", "infrastructure".into())])),
    ]);
    let gestion = match s {
        Securite::Psk => "wpa-psk",
        Securite::Sae => "sae",
        Securite::Owe => "owe",
        _ => return r,
    };
    let mut p = HashMap::from([("key-mgmt", Variant::from(gestion))]);
    if let Some(x) = passe {
        p.insert("psk", x.0.as_str().into());
        p.insert("psk-flags", 1u32.into());
    }
    r.insert("802-11-wireless-security", p);
    r
}

/// Raison donnée par NetworkManager (NMDeviceStateReason).
fn raison(r: u32) -> &'static str {
    match r {
        7..=11 => "mot de passe refusé, ou signal trop faible",
        5 | 6 | 15..=20 => "le réseau n'a pas donné d'adresse",
        53 => "réseau introuvable",
        _ => "la connexion n'a pas abouti",
    }
}

struct Wifi {
    bus: Connection,
    dire: Dire,
    profils: Profils,
    derniere: Lecture,
}

impl Wifi {
    async fn ouvrir(dire: &Dire, bus: Option<&str>) -> zbus::Result<(Wifi, MessageStream)> {
        let bus = match bus {
            None => Connection::system().await?,
            Some(a) => zbus::connection::Builder::address(a).build().await?,
        };
        let regle = MatchRule::builder().msg_type(zbus::message::Type::Signal).sender(NM).path_namespace("/org/freedesktop").build()?.to_owned();
        let signaux = MessageStream::for_match_rule(regle, &bus, NonZeroUsize::new(256)).await?;
        Ok((Wifi { bus, dire: dire.clone(), profils: HashMap::new(), derniere: Lecture::default() }, signaux))
    }

    async fn relire(&mut self) {
        let lu = timeout(PATIENCE, self.lire()).await.ok().and_then(Result::ok);
        (self.dire)(Dite::Vue(lu.is_some().then(|| self.derniere.vue.clone())));
    }

    async fn lire(&mut self) -> zbus::Result<()> {
        let o: Objets = ObjectManagerProxy::builder(&self.bus).destination(NM).path("/org/freedesktop").build().await?.get_managed_objects().await?;
        let utilisables: Vec<OwnedObjectPath> = carte(&o).and_then(|(_, i)| Objet(i, "org.freedesktop.NetworkManager.Device").lire("AvailableConnections")).unwrap_or_default();
        self.profils.retain(|p, _| utilisables.contains(p));
        for p in utilisables.into_iter().take(200) {
            if self.profils.contains_key(&p) {
                continue;
            }
            // réglages sans leurs mots de passe : NetworkManager ne les donne pas par ici
            let Ok(r) = self.bus.call_method(Some(NM), &p, Some("org.freedesktop.NetworkManager.Settings.Connection"), "GetSettings", &()).await else { continue };
            let Ok(r) = r.body().deserialize::<Reglages>() else { continue };
            let v = |a: &str, b: &str| r.get(a).and_then(|x| x.get(b)).and_then(|x| x.try_clone().ok());
            let Some(ssid) = v("802-11-wireless", "ssid").and_then(|x| Vec::<u8>::try_from(x).ok()) else { continue };
            let gestion = v("802-11-wireless-security", "key-mgmt").and_then(|x| String::try_from(x).ok()).unwrap_or_default();
            self.profils.insert(p, (ssid, securite_du_profil(&gestion)));
        }
        self.derniere = vue(&o, &self.profils);
        Ok(())
    }

    /// Sans attendre la fin : la liste se remplit par les signaux. Refusé si la carte vient de chercher.
    fn chercher(&self) {
        let (Some(c), true) = (self.derniere.carte.clone(), self.derniere.vue.actif) else { return };
        let bus = self.bus.clone();
        tokio::spawn(async move {
            let rien: HashMap<&str, Variant<'_>> = HashMap::new();
            let _ = timeout(PATIENCE, bus.call_method(Some(NM), &c, Some("org.freedesktop.NetworkManager.Device.Wireless"), "RequestScan", &rien)).await;
        });
    }

    fn echec(&self, quoi: &str) {
        (self.dire)(Dite::Echec(quoi.into()));
    }

    async fn allumer(&self, oui: bool) {
        let voulu = (NM, "WirelessEnabled", Variant::from(oui));
        let r = self.bus.call_method(Some(NM), RACINE, Some("org.freedesktop.DBus.Properties"), "Set", &voulu);
        if !matches!(timeout(PATIENCE, r).await, Ok(Ok(_))) {
            self.echec("Wi-Fi : le système a refusé");
        }
    }

    async fn deconnecter(&self) {
        let Some(c) = &self.derniere.carte else { return };
        let r = self.bus.call_method(Some(NM), c, Some("org.freedesktop.NetworkManager.Device"), "Disconnect", &());
        if !matches!(timeout(PATIENCE, r).await, Ok(Ok(_))) {
            self.echec("Wi-Fi : déconnexion refusée");
        }
    }

    /// Le résultat est suivi à part : le panneau peut se fermer.
    async fn connecter(&self, ssid: &[u8], s: Securite, passe: Option<Secret>) {
        let (Some(c), Some(r)) = (self.derniere.carte.clone(), self.derniere.vue.reseaux.iter().find(|r| r.ssid == ssid && r.securite == s).cloned()) else {
            return self.echec("Wi-Fi : ce réseau n'est plus là");
        };
        if r.profil.is_none() && !recevable(s, passe.as_ref().map_or("", |p| &p.0)) {
            return self.echec("Wi-Fi : ce mot de passe n'a pas la bonne longueur");
        }
        let regle = MatchRule::builder().msg_type(zbus::message::Type::Signal).sender(NM).path(c.clone())
            .interface("org.freedesktop.NetworkManager.Device").member("StateChanged").build();
        let Ok(regle) = regle.map(|m| m.to_owned()) else { return };
        let Ok(mut etats) = MessageStream::for_match_rule(regle, &self.bus, NonZeroUsize::new(64)).await else { return };
        let demande = async {
            match &r.profil {
                Some(p) => self.bus.call_method(Some(NM), RACINE, Some(NM), "ActivateConnection", &(p, &c, &r.point)).await,
                None => self.bus.call_method(Some(NM), RACINE, Some(NM), "AddAndActivateConnection", &(reglages(ssid, &r.nom, s, passe.as_ref()), &c, &r.point)).await,
            }
        };
        let cree = match timeout(PATIENCE, demande).await {
            Ok(Ok(m)) => {
                (self.dire)(Dite::Commence(r.nom.clone()));
                m.body().deserialize::<(OwnedObjectPath, OwnedObjectPath)>().ok().map(|(profil, _)| profil).filter(|_| r.profil.is_none())
            }
            // le texte de l'erreur n'est pas répété : il vient d'un échange qui contenait le mot de passe
            _ => return self.echec(&format!("{} : NetworkManager a refusé la demande", r.nom)),
        };
        let (dire, bus) = (self.dire.clone(), self.bus.clone());
        tokio::spawn(async move {
            let fin = async {
                let mut partie = false;
                while let Some(Ok(m)) = etats.next().await {
                    let Ok((neuf, _, pourquoi)) = m.body().deserialize::<(u32, u32, u32)>() else { continue };
                    match neuf {
                        100 => return None,
                        30 | 120 if matches!(pourquoi, 39 | 60) => return None, // coupé à la main, ou un autre réseau choisi entre-temps
                        120 => return Some(pourquoi),
                        30 if partie => return Some(pourquoi),
                        40..=90 => partie = true,
                        _ => {}
                    }
                }
                None
            };
            if let Ok(Some(p)) = timeout(CONNEXION, fin).await {
                if let Some(c) = cree {
                    // créé à l'instant, jamais connecté : gardé, il ferait passer le réseau pour « enregistré » avec un mauvais mot de passe
                    let _ = timeout(PATIENCE, bus.call_method(Some(NM), &c, Some("org.freedesktop.NetworkManager.Settings.Connection"), "Delete", &())).await;
                }
                dire(Dite::Echec(format!("{} : {}", r.nom, raison(p))));
            }
        });
    }
}

/// Dort jusqu'à l'ouverture du panneau, et tout s'arrête avec lui.
/// `bus` : adresse d'un autre bus que celui du système, pour les essais.
pub async fn servir(dire: Dire, mut ordres: UnboundedReceiver<Ordre>, bus: Option<String>) {
    while let Some(o) = ordres.recv().await {
        if !matches!(o, Ordre::Ouvrir) {
            continue;
        }
        let Ok(Ok((mut w, mut signaux))) = timeout(PATIENCE, Wifi::ouvrir(&dire, bus.as_deref())).await else {
            dire(Dite::Vue(None));
            continue;
        };
        w.relire().await;
        w.chercher();
        let mut recherche = Instant::now() + RECHERCHE;
        let mut relecture: Option<Instant> = None;
        loop {
            tokio::select! {
                o = ordres.recv() => match o {
                    None => return,
                    Some(Ordre::Fermer) => break,
                    Some(Ordre::Ouvrir) => w.relire().await,
                    Some(Ordre::Allumer(oui)) => w.allumer(oui).await,
                    Some(Ordre::Deconnecter) => w.deconnecter().await,
                    Some(Ordre::Connecter(ssid, s, passe)) => w.connecter(&ssid, s, passe).await,
                },
                s = signaux.next() => match s {
                    Some(_) => relecture = relecture.or(Some(Instant::now() + REGROUPER)),
                    None => {
                        dire(Dite::Vue(None));
                        break;
                    }
                },
                _ = sleep_until(relecture.unwrap_or(recherche)), if relecture.is_some() => {
                    relecture = None;
                    let eteint = !w.derniere.vue.actif;
                    w.relire().await;
                    if eteint { w.chercher() } // vient d'être allumé
                }
                _ = sleep_until(recherche) => {
                    recherche = Instant::now() + RECHERCHE;
                    w.chercher();
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::essais::{Bus, attendre, dans_un_fil};
    use tokio::sync::mpsc::{UnboundedSender, unbounded_channel};
    use zbus::object_server::SignalEmitter;

    type R = HashMap<String, HashMap<String, OwnedVariant>>;
    const CARTE: &str = "/org/freedesktop/NetworkManager/Devices/2";

    fn ch(c: &str) -> OwnedObjectPath {
        OwnedObjectPath::try_from(c).unwrap()
    }
    fn point(n: u32) -> OwnedObjectPath {
        ch(&format!("/org/freedesktop/NetworkManager/AccessPoint/{n}"))
    }

    struct General(bool, UnboundedSender<String>);
    #[zbus::interface(name = "org.freedesktop.NetworkManager")]
    impl General {
        #[zbus(property)]
        fn wireless_enabled(&self) -> bool {
            self.0
        }
        #[zbus(property)]
        fn set_wireless_enabled(&mut self, v: bool) {
            self.0 = v;
        }
        #[zbus(property)]
        fn wireless_hardware_enabled(&self) -> bool {
            true
        }
        fn activate_connection(&self, profil: OwnedObjectPath, _carte: OwnedObjectPath, point: OwnedObjectPath) -> OwnedObjectPath {
            let _ = self.1.send(format!("activer {} {}", profil.as_str(), point.as_str()));
            ch("/actif/1")
        }
        fn add_and_activate_connection(&self, r: R, _carte: OwnedObjectPath, point: OwnedObjectPath) -> (OwnedObjectPath, OwnedObjectPath) {
            let t = |a: &str, b: &str| r[a].get(b).map(|v| String::try_from(v.try_clone().unwrap()).unwrap()).unwrap_or_default();
            let ssid = Vec::<u8>::try_from(r["802-11-wireless"]["ssid"].try_clone().unwrap()).unwrap();
            let s = "802-11-wireless-security";
            let garde = r.get(s).map(|x| u32::try_from(x["psk-flags"].try_clone().unwrap()).unwrap());
            let cle = if garde.is_some() { t(s, "key-mgmt") + " " + &t(s, "psk") } else { String::new() };
            let _ = self.1.send(format!("ajouter {} {} {cle} {garde:?} {}", t("connection", "id"), String::from_utf8(ssid).unwrap(), point.as_str()));
            (ch("/profil/9"), ch("/actif/2"))
        }
    }
    struct Appareil(u32);
    #[zbus::interface(name = "org.freedesktop.NetworkManager.Device")]
    impl Appareil {
        #[zbus(property)]
        fn state(&self) -> u32 {
            self.0
        }
        #[zbus(property)]
        fn available_connections(&self) -> Vec<OwnedObjectPath> {
            vec![ch("/org/freedesktop/NetworkManager/Settings/1")]
        }
        #[zbus(signal, name = "StateChanged")]
        async fn etat_change(e: &SignalEmitter<'_>, neuf: u32, ancien: u32, raison: u32) -> zbus::Result<()>;
    }
    struct SansFil(UnboundedSender<String>);
    #[zbus::interface(name = "org.freedesktop.NetworkManager.Device.Wireless")]
    impl SansFil {
        #[zbus(property)]
        fn access_points(&self) -> Vec<OwnedObjectPath> {
            (1..=6).map(point).collect()
        }
        #[zbus(property)]
        fn active_access_point(&self) -> OwnedObjectPath {
            point(1)
        }
        fn request_scan(&self, _o: HashMap<String, OwnedVariant>) {
            let _ = self.0.send("recherche".into());
        }
    }
    struct Point(&'static str, u8, u32);
    #[zbus::interface(name = "org.freedesktop.NetworkManager.AccessPoint")]
    impl Point {
        #[zbus(property)]
        fn ssid(&self) -> Vec<u8> {
            self.0.into()
        }
        #[zbus(property)]
        fn strength(&self) -> u8 {
            self.1
        }
        #[zbus(property)]
        fn flags(&self) -> u32 {
            1
        }
        #[zbus(property)]
        fn wpa_flags(&self) -> u32 {
            0
        }
        #[zbus(property)]
        fn rsn_flags(&self) -> u32 {
            self.2
        }
    }
    struct Profil(UnboundedSender<String>);
    #[zbus::interface(name = "org.freedesktop.NetworkManager.Settings.Connection")]
    impl Profil {
        fn delete(&self) {
            let _ = self.0.send("profil supprimé".into());
        }
        fn get_settings(&self) -> HashMap<String, HashMap<String, Variant<'static>>> {
            HashMap::from([
                ("802-11-wireless".into(), HashMap::from([("ssid".into(), Variant::from(b"Maison".to_vec()))])),
                ("802-11-wireless-security".into(), HashMap::from([("key-mgmt".into(), Variant::from("wpa-psk"))])),
            ])
        }
    }

    #[test]
    fn liste_connexion_et_mot_de_passe() {
        let b = Bus::new();
        dans_un_fil(async {
            let nm = b.relier().await;
            let (fait, mut faits) = unbounded_channel();
            let s = nm.object_server();
            s.at("/org/freedesktop", zbus::fdo::ObjectManager).await.unwrap();
            s.at(RACINE, General(true, fait.clone())).await.unwrap();
            s.at(CARTE, Appareil(100)).await.unwrap();
            s.at(CARTE, SansFil(fait.clone())).await.unwrap();
            s.at("/org/freedesktop/NetworkManager/Settings/1", Profil(fait.clone())).await.unwrap();
            s.at("/profil/9", Profil(fait.clone())).await.unwrap();
            let points = [("Maison", 40, 0x100), ("Maison", 90, 0x100), ("Café\u{202e}\n", 70, 0x100), ("eduroam", 50, 0x200), ("Neuf", 30, 0x400), ("", 99, 0x100)];
            for (i, (n, f, r)) in points.into_iter().enumerate() {
                s.at(point(i as u32 + 1), Point(n, f, r)).await.unwrap();
            }
            nm.request_name(NM).await.unwrap();

            let (dire, mut dites) = unbounded_channel();
            let (ordres, o) = unbounded_channel();
            tokio::spawn(servir(Arc::new(move |d| { let _ = dire.send(d); }), o, Some(b.adresse.clone())));
            let une_vue = |d: &Dite| if let Dite::Vue(Some(v)) = d { Some(v.clone()) } else { None };
            ordres.send(Ordre::Ouvrir).unwrap();
            let v = attendre(&mut dites, une_vue).await;
            assert_eq!(v.reseaux.iter().map(|r| (r.nom.as_str(), r.force, r.securite, r.connecte, r.connu)).collect::<Vec<_>>(),
                       [("Maison", 40, Securite::Psk, true, true), ("Café", 70, Securite::Psk, false, false), ("eduroam", 50, Securite::Entreprise, false, false),
                        ("Neuf", 30, Securite::Sae, false, false)], "une ligne par réseau, la borne utilisée d'abord, le réseau caché absent");
            assert_eq!(attendre(&mut faits, |f| Some(f.clone())).await, "recherche");

            // le mot de passe n'arrive qu'à NetworkManager, à garder par le trousseau (psk-flags = 1)
            let neuf = || v.reseaux[1].ssid.clone();
            ordres.send(Ordre::Connecter(neuf(), Securite::Psk, Some(Secret("court".into())))).unwrap();
            attendre(&mut dites, |d| if let Dite::Echec(m) = d { assert!(m.contains("longueur") && !m.contains("court"), "{m}"); Some(()) } else { None }).await;
            ordres.send(Ordre::Connecter(neuf(), Securite::Psk, Some(Secret("très secret".into())))).unwrap();
            let f = attendre(&mut faits, |f| f.starts_with("ajouter").then(|| f.clone())).await;
            assert!(f.starts_with("ajouter Café") && f.contains("wpa-psk très secret Some(1)"), "{f}");
            attendre(&mut dites, |d| matches!(d, Dite::Commence(n) if n == "Café").then_some(())).await;

            // le panneau se ferme ; un refus se dit quand même
            ordres.send(Ordre::Fermer).unwrap();
            let e = nm.object_server().interface::<_, Appareil>(CARTE).await.unwrap();
            for (n, a, r) in [(30, 100, 0), (40, 30, 0), (60, 50, 0), (120, 60, 7)] {
                Appareil::etat_change(e.signal_emitter(), n, a, r).await.unwrap();
            }
            attendre(&mut dites, |d| if let Dite::Echec(m) = d { assert_eq!(m, "Café : mot de passe refusé, ou signal trop faible"); Some(()) } else { None }).await;

            assert_eq!(attendre(&mut faits, |f| f.starts_with("profil").then(|| f.clone())).await, "profil supprimé");

            // réseau enregistré : son profil, sans rien redemander ; puis Wi-Fi coupé
            ordres.send(Ordre::Ouvrir).unwrap();
            attendre(&mut dites, une_vue).await;
            ordres.send(Ordre::Connecter(b"Maison".to_vec(), Securite::Psk, None)).unwrap();
            assert_eq!(attendre(&mut faits, |f| f.starts_with("activer").then(|| f.clone())).await,
                       "activer /org/freedesktop/NetworkManager/Settings/1 /org/freedesktop/NetworkManager/AccessPoint/1");
            ordres.send(Ordre::Allumer(false)).unwrap();
            let v = attendre(&mut dites, |d| une_vue(d).filter(|v| !v.actif)).await;
            assert!(v.carte && v.reseaux.is_empty());

            // NetworkManager absent
            nm.close().await.unwrap();
            ordres.send(Ordre::Ouvrir).unwrap();
            attendre(&mut dites, |d| (*d == Dite::Vue(None)).then_some(())).await;
        });
    }

    #[test]
    fn regles() {
        assert_eq!([securite(0, 0, 0), securite(1, 0, 0), securite(1, 0x100, 0x500), securite(1, 0, 0x400), securite(1, 0, 0x200), securite(0, 0, 0x800), securite(0, 0, 0x1000)],
                   [Securite::Libre, Securite::Ancienne, Securite::Psk, Securite::Sae, Securite::Entreprise, Securite::Owe, Securite::Libre]);
        assert!(recevable(Securite::Psk, "12345678") && !recevable(Securite::Psk, "1234567") && !recevable(Securite::Psk, &"g".repeat(64)) && recevable(Securite::Psk, &"a".repeat(64)));
        assert!(recevable(Securite::Sae, "x") && recevable(Securite::Libre, "") && !recevable(Securite::Entreprise, "x"));
        // ouvert : aucun réglage de sécurité
        assert_eq!(reglages(b"x", "x", Securite::Libre, None).len(), 2);
    }
}
