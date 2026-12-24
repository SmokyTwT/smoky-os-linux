//! Le vrai moteur : librespot (client libre, non officiel, compte Premium exigé). Il tourne seul dans son processus,
//! lancé par `moteur::processus` ; il lit des `Commande` sur l'entrée standard et écrit des `Evenement` sur la sortie.
//! Rien n'est gardé sur le disque : ni identifiants, ni morceaux (librespot tient le titre en cours, chiffré, dans un
//! fichier provisoire de /tmp effacé aussitôt après).

use super::{api, oauth};
use crate::modele::*;
use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use bytes::Bytes;
use http_body_util::BodyExt;
use librespot_core::authentication::Credentials;
use librespot_core::http_client::HttpClient;
use librespot_core::{FileId, Session, SessionConfig, SpotifyUri};
use librespot_playback::audio_backend;
use librespot_playback::config::{AudioFormat, Bitrate, PlayerConfig};
use librespot_playback::mixer::softmixer::SoftMixer;
use librespot_playback::mixer::{Mixer, MixerConfig};
use librespot_playback::player::{Player, PlayerEvent};
use librespot_protocol::authentication::AuthenticationType;
use librespot_protocol::context::Context;
use librespot_protocol::context_page::ContextPage;
use librespot_protocol::extended_metadata::{BatchedEntityRequest, EntityRequest, ExtensionQuery};
use librespot_protocol::extension_kind::ExtensionKind;
use librespot_protocol::metadata::{Track, image::Size};
use librespot_protocol::playlist4_external::SelectedListContent;
use protobuf::{EnumOrUnknown, Message};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::io::{BufRead, Write};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tokio::sync::{Semaphore, mpsc};
use tokio::task::JoinHandle;

/// Taille d'un lot de titres, et borne d'une liste (mémoire et nombre de demandes).
const LOT: usize = 50;
const LISTE_MAX: usize = 3000;
const IMAGE_MAX: usize = 1 << 20;

pub fn dire(e: Evenement) {
    let mut s = std::io::stdout().lock();
    // interface partie : le moteur n'a plus de raison d'être
    if writeln!(s, "{}", serde_json::to_string(&e).unwrap()).and_then(|_| s.flush()).is_err() {
        std::process::exit(0);
    }
}

/// Journal de librespot : les avertissements vont au journal de la session ; trois messages servent aussi à prévenir
/// l'interface, car la bibliothèque ne donne pas d'autre signe (et quitte le processus pour un compte gratuit).
struct Journal;

fn signal(niveau: log::Level, message: &str) -> Option<Evenement> {
    if niveau != log::Level::Error {
        None
    } else if message.starts_with("librespot does not support") {
        Some(Evenement::CompteGratuit)
    } else if message.starts_with("error audio key") {
        Some(Evenement::CleRefusee)
    } else if message.contains("Audio Sink Error") || message.contains("<PulseAudioSink>") {
        Some(Evenement::SortieAudio)
    } else {
        None
    }
}

impl log::Log for Journal {
    fn enabled(&self, m: &log::Metadata) -> bool {
        m.level() <= log::Level::Warn && m.target().starts_with("librespot")
    }
    fn log(&self, r: &log::Record) {
        if self.enabled(r.metadata()) {
            let message = r.args().to_string();
            eprintln!("{} : {message}", r.target());
            if let Some(e) = signal(r.level(), &message) {
                dire(e);
            }
        }
    }
    fn flush(&self) {}
}

pub fn servir() {
    let _ = log::set_logger(&Journal);
    log::set_max_level(log::LevelFilter::Warn);
    let (tx, rx) = mpsc::unbounded_channel();
    std::thread::spawn(move || {
        for ligne in std::io::stdin().lock().lines().map_while(Result::ok) {
            if let Ok(c) = serde_json::from_str::<Commande>(&ligne) {
                let _ = tx.send(c);
            }
        }
        std::process::exit(0); // fenêtre fermée
    });
    tokio::runtime::Builder::new_current_thread().enable_all().build().expect("tokio").block_on(async {
        Moteur::nouveau().boucle(rx).await;
    });
}

/// Retours des tâches de connexion et d'autorisation.
enum Interne {
    Session(Result<(Session, Identifiants), Raison>),
    Autorisation(Result<AccesRecherche, Raison>),
}

