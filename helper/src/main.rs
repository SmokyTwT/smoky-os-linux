use slint::ComponentHandle;
use slint::winit_030::{EventResult, WinitWindowAccessor, winit::event::WindowEvent};
use smoky_helper::interface::{Interface, Lectures, montrer};
use smoky_helper::{demo, essais, modele, xg};
use smoky_socle::unique::{self, Place};
use smoky_socle::{fenetre, ouvrir};
use std::process::ExitCode;

const AIDE: &str = "\
SMOKY Helper : modes, cartes graphiques, écran, charge, ventilateurs, mises à jour et sauvegarde

  smoky-helper                    ouvre l'appli
  smoky-helper --ouvrir CARTE     l'ouvre sur une carte (mode, gpu, ventilateurs, sauvegarde…) ; rien n'est réglé
  smoky-helper --taux HZ          règle la fréquence de l'écran, sans fenêtre
  smoky-helper --xg               fenêtre « XG Mobile détecté » (service de session)
  smoky-helper --demo             faux PC : rien n'est réglé pour de vrai
  smoky-helper --capture FICHIER.png [ÉCRAN] [LARGEURxHAUTEUR]
                                  dessine un écran de démonstration, sans bureau
  smoky-helper --version";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mots: Vec<&str> = args.iter().map(String::as_str).collect();
    let r = match mots[..] {
        [] | ["--ouvrir", ..] => lancer(&ouvrir::demande(&args)),
        ["--demo"] => {
            let _banc = demo::Banc::nouveau("secteur");
            lancer("")
        }
        ["--xg"] => xg::ouvrir(),
        ["--essais", taille] => {
            let (l, h) = taille.split_once('x').and_then(|(l, h)| Some((l.parse().ok()?, h.parse().ok()?))).unwrap_or((460, 860));
            return essais::servir(l, h);
        }
        ["--taux", hz] if hz.parse::<i64>().is_ok_and(|n| n > 0) => {
            let hz = hz.parse().unwrap_or(60);
            // comme l'ancienne commande : la phrase dit le résultat, le widget Énergie la montre
            println!("{}", modele::regler_ecran(Some(hz), hz).unwrap_or_else(|e| e));
            return ExitCode::SUCCESS;
        }
        ["--capture", fichier, ref reste @ ..] => return demo::capturer(fichier, reste),
        ["--version"] => {
            println!("smoky-helper {}", env!("CARGO_PKG_VERSION"));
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
            eprintln!("smoky-helper : {e}");
            ExitCode::FAILURE
        }
    }
}

fn lancer(carte: &str) -> Result<(), slint::PlatformError> {
    let place = unique::dossier().map(|d| unique::prendre(&d, "smoky-helper", carte));
    if matches!(place, Some(Place::Deuxieme)) {
        return Ok(());
    }
    let lectures = Lectures::lancer();
    fenetre::preparer("smoky-helper")?;
    let i = Interface::nouvelle(lectures)?;
    let verrou = match place {
        Some(Place::Premiere(v, ecoute)) => {
            if let Some(e) = ecoute {
                unique::ecouter(e, montrer);
            }
            Some(v)
        }
        _ => None,
    };
    let faible = std::rc::Rc::downgrade(&i);
    // comme `fenetre::suivre_dessins`, et le retour dans la fenêtre
    i.fenetre.window().on_winit_window_event(move |_, e| {
        if let Some(i) = faible.upgrade() {
            match e {
                WindowEvent::RedrawRequested => i.dessinee(),
                WindowEvent::Focused(true) => i.revenue(),
                _ => {}
            }
        }
        EventResult::Propagate
    });
    i.demarrer();
    i.ouvrir(carte);
    fenetre::endormir_les_aides();
    let r = i.fenetre.run();
    drop(verrou); // une nouvelle fenêtre peut s'ouvrir pendant que les dernières commandes finissent
    i.finir();
    r
}
