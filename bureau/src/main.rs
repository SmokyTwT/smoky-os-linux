//! SMOKY : bureau léger. Un seul programme, qui dort entre deux événements : l'heure (une fois par minute), l'état de smokyd,
//! le réseau, le son et les gestes. Lancé par la session « SMOKY (léger) », jamais dans la session Plasma.

mod applis;
mod avis;
mod bus;
mod centre;
mod copies;
mod dock;
#[cfg(test)]
mod essais;
mod etat;
mod fond;
mod horloge;
mod kwin;
mod panneau;
mod reseau;
mod saisie;
mod session;
mod son;
mod toile;
mod volets;
mod wayland;
mod wifi;
mod zone;

use reseau::Reseau;
use rustix::fs::inotify;
use sctk::reexports::calloop::channel::{Event, Sender, channel};
use sctk::reexports::calloop::generic::Generic;
use sctk::reexports::calloop::{EventLoop, Interest, LoopHandle, Mode as Reveil, PostAction};
use sctk::reexports::calloop_wayland_source::WaylandSource;
use sctk::reexports::client::globals::registry_queue_init;
use sctk::reexports::client::protocol::wl_output::WlOutput;
use sctk::reexports::client::{Connection, QueueHandle};
use sctk::shell::wlr_layer::{Anchor, Layer};
use slint::{ComponentHandle, ModelRc, VecModel};
use smithay_client_toolkit as sctk;
use smokyd::json::Val;
use smoky_socle as socle;
use std::cell::RefCell;
use std::collections::VecDeque;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode, Stdio};
use std::rc::Rc;
use std::time::{Duration, Instant};
use bus::Demande;
use tokio::sync::mpsc::UnboundedSender;
use wayland::{Etats, Place, Surface};

slint::include_modules!();

const HAUTEUR: u32 = 38;
/// Carte graphique en BEAST : comme la barre de Plasma ; « smokyctl carte » ne réveille jamais une carte endormie.
const CARTE: Duration = Duration::from_secs(10);