struct Moteur {
    session: Option<Session>,
    lecteur: Option<Arc<Player>>,
    nouvelles: Option<mpsc::UnboundedReceiver<PlayerEvent>>,
    volume: Arc<SoftMixer>,
    debit: Debit,
    /// Titre demandé et numéro de la demande : les nouvelles d'un titre précédent sont ignorées
    courant: Option<SpotifyUri>,
    demande: u64,
    connexion: Option<JoinHandle<()>>,
    /// À part : elle peut durer des minutes (navigateur), et une reconnexion ne doit ni l'annuler ni être annulée par elle
    autorisation: Option<JoinHandle<()>>,
    contenu: Option<JoinHandle<()>>,
    recherche: Option<JoinHandle<()>>,
    images: Arc<Semaphore>,
    http: Arc<HttpClient>,
    jeton_recherche: Arc<Garde>,
    tx: mpsc::UnboundedSender<Interne>,
    rx: mpsc::UnboundedReceiver<Interne>,
}

impl Moteur {
    fn nouveau() -> Self {
        let (tx, rx) = mpsc::unbounded_channel();
        Moteur {
            session: None,
            lecteur: None,
            nouvelles: None,
            volume: Arc::new(SoftMixer::open(MixerConfig::default()).expect("volume logiciel")),
            debit: Debit::K320,
            courant: None,
            demande: 0,
            connexion: None,
            autorisation: None,
            contenu: None,
            recherche: None,
            images: Arc::new(Semaphore::new(4)),
            http: Arc::new(HttpClient::new(None)),
            jeton_recherche: Arc::default(),
            tx,
            rx,
        }
    }

    async fn boucle(mut self, mut commandes: mpsc::UnboundedReceiver<Commande>) {
        loop {
            // aucune minuterie ici : tout dort tant que rien n'arrive
            tokio::select! {
                Some(c) = commandes.recv() => self.obeir(c),
                Some(i) = self.rx.recv() => self.retour(i),
                e = async { self.nouvelles.as_mut().unwrap().recv().await }, if self.nouvelles.is_some() => match e {
                    Some(e) => self.traduire(e),
                    None => self.nouvelles = None,
                },
            }
        }
    }

    /// La session, si elle vit encore ; sinon l'interface est prévenue et redonne les identifiants.
    fn session(&mut self) -> Option<Session> {
        if self.session.as_ref().is_some_and(|s| !s.is_invalid()) {
            return self.session.clone();
        }
        self.fermer();
        dire(Evenement::SessionPerdue);
        None
    }

    fn fermer(&mut self) {
        (self.lecteur, self.nouvelles, self.courant) = (None, None, None);
        if let Some(s) = self.session.take() {
            s.shutdown();
        }
    }

