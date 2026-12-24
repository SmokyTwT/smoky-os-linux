use smoky_planner::interface::{self, Interface};
use smoky_planner::modele::Planner;
use smoky_planner::{actualiser, commande, demo};
use smoky_session::{commande::a_part, emploi};
use smoky_socle::unique::{self, Place};
use smoky_socle::{fenetre, ouvrir};
use std::process::ExitCode;
use std::time::Duration;

const AIDE: &str = "\
SMOKY Planner : emploi du temps, partiels et devoirs

  smoky-planner                        ouvre l'appli
  smoky-planner fait ID                devoir fait
  smoky-planner afaire ID              devoir à refaire
  smoky-planner devoir TITRE [AAAA-MM-JJ] [COURS]
  smoky-planner --ouvrir ÉLÉMENT       seance:… ou devoir:… (recherche du système)
  smoky-planner --actualiser           relit les agendas en ligne vieux de 12 h, sans fenêtre
  smoky-planner --demo                 un emploi du temps inventé, jamais enregistré chez toi
  smoky-planner --capture FICHIER.png [ÉCRAN] [LARGEURxHAUTEUR]
                                       dessine un écran de démonstration, sans bureau
  smoky-planner --version";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mots: Vec<&str> = args.iter().map(String::as_str).collect();
    let r = match mots[..] {
        [] | ["--ouvrir", ..] => lancer(false, ouvrir::demande(&args)),
        ["--demo"] => lancer(true, String::new()),
        ["--capture", fichier, ref reste @ ..] => return demo::capturer(fichier, reste),
        [verbe, _, ..] if commande::VERBES.contains(&verbe) => {
            let (code, reponse) = commande::faire(&args);
            println!("{reponse}");
            return ExitCode::from(code);
        }
        ["--actualiser"] => {
            return match actualiser::passe(&mut Planner::ouvrir(emploi::fichier())) {
                Ok(()) => ExitCode::SUCCESS,
                Err(e) => {
                    eprintln!("emploi du temps non enregistré : {e}");
                    ExitCode::FAILURE
                }
            };
        }
        ["--version"] => {
            println!("smoky-planner {}", env!("CARGO_PKG_VERSION"));
            return ExitCode::SUCCESS;
        }
        ["--help" | "-h"] => {
            println!("{AIDE}");
            return ExitCode::SUCCESS;
        }
        _ => {
            eprintln!("{AIDE}");
            return ExitCode::from(64);
        }
    };
    match r {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("smoky-planner : {e}");
            ExitCode::FAILURE
        }
    }
}

fn lancer(en_demo: bool, element: String) -> Result<(), slint::PlatformError> {
    let place = unique::dossier().filter(|_| !en_demo).map(|d| unique::prendre(&d, "smoky-planner", &element));
    if matches!(place, Some(Place::Deuxieme)) {
        return Ok(());
    }
    fenetre::preparer("smoky-planner")?;
    let banc = en_demo.then(demo::Banc::vide);
    let fichier = banc.as_ref().map_or_else(emploi::fichier, demo::Banc::fichier);
    let mut planner = Planner::ouvrir(fichier.clone());
    if en_demo {
        demo::remplir(&mut planner, "semaine");
    }
    let i = Interface::nouvelle(planner)?;
    i.pont().set_demo(en_demo);
    i.montrer_element(&element);
    i.vivre();
    let _verrou = match place {
        Some(Place::Premiere(v, ecoute)) => {
            if let Some(e) = ecoute {
                unique::ecouter(e, interface::montrer);
            }
            Some(v)
        }
        _ => None,
    };
    if !en_demo {
        interface::suivre(&fichier);
        // sans attendre, puis rien : le service de session relit les agendas toutes les 12 h
        if std::env::var_os("SMOKY_PLANNER_NO_SYNC").is_none() {
            let f = slint::ComponentHandle::as_weak(&i.fenetre);
            a_part(move || {
                std::thread::sleep(Duration::from_millis(1500));
                let _ = f.upgrade_in_event_loop(|_| interface::relire_en_ligne());
            });
        }
    }
    fenetre::endormir_les_aides();
    let r = slint::ComponentHandle::run(&i.fenetre);
    i.arreter();
    r
}
