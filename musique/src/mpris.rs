//! Fil du bus de session : contrôles multimédia (MPRIS : touches du clavier, panneau de Plasma, écran de verrouillage)
//! et trousseau. Il dort tant que rien n'est demandé.

use crate::appli::{Action, Etat};
use crate::file::Repetition;
use crate::modele::{AccesRecherche, Identifiants, Morceau};
use mpris_server::zbus::{self, fdo};
use mpris_server::*;
use smoky_socle::trousseau;
use std::sync::{Arc, Mutex};
use std::time::Instant;
use tokio::sync::mpsc;

const APPLI: &str = "smoky-musique";
const BUS: &str = "smokymusique";
const COMPTE: &str = "compte";
const RECHERCHE: &str = "recherche";

#[derive(Clone, Debug, PartialEq)]
pub struct Instantane {
    pub morceau: Option<Morceau>,
    pub etat: Etat,
    pub position_ms: u32,
    pub a: Instant,
    pub volume: u8,
    pub aleatoire: bool,
    pub repetition: Repetition,
    pub suivant: bool,
}

impl Instantane {
    fn position(&self) -> Time {
        let passe = if self.etat == Etat::Lecture { self.a.elapsed().as_millis() as i64 } else { 0 };
        let fin = self.morceau.as_ref().map_or(0, |m| m.duree_ms as i64);
        Time::from_millis((self.position_ms as i64 + passe).min(fin))
    }
    fn statut(&self) -> PlaybackStatus {
        match self.etat {
            Etat::Lecture | Etat::Chargement => PlaybackStatus::Playing,
            Etat::Pause => PlaybackStatus::Paused,
            Etat::Arret => PlaybackStatus::Stopped,
        }
    }
    fn boucle(&self) -> LoopStatus {
        match self.repetition {
            Repetition::Non => LoopStatus::None,
            Repetition::Tout => LoopStatus::Playlist,
            Repetition::Un => LoopStatus::Track,
        }
    }
    fn fiche(&self) -> Metadata {
        let Some(m) = &self.morceau else { return Metadata::builder().trackid(TrackId::NO_TRACK).build() };
        let mut b = Metadata::builder()
            .trackid(numero(m))
            .title(&m.titre)
            .artist([&m.artistes])
            .album(&m.album)
            .length(Time::from_millis(m.duree_ms as i64));
        if m.pochette.len() == 40 {
            b = b.art_url(format!("https://i.scdn.co/image/{}", m.pochette));
        }
        b.build()
    }
}

fn numero(m: &Morceau) -> TrackId {
    let id: String = m.uri.chars().map(|c| if c.is_ascii_alphanumeric() { c } else { '_' }).collect();
    TrackId::try_from(format!("/org/smoky/musique/{id}")).unwrap_or(TrackId::NO_TRACK)
}

pub enum Demande {
    LireTrousseau,
    GarderIdentifiants(Identifiants),
    OublierIdentifiants,
    GarderAcces(AccesRecherche),
    OublierAcces,
    Etat(Box<Instantane>),
    /// Répond quand tout ce qui a été demandé au trousseau avant est fait (fermeture de l'appli)
    Finir(std::sync::mpsc::Sender<()>),
}

pub enum Retour {
    Action(Action),
    /// Montrer la fenêtre
    Montrer,
    Quitter,
}

type Dire = Arc<dyn Fn(Retour) + Send + Sync>;

struct Controle {
    etat: Arc<Mutex<Instantane>>,
    dire: Dire,
}

impl Controle {
    fn vu<T>(&self, f: impl FnOnce(&Instantane) -> T) -> fdo::Result<T> {
        Ok(f(&self.etat.lock().unwrap()))
    }
    fn agir(&self, a: Action) -> fdo::Result<()> {
        (self.dire)(Retour::Action(a));
        Ok(())
    }
}

impl RootInterface for Controle {
    async fn raise(&self) -> fdo::Result<()> {
        (self.dire)(Retour::Montrer);
        Ok(())
    }
    async fn quit(&self) -> fdo::Result<()> {
        (self.dire)(Retour::Quitter);
        Ok(())
    }
    async fn can_quit(&self) -> fdo::Result<bool> {
        Ok(true)
    }
    async fn fullscreen(&self) -> fdo::Result<bool> {
        Ok(false)
    }
    async fn set_fullscreen(&self, _: bool) -> zbus::Result<()> {
        Ok(())
    }
    async fn can_set_fullscreen(&self) -> fdo::Result<bool> {
        Ok(false)
    }
    async fn can_raise(&self) -> fdo::Result<bool> {
        Ok(true)
    }
    async fn has_track_list(&self) -> fdo::Result<bool> {
        Ok(false)
    }
    async fn identity(&self) -> fdo::Result<String> {
        Ok("SMOKY Musique".into())
    }
    async fn desktop_entry(&self) -> fdo::Result<String> {
        Ok(APPLI.into())
    }
    async fn supported_uri_schemes(&self) -> fdo::Result<Vec<String>> {
        Ok(vec![])
    }
    async fn supported_mime_types(&self) -> fdo::Result<Vec<String>> {
        Ok(vec![])
    }
}