    fn obeir(&mut self, c: Commande) {
        match c {
            Commande::ConnecterNavigateur => {
                let http = self.http.clone();
                // les deux attendent le navigateur sur le même port
                let port_libre = abandonner(self.autorisation.take());
                self.connecter(async move {
                    port_libre.await;
                    let client = SessionConfig::default().client_id;
                    // « streaming » suffit pour ouvrir la session : aucun autre droit n'est demandé
                    let jetons = navigateur(&http, &client, "streaming").await?;
                    Ok(Credentials::with_access_token(jetons.access_token))
                });
            }
            Commande::ConnecterAvec(i) => self.connecter(async move {
                Ok(Credentials {
                    username: Some(i.nom),
                    auth_type: AuthenticationType::AUTHENTICATION_STORED_SPOTIFY_CREDENTIALS,
                    auth_data: STANDARD.decode(i.donnees.0).map_err(|_| Raison::Expiree)?,
                })
            }),
            Commande::AnnulerConnexion => {
                let autorisation = self.autorisation.take().filter(|t| !t.is_finished());
                if let Some(t) = autorisation.or_else(|| self.connexion.take()) {
                    t.abort();
                }
            }
            Commande::Debit(d) => {
                if d != self.debit {
                    self.debit = d;
                    self.lecteur = None; // le débit se choisit à la création du lecteur
                }
            }
            Commande::Volume(v) => self.volume.set_volume(v),
            Commande::Charger { uri, position_ms, lecture } => {
                let Some(session) = self.session() else { return };
                let Ok(titre) = SpotifyUri::from_uri(&uri) else { return dire(Evenement::Indisponible(uri)) };
                self.courant = Some(titre.clone());
                let lecteur = self.lecteur(session);
                lecteur.load(titre, lecture, position_ms);
            }
            Commande::Precharger(uri) => {
                if let (Some(l), Ok(u)) = (&self.lecteur, SpotifyUri::from_uri(&uri)) {
                    l.preload(u);
                }
            }
            Commande::Lire => {
                if self.session().is_some() && let Some(l) = &self.lecteur {
                    l.play();
                }
            }
            Commande::Pause => self.lecteur.iter().for_each(|l| l.pause()),
            Commande::Aller(ms) => self.lecteur.iter().for_each(|l| l.seek(ms)),
            Commande::Arreter => {
                self.courant = None;
                self.lecteur.iter().for_each(|l| l.stop());
            }
            Commande::Bibliotheque => {
                if let Some(s) = self.session() {
                    tokio::spawn(async move {
                        dire(match bibliotheque(&s).await {
                            Ok(l) => Evenement::Listes(l),
                            Err(e) => Evenement::EchecListes(raison(&e)),
                        })
                    });
                }
            }
            Commande::Contenu(uri) => {
                if let Some(s) = self.session() {
                    if let Some(t) = self.contenu.take() {
                        t.abort();
                    }
                    self.contenu = Some(tokio::spawn(async move {
                        if let Err(e) = contenu(&s, &uri).await {
                            dire(Evenement::EchecContenu { uri, raison: raison(&e) });
                        }
                    }));
                }
            }
            Commande::AutoriserRecherche { client_id } => {
                let (http, tx, port_libre) = (self.http.clone(), self.tx.clone(), abandonner(self.autorisation.take()));
                self.autorisation = Some(tokio::spawn(async move {
                    port_libre.await;
                    // aucun droit demandé : la recherche n'en a pas besoin
                    let r = navigateur(&http, &client_id, "").await;
                    let r = r.and_then(|j| Ok(AccesRecherche { client_id, jeton: Secret(j.refresh_token.ok_or(Raison::Autre)?) }));
                    let _ = tx.send(Interne::Autorisation(r));
                }));
            }
            Commande::Rechercher { texte, depuis, acces } => {
                if let Some(t) = self.recherche.take() {
                    t.abort();
                }
                let (http, garde) = (self.http.clone(), self.jeton_recherche.clone());
                self.recherche = Some(tokio::spawn(async move {
                    dire(match rechercher(&http, &garde, &texte, depuis, acces).await {
                        Ok((morceaux, reste)) => Evenement::Resultats { texte, depuis, morceaux, reste },
                        Err(r) => Evenement::EchecRecherche(r),
                    })
                }));
            }
            Commande::Image(id) => {
                let Some(s) = self.session.clone() else { return dire(Evenement::Image { id, jpeg: String::new() }) };
                let places = self.images.clone();
                tokio::spawn(async move {
                    let _place = places.acquire().await;
                    let jpeg = image(&s, &id).await.map(|b| STANDARD.encode(b)).unwrap_or_default();
                    dire(Evenement::Image { id, jpeg });
                });
            }
        }
    }

    fn connecter(&mut self, identifiants: impl Future<Output = Result<Credentials, Raison>> + Send + 'static) {
        self.fermer();
        let (tx, finie) = (self.tx.clone(), abandonner(self.connexion.take()));
        self.connexion = Some(tokio::spawn(async move {
            finie.await;
            let r = async {
                let session = Session::new(configuration(), None);
                let temps = Duration::from_secs(30);
                let i = identifiants.await?;
                tokio::time::timeout(temps, session.connect(i, false)).await.map_err(|_| Raison::Reseau)?.map_err(|e| raison_connexion(&e))?;
                // Le type de compte arrive juste après : un compte gratuit arrête le processus ici (voir Journal)
                for _ in 0..30 {
                    if session.get_user_attribute("type").is_some() {
                        break;
                    }
                    tokio::time::sleep(Duration::from_millis(100)).await;
                }
                let i = Identifiants { nom: session.username(), donnees: Secret(STANDARD.encode(session.auth_data())) };
                Ok((session, i))
            };
            let _ = tx.send(Interne::Session(r.await));
        }));
    }

    fn retour(&mut self, i: Interne) {
        dire(match i {
            Interne::Session(Ok((s, i))) => {
                self.fermer();
                self.session = Some(s);
                Evenement::Connecte(i)
            }
            Interne::Session(Err(r)) => Evenement::EchecConnexion(r),
            Interne::Autorisation(Ok(a)) => Evenement::RechercheAutorisee(a),
            Interne::Autorisation(Err(r)) => Evenement::EchecAutorisation(r),
        })
    }

