//! Tout le D-Bus, dans un seul fil qui dort : serveur de notifications (org.freedesktop.Notifications), réseau, et ce que KWin et les
//! démons de KDE attendent du bureau (kwin.rs).

use crate::avis::{self, Avis, Ordre};
use crate::{Nouvelle, etat, kwin, reseau, wifi, zone};
use futures_util::StreamExt;
use smithay_client_toolkit::reexports::calloop::channel::Sender;
use std::collections::{HashMap, HashSet};
use std::sync::atomic::{AtomicU32, Ordering::Relaxed};
use tokio::sync::mpsc::{UnboundedReceiver, UnboundedSender, unbounded_channel};
use zbus::message::Header;
use zbus::object_server::SignalEmitter;
use zbus::OwnedVariant;

pub enum Demande {
    Avis(Ordre),
    /// demander aux fenêtres de se fermer ; la réponse revient par `Nouvelle::Fermees`
    Fermer(crate::Sortie),
    Verrouiller,
}

static NUMERO: AtomicU32 = AtomicU32::new(1);
pub fn numero() -> u32 {
    // jamais 0, même après un tour complet
    NUMERO.fetch_add(1, Relaxed).max(1)
}

const CHEMIN: &str = "/org/freedesktop/Notifications";

struct Notifications {
    dire: Sender<Nouvelle>,
    /// « Ne pas déranger » demandé par un programme : (numéro, adresse) ; oublié quand il quitte le bus
    silences: HashSet<(u32, String)>,
}

impl Notifications {
    async fn silence_change(&self, e: &SignalEmitter<'_>) {
        let _ = self.dire.send(Nouvelle::Silence(!self.silences.is_empty()));
        let _ = self.inhibited_changed(e).await;
    }
}

#[zbus::interface(name = "org.freedesktop.Notifications")]
impl Notifications {
    #[allow(clippy::too_many_arguments)]
    fn notify(&self, app_name: String, replaces_id: u32, _app_icon: String, summary: String, body: String, actions: Vec<String>,
              hints: HashMap<String, OwnedVariant>, expire_timeout: i32) -> u32 {
        let id = if replaces_id == 0 { numero() } else { replaces_id };
        let vrai = |c: &str| hints.get(c).is_some_and(|v| bool::try_from(v).unwrap_or(false));
        let _ = self.dire.send(Nouvelle::Avis(Avis {
            id,
            appli: avis::propre(&app_name, 40).replace('\n', " "),
            titre: avis::propre(&summary, 200).replace('\n', " "),
            texte: avis::propre(&body, 600),
            actions: avis::actions(&actions),
            critique: hints.get("urgency").is_some_and(|v| u8::try_from(v).is_ok_and(|u| u >= 2)),
            delai: expire_timeout,
            passager: vrai("transient"),
            reste: vrai("resident"),
            heure: etat::heure_du_pc(),
        }));
        id
    }

    fn close_notification(&self, id: u32) {
        let _ = self.dire.send(Nouvelle::Fermer(id));
    }

