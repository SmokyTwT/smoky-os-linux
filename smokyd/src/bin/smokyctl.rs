//! smokyctl : SMOKY Helper en ligne de commande (sans sudo pour les comptes administrateurs).
//!
//!   smokyctl                          état : mode, batterie, cartes graphiques, réglages
//!   smokyctl profil <auto|silent|secteur|beast>
//!   smokyctl gpu <eco|standard|ultimate|xg>   appliqué au prochain redémarrage
//!   smokyctl gpu standard --maintenant [--oui]   Éco → Standard sans redémarrer (docs/gpu-sans-redemarrer.md)
//!   smokyctl gpu diagnostic           relevé en lecture seule des cartes graphiques
//!   smokyctl beast                    = gpu xg (XG Mobile au prochain démarrage)
//!   smokyctl retirer                  = gpu standard (avant de débrancher le XG Mobile)
//!   smokyctl charge <20-100>          limite de charge de la batterie
//!   smokyctl ventilos <auto|usine|silencieux|perf>
//!   smokyctl clavier <0-3>            rétroéclairage du clavier (0 = éteint)
//!   smokyctl veille <avant|apres>     lancé par smoky-veille-calme.service : BEAST rend ses réglages le temps d'une veille
//!   smokyctl carte                    pour les widgets : carte NVIDIA, sans réveiller une carte endormie (carte.rs)
//!   smokyctl centre <etat|wifi|bt|son|…>   centre de contrôle, pour les widgets : lecture et réglages de la session (centre.rs)
//!   smokyctl suivre [planner] <jeton> pour les widgets : attend un changement et l'affiche (smokyd/src/suivre.rs)

use smokyd::{carte, centre, gpu_chaud, suivre, RUN_DIR};
use std::fs;
use std::io::{BufRead, BufReader, ErrorKind, IsTerminal, Write};
use std::os::unix::net::UnixStream;
use std::path::PathBuf;
use std::process::exit;
use std::time::{Duration, Instant};

fn run_dir() -> PathBuf {
    PathBuf::from(std::env::var("SMOKY_RUN_DIR").unwrap_or_else(|_| RUN_DIR.to_string()))
}

/// Envoie une commande à smokyd et renvoie sa réponse (« ok … » ou « err … »).
fn send(cmd: &str) -> String {
    let sock = run_dir().join("control.sock");
    let mut s = match UnixStream::connect(&sock) {
        Ok(s) => s,
        Err(e) if e.kind() == ErrorKind::PermissionDenied => {
            eprintln!("Accès refusé : ton compte doit être administrateur (groupe wheel).");
            exit(1);
        }
        Err(_) => {
            eprintln!("smokyd ne répond pas. Vérifie : systemctl status smokyd");
            exit(1);
        }
    };
    let _ = s.set_read_timeout(Some(Duration::from_secs(5)));
    if writeln!(s, "{}", cmd).is_err() {
        eprintln!("smokyd ne répond pas.");
        exit(1);
    }
    let mut line = String::new();
    let _ = BufReader::new(&s).read_line(&mut line);
    line.trim().to_string()
}

fn print_reply(r: &str) {
    if let Some(msg) = r.strip_prefix("ok ") {
        println!("OK : {}", msg);
        if msg.contains("prochain redémarrage") {
            println!("Redémarre le PC quand tu veux : le changement se fera avant l'écran de connexion.");
        }
    } else {
        eprintln!("{}", r.strip_prefix("err ").unwrap_or(r));
        exit(1);
    }
}

fn racine() -> PathBuf {
    PathBuf::from(std::env::var("SMOKY_SYSFS_ROOT").unwrap_or_else(|_| "/".into()))
}

