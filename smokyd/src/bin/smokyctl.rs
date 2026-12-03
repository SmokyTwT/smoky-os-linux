//! smokyctl : commande pour l'utilisateur.
//!
//!   smokyctl                 état actuel (mode, batterie, XG Mobile…)
//!   smokyctl beast           activer le XG Mobile RTX 3080 (puis fermer la session)
//!   smokyctl retirer         préparer le débranchement du XG Mobile
//!   smokyctl eco             couper la RTX 3050 Ti interne (autonomie maximale)
//!   smokyctl hybride         RTX 3050 Ti disponible à la demande
//!   smokyctl profil <auto|silent|secteur|beast>   forcer un profil d'énergie (sudo)

use smokyd::*;
use std::fs;
use std::io::{self, Write};
use std::path::Path;
use std::process::{exit, Command};

fn run_dir() -> String {
    std::env::var("SMOKY_RUN_DIR").unwrap_or_else(|_| RUN_DIR.to_string())
}

fn confirm(question: &str) -> bool {
    print!("{} [o/N] ", question);
    let _ = io::stdout().flush();
    let mut s = String::new();
    if io::stdin().read_line(&mut s).is_err() {
        return false;
    }
    matches!(s.trim().to_lowercase().as_str(), "o" | "oui" | "y" | "yes")
}

fn supergfx(mode: &str) -> bool {
    match Command::new("supergfxctl").args(["-m", mode]).status() {
        Ok(s) if s.success() => true,
        Ok(_) => {
            eprintln!("supergfxctl a refusé le mode {}. Détails : journalctl -u supergfxd -b", mode);
            false
        }
        Err(e) => {
            eprintln!("supergfxctl introuvable ({}). Le service supergfxd est-il installé ?", e);
            false
        }
    }
}

fn status() {
    let path = Path::new(&run_dir()).join("state.env");
    let txt = match fs::read_to_string(&path) {
        Ok(t) => t,
        Err(_) => {
            eprintln!("smokyd ne tourne pas (pas de {}). Vérifie : systemctl status smokyd", path.display());
            exit(1);
        }
    };
    let get = |k: &str| {
        txt.lines()
            .find_map(|l| l.strip_prefix(&format!("{}=", k)))
            .unwrap_or("")
            .to_string()
    };
    let mode = get("MODE");
    let forced = if get("FORCED") == "1" { " (forcé)" } else { "" };
    println!("SMOKY OS — mode {}{}", mode, forced);
    let alim = if get("ON_AC") == "1" { "secteur" } else { "batterie" };
    let mut bat = format!("{} %", get("BATTERY_PERCENT"));
    let mins = get("MINUTES_LEFT");
    if let Ok(m) = mins.parse::<u32>() {
        bat.push_str(&format!(", environ {} h {:02} restantes", m / 60, m % 60));
    }
    let w = get("BATTERY_WATTS");
    if !w.is_empty() {
        bat.push_str(&format!(", {} W", w));
    }
    println!("  Alimentation : {} · Batterie : {}", alim, bat);
    let cpu_t = get("CPU_TEMP_C");
    let cpu_f = get("CPU_MHZ");
    println!(
        "  Processeur   : {} °C · {} MHz",
        if cpu_t.is_empty() { "?" } else { &cpu_t },
        if cpu_f.is_empty() { "?" } else { &cpu_f }
    );
    let xg = match (get("EGPU_CONNECTED").as_str(), get("EGPU_ENABLED").as_str()) {
        ("1", "1") => "branché et actif (RTX 3080)",
        ("1", _) => "branché, pas encore activé → smokyctl beast",
        ("0", "1") => "absent mais encore activé → smokyctl eco puis fermer la session",
        ("0", _) => "non branché",
        _ => "inconnu (attribut ASUS absent sur ce noyau)",
    };
    println!("  XG Mobile    : {}", xg);
    let dgpu = match get("DGPU_DISABLED").as_str() {
        "1" => "coupée (économie)",
        "0" => "disponible",
        _ => "inconnue",
    };
    println!("  RTX 3050 Ti  : {}", dgpu);
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(|s| s.as_str()) {
        None | Some("status") | Some("etat") => status(),

        Some("beast") => {
            let s = Sys::from_env().snapshot();
            match s.egpu_connected {
                Some(true) => {}
                Some(false) => {
                    eprintln!("XG Mobile non détecté. Branche-le et ferme bien le verrou du câble, puis réessaie.");
                    exit(1);
                }
                None => eprintln!("Attention : ce noyau n'indique pas si le XG Mobile est branché. On tente quand même."),
            }
            println!("Passage en BEAST : la RTX 3080 du XG Mobile sera activée.");
            println!("Il faudra ensuite fermer la session (tes fenêtres seront fermées).");
            if !confirm("Continuer ?") {
                println!("Annulé.");
                return;
            }
            if supergfx("AsusEgpu") {
                println!("C'est prêt. Enregistre ton travail, puis Déconnexion → reconnexion pour démarrer sur la RTX 3080.");
            } else {
                exit(1);
            }
        }

        Some("retirer") => {
            println!("Préparation du débranchement : retour sur la carte graphique intégrée.");
            println!("Les applis qui utilisent la RTX 3080 seront fermées avec la session.");
            if !confirm("Continuer ?") {
                println!("Annulé.");
                return;
            }
            if supergfx("Integrated") {
                println!("Ferme la session, reconnecte-toi, puis seulement ensuite ouvre le verrou et débranche le XG Mobile.");
            } else {
                exit(1);
            }
        }

        Some("eco") => {
            if supergfx("Integrated") {
                println!("RTX 3050 Ti coupée. Ferme la session pour terminer le changement.");
            } else {
                exit(1);
            }
        }

        Some("hybride") => {
            if supergfx("Hybrid") {
                println!("RTX 3050 Ti disponible à la demande. Ferme la session pour terminer le changement.");
            } else {
                exit(1);
            }
        }

        Some("profil") => {
            let what = args.get(1).map(|s| s.as_str()).unwrap_or("");
            let path = Path::new(&run_dir()).join("override");
            let res = if what == "auto" {
                match fs::remove_file(&path) {
                    Err(e) if e.kind() != io::ErrorKind::NotFound => Err(e),
                    _ => Ok(()),
                }
            } else if let Some(m) = Mode::parse(what) {
                fs::write(&path, m.name().to_lowercase())
            } else {
                eprintln!("Utilisation : smokyctl profil <auto|silent|secteur|beast>");
                exit(2);
            };
            match res {
                Ok(()) => println!("Profil : {} (appliqué dans quelques secondes)", what),
                Err(e) if e.kind() == io::ErrorKind::PermissionDenied => {
                    eprintln!("Il faut les droits administrateur : sudo smokyctl profil {}", what);
                    exit(1);
                }
                Err(e) => {
                    eprintln!("Impossible d'écrire {} : {}", path.display(), e);
                    exit(1);
                }
            }
        }

        Some("-h") | Some("--help") | Some("aide") => {
            println!(
                "smokyctl — modes SMOKY OS\n\n  smokyctl                 état actuel\n  smokyctl beast           activer le XG Mobile RTX 3080\n  smokyctl retirer         préparer le débranchement du XG Mobile\n  smokyctl eco             couper la RTX 3050 Ti (autonomie)\n  smokyctl hybride         RTX 3050 Ti à la demande\n  sudo smokyctl profil <auto|silent|secteur|beast>   forcer un profil d'énergie"
            );
        }

        Some(other) => {
            eprintln!("Commande inconnue : {}. Voir : smokyctl --help", other);
            exit(2);
        }
    }
}
