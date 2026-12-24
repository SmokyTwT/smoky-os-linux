use smoky_socle::fenetre;
use smoky_visionneuse::{atelier, coeur, demo, document, ecran, interface};
use std::ffi::OsString;
use std::path::Path;
use std::process::ExitCode;

const AIDE: &str = "\
SMOKY Visionneuse : photos et PDF

  smoky-visionneuse [FICHIER]
  smoky-visionneuse --capture FICHIER.png [ÉCRAN] [LARGEURxHAUTEUR]
                             dessine un écran de démonstration, sans bureau
  smoky-visionneuse --page FICHIER.pdf PAGE LARGEUR SORTIE.png
                             dessine une page comme dans la fenêtre
  smoky-visionneuse --version";

fn main() -> ExitCode {
    let args: Vec<OsString> = std::env::args_os().skip(1).collect();
    let mots: Vec<&str> = args.iter().map(|a| a.to_str().unwrap_or("")).collect();
    let r = match mots[..] {
        ["--atelier", _] => return if atelier::atelier(Path::new(&args[1])).is_ok() { ExitCode::SUCCESS } else { ExitCode::FAILURE },
        ["--outil", ..] => return document::outil(&args[1..]),
        ["--capture", fichier, ref reste @ ..] => return demo::capturer(fichier, reste),
        ["--page", _, page, largeur, sortie] => return demo::page(Path::new(&args[1]), page, largeur, sortie),
        // essais : tient l'écran allumé, le lâche à la première ligne reçue, puis attend la fin de l'entrée
        ["--eveil"] => {
            let e = ecran::Eveil::default();
            e.tenir("Diaporama en cours");
            e.tenir("Diaporama en cours");
            let mut l = std::io::stdin().lines();
            l.next();
            e.lacher();
            l.for_each(drop);
            return ExitCode::SUCCESS;
        }
        ["--version"] => {
            println!("smoky-visionneuse {}", env!("CARGO_PKG_VERSION"));
            return ExitCode::SUCCESS;
        }
        ["--help" | "-h"] => {
            println!("{AIDE}");
            return ExitCode::SUCCESS;
        }
        // comme l'ancienne version : une option inconnue ne change rien
        _ => ouvrir(args.iter().find(|a| !a.as_encoded_bytes().starts_with(b"-"))),
    };
    match r {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("smoky-visionneuse : {e}");
            ExitCode::FAILURE
        }
    }
}

/// Une fenêtre par fichier ouvert, comme avant : comparer deux PDF reste possible.
fn ouvrir(fichier: Option<&OsString>) -> Result<(), slint::PlatformError> {
    ecran::preparer()?;
    let i = interface::Interface::nouvelle()?;
    if let Some(f) = fichier {
        i.charger(&coeur::chemin(f));
    }
    fenetre::endormir_les_aides();
    slint::ComponentHandle::show(&i.fenetre)?;
    slint::run_event_loop()
}
