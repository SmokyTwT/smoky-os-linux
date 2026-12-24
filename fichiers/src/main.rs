use smoky_fichiers::etat::depart;
use smoky_fichiers::interface::{self, Interface};
use smoky_fichiers::{corbeille, demo};
use smoky_socle::fenetre;
use smoky_socle::unique::{self, Place};
use std::ffi::{OsStr, OsString};
use std::path::PathBuf;
use std::process::ExitCode;

const AIDE: &str = "\
SMOKY Fichiers : parcourir, copier, ranger tes fichiers

  smoky-fichiers [DOSSIER]     ouvre l'appli, dans ce dossier (chemin ou adresse file://)
  smoky-fichiers --demo        un compte inventé, dans un dossier provisoire
  smoky-fichiers --capture FICHIER.png [ÉCRAN] [LARGEURxHAUTEUR]
                               dessine un écran de démonstration, sans bureau
  smoky-fichiers --version";

fn main() -> ExitCode {
    let args: Vec<OsString> = std::env::args_os().skip(1).collect();
    let mots: Vec<&str> = args.iter().map(|a| a.to_str().unwrap_or_default()).collect();
    let r = match mots[..] {
        ["--demo"] => lancer(true, None),
        ["--capture", fichier, ref reste @ ..] => return demo::capturer(fichier, reste),
        ["--version"] => {
            println!("smoky-fichiers {}", env!("CARGO_PKG_VERSION"));
            return ExitCode::SUCCESS;
        }
        ["--help" | "-h"] => {
            println!("{AIDE}");
            return ExitCode::SUCCESS;
        }
        // comme l'ancienne : le premier dossier qui existe, le reste est ignoré
        _ => lancer(false, args.iter().filter(|a| !a.as_encoded_bytes().starts_with(b"-")).find_map(|a| depart(a))),
    };
    match r {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("smoky-fichiers : {e}");
            ExitCode::FAILURE
        }
    }
}

/// Un dossier voyage protégé (« %C3%A9 ») : une ligne sans surprise, même s'il n'est pas en UTF-8.
fn lire_demande(t: &str) -> Option<PathBuf> {
    let p = PathBuf::from(corbeille::lire_protege(t.as_bytes()));
    (p.is_absolute() && p.is_dir()).then_some(p)
}

fn lancer(en_demo: bool, dossier: Option<PathBuf>) -> Result<(), slint::PlatformError> {
    let demande = dossier.as_ref().and_then(|d| d.canonicalize().ok()).map(|d| corbeille::proteger(d.as_os_str().as_encoded_bytes()));
    let place = unique::dossier().filter(|_| !en_demo).map(|d| unique::prendre(&d, "smoky-fichiers", &demande.unwrap_or_default()));
    if matches!(place, Some(Place::Deuxieme)) {
        return Ok(());
    }
    // avant tout fil : la démonstration change de compte
    let banc = en_demo.then(|| demo::Banc::nouveau().expect("dossier provisoire"));
    fenetre::preparer("smoky-fichiers")?;
    let depart = banc.as_ref().map(|b| b.m("Cours L2")).or(dossier);
    let i = Interface::nouvelle(depart, true)?;
    i.pont().set_demo(en_demo);
    let verrou = match place {
        Some(Place::Premiere(v, ecoute)) => {
            if let Some(e) = ecoute {
                unique::ecouter_texte(e, |t| interface::montrer(lire_demande(&t)));
            }
            Some(v)
        }
        _ => None,
    };
    {
        let f = i.f.borrow();
        f.relire_disques();
        let boite = f.boite.clone();
        smoky_fichiers::disques::surveiller(move || boite.poster(smoky_fichiers::etat::Evenement::Disques(smoky_fichiers::disques::relever())));
    }
    let faible = std::rc::Rc::downgrade(&i);
    slint::ComponentHandle::show(&i.fenetre)?;
    fenetre::suivre_dessins(slint::ComponentHandle::window(&i.fenetre), move || {
        if let Some(i) = faible.upgrade() {
            i.dessinee();
        }
    });
    fenetre::endormir_les_aides();
    // bureau planté compris : une copie en cours se finit
    let fin = slint::ComponentHandle::run(&i.fenetre);
    // fenêtre fermée pendant une copie ou une éjection : une relance en ouvre une autre pendant que celle-ci se finit
    drop(verrou);
    if let Some(bilan) = i.f.borrow_mut().finir() {
        let dit = std::process::Command::new("notify-send")
            .args(["-a", "SMOKY Fichiers", "-i", "smoky-fichiers", "SMOKY Fichiers"])
            .arg(OsStr::new(&bilan))
            .status();
        if dit.is_err() {
            eprintln!("{bilan}");
        }
    }
    fin
}
