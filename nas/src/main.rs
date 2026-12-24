use smoky_nas::coeur::{Etat, Reglages, passage};
use smoky_nas::{demo, interface};
use smoky_socle::fenetre;
use smoky_socle::unique::{self, Place};
use std::process::ExitCode;

const AIDE: &str = "\
SMOKY NAS : synchroniser tes dossiers avec ton NAS UGREEN

  smoky-nas                  ouvre l'appli
  smoky-nas sync             synchronise tout (minuteur smoky-nas-sync)
  smoky-nas --demo           un NAS inventé, rien n'est envoyé
  smoky-nas --capture FICHIER.png [ÉCRAN] [LARGEURxHAUTEUR]
                             dessine un écran de démonstration, sans bureau
  smoky-nas --version";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mots: Vec<&str> = args.iter().map(String::as_str).collect();
    let r = match mots[..] {
        // une seule page : l'élément demandé par la recherche ne change rien
        [] | ["--ouvrir", ..] => ouvrir(false),
        ["sync", ..] => return ExitCode::from(passage()),
        ["--demo"] => ouvrir(true),
        ["--capture", fichier, ref reste @ ..] => return demo::capturer(fichier, reste),
        ["--version"] => {
            println!("smoky-nas {}", env!("CARGO_PKG_VERSION"));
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
            eprintln!("smoky-nas : {e}");
            ExitCode::FAILURE
        }
    }
}

fn ouvrir(en_demo: bool) -> Result<(), slint::PlatformError> {
    let place = unique::dossier().filter(|_| !en_demo).map(|d| unique::prendre(&d, "smoky-nas", ""));
    if matches!(place, Some(Place::Deuxieme)) {
        return Ok(());
    }
    fenetre::preparer("smoky-nas")?;
    let i = if en_demo {
        demo::installer("synchros").expect("écran de démonstration")
    } else {
        interface::Interface::nouvelle(Reglages::charger(), Etat::charger(), false)?
    };
    let _verrou = match place {
        Some(Place::Premiere(v, ecoute)) => {
            if let Some(e) = ecoute {
                unique::ecouter(e, |_| interface::montrer());
            }
            Some(v)
        }
        _ => None,
    };
    if !en_demo && i.pont().get_connecte() {
        i.rafraichir(); // partages à jour dès l'ouverture
    }
    fenetre::endormir_les_aides();
    slint::ComponentHandle::run(&i.fenetre)
}