/// Éco → Standard sans redémarrer : confirmation, demande à smokyd, puis suivi des étapes jusqu'au résultat.
fn gpu_maintenant(cible: &str, oui: bool) {
    if !oui {
        if !std::io::stdin().is_terminal() {
            eprintln!("Confirmation impossible hors d'un terminal : ajoute --oui.");
            exit(2);
        }
        println!("Essai SANS redémarrer. Enregistre ton travail et ferme tes documents d'abord :");
        println!("si l'écran se fige, il faudra éteindre le PC et ce qui n'est pas enregistré sera perdu.");
        print!("Tape « oui » pour continuer : ");
        let _ = std::io::stdout().flush();
        let mut l = String::new();
        let _ = std::io::stdin().read_line(&mut l);
        if l.trim().to_lowercase() != "oui" {
            println!("Rien n'a changé.");
            exit(1);
        }
    }
    let r = send(&format!("gpu-chaud {}", cible));
    if !r.starts_with("ok ") {
        eprintln!("{}", r.strip_prefix("err ").unwrap_or(&r));
        exit(1);
    }
    let suivi = run_dir().join(gpu_chaud::SUIVI);
    let fin = Instant::now() + Duration::from_secs(160); // au-delà de la limite de smoky-gpu-chaud.service
    let mut lues = 0;
    while Instant::now() < fin {
        let t = fs::read_to_string(&suivi).unwrap_or_default();
        for l in t.split_inclusive('\n').skip(lues).filter(|l| l.ends_with('\n')) {
            lues += 1;
            print!("{}", l);
            if l.contains(gpu_chaud::FIN_OK) {
                return;
            }
            if l.contains(gpu_chaud::FIN_ECHEC) {
                eprintln!("Le prochain démarrage se fera en Standard. Pour rester en Éco : smokyctl gpu eco");
                exit(1);
            }
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    eprintln!("Pas de réponse : enregistre ton travail et redémarre. Détails : journalctl -u {}", gpu_chaud::UNITE);
    exit(1);
}

fn status() {
    let path = run_dir().join("state.env");
    let txt = fs::read_to_string(&path).unwrap_or_else(|_| {
        eprintln!("smokyd ne tourne pas (pas de {}). Vérifie : systemctl status smokyd", path.display());
        exit(1);
    });
    let get = |k: &str| txt.lines().find_map(|l| l.strip_prefix(&format!("{}=", k))).unwrap_or("").to_string();
    let or_q = |v: String| if v.is_empty() { "?".to_string() } else { v };

    let choix = if get("PROFILE") == "auto" { "automatique".to_string() } else { format!("choisi : {}", get("PROFILE")) };
    println!("SMOKY OS — mode {} ({})", get("MODE"), choix);

    let mut bat = format!("{} %", get("BATTERY_PERCENT"));
    if let Ok(m) = get("MINUTES_LEFT").parse::<u32>() {
        bat.push_str(&format!(", environ {} h {:02} restantes", m / 60, m % 60));
    }
    if !get("BATTERY_WATTS").is_empty() {
        bat.push_str(&format!(", {} W", get("BATTERY_WATTS")));
    }
    let limite = get("CHARGE_LIMIT");
    if !limite.is_empty() {
        bat.push_str(&format!(" (limite {} %)", limite));
    }
    let alim = if get("ON_AC") == "1" { "secteur" } else { "batterie" };
    println!("  Alimentation : {} · Batterie : {}", alim, bat);
    println!("  Processeur   : {} °C · {} MHz", or_q(get("CPU_TEMP_C")), or_q(get("CPU_MHZ")));

    let label = |g: &str| match g {
        "eco" => "Éco (RTX 3050 Ti coupée)",
        "standard" => "Standard (RTX 3050 Ti à la demande)",
        "ultimate" => "Ultimate",
        "xg" => "XG Mobile RTX 3080",
        _ => "inconnu",
    };
    let cur = get("GPU_CURRENT");
    let tgt = get("GPU_TARGET");
    println!("  Graphique    : {}", label(&cur));
    if !tgt.is_empty() && tgt != cur {
        println!("                 → {} au prochain redémarrage", label(&tgt));
    }
    let xg = match get("EGPU_CONNECTED").as_str() {
        "1" => "branché",
        "0" => "non branché",
        _ => "inconnu",
    };
    println!("  XG Mobile    : {}", xg);
    println!("  Ventilateurs : {}", get("FANS"));
    if get("GAME") == "1" {
        // nom déjà réduit par smokyd à des caractères sûrs (jeu.rs) : ni guillemet ni barre oblique à décoder
        let json = fs::read_to_string(run_dir().join("state.json")).unwrap_or_default();
        let nom = json.split_once("\"game\":{\"active\":true,\"name\":\"").and_then(|(_, r)| r.split('"').next()).unwrap_or("en cours");
        let effet = if get("GAME_BOOST") == "1" {
            "profil performance, ventilateurs en courbe BEAST si « auto »"
        } else if get("ON_AC") == "0" {
            "sur batterie : aucun réglage augmenté"
        } else {
            "réglages du mode gardés"
        };
        println!("  Jeu          : {} ({})", nom, effet);
    }
    let kbd = get("KBD_BACKLIGHT");
    if !kbd.is_empty() {
        let nom = match kbd.as_str() {
            "0" => "éteint",
            "1" if get("KBD_BACKLIGHT_MAX") == "1" => "allumé",
            "1" => "faible",
            "2" => "moyen",
            _ => "fort",
        };
        println!("  Clavier      : rétroéclairage {} ({} / {})", nom, kbd, get("KBD_BACKLIGHT_MAX"));
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let a1 = args.get(1).map(|s| s.as_str()).unwrap_or("");
    match args.first().map(|s| s.as_str()) {
        None | Some("status") | Some("etat") => status(),
        Some("profil") => print_reply(&send(&format!("profil {}", a1))),
        Some("gpu") if args.iter().any(|a| a == "--maintenant") => {
            gpu_maintenant(a1, args.iter().any(|a| a == "--oui"))
        }
        Some("gpu") if a1 == "diagnostic" => print!("{}", gpu_chaud::diagnostic(&racine(), &run_dir())),
        Some("gpu") => print_reply(&send(&format!("gpu {}", a1))),
        Some("beast") => print_reply(&send("gpu xg")),
        Some("retirer") => {
            print_reply(&send("gpu standard"));
            println!("Après le redémarrage, tu pourras ouvrir le verrou et débrancher le XG Mobile.");
        }
        Some("eco") => print_reply(&send("gpu eco")),
        Some("hybride") | Some("standard") => print_reply(&send("gpu standard")),
        Some("charge") => print_reply(&send(&format!("charge {}", a1))),
        Some("sante") => print_reply(&send(&format!("sante {}", a1))),
        Some("maj") => {
            print_reply(&send("maj"));
            println!("Suivi : journalctl -fu smoky-maj · état : cat /run/smoky/update.json");
        }
        Some("ventilos") => print_reply(&send(&format!("ventilos {}", a1))),
        Some("clavier") => print_reply(&send(&format!("clavier {}", a1))),
        Some("veille") => print_reply(&send(&format!("veille {}", a1))),
        Some("carte") => println!("{}", carte::json()),
        Some("centre") => {
            let (texte, code) = centre::commande(&args[1..]);
            let _ = std::io::stdout().write_all(texte.as_bytes());
            exit(code);
        }
        Some("suivre") => {
            // « suivre <jeton> [n°] [--top] [--pause] » ou « suivre planner <jeton> [n°] ». Le numéro ne sert qu'à Plasma :
            // une source au même nom rendrait l'ancien résultat sans relancer la commande.
            let sortie = if a1 == "planner" {
                suivre::fichier(&suivre::planner_json(), args.get(2).map_or("", |s| s))
            } else {
                let d = suivre::Demande {
                    jeton: a1.to_string(),
                    top: args.iter().any(|a| a == "--top"),
                    pause: args.iter().any(|a| a == "--pause"),
                };
                suivre::etat(&run_dir(), &racine(), &d)
            };
            if let Some(t) = sortie {
                let _ = std::io::stdout().write_all(t.as_bytes());
            }
        }
        Some("-h") | Some("--help") | Some("aide") => println!(
            "smokyctl — SMOKY Helper en ligne de commande\n\n  smokyctl                               état\n  smokyctl profil <auto|silent|secteur|beast>\n  smokyctl gpu <eco|standard|ultimate|xg>  (au prochain redémarrage)\n  smokyctl gpu standard --maintenant     Éco → Standard sans redémarrer (essai)\n  smokyctl gpu diagnostic                relevé des cartes graphiques (lecture seule)\n  smokyctl beast | retirer               XG Mobile : activer / préparer le débranchement\n  smokyctl charge <20-100>               limite de charge\n  smokyctl ventilos <auto|usine|silencieux|perf>\n  smokyctl clavier <0-3>                 rétroéclairage du clavier (0 = éteint)\n  smokyctl maj                           chercher et préparer une mise à jour (sans redémarrer)\n  smokyctl sante garder|reessayer        après un retour arrière automatique"
        ),
        Some(other) => {
            eprintln!("Commande inconnue : {}. Voir : smokyctl --help", other);
            exit(2);
        }
    }
}
