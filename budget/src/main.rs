use smoky_budget::interface::{self, Interface};
use smoky_budget::{demo, modele};
use smoky_socle::unique::{self, Place};
use smoky_socle::{fenetre, ouvrir};
use std::process::ExitCode;

const AIDE: &str = "\
SMOKY Budget : dépenses, revenus, comptes, budgets et épargne

  smoky-budget               ouvre l'appli
  smoky-budget --ouvrir PAGE mois, comptes, fixes, budgets, epargne ou graphiques
  smoky-budget --csv         toutes les opérations et les virements, sur la sortie
  smoky-budget --demo        un budget inventé, jamais enregistré chez toi
  smoky-budget --capture FICHIER.png [ÉCRAN] [LARGEURxHAUTEUR]
                             dessine un écran de démonstration, sans bureau
  smoky-budget --version";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mots: Vec<&str> = args.iter().map(String::as_str).collect();
    let r = match mots[..] {
        [] | ["--ouvrir", ..] => lancer(false, ouvrir::demande(&args)),
        ["--demo"] => lancer(true, String::new()),
        ["--capture", fichier, ref reste @ ..] => return demo::capturer(fichier, reste),
        // l'export sur la sortie, sans rien ouvrir ni écrire (virements compris)
        ["--csv"] => {
            print!("{}", modele::Budget::charger(modele::dossier()).csv(None, true));
            return ExitCode::SUCCESS;
        }
        ["--version"] => {
            println!("smoky-budget {}", env!("CARGO_PKG_VERSION"));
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
            eprintln!("smoky-budget : {e}");
            ExitCode::FAILURE
        }
    }
}

fn lancer(en_demo: bool, page: String) -> Result<(), slint::PlatformError> {
    let place = unique::dossier().filter(|_| !en_demo).map(|d| unique::prendre(&d, "smoky-budget", &page));
    if matches!(place, Some(Place::Deuxieme)) {
        return Ok(());
    }
    fenetre::preparer("smoky-budget")?;
    let banc = en_demo.then(demo::Banc::vide);
    let mut budget = modele::Budget::charger(banc.as_ref().map_or_else(modele::dossier, |b| b.0.clone()));
    if en_demo {
        budget.jour = smoky_socle::temps::Jour::lire("2026-12-08");
        demo::remplir(&mut budget, "mois").expect("données de démonstration");
    }
    let i = Interface::nouvelle(budget)?;
    i.pont().set_demo(en_demo);
    i.aller(&page);
    let _verrou = match place {
        Some(Place::Premiere(v, ecoute)) => {
            if let Some(e) = ecoute {
                unique::ecouter(e, interface::montrer);
            }
            Some(v)
        }
        _ => None,
    };
    fenetre::endormir_les_aides();
    slint::ComponentHandle::run(&i.fenetre)
}