    fn lecteur(&mut self, session: Session) -> Arc<Player> {
        if let Some(l) = self.lecteur.clone().filter(|l| !l.is_invalid()) {
            return l;
        }
        let config = PlayerConfig {
            bitrate: match self.debit {
                Debit::K320 => Bitrate::Bitrate320,
                Debit::K160 => Bitrate::Bitrate160,
            },
            ..Default::default()
        };
        let sortie = audio_backend::find(Some("pulseaudio".into())).expect("sortie PulseAudio compilée");
        let l = Player::new(config, session, self.volume.get_soft_volume(), move || sortie(None, AudioFormat::S16));
        self.nouvelles = Some(l.get_player_event_channel());
        self.lecteur = Some(l.clone());
        l
    }

    fn traduire(&mut self, e: PlayerEvent) {
        if let PlayerEvent::PlayRequestIdChanged { play_request_id } = e {
            self.demande = play_request_id;
            return;
        }
        if e.get_play_request_id().is_some_and(|d| d != self.demande) {
            return;
        }
        let mien = |u: &SpotifyUri| self.courant.as_ref() == Some(u);
        match e {
            PlayerEvent::Loading { track_id, .. } if mien(&track_id) => dire(Evenement::Chargement(track_id.to_uri())),
            PlayerEvent::Playing { track_id, position_ms, .. }
            | PlayerEvent::PositionCorrection { track_id, position_ms, .. } if mien(&track_id) => {
                dire(Evenement::Lecture { uri: track_id.to_uri(), position_ms })
            }
            PlayerEvent::Paused { track_id, position_ms, .. } if mien(&track_id) => {
                dire(Evenement::EnPause { uri: track_id.to_uri(), position_ms })
            }
            PlayerEvent::TimeToPreloadNextTrack { track_id, .. } => dire(Evenement::PrechargerSuivant(track_id.to_uri())),
            PlayerEvent::EndOfTrack { track_id, .. } if mien(&track_id) => dire(Evenement::Fini(track_id.to_uri())),
            // un titre préchargé peut l'être aussi : on ne le dit que si c'est celui demandé
            PlayerEvent::Unavailable { track_id, .. } if mien(&track_id) => {
                if self.session().is_some() {
                    dire(Evenement::Indisponible(track_id.to_uri()));
                }
            }
            _ => {}
        }
    }
}

/// Arrête une tâche tout de suite ; ce qui est rendu attend sa fin : le port du navigateur est libre avant d'être repris.
fn abandonner(tache: Option<JoinHandle<()>>) -> impl Future<Output = ()> + Send + 'static {
    tache.iter().for_each(|t| t.abort());
    async {
        if let Some(t) = tache {
            let _ = t.await;
        }
    }
}

fn configuration() -> SessionConfig {
    SessionConfig { device_id: appareil(&std::fs::read_to_string("/etc/machine-id").unwrap_or_default()), ..Default::default() }
}

/// Identifiant d'appareil stable, sans donner celui du PC : une empreinte.
fn appareil(machine: &str) -> String {
    Sha256::digest(format!("smoky-musique:{}", machine.trim())).iter().take(20).map(|o| format!("{o:02x}")).collect()
}

fn raison(e: &librespot_core::Error) -> Raison {
    use librespot_core::error::ErrorKind::*;
    match e.kind {
        PermissionDenied => Raison::Refusee,
        ResourceExhausted => Raison::Limite,
        Unavailable | DeadlineExceeded | Aborted | Unknown => Raison::Reseau,
        _ => Raison::Autre,
    }
}

fn raison_connexion(e: &librespot_core::Error) -> Raison {
    // « Bad credentials » : le seul refus qui oblige à repasser par le navigateur. Les autres refus d'un serveur
    // (occupé, à réessayer) ne doivent pas effacer les identifiants du trousseau.
    let texte = e.to_string();
    if texte.contains("Bad credentials") || matches!(e.kind, librespot_core::error::ErrorKind::Unauthenticated) {
        Raison::Expiree
    } else if texte.contains("Premium account required") {
        Raison::Premium
    } else if texte.contains("Login failed") {
        Raison::Refusee
    } else {
        Raison::Reseau
    }
}

// ---------------------------------------------------------------------- navigateur et recherche officielle

