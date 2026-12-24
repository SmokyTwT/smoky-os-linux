//! smoky-lanceur : les lanceurs de SMOKY OS, dans la session (jamais root). Un seul programme, appelé par des liens de
//! /usr/bin ; le nom d'appel choisit le lanceur :
//!
//!   smoky-epic, smoky-horizon, smoky-ounce2nx   applis tierces officielles, téléchargées et vérifiées au premier lancement
//!   smoky-appli                                 applis de Flathub, installées au premier besoin
//!   smoky-claude                                Claude Code dans un terminal
//!   smoky-chaleur                               essai de chaleur normalisé
//!   smoky-lanceur                               ce qui est épinglé et vérifié (lecture seule)
//!
//! curl, sha256sum, tar, flatpak et kdialog restent des commandes, avec une liste d'arguments, jamais par un shell.

mod appli;
mod claude;
mod commun;
mod tiers;

use std::ffi::OsString;
use std::path::Path;
use std::process::{exit, Command};

/// Tous les cœurs à fond pendant 30 s, ou 3 × la fenêtre de la limite longue PL1 si elle est plus longue (sinon PL1 n'a pas le
/// temps d'agir), ou la durée donnée ; le résultat est gardé et apparaît dans le rapport de diagnostic.
fn chaleur(args: &[OsString]) -> i32 {
    let mut c = Command::new("/usr/libexec/smoky/thermique");
    c.arg("--charge");
    match args.first().filter(|d| !d.is_empty()) {
        Some(d) => {
            println!("Essai de chaleur : le processeur va tourner à fond pendant {} s (les ventilateurs vont souffler).", d.to_string_lossy());
            c.arg(d);
        }
        None => println!("Essai de chaleur : le processeur va tourner à fond (30 s à 3 min selon la limite PL1 ; les ventilateurs vont souffler)."),
    }
    commun::remplacer(&mut c)
}

fn main() {
    commun::signaux_ordinaires();
    let mut args = std::env::args_os();
    let nom = args.next().unwrap_or_default();
    let nom = Path::new(&nom).file_name().and_then(|n| n.to_str()).unwrap_or("").to_string();
    let args: Vec<OsString> = args.collect();
    exit(match nom.as_str() {
        "smoky-appli" => appli::principal(&args),
        "smoky-claude" => claude::principal(&args),
        "smoky-chaleur" => chaleur(&args),
        _ => match tiers::TIERS.iter().find(|t| t.commande == nom) {
            Some(t) => tiers::principal(t, &args),
            None if args.is_empty() => {
                tiers::etat();
                0
            }
            None if args.len() == 1 && args[0] == claude::DANS_LE_TERMINAL => claude::dans_le_terminal(),
            None => {
                eprintln!("usage : smoky-lanceur (sans argument) | smoky-epic, smoky-horizon, smoky-ounce2nx, smoky-appli, smoky-claude, smoky-chaleur");
                2
            }
        },
    })
}