    fn get_capabilities(&self) -> Vec<&'static str> {
        // pas de « body-markup » : le texte s'affiche tel quel
        vec!["body", "actions", "persistence", "inhibitions"]
    }

    fn get_server_information(&self) -> (&'static str, &'static str, &'static str, &'static str) {
        ("SMOKY", "SMOKY OS", env!("CARGO_PKG_VERSION"), "1.2")
    }

    async fn inhibit(&mut self, _desktop_entry: String, _reason: String, _hints: HashMap<String, OwnedVariant>,
                     #[zbus(header)] h: Header<'_>, #[zbus(signal_emitter)] e: SignalEmitter<'_>) -> zbus::fdo::Result<u32> {
        if self.silences.len() >= 64 {
            return Err(zbus::fdo::Error::LimitsExceeded("trop de demandes".into()));
        }
        let n = numero();
        self.silences.insert((n, h.sender().map(|s| s.to_string()).unwrap_or_default()));
        self.silence_change(&e).await;
        Ok(n)
    }

    async fn un_inhibit(&mut self, cookie: u32, #[zbus(signal_emitter)] e: SignalEmitter<'_>) {
        self.silences.retain(|s| s.0 != cookie);
        self.silence_change(&e).await;
    }

    #[zbus(property)]
    fn inhibited(&self) -> bool {
        !self.silences.is_empty()
    }

    #[zbus(signal)]
    async fn notification_closed(e: &SignalEmitter<'_>, id: u32, reason: u32) -> zbus::Result<()>;
    #[zbus(signal)]
    async fn action_invoked(e: &SignalEmitter<'_>, id: u32, action_key: &str) -> zbus::Result<()>;
}

async fn session(dire: Sender<Nouvelle>, mut demandes: UnboundedReceiver<Demande>, applis: UnboundedReceiver<zone::Ordre>) -> zbus::Result<()> {
    let bus = zbus::connection::Builder::session()
        .serve_at(CHEMIN, Notifications { dire: dire.clone(), silences: HashSet::new() })
        .build().await?;
    if let Err(e) = bus.request_name("org.freedesktop.Notifications").await {
        eprintln!("SMOKY bureau : notifications déjà affichées par un autre programme ({e})");
    }
    if let Err(e) = kwin::servir(&bus, &dire).await {
        eprintln!("SMOKY bureau : touches de KWin : {e}");
    }
    let (b, d) = (bus.clone(), dire.clone());
    tokio::spawn(async move {
        let d = std::sync::Arc::new(move |x| { let _ = d.send(Nouvelle::Zone(x)); });
        if let Err(e) = zone::suivre(b, d, applis, None).await {
            eprintln!("SMOKY bureau : icônes des applis : {e}");
        }
    });
    let mut departs = zbus::fdo::DBusProxy::new(&bus).await?.receive_name_owner_changed_with_args(&[(2, "")]).await?;
    let serveur = bus.object_server().interface::<_, Notifications>(CHEMIN).await?;
    loop {
        tokio::select! {
            d = demandes.recv() => match d {
                None => return Ok(()),
                Some(Demande::Avis(Ordre::Action(id, cle))) => serveur.signal_emitter().action_invoked(id, &cle).await?,
                Some(Demande::Avis(Ordre::Fermee(id, raison))) => serveur.signal_emitter().notification_closed(id, raison).await?,
                Some(Demande::Verrouiller) => {
                    // le verrou est celui de KWin : aucun mot de passe ne passe ici
                    let r = bus.call_method(Some("org.freedesktop.ScreenSaver"), "/ScreenSaver", Some("org.freedesktop.ScreenSaver"), "Lock", &()).await;
                    let verrou = r.is_ok() || tokio::process::Command::new("loginctl").arg("lock-session").status().await.is_ok_and(|s| s.success());
                    let _ = dire.send(Nouvelle::Verrou(verrou));
                }
                Some(Demande::Fermer(sortie)) => {
                    // à part : les fenêtres peuvent poser une question, les avis continuent
                    let (bus, dire) = (bus.clone(), dire.clone());
                    tokio::spawn(async move {
                        let fermees = kwin::fermer_les_fenetres(&bus).await;
                        let _ = dire.send(Nouvelle::Fermees(sortie, fermees));
                    });
                }
            },
            Some(d) = departs.next() => {
                let Ok(a) = d.args() else { continue };
                let mut s = serveur.get_mut().await;
                let avant = s.silences.len();
                s.silences.retain(|x| x.1 != a.name().as_str());
                if s.silences.len() != avant {
                    s.silence_change(serveur.signal_emitter()).await;
                }
            }
        }
    }
}

/// Les trois entrées du fil D-Bus.
pub struct Envois {
    pub demandes: UnboundedSender<Demande>,
    pub zone: UnboundedSender<zone::Ordre>,
    pub wifi: UnboundedSender<wifi::Ordre>,
}

pub fn ouvrir(dire: Sender<Nouvelle>) -> Envois {
    let (envoi, demandes) = unbounded_channel();
    let (vers_zone, applis) = unbounded_channel();
    let (vers_wifi, sans_fil) = unbounded_channel();
    let _ = std::thread::Builder::new().name("dbus".into()).spawn(move || {
        let Ok(rt) = tokio::runtime::Builder::new_current_thread().enable_all().build() else { return };
        let d = dire.clone();
        rt.spawn(reseau::suivre_toujours(move |r| { let _ = d.send(Nouvelle::Reseau(r)); }));
        let d = dire.clone();
        rt.spawn(wifi::servir(std::sync::Arc::new(move |x| { let _ = d.send(Nouvelle::Wifi(x)); }), sans_fil, None));
        if let Err(e) = rt.block_on(session(dire.clone(), demandes, applis)) {
            eprintln!("SMOKY bureau : D-Bus : {e}");
        }
        // sans bus de session, plus de session : le service est relancé
        let _ = dire.send(Nouvelle::BusPerdu);
    });
    Envois { demandes: envoi, zone: vers_zone, wifi: vers_wifi }
}
