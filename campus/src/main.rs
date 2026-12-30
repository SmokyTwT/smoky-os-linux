use smoky_campus::depot::Lieux;
use smoky_campus::interface::{self, Interface};
use smoky_campus::trousseau::Trousseau;
use smoky_campus::{actualiser, demo};
use smoky_socle::unique::{self, Place};
use smoky_socle::{fenetre, ouvrir};
use std::process::ExitCode;

const AIDE: &str = "\
SMOKY Campus : la Moodle de l'université, hors ligne aussi

  smoky-campus                        ouvre l'appli
  smoky-campus --ouvrir ÉLÉMENT       cours:…, echeance:… ou activite:… (recherche du système)
  smoky-campus --actualiser           relit les échéances et les reporte dans Planner, sans fenêtre
  smoky-campus --demo                 des cours inventés, jamais enregistrés chez toi
  smoky-campus --capture FICHIER.png [ÉCRAN] [LARGEURxHAUTEUR]
                                      dessine un écran de démonstration, sans bureau
  smoky-campus --version
  smoky-campus smokycampus://…        retour de la page de l'université (par le navigateur)";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mots: Vec<&str> = args.iter().map(String::as_str).collect();
    let r = match mots[..] {
        [] | ["--ouvrir", ..] => lancer(false, ouvrir::demande(&args)),
        [adresse] if adresse.starts_with("smokycampus:") => lancer(false, adresse.into()),
        ["--demo"] => lancer(true, String::new()),
        ["--actualiser"] => return ExitCode::from(actualiser::actualiser()),
        ["--capture", fichier, ref reste @ ..] => return demo::capturer(fichier, reste),
        ["--version"] => {
            println!("smoky-campus {}", env!("CARGO_PKG_VERSION"));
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
            eprintln!("smoky-campus : {e}");
            ExitCode::FAILURE
        }
    }
}

/// `demande` : un élément à montrer, ou l'adresse de retour de l'université. Déjà ouverte, la première fenêtre la reçoit.
fn lancer(en_demo: bool, demande: String) -> Result<(), slint::PlatformError> {
    let place = unique::dossier().filter(|_| !en_demo).map(|d| unique::prendre(&d, "smoky-campus", &demande));
    if matches!(place, Some(Place::Deuxieme)) {
        return Ok(());
    }
    fenetre::preparer("smoky-campus")?;
    let banc = en_demo.then(demo::Banc::vide);
    if let Some(b) = &banc {
        demo::remplir(b, "cours");
    }
    let lieux = banc.as_ref().map_or_else(Lieux::habituels, |b| b.lieux.clone());
    let i = Interface::nouvelle(lieux, if en_demo { Trousseau::absent() } else { Trousseau::nouveau() })?;
    i.pont().set_demo(en_demo);
    if demande.starts_with("smokycampus:") {
        i.retour(&demande);
    } else {
        i.vivre(&demande);
    }
    let _verrou = match place {
        Some(Place::Premiere(v, ecoute)) => {
            if let Some(e) = ecoute {
                unique::ecouter_texte(e, interface::recevoir);
            }
            Some(v)
        }
        _ => None,
    };
    fenetre::endormir_les_aides();
    let r = slint::ComponentHandle::run(&i.fenetre);
    i.arreter();
    r
}