impl PlayerInterface for Controle {
    async fn next(&self) -> fdo::Result<()> {
        self.agir(Action::Suivant)
    }
    async fn previous(&self) -> fdo::Result<()> {
        self.agir(Action::Precedent)
    }
    async fn pause(&self) -> fdo::Result<()> {
        self.agir(Action::Pause)
    }
    async fn play_pause(&self) -> fdo::Result<()> {
        self.agir(Action::LirePause)
    }
    async fn stop(&self) -> fdo::Result<()> {
        self.agir(Action::Arreter)
    }
    async fn play(&self) -> fdo::Result<()> {
        self.agir(Action::Lire)
    }
    async fn seek(&self, ecart: Time) -> fdo::Result<()> {
        let (p, fin) = self.vu(|e| (e.position(), e.morceau.as_ref().map_or(0, |m| m.duree_ms as i64)))?;
        match p.as_millis().saturating_add(ecart.as_millis()) {
            // la norme : au-delà de la fin, comme « suivant »
            v if v >= fin => self.agir(Action::Suivant),
            v => self.agir(Action::Aller(v.max(0) as u32)),
        }
    }
    async fn set_position(&self, titre: TrackId, p: Time) -> fdo::Result<()> {
        let bon = self.vu(|e| e.morceau.as_ref().is_some_and(|m| numero(m) == titre && (0..=m.duree_ms as i64).contains(&p.as_millis())))?;
        if bon { self.agir(Action::Aller(p.as_millis() as u32)) } else { Ok(()) }
    }
    async fn open_uri(&self, _: String) -> fdo::Result<()> {
        Err(fdo::Error::NotSupported("ouvrir une adresse".into()))
    }
    async fn playback_status(&self) -> fdo::Result<PlaybackStatus> {
        self.vu(Instantane::statut)
    }
    async fn loop_status(&self) -> fdo::Result<LoopStatus> {
        self.vu(Instantane::boucle)
    }
    async fn set_loop_status(&self, l: LoopStatus) -> zbus::Result<()> {
        let r = match l {
            LoopStatus::None => Repetition::Non,
            LoopStatus::Track => Repetition::Un,
            LoopStatus::Playlist => Repetition::Tout,
        };
        Ok(self.agir(Action::Repeter(r))?)
    }
    async fn rate(&self) -> fdo::Result<PlaybackRate> {
        Ok(1.0)
    }
    async fn set_rate(&self, _: PlaybackRate) -> zbus::Result<()> {
        Ok(())
    }
    async fn shuffle(&self) -> fdo::Result<bool> {
        self.vu(|e| e.aleatoire)
    }
    async fn set_shuffle(&self, oui: bool) -> zbus::Result<()> {
        Ok(self.agir(Action::Aleatoire(oui))?)
    }
    async fn metadata(&self) -> fdo::Result<Metadata> {
        self.vu(Instantane::fiche)
    }
    async fn volume(&self) -> fdo::Result<Volume> {
        self.vu(|e| e.volume as f64 / 100.0)
    }
    async fn set_volume(&self, v: Volume) -> zbus::Result<()> {
        self.agir(Action::Volume((v.clamp(0.0, 1.0) * 100.0).round() as u8))?;
        Ok(self.agir(Action::VolumePose)?)
    }
    async fn position(&self) -> fdo::Result<Time> {
        self.vu(Instantane::position)
    }
    async fn minimum_rate(&self) -> fdo::Result<PlaybackRate> {
        Ok(1.0)
    }
    async fn maximum_rate(&self) -> fdo::Result<PlaybackRate> {
        Ok(1.0)
    }
    async fn can_go_next(&self) -> fdo::Result<bool> {
        self.vu(|e| e.suivant)
    }
    async fn can_go_previous(&self) -> fdo::Result<bool> {
        self.vu(|e| e.morceau.is_some())
    }
    async fn can_play(&self) -> fdo::Result<bool> {
        self.vu(|e| e.morceau.is_some())
    }
    async fn can_pause(&self) -> fdo::Result<bool> {
        self.vu(|e| e.morceau.is_some())
    }
    async fn can_seek(&self) -> fdo::Result<bool> {
        self.vu(|e| e.morceau.is_some())
    }
    async fn can_control(&self) -> fdo::Result<bool> {
        Ok(true)
    }
}

