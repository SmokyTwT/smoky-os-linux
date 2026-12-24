use smoky_moniteur::releves::{Moniteur, texte};
use smoky_moniteur::{demo, interface};
use smoky_socle::unique::{self, Place};
use smoky_socle::fenetre;
use std::process::ExitCode;
use std::time::{Duration, Instant};

const AIDE: &str = "\
SMOKY Moniteur : processeur, mémoire, énergie, chaleur, cartes graphiques et programmes, en direct

  smoky-moniteur             ouvre l'appli
  smoky-moniteur --texte     un relevé dans le terminal (une seconde de mesure)
  smoky-moniteur --demo      relevés inventés
  smoky-moniteur --capture FICHIER.png [ÉCRAN] [LARGEURxHAUTEUR]
                             dessine un écran de démonstration, sans bureau
  smoky-moniteur --version";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mots: Vec<&str> = args.iter().map(String::as_str).collect();
    let r = match mots[..] {
        // une seule page : l'élément demandé par la recherche ne change rien
        [] | ["--ouvrir", ..] => ouvrir(false),
        ["--demo"] => ouvrir(true),
        ["--texte"] => {
            let mut m = Moniteur::du_systeme();
            m.attendre = true;
            std::thread::sleep(Duration::from_secs(1));
            println!("{}", texte(&m.releve(true, Instant::now())));
            return ExitCode::SUCCESS;
        }
        ["--capture", fichier, ref reste @ ..] => return demo::capturer(fichier, reste),
        ["--version"] => {
            println!("smoky-moniteur {}", env!("CARGO_PKG_VERSION"));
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
            eprintln!("smoky-moniteur : {e}");
            ExitCode::FAILURE
        }
    }
}

fn ouvrir(en_demo: bool) -> Result<(), slint::PlatformError> {
    let place = unique::dossier().filter(|_| !en_demo).map(|d| unique::prendre(&d, "smoky-moniteur", ""));
    if matches!(place, Some(Place::Deuxieme)) {
        return Ok(());
    }
    fenetre::preparer("smoky-moniteur")?;
    let banc = en_demo.then(|| demo::Banc::nouveau("bureau").expect("écran de démonstration"));
    let i = interface::Interface::nouvelle(banc.as_ref().map_or_else(Moniteur::du_systeme, |b| b.moniteur()))?;
    i.pont().set_demo(en_demo);
    let _verrou = match place {
        Some(Place::Premiere(v, ecoute)) => {
            if let Some(e) = ecoute {
                unique::ecouter(e, |_| interface::montrer());
            }
            Some(v)
        }
        _ => None,
    };
    let faible = std::rc::Rc::downgrade(&i);
    let w = slint::ComponentHandle::window(&i.fenetre);
    fenetre::suivre_dessins(w, move || {
        if let Some(i) = faible.upgrade() {
            i.dessinee(Instant::now());
        }
    });
    i.demarrer();
    fenetre::endormir_les_aides();
    slint::ComponentHandle::run(&i.fenetre)
}