async fn demander(http: &HttpClient, r: http::request::Builder, corps: String) -> Result<(u16, Bytes), Raison> {
    let r = r.body(Bytes::from(corps)).map_err(|_| Raison::Autre)?;
    let reponse = http.request_fut(r).map_err(|_| Raison::Limite)?;
    let lecture = async {
        let reponse = reponse.await.map_err(|_| Raison::Reseau)?;
        let code = reponse.status().as_u16();
        let corps = http_body_util::Limited::new(reponse.into_body(), 4 << 20).collect().await.map_err(|_| Raison::Reseau)?;
        Ok((code, corps.to_bytes()))
    };
    tokio::time::timeout(Duration::from_secs(20), lecture).await.unwrap_or(Err(Raison::Reseau))
}

async fn jetons(http: &HttpClient, corps: String) -> Result<api::Jetons, Raison> {
    let r = http::Request::post(oauth::JETONS).header("content-type", "application/x-www-form-urlencoded");
    match demander(http, r, corps).await? {
        (200, o) => serde_json::from_slice(&o).map_err(|_| Raison::Autre),
        (code, _) => Err(api::raison(code)),
    }
}

async fn navigateur(http: &HttpClient, client: &str, droits: &str) -> Result<api::Jetons, Raison> {
    let ecoute = oauth::ecouter().await?;
    let d = oauth::Demande::nouvelle(client);
    dire(Evenement::OuvrirNavigateur(d.adresse(droits)));
    let code = d.attendre(ecoute).await?;
    jetons(http, d.echange(&code)).await.map_err(|r| if r == Raison::Expiree { Raison::Refusee } else { r })
}

type Garde = tokio::sync::Mutex<Option<(String, String, Instant)>>;

/// Jeton encore valable, ou renouvelé par `demande`.
async fn jeton<F>(garde: &Arc<Garde>, client_id: String, demande: F, dire: fn(Evenement)) -> Result<String, Raison>
where
    F: Future<Output = Result<api::Jetons, Raison>> + Send + 'static,
{
    let mut g = garde.clone().lock_owned().await;
    if let Some((_, j, _)) = g.as_ref().filter(|(c, _, fin)| *c == client_id && Instant::now() < *fin) {
        return Ok(j.clone());
    }
    // tâche à part : une recherche abandonnée en route ne doit pas perdre la réponse
    let renouveler = tokio::spawn(async move {
        let j = demande.await?;
        // Spotify donne un nouveau jeton de renouvellement à chaque fois : le garder, l'ancien peut ne plus servir
        if let Some(nouveau) = j.refresh_token {
            dire(Evenement::RechercheAutorisee(AccesRecherche { client_id: client_id.clone(), jeton: Secret(nouveau) }));
        }
        let fin = Instant::now() + Duration::from_secs(j.expires_in.saturating_sub(60));
        *g = Some((client_id, j.access_token.clone(), fin));
        Ok(j.access_token)
    });
    renouveler.await.unwrap_or(Err(Raison::Autre))
}

async fn rechercher(http: &Arc<HttpClient>, garde: &Arc<Garde>, texte: &str, depuis: u32, acces: AccesRecherche) -> Result<(Vec<Morceau>, bool), Raison> {
    let (h, corps) = (http.clone(), oauth::renouvellement(&acces.client_id, &acces.jeton.0));
    let jeton = jeton(garde, acces.client_id, async move { jetons(&h, corps).await }, dire).await?;
    let r = http::Request::get(api::adresse(texte, depuis)).header("authorization", format!("Bearer {jeton}"));
    match demander(http, r, String::new()).await? {
        (200, o) => api::lire(&o),
        (code, _) => {
            *garde.lock().await = None;
            Err(api::raison(code))
        }
    }
}

// ---------------------------------------------------------------------- bibliothèque (session librespot)

fn lire_listes(octets: &[u8]) -> Result<Vec<Liste>, protobuf::Error> {
    let c = SelectedListContent::parse_from_bytes(octets)?.contents.unwrap_or_default();
    let meta = c.meta_items.iter().map(Some).chain(std::iter::repeat(None));
    Ok(c.items
        .iter()
        .zip(meta)
        // les dossiers (« start-group ») ne sont pas des listes : leur contenu suit, à plat
        .filter(|(i, _)| i.uri().contains(":playlist:"))
        .map(|(i, m)| Liste {
            uri: i.uri().into(),
            titre: m.map(|m| m.attributes.name()).filter(|n| !n.is_empty()).unwrap_or("Liste sans nom").into(),
            auteur: m.map(|m| m.owner_username()).unwrap_or_default().into(),
            nombre: m.map_or(0, |m| m.length().max(0) as u32),
            image: m.map(|m| m.attributes.picture()).filter(|p| p.len() == 20).map(hexa).unwrap_or_default(),
        })
        .collect())
}

