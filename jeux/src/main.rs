use slint::winit_030::{EventResult, WinitWindowAccessor, winit::event::WindowEvent};
use smoky_jeux::interface::{self, Interface, Nouvelle};
use smoky_jeux::prefs::Prefs;
use smoky_jeux::unique::{self, Place};
use smoky_jeux::{Lieux, demo};
use smoky_socle::fenetre;
use std::path::PathBuf;
use std::process::ExitCode;

const AIDE: &str = "\
SMOKY Jeux : les jeux de Steam, d'Epic et des autres lanceurs, dans une seule bibliothèque

  smoky-jeux                 ouvre l'appli
  smoky-jeux --liste         ce qui est trouvé sur ce PC, en texte
  smoky-jeux --demo          jeux inventés, rien n'est lancé ni enregistré
  smoky-jeux --capture FICHIER.png [ÉCRAN] [LARGEURxHAUTEUR]
                             dessine un écran de démonstration, sans bureau
  smoky-jeux --version";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mots: Vec<&str> = args.iter().map(String::as_str).collect();
    let r = match mots[..] {
        [] => ouvrir(false),
        ["--demo"] => ouvrir(true),
        ["--liste"] => {
            print!("{}", interface::liste(&Lieux::du_compte()));
            return ExitCode::SUCCESS;
        }
        ["--capture", fichier, ref reste @ ..] => return demo::capturer(fichier, reste),
        ["--version"] => {
            println!("smoky-jeux {}", env!("CARGO_PKG_VERSION"));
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
            eprintln!("smoky-jeux : {e}");
            ExitCode::FAILURE
        }
    }
}

fn ouvrir(en_demo: bool) -> Result<(), slint::PlatformError> {
    // une seule fenêtre ; sans dossier de session, on ne peut pas savoir et on ouvre
    let session = std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from).filter(|d| d.is_dir() && !en_demo);
    let place = session.map(|d| unique::prendre(&d));
    if matches!(place, Some(Place::Deuxieme)) {
        return Ok(());
    }
    fenetre::preparer("smoky-jeux")?;
    let l = Lieux::du_compte();
    let i = if en_demo {
        let i = Interface::nouvelle(l, Prefs::vides(), true, true)?;
        let (jeux, applis) = demo::jeux();
        i.poser(jeux, applis);
        i
    } else {
        let prefs = Prefs::lire(&l.config);
        Interface::nouvelle(l, prefs, true, false)?
    };
    let _verrou = match place {
        Some(Place::Premiere(v, ecoute)) => {
            if let Some(e) = ecoute {
                let b = i.boite();
                unique::ecouter(e, move || b.deposer(Nouvelle::Montrer));
            }
            Some(v)
        }
        _ => None,
    };
    i.relire();
    let faible = std::rc::Rc::downgrade(&i);
    slint::ComponentHandle::window(&i.fenetre).on_winit_window_event(move |_, e| {
        let (montree, devant) = match e {
            WindowEvent::Occluded(cachee) => (Some(!cachee), None),
            WindowEvent::Focused(oui) => (None, Some(*oui)),
            _ => return EventResult::Propagate,
        };
        if let Some(i) = faible.upgrade() {
            i.regardee(montree, devant);
        }
        EventResult::Propagate
    });
    fenetre::endormir_les_aides();
    let r = slint::ComponentHandle::run(&i.fenetre);
    drop(i);
    interface::fermer();
    r
}