pub enum Nouvelle {
    Reseau(Reseau),
    Son(son::Son),
    Carte(Option<Val>),
    Avis(avis::Avis),
    Fermer(u32),
    Silence(bool),
    /// touche Windows
    Menu,
    /// raccourci du presse-papiers
    MenuCopies,
    Zone(zone::Dite),
    Wifi(wifi::Dite),
    /// état relu pour le centre de contrôle
    Centre(Option<Val>),
    /// réglage du centre fini ; phrase à montrer s'il a été refusé
    Fait(String, Option<String>),
    Osd(String, Option<u32>),
    /// les fenêtres ont été priées de se fermer : toutes l'ont fait ?
    Fermees(Sortie, bool),
    Verrou(bool),
    BusPerdu,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Sortie {
    Deconnecter,
    Redemarrer,
    Eteindre,
}

/// Ce que l'utilisateur vient de toucher : fait après la distribution des événements, jamais pendant.
pub enum Geste {
    /// 0 : applis ; 1 : avis
    Panneau(i32),
    FermerPanneau,
    OuvrirVolet(Page),
    /// appli en fond touchée dans la barre ; 0 : toutes
    OuvrirZone(u32),
    Volet(volets::Toucher),
    Chercher(String),
    Ouvrir(usize),
    Sortir(String),
    Agir(u32, i32),
    Ecarter(u32),
    ToutEcarter,
    /// rang dans le dock
    Dock(usize),
    /// numéro du dock touché
    RappelerDock(u32),
}

#[derive(Clone, Default)]
pub struct Gestes(Rc<RefCell<VecDeque<Geste>>>);

impl Gestes {
    fn faire(&self, g: Geste) {
        self.0.borrow_mut().push_back(g);
    }
}

struct UneBarre {
    ui: Barre,
    surface: Surface,
}

pub struct Bureau {
    etats: Etats,
    barres: Vec<UneBarre>,
    dire: Sender<Nouvelle>,
    reseau: Reseau,
    son: son::Son,
    smokyd: Option<Val>,
    carte: Option<Val>,
    demande_carte: slint::Timer,
    beast: bool,
    fonds: Vec<fond::Fond>,
    docks: Vec<dock::UnDock>,
    fenetres: kwin::Fenetres,
    gestes: Gestes,
    envoi: UnboundedSender<Demande>,
    vers_zone: UnboundedSender<zone::Ordre>,
    vers_wifi: UnboundedSender<wifi::Ordre>,
    poignee: LoopHandle<'static, Bureau>,
    volet: Option<volets::UnVolet>,
    voletier: volets::Etat,
    /// applis en fond qui ont quelque chose à montrer
    en_barre: Vec<LigneZone>,
    copies: copies::Copies,
    saisie: saisie::Saisie,
    /// la recherche du lanceur a été touchée : le clavier tactile peut venir
    recherche_touchee: bool,
    debut: Instant,
    registre: avis::Registre,
    silence: bool,
    affiches: Option<(AvisAffiches, Surface)>,
    osd: Option<(Osd, Surface, u64)>,
    panneau: Option<(Panneau, Surface)>,
    applis: Vec<applis::Appli>,
    trouvees: Vec<usize>,
    donnees: Vec<PathBuf>,
    /// notre question « quitter quand même ? »
    question: Option<(u32, Sortie)>,
    osd_voulu: Option<(String, Option<u32>)>,
    session_tenue: bool,
    fini: bool,
}

/// Ouvre un programme détaché, dans son propre groupe systemd comme le fait Plasma : smokyd y reconnaît les jeux, et relancer la
/// barre ne ferme rien. Liste d'arguments, jamais de shell.
fn ouvrir<S: AsRef<std::ffi::OsStr>>(id: &str, argv: &[S]) {
    let hasard = std::fs::read_to_string("/proc/sys/kernel/random/uuid").unwrap_or_default().replace(['-', '\n'], "");
    let propre: String = id.chars().map(|c| if c.is_ascii_alphanumeric() || c == '.' || c == '_' { c.to_string() } else { format!("\\x{:02x}", c as u32 & 0xff) }).collect();
    let mut c = Command::new("systemd-run");
    c.args(["--user", "--quiet", "--collect", "--slice=app.slice", "-p", "Type=exec", "-p", "ExitType=cgroup"])
        .arg(format!("--unit=app-{propre}@{hasard}.service")).arg("--").args(argv);
    // le fil attend la fin de systemd-run : pas de processus mort laissé derrière
    std::thread::spawn(move || {
        let r = c.stdin(Stdio::null()).stdout(Stdio::null()).status();
        if !r.as_ref().is_ok_and(|s| s.success()) {
            eprintln!("SMOKY bureau : ouverture refusée ({r:?})");
        }
    });
}

impl Bureau {
    fn ajouter_ecran(&mut self, qh: &QueueHandle<Self>, o: &WlOutput) {
        self.fonds.extend(fond::Fond::new(&self.etats, qh, o));
        if self.barres.iter().any(|b| b.surface.sortie.as_ref() == Some(o)) {
            return;
        }
        let Ok((ui, toile)) = toile::avec_toile(Barre::new) else { return };
        let _ = ui.show();
        ui.set_classique(socle::fenetre::police_classique());
        let g = self.gestes.clone();
        ui.on_menu(move || g.faire(Geste::Panneau(0)));
        let g = self.gestes.clone();
        ui.on_historique(move || g.faire(Geste::Panneau(1)));
        ui.on_helper(|| ouvrir("smoky-helper", &["smoky-helper"]));
        let g = self.gestes.clone();
        ui.on_centre(move || g.faire(Geste::OuvrirVolet(Page::Centre)));
        let g = self.gestes.clone();
        ui.on_wifi(move || g.faire(Geste::OuvrirVolet(Page::Wifi)));
        let g = self.gestes.clone();
        ui.on_zone(move |c| g.faire(Geste::OuvrirZone(c as u32)));
        let u = ui.as_weak();
        ui.on_couper_son(move || {
            let sens = if u.upgrade().is_some_and(|u| u.get_muet()) { "off" } else { "on" };
            std::thread::spawn(move || smokyd::centre::commande(&["muet".into(), sens.into()]));
        });
        let place = Place { nom: "smoky-barre", couche: Layer::Top, ancres: Anchor::TOP | Anchor::LEFT | Anchor::RIGHT,
                            reserve: HAUTEUR as i32, taille: (0, HAUTEUR), flou: true, clavier: false };
        if let Some(surface) = Surface::new(&self.etats, qh, Some(o), toile, place) {
            self.barres.push(UneBarre { ui, surface });
            self.accorder();
            self.accorder_zone();
        }
        self.ajouter_dock(qh, o);
    }

    /// Icônes des applis en fond : seulement quand leur liste change.
    fn accorder_zone(&self) {
        for UneBarre { ui, .. } in &self.barres {
            ui.set_applis(ModelRc::new(VecModel::from(self.en_barre.clone())));
            ui.set_applis_en_tout(self.voletier.nombre());
        }
    }