async fn bibliotheque(s: &Session) -> Result<Vec<Liste>, librespot_core::Error> {
    let mut l = lire_listes(&s.spclient().get_rootlist(0, Some(500)).await?)?;
    let moi = s.username();
    // ses propres listes n'ont pas besoin de son nom
    l.iter_mut().filter(|l| l.auteur == moi).for_each(|l| l.auteur.clear());
    Ok(l)
}

fn uris(p: &ContextPage) -> impl Iterator<Item = String> + '_ {
    p.tracks.iter().map(|t| t.uri()).filter(|u| u.starts_with("spotify:track:")).map(|u| u.split('?').next().unwrap().to_string())
}

async fn contenu(s: &Session, uri: &str) -> Result<(), librespot_core::Error> {
    let adresse = if uri == crate::appli::AIMES { format!("spotify:user:{}:collection", s.username()) } else { uri.to_string() };
    let (mut titres, titre) = if uri.starts_with("spotify:track:") {
        (vec![uri.to_string()], "Titre partagé".into())
    } else {
        let c: Context = s.spclient().get_context(&adresse).await?;
        let titre = c.metadata.get("context_description").cloned().unwrap_or_default();
        let mut titres: Vec<String> = c.pages.iter().flat_map(uris).collect();
        let mut suite = c.pages.last().and_then(|p| p.next_page_url.clone()).filter(|u| !u.is_empty());
        while let Some(u) = suite.take().filter(|_| titres.len() < LISTE_MAX) {
            let page = s.spclient().get_next_page(&u).await?;
            let page: ContextPage = protobuf_json(&page)?;
            titres.extend(uris(&page));
            suite = page.next_page_url.filter(|v| !v.is_empty() && *v != u);
        }
        (titres, titre)
    };
    titres.truncate(LISTE_MAX);
    if titres.is_empty() {
        dire(Evenement::Contenu { uri: uri.into(), titre: titre.clone(), depuis: 0, morceaux: vec![], fini: true });
    }
    let n = titres.len().div_ceil(LOT);
    let mut depuis = 0;
    for (i, lot) in titres.chunks(LOT).enumerate() {
        let morceaux = details(s, lot).await?;
        let suivant = depuis + morceaux.len() as u32;
        dire(Evenement::Contenu { uri: uri.into(), titre: titre.clone(), depuis, morceaux, fini: i + 1 == n });
        depuis = suivant;
    }
    Ok(())
}

fn protobuf_json<M: protobuf::MessageFull>(o: &[u8]) -> Result<M, librespot_core::Error> {
    let texte = std::str::from_utf8(o)?;
    let o = protobuf_json_mapping::ParseOptions { ignore_unknown_fields: true, ..Default::default() };
    protobuf_json_mapping::parse_from_str_with_options(texte, &o).map_err(librespot_core::Error::internal)
}

async fn details(s: &Session, uris: &[String]) -> Result<Vec<Morceau>, librespot_core::Error> {
    let demande = BatchedEntityRequest {
        entity_request: uris
            .iter()
            .map(|u| EntityRequest {
                entity_uri: u.clone(),
                query: vec![ExtensionQuery { extension_kind: EnumOrUnknown::new(ExtensionKind::TRACK_V4), ..Default::default() }],
                ..Default::default()
            })
            .collect(),
        ..Default::default()
    };
    let r = s.spclient().get_extended_metadata(demande).await?;
    let mut lus: HashMap<String, Morceau> = HashMap::new();
    for e in r.extended_metadata.into_iter().flat_map(|t| t.extension_data) {
        if let Some(t) = e.extension_data.as_ref().and_then(|d| Track::parse_from_bytes(&d.value).ok()) {
            lus.insert(e.entity_uri.clone(), morceau(e.entity_uri, &t));
        }
    }
    // dans l'ordre de la liste ; un titre sans fiche n'existe plus
    Ok(uris.iter().filter_map(|u| lus.get(u).cloned()).collect())
}