/// Seulement ce qui a changé : un signal pour rien réveillerait Plasma.
fn changements(a: &Instantane, n: &Instantane) -> Vec<Property> {
    let mut p = vec![];
    if a.statut() != n.statut() {
        p.push(Property::PlaybackStatus(n.statut()));
    }
    if a.morceau != n.morceau {
        p.push(Property::Metadata(n.fiche()));
    }
    if a.morceau.is_some() != n.morceau.is_some() {
        let oui = n.morceau.is_some();
        p.extend([Property::CanPlay(oui), Property::CanPause(oui), Property::CanSeek(oui), Property::CanGoPrevious(oui)]);
    }
    if a.suivant != n.suivant {
        p.push(Property::CanGoNext(n.suivant));
    }
    if a.volume != n.volume {
        p.push(Property::Volume(n.volume as f64 / 100.0));
    }
    if a.aleatoire != n.aleatoire {
        p.push(Property::Shuffle(n.aleatoire));
    }
    if a.repetition != n.repetition {
        p.push(Property::LoopStatus(n.boucle()));
    }
    p
}

/// La position affichée ailleurs est calculée par Plasma : on ne la redonne que si elle a sauté.
fn saut(a: &Instantane, n: &Instantane) -> bool {
    a.morceau == n.morceau && (a.position().as_millis() - n.position().as_millis()).abs() > 1500
}

/// Une autre fenêtre est-elle ouverte ? Si oui, elle est montrée.
pub fn deja_ouverte() -> bool {
    let Ok(rt) = tokio::runtime::Builder::new_current_thread().enable_all().build() else { return false };
    rt.block_on(async {
        let Ok(c) = zbus::Connection::session().await else { return false };
        let nom = format!("org.mpris.MediaPlayer2.{BUS}");
        let r = c.call_method(Some(nom.as_str()), "/org/mpris/MediaPlayer2", Some("org.mpris.MediaPlayer2"), "Raise", &());
        // sans destinataire, le bus répond tout de suite par une erreur
        matches!(tokio::time::timeout(std::time::Duration::from_secs(2), r).await, Ok(Ok(_)))
    })
}

pub fn lancer(depart: Instantane, dire: Dire) -> mpsc::UnboundedSender<Demande> {
    let (tx, rx) = mpsc::unbounded_channel();
    std::thread::Builder::new()
        .name("bus".into())
        .spawn(move || {
            let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().expect("tokio");
            rt.block_on(servir(depart, dire, rx));
        })
        .expect("fil du bus");
    tx
}

async fn servir(depart: Instantane, dire: Dire, mut rx: mpsc::UnboundedReceiver<Demande>) {
    let etat = Arc::new(Mutex::new(depart));
    // sans bus de session, l'appli marche quand même
    let serveur = Server::new(BUS, Controle { etat: etat.clone(), dire: dire.clone() }).await.ok();
    let (coffre, demandes) = mpsc::unbounded_channel();
    tokio::spawn(en_ordre(demandes, move |d| garder(d, dire.clone())));
    while let Some(d) = rx.recv().await {
        match d {
            Demande::Etat(n) => {
                let (p, s) = {
                    let mut e = etat.lock().unwrap();
                    let r = (changements(&e, &n), saut(&e, &n));
                    *e = *n;
                    r
                };
                if let Some(serveur) = &serveur {
                    if !p.is_empty() {
                        let _ = serveur.properties_changed(p).await;
                    }
                    if s {
                        let position = etat.lock().unwrap().position();
                        let _ = serveur.emit(Signal::Seeked { position }).await;
                    }
                }
            }
            d => drop(coffre.send(d)),
        }
    }
}

/// Le trousseau à part : il peut attendre le mot de passe de l'utilisateur, et les touches multimédia répondent quand même.
async fn en_ordre<F: Future<Output = ()> + Send + 'static>(mut rx: mpsc::UnboundedReceiver<Demande>, faire: impl Fn(Demande) -> F) {
    while let Some(d) = rx.recv().await {
        faire(d).await;
    }
}

