use smoky_session::{auto, ecrit, emploi, essais, service, temps};
use smokyd::json::Val;
use std::process::ExitCode;

const AIDE: &str = "\
SMOKY OS : service de session (avis, modes, écran, jeu, cours, rappels)

  smoky-session --service    le service, lancé par smoky-notify.service
  smoky-session cours        les cours d'hier à demain, réunis quand ils se suivent (JSON, pour SMOKY Helper)
  smoky-session --version";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.iter().map(String::as_str).collect::<Vec<_>>()[..] {
        ["--service"] => service::servir(),
        ["--essais"] => essais::servir(),
        ["cours"] => {
            let mut e = emploi::Emploi::default();
            e.relire(temps::maintenant());
            let l = auto::periodes(&e.seances).iter().map(|(b, f)| Val::Liste(vec![ecrit::t(b.iso()), ecrit::t(f.iso())])).collect();
            println!("{}", ecrit::json(&Val::Liste(l)));
        }
        ["--version"] => println!("smoky-session {}", env!("CARGO_PKG_VERSION")),
        ["--help" | "-h"] => println!("{AIDE}"),
        _ => {
            eprintln!("{AIDE}");
            return ExitCode::from(64);
        }
    }
    ExitCode::SUCCESS
}