fn morceau(uri: String, t: &Track) -> Morceau {
    let images: Vec<_> = t.album.cover_group.image.iter().chain(&t.album.cover).collect();
    let choisir = |ordre: [Size; 3]| {
        ordre.iter().find_map(|&o| images.iter().find(|i| i.size() == o)).or(images.first()).map(|i| hexa(i.file_id())).unwrap_or_default()
    };
    Morceau {
        uri,
        titre: t.name().into(),
        artistes: t.artist.iter().map(|a| a.name()).collect::<Vec<_>>().join(", "),
        album: t.album.name().into(),
        duree_ms: t.duration().max(0) as u32,
        vignette: choisir([Size::SMALL, Size::DEFAULT, Size::LARGE]),
        pochette: choisir([Size::DEFAULT, Size::LARGE, Size::SMALL]),
    }
}

fn hexa(o: &[u8]) -> String {
    o.iter().map(|o| format!("{o:02x}")).collect()
}

async fn image(s: &Session, id: &str) -> Option<Bytes> {
    if id.len() != 40 {
        return None;
    }
    let mut o = [0u8; 20];
    for (i, x) in o.iter_mut().enumerate() {
        *x = u8::from_str_radix(id.get(2 * i..2 * i + 2)?, 16).ok()?;
    }
    let lu = tokio::time::timeout(Duration::from_secs(15), s.spclient().get_image(&FileId(o))).await.ok()?.ok()?;
    (lu.len() <= IMAGE_MAX).then_some(lu)
}

#[cfg(test)]
mod tests {
    use super::*;
    use librespot_protocol::metadata::{Artist, Image, ImageGroup};
    use librespot_protocol::playlist4_external::{Item, ListItems, MetaItem};

    #[test]
    fn messages_de_librespot_reconnus() {
        use log::Level::*;
        // textes de core/src/session.rs, core/src/audio_key.rs et playback/src/audio_backend (révision du Cargo.toml)
        assert_eq!(signal(Error, "librespot does not support \"free\" accounts."), Some(Evenement::CompteGratuit));
        assert_eq!(signal(Error, "error audio key 0 1"), Some(Evenement::CleRefusee));
        assert_eq!(signal(Error, "Audio Sink Error Connection Refused: x"), Some(Evenement::SortieAudio));
        assert_eq!(signal(Warn, "error audio key 0 1"), None);
        assert_eq!(signal(Error, "autre"), None);
    }

    #[test]
    fn les_textes_attendus_existent_dans_cette_version_de_librespot() {
        // La détection tient à des messages : si une mise à jour de librespot les change, ce test le dit.
        let Some(racine) = sources() else { return eprintln!("sources de librespot introuvables : test passé") };
        for (f, texte) in [
            ("core/src/session.rs", "librespot does not support {account_type:?} accounts."),
            ("core/src/audio_key.rs", "error audio key {:x} {:x}"),
            ("playback/src/audio_backend/mod.rs", "Audio Sink Error Connection Refused"),
        ] {
            assert!(std::fs::read_to_string(racine.join(f)).unwrap().contains(texte), "{f}");
        }
    }

    fn sources() -> Option<std::path::PathBuf> {
        let rev = include_str!("../../Cargo.toml").split("rev = \"").nth(1)?.get(..7)?;
        let cargo = std::env::var_os("CARGO_HOME").map(Into::into).or_else(|| Some(std::path::PathBuf::from(std::env::var_os("HOME")?).join(".cargo")))?;
        std::fs::read_dir(cargo.join("git/checkouts")).ok()?.flatten().map(|d| d.path().join(rev)).find(|p| p.join("core/src/session.rs").exists())
    }

    /// Autoriser la recherche pendant une reconnexion abandonnait la reconnexion sans un mot (« Connexion… » pour toujours),
    /// et l'inverse. Une tâche qui dort tient lieu de connexion : ni réseau, ni compte.
    #[test]
    fn connexion_et_autorisation_ne_s_annulent_pas() {
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        rt.block_on(async {
            let id = || Commande::AutoriserRecherche { client_id: "0".repeat(32) };
            let respirer = || tokio::time::sleep(Duration::from_millis(50));
            let mut m = Moteur::nouveau();
            m.connexion = Some(tokio::spawn(std::future::pending()));
            let connexion = m.connexion.as_ref().unwrap().abort_handle();
            m.obeir(id());
            respirer().await;
            assert!(!connexion.is_finished(), "l'autorisation a coupé la connexion");
            // annuler l'autorisation : la connexion continue (tâche qui dort : le port 8898 peut être pris par un autre test)
            m.autorisation = Some(tokio::spawn(std::future::pending()));
            m.obeir(Commande::AnnulerConnexion);
            respirer().await;
            assert!(!connexion.is_finished());
            m.obeir(Commande::AnnulerConnexion);
            respirer().await;
            assert!(connexion.is_finished());
            // deux demandes coup sur coup, avant que la première ait commencé : aucune tâche oubliée en vie
            let ancienne = tokio::spawn(std::future::pending());
            let vie = ancienne.abort_handle();
            m.autorisation = Some(ancienne);
            m.obeir(id());
            m.obeir(id());
            respirer().await;
            assert!(vie.is_finished(), "tâche orpheline");
        });
    }

