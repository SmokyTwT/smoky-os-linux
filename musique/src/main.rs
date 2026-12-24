use smoky_musique::interface::{self, Boite, Interface, Nouvelle};
use smoky_musique::moteur::{Moteur, faux::Faux, processus::Processus, spotify};
use smoky_musique::mpris;
use smoky_musique::reglages::{self, Reglages};
use smoky_socle::fenetre;
use std::process::{Command, ExitCode};
use std::sync::Arc;

const AIDE: &str = "\
SMOKY Musique : lecteur non officiel pour Spotify (compte Premium)

  smoky-musique                 ouvre l'appli
  smoky-musique --demo          titres inventés, sans compte ni son, rien n'est enregistré
  smoky-musique --capture FICHIER.png [ÉCRAN] [LARGEURxHAUTEUR]
                                dessine un écran de démonstration, sans bureau
  smoky-musique --version";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mots: Vec<&str> = args.iter().map(String::as_str).collect();
    let r = match mots[..] {
        [] => ouvrir(false),
        ["--demo"] => ouvrir(true),
        ["--moteur"] => {
            spotify::servir();
            return ExitCode::SUCCESS;
        }
        ["--capture", fichier, ref reste @ ..] => return smoky_musique::demo::capturer(fichier, reste),
        ["--version"] => {
            println!("smoky-musique {}", env!("CARGO_PKG_VERSION"));
            return ExitCode::SUCCESS;
        }
        ["--help" | "-h"] => {
            println!("{AIDE}");
            return ExitCode::SUCCESS;
        }
        _ => {
            eprintln!("{AIDE}");
            return ExitCode::from(2);
        }
    };
    match r {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("smoky-musique : {e}");
            ExitCode::FAILURE
        }
    }
}

fn ouvrir(demo: bool) -> Result<(), slint::PlatformError> {
    if !demo && mpris::deja_ouverte() {
        return Ok(());
    }
    fenetre::preparer("smoky-musique")?;
    let (boite, rx) = Boite::nouvelle(interface::reveiller_l_ecran);
    let (reglages, chemin, moteur): (_, _, Box<dyn Moteur>) = if demo {
        (Reglages::default(), None, Box::new(Faux::nouveau(boite.moteur())))
    } else {
        let p = reglages::chemin();
        (Reglages::lire(&p), Some(p), Box::new(Processus::nouveau(moteur, boite.moteur())))
    };
    let i = Interface::nouvelle(reglages, chemin, moteur, rx)?;
    let retour = boite.clone();
    let bus = mpris::lancer(i.instantane(), Arc::new(move |r| retour.deposer(Nouvelle::Bus(r))));
    if !demo {
        let _ = bus.send(mpris::Demande::LireTrousseau);
    }
    i.relier_bus(bus.clone());
    if demo {
        i.agir(smoky_musique::appli::Action::SeConnecter);
    }
    let faible = std::rc::Rc::downgrade(&i);
    fenetre::suivre_dessins(slint::ComponentHandle::window(&i.fenetre), move || {
        if let Some(i) = faible.upgrade() {
            i.dessinee();
        }
    });
    fenetre::endormir_les_aides();
    let r = slint::ComponentHandle::run(&i.fenetre);
    drop(i);
    interface::fermer();
    // une déconnexion ou une première connexion faite juste avant de fermer : laisser le trousseau finir, sans l'attendre longtemps
    let (fait, fini) = std::sync::mpsc::channel();
    let _ = bus.send(mpris::Demande::Finir(fait));
    let _ = fini.recv_timeout(std::time::Duration::from_secs(2));
    r
}

/// Le moteur est ce même programme : librespot arrête tout son processus sur un compte gratuit.
fn moteur() -> Command {
    let mut c = Command::new(std::env::current_exe().unwrap_or_else(|_| "smoky-musique".into()));
    c.arg("--moteur")
        .env("PULSE_PROP_application.name", "SMOKY Musique")
        .env("PULSE_PROP_application.icon_name", "smoky-musique")
        .env("PULSE_PROP_media.role", "music");
    c
}