async fn garder(d: Demande, dire: Dire) {
    let fait = match d {
        Demande::LireTrousseau => {
            let i = match trousseau::lire(APPLI, COMPTE).await {
                Ok(s) => Ok(s.and_then(|s| serde_json::from_slice(&s).ok())),
                Err(e) => {
                    eprintln!("trousseau : {e}");
                    Err(())
                }
            };
            let lisible = i.is_ok();
            dire(Retour::Action(Action::IdentifiantsLus(i)));
            if lisible {
                let a = trousseau::lire(APPLI, RECHERCHE).await.ok().flatten().and_then(|s| serde_json::from_slice(&s).ok());
                dire(Retour::Action(Action::AccesRechercheLu(a)));
            }
            Ok(())
        }
        Demande::GarderIdentifiants(i) => ecrire(&dire, COMPTE, "SMOKY Musique : compte Spotify", serde_json::to_vec(&i).unwrap()).await,
        Demande::GarderAcces(a) => ecrire(&dire, RECHERCHE, "SMOKY Musique : recherche Spotify", serde_json::to_vec(&a).unwrap()).await,
        Demande::OublierIdentifiants => trousseau::effacer(APPLI, COMPTE).await,
        Demande::OublierAcces => trousseau::effacer(APPLI, RECHERCHE).await,
        Demande::Finir(fait) => {
            let _ = fait.send(());
            Ok(())
        }
        Demande::Etat(_) => Ok(()),
    };
    if let Err(e) = fait {
        eprintln!("trousseau : {e}");
    }
}

async fn ecrire(dire: &Dire, cle: &'static str, titre: &'static str, secret: Vec<u8>) -> Result<(), trousseau::Error> {
    let r = trousseau::ecrire(APPLI, cle, titre, &secret).await;
    if r.is_err() {
        dire(Retour::Action(Action::TrousseauRefuse));
    }
    r
}

#[cfg(test)]
mod tests {
    use super::*;

    fn etat() -> Instantane {
        Instantane {
            morceau: crate::moteur::faux::morceaux(1).pop(),
            etat: Etat::Pause,
            position_ms: 5000,
            a: Instant::now(),
            volume: 50,
            aleatoire: false,
            repetition: Repetition::Non,
            suivant: true,
        }
    }

    #[test]
    fn rien_de_change_rien_d_envoye() {
        let a = etat();
        assert!(changements(&a, &a).is_empty() && !saut(&a, &a));
        let n = Instantane { etat: Etat::Lecture, ..a.clone() };
        assert_eq!(changements(&a, &n).len(), 1);
        assert!(saut(&a, &Instantane { position_ms: 60_000, ..a.clone() }));
    }

    /// Se déconnecter pendant que l'enregistrement attend le mot de passe du trousseau : les identifiants revenaient après.
    #[test]
    fn trousseau_dans_l_ordre_des_demandes() {
        let coffre: Arc<Mutex<Vec<&str>>> = Default::default();
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        rt.block_on(async {
            let (tx, rx) = mpsc::unbounded_channel();
            tx.send(Demande::GarderIdentifiants(crate::modele::Identifiants { nom: "x".into(), donnees: crate::modele::Secret("y".into()) })).ok();
            tx.send(Demande::OublierIdentifiants).ok();
            let (fin, finie) = std::sync::mpsc::channel();
            tx.send(Demande::Finir(fin)).ok();
            drop(tx);
            en_ordre(rx, |d| {
                let coffre = coffre.clone();
                async move {
                    match d {
                        Demande::GarderIdentifiants(_) => {
                            tokio::time::sleep(std::time::Duration::from_millis(50)).await;
                            coffre.lock().unwrap().push("compte");
                        }
                        Demande::OublierIdentifiants => coffre.lock().unwrap().clear(),
                        Demande::Finir(f) => f.send(()).unwrap(),
                        _ => {}
                    }
                }
            })
            .await;
            tokio::time::sleep(std::time::Duration::from_millis(100)).await;
            assert!(finie.try_recv().is_ok() && coffre.lock().unwrap().is_empty(), "identifiants encore dans le trousseau");
        });
    }

    #[test]
    fn fiche_du_titre() {
        let mut e = etat();
        assert_eq!(e.fiche().title(), Some("Marée basse"));
        assert_eq!(e.fiche().art_url(), None, "image de démonstration : pas d'adresse");
        e.morceau.as_mut().unwrap().pochette = "a".repeat(40);
        assert!(e.fiche().art_url().is_some());
        e.morceau = None;
        assert_eq!(e.fiche().trackid(), Some(TrackId::NO_TRACK));
    }
}