    /// Une deuxième recherche abandonne la première. Si celle-ci était en train de renouveler le jeton, le nouveau se
    /// perdait et l'ancien ne servait plus : il fallait tout autoriser de nouveau.
    #[test]
    fn jeton_renouvele_garde_meme_si_la_recherche_est_abandonnee() {
        static GARDES: std::sync::Mutex<Vec<Evenement>> = std::sync::Mutex::new(vec![]);
        fn noter(e: Evenement) {
            GARDES.lock().unwrap().push(e);
        }
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        rt.block_on(async {
            let garde: Arc<Garde> = Arc::default();
            let g = garde.clone();
            let premiere = tokio::spawn(async move {
                let demande = async {
                    tokio::time::sleep(Duration::from_millis(80)).await; // Spotify a reçu la demande, sa réponse arrive
                    Ok(api::Jetons { access_token: "acces".into(), refresh_token: Some("nouveau".into()), expires_in: 3600 })
                };
                jeton(&g, "c".into(), demande, noter).await
            });
            tokio::time::sleep(Duration::from_millis(20)).await;
            premiere.abort();
            let seconde = jeton(&garde, "c".into(), async { Err(Raison::Expiree) }, noter).await;
            assert_eq!(seconde, Ok("acces".into()), "l'ancien jeton ne sert plus");
            assert_eq!(GARDES.lock().unwrap().len(), 1);
        });
    }

    #[test]
    fn listes_du_compte() {
        let item = |u: &str| Item { uri: Some(u.into()), ..Default::default() };
        let mut m = MetaItem { length: Some(12), owner_username: Some("camille".into()), ..Default::default() };
        m.attributes.mut_or_insert_default().set_name("Bus".into());
        m.attributes.mut_or_insert_default().set_picture(vec![0xab; 20]);
        let c = ListItems {
            pos: Some(0),
            truncated: Some(false),
            items: vec![item("spotify:start-group:1:Dossier"), item("spotify:playlist:x"), item("spotify:playlist:y")],
            meta_items: vec![MetaItem::new(), m],
            ..Default::default()
        };
        let l = lire_listes(&SelectedListContent { contents: Some(c).into(), ..Default::default() }.write_to_bytes().unwrap()).unwrap();
        assert_eq!(l.len(), 2);
        assert_eq!((l[0].titre.as_str(), l[0].nombre, l[0].image.len()), ("Bus", 12, 40));
        assert_eq!(l[1].titre, "Liste sans nom");
        assert!(lire_listes(b"\xff\xff").is_err());
    }

    #[test]
    fn fiche_d_un_titre() {
        let img = |s: Size, o: u8| Image { file_id: Some(vec![o; 20]), size: Some(s.into()), ..Default::default() };
        let mut t = Track { name: Some("T".into()), duration: Some(-5), ..Default::default() };
        t.artist = ["A", "B"].map(|n| Artist { name: Some(n.into()), ..Default::default() }).into();
        t.album.mut_or_insert_default().cover_group =
            Some(ImageGroup { image: vec![img(Size::DEFAULT, 1), img(Size::SMALL, 2)], ..Default::default() }).into();
        let m = morceau("spotify:track:x".into(), &t);
        assert_eq!((m.artistes.as_str(), m.duree_ms, &m.vignette[..2], &m.pochette[..2]), ("A, B", 0, "02", "01"));
        assert_eq!(morceau("u".into(), &Track::new()).vignette, "");
    }

    #[test]
    fn appareil_stable_et_anonyme() {
        assert_eq!(appareil("abc\n"), appareil("abc"));
        assert_ne!(appareil("abc"), appareil("abd"));
        assert_eq!(appareil("abc").len(), 40);
    }
}