    /// Met les textes à jour ; une valeur identique ne redessine rien.
    fn accorder(&self) {
        let noyau = || etat::batterie_noyau(Path::new("/sys/class/power_supply"));
        let m = etat::mode(self.smokyd.as_ref(), self.carte.as_ref(), self.smokyd.is_none().then(noyau).flatten());
        for UneBarre { ui, .. } in &self.barres {
            ui.set_heure(etat::heure_du_pc().into());
            ui.set_mode(m.nom.as_str().into());
            ui.set_beast(m.beast);
            ui.set_avis(m.avis.into());
            ui.set_avis_calme(m.avis_calme);
            ui.set_mesure(m.mesure.as_str().into());
            ui.set_batterie(m.batterie.as_str().into());
            ui.set_batterie_basse(m.batterie_basse);
            ui.set_reseau(match self.reseau {
                Reseau::Inconnu => EtatReseau::Inconnu,
                Reseau::Aucun => EtatReseau::Aucun,
                Reseau::Wifi => EtatReseau::Wifi,
                Reseau::Filaire => EtatReseau::Filaire,
            });
            ui.set_son(self.son.map_or_else(String::new, |(p, _)| format!("{p} %")).into());
            ui.set_muet(self.son.is_some_and(|s| s.1));
            ui.set_avis_gardes(self.registre.historique().count() as i32);
            ui.set_silence(self.voletier.derange_pas);
        }
    }

    fn relire_smokyd(&mut self) {
        self.smokyd = etat::lire_etat();
        let beast = self.smokyd.as_ref().and_then(|e| e.get("mode")).and_then(Val::texte) == Some("BEAST");
        if self.beast != beast {
            self.beast = beast;
        }
        if beast && !self.demande_carte.running() {
            let demander = {
                let dire = self.dire.clone();
                move || {
                    let dire = dire.clone();
                    std::thread::spawn(move || {
                        let t = smokyd::carte::releve(Path::new("/sys/bus/pci/devices"));
                        let _ = dire.send(Nouvelle::Carte(smokyd::json::lire(&t)));
                    });
                }
            };
            demander();
            self.demande_carte.start(slint::TimerMode::Repeated, CARTE, demander);
        } else if !beast {
            self.demande_carte.stop();
            self.carte = None;
        }
        self.accorder();
        self.accorder_volet();
    }

    fn apprendre(&mut self, n: Nouvelle) {
        match n {
            Nouvelle::Reseau(r) => self.reseau = r,
            Nouvelle::Son(s) => self.son = s,
            Nouvelle::Carte(c) => self.carte = c,
            autre => return self.apprendre_bus(autre),
        }
        self.accorder();
        self.accorder_volet();
    }
}

fn lancer() -> Result<(), Box<dyn std::error::Error>> {
    let conn = Connection::connect_to_env()?;
    let (globaux, file) = registry_queue_init::<Bureau>(&conn)?;
    let qh = file.handle();
    let mut boucle = EventLoop::<'static, Bureau>::try_new()?;
    let h = boucle.handle();
    WaylandSource::new(conn.clone(), file).insert(h.clone())?;

    let (dire, ecoute) = channel();
    h.insert_source(ecoute, |e, _, b| if let Event::Msg(n) = e { b.apprendre(n) }).map_err(|e| e.error)?;
    h.insert_source(Generic::new(horloge::Minute::new()?, Interest::READ, Reveil::Level), |_, m, b| {
        m.armer();
        if b.smokyd.is_none() { b.relire_smokyd() } else { b.accorder() }
        Ok(PostAction::Continue)
    }).map_err(|e| e.error)?;
    // smokyd remplace state.json : le noyau prévient, sans relecture
    let guet = inotify::init(inotify::CreateFlags::CLOEXEC | inotify::CreateFlags::NONBLOCK)?;
    if let Err(e) = inotify::add_watch(&guet, etat::dossier_smokyd(), inotify::WatchFlags::MOVED_TO | inotify::WatchFlags::CLOSE_WRITE) {
        eprintln!("SMOKY bureau : état de smokyd relu une fois par minute ({e})");
    }
    h.insert_source(Generic::new(guet, Interest::READ, Reveil::Level), |_, g, b| {
        let mut t = [0u8; 4096];
        let mut etat = false;
        while let Ok(n) = rustix::io::read(&**g, &mut t) {
            etat |= n > 0 && t[..n].windows(10).any(|w| w == b"state.json");
            if n == 0 { break }
        }
        if etat { b.relire_smokyd() }
        Ok(PostAction::Continue)
    }).map_err(|e| e.error)?;

    let gestes = Gestes::default();
    let envois = bus::ouvrir(dire.clone());
    let mut b = Bureau {
        etats: Etats::new(&globaux, &qh)?, barres: Vec::new(), dire: dire.clone(),
        reseau: Reseau::Inconnu, son: None, smokyd: None, carte: None, demande_carte: slint::Timer::default(),
        beast: false, fonds: Vec::new(), docks: Vec::new(), fenetres: kwin::Fenetres::new(&globaux, &qh), gestes: gestes.clone(), envoi: envois.demandes, vers_zone: envois.zone, vers_wifi: envois.wifi,
        poignee: h.clone(), volet: None, voletier: Default::default(), en_barre: Vec::new(), copies: copies::Copies::new(&globaux, &qh),
        saisie: saisie::Saisie::new(&globaux, &qh), recherche_touchee: false, debut: Instant::now(),
        registre: Default::default(), silence: false, affiches: None, osd: None, panneau: None, applis: Vec::new(), trouvees: Vec::new(),
        donnees: applis::donnees(), question: None, osd_voulu: None, session_tenue: false, fini: false,
    };
    b.applis = applis::toutes(&b.donnees);
    b.relire_smokyd();
    son::surveiller(move |s| { let _ = dire.send(Nouvelle::Son(s)); });
    loop {
        slint::platform::update_timers_and_animations();
        loop {
            let g = gestes.0.borrow_mut().pop_front();
            let Some(g) = g else { break };
            b.faire(g, &qh);
        }
        if std::mem::take(&mut b.copies.change) {
            b.accorder_volet();
        }
        let champ = b.champ();
        b.saisie.accorder(champ);
        let attente = b.a_l_heure(&qh);
        for x in b.surfaces() {
            x.dessiner(&qh);
        }
        for f in &mut b.fonds {
            f.peindre(&b.etats.shm, b.beast);
            f.alleger();
        }
        if b.fini {
            return Err("bus de session perdu".into());
        }
        // événement Slint tout de suite après un dessin, échéance la plus proche, ou sommeil
        boucle.dispatch([slint::platform::duration_until_next_timer_update(), attente].into_iter().flatten().min(), &mut b)?;
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.iter().map(String::as_str).collect::<Vec<_>>()[..] {
        ["--service"] => {}
        ["--session"] => return session::ouvrir(),
        ["--abandon"] => return session::abandonner(),
        ["--version"] => {
            println!("smoky-bureau {}", env!("CARGO_PKG_VERSION"));
            return ExitCode::SUCCESS;
        }
        ["--capture", fichier, ecran, taille] => return capture(fichier, ecran, taille),
        _ => {
            println!("SMOKY OS : bureau léger\n\n  smoky-bureau --service    lancé par la session « SMOKY (léger) »\n  smoky-bureau --session    ouvre cette session ; Plasma prend la place après deux échecs\n  smoky-bureau --capture <fichier.png> <silent|beast|secours|applis|recus|avis|osd|dock|centre|wifi|wifi-passe|zone|copies> <largeurxhauteur>");
            return if args.is_empty() { ExitCode::SUCCESS } else { ExitCode::from(64) };
        }
    }
    toile::preparer();
    if let Err(e) = lancer() {
        eprintln!("SMOKY bureau : {e}");
    }
    ExitCode::FAILURE // relancé par la session
}

/// La vraie barre, dessinée sans écran.
fn capture(fichier: &str, ecran: &str, taille: &str) -> ExitCode {
    let Some((l, h)) = taille.split_once('x').and_then(|(l, h)| Some((l.parse().ok()?, h.parse().ok()?))) else { return ExitCode::from(64) };
    let texte = match ecran {
        "silent" => r#"{"mode":"SILENT","cpu_temp_c":46,"on_ac":false,"battery":{"percent":78,"minutes_left":400}}"#,
        "beast" => r#"{"mode":"BEAST","on_ac":true,"hint":"xg_enabled_but_absent","battery":{"percent":100}}"#,
        _ => "",
    };
    socle::capture::polices_du_depot();
    let e = socle::capture::sans_ecran(1.25);
    if matches!(ecran, "applis" | "recus" | "avis" | "osd" | "dock" | "centre" | "wifi" | "wifi-passe" | "zone" | "copies") {
        return panneau::capture(Path::new(fichier), ecran, &e, (l, h));
    }
    let Ok(ui) = Barre::new() else { return ExitCode::FAILURE };
    let m = etat::mode(smokyd::json::lire(texte).as_ref(), smokyd::json::lire(r#"{"temp":62,"power":148}"#).as_ref(), Some((12.0, false)));
    ui.set_heure("jeu. 24 déc. 17:05".into());
    ui.set_mode(m.nom.as_str().into());
    ui.set_beast(m.beast);
    ui.set_avis(m.avis.into());
    ui.set_mesure(m.mesure.as_str().into());
    ui.set_batterie(m.batterie.as_str().into());
    ui.set_batterie_basse(m.batterie_basse);
    ui.set_reseau(if ecran == "silent" { EtatReseau::Wifi } else { EtatReseau::Aucun });
    ui.set_son("45 %".into());
    ui.set_muet(ecran == "beast");
    ui.set_silence(ecran == "beast");
    ui.set_applis(volets::exemples_zone());
    ui.set_applis_en_tout(if ecran == "beast" { 5 } else { 2 });
    let _ = ui.show();
    e.taille(l, h);
    if e.png(Path::new(fichier)).is_ok() { ExitCode::SUCCESS } else { ExitCode::FAILURE }
}
