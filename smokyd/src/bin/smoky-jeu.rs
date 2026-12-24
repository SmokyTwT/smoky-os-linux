//! smoky-jeu : préréglages de jeu de SMOKY OS, dans la session (jamais root).
//!
//!   smoky-jeu                    le préréglage choisi
//!   smoky-jeu regler <nom>       jeu (le jeu décide), qualite, equilibre ou perf : pour les prochains lancements
//!   smoky-jeu regler-jeu <numéro> <nom|commun>   préréglage propre à un jeu Steam ; commun = comme les autres
//!   smoky-jeu steam [arguments]  prépare les jeux Steam (Steam fermé), puis ouvre Steam
//!   smoky-jeu epic               règle les jeux Unreal d'Epic et affiche les variables, pour smoky-epic
//!   smoky-jeu <commande…>        lance ce jeu avec le préréglage (option de lancement de Steam)
//!
//! Quoi qu'il arrive au réglage, le jeu est lancé.

use smokyd::prereglage::{self, Prereglage};
use smokyd::steam;
use std::ffi::OsString;
use std::io::Write;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{exit, Command};

fn dire(m: &str) {
    let _ = writeln!(std::io::stderr(), "smoky-jeu : {}", m);
}

fn env_dossier(nom: &str) -> Option<PathBuf> {
    std::env::var_os(nom).map(PathBuf::from).filter(|p| p.is_absolute())
}

/// Cette ligne est-elle dans l'état publié par smokyd ?
fn etat(ligne: &str) -> bool {
    let run = env_dossier("SMOKY_RUN_DIR").unwrap_or_else(|| PathBuf::from(smokyd::RUN_DIR));
    std::fs::read_to_string(run.join("state.env")).is_ok_and(|t| t.lines().any(|l| l == ligne))
}

/// RTX 3080 du XG Mobile en service ?
fn grosse_carte() -> bool {
    etat("GPU_CURRENT=xg")
}

fn lancer(cmd: &[OsString], p: Prereglage) -> ! {
    let mut c = Command::new(&cmd[0]);
    c.args(&cmd[1..]);
    for (k, v) in p.variables() {
        if std::env::var_os(k).is_none() {
            c.env(k, v); // une variable choisie à la main passe avant
        }
    }
    let e = c.exec();
    dire(&format!("{} : {}", cmd[0].to_string_lossy(), e));
    exit(127)
}

/// Numéro du jeu lancé par Steam : dans sa commande (« SteamLaunch AppId=… »), sinon dans l'environnement qu'il donne.
fn id_du_jeu(args: &[OsString]) -> Option<String> {
    let commande = args.windows(2).find(|p| p[0] == "SteamLaunch").and_then(|p| p[1].to_str()?.strip_prefix("AppId=").map(String::from));
    commande.or_else(|| std::env::var("SteamAppId").ok()).filter(|i| prereglage::id_steam(i))
}

fn main() {
    let args: Vec<OsString> = std::env::args_os().skip(1).collect();
    let maison = env_dossier("HOME").unwrap_or_else(|| PathBuf::from("/"));
    let conf = env_dossier("XDG_CONFIG_HOME").unwrap_or_else(|| maison.join(".config"));
    let p = prereglage::choisi(&conf);
    match args.first().and_then(|a| a.to_str()) {
        None if args.is_empty() => println!("{}\t{}", p.nom(), p.libelle()),
        Some("regler") => {
            let Some(n) = args.get(1).and_then(|a| a.to_str()).and_then(Prereglage::lire) else {
                dire("préréglage attendu : jeu, qualite, equilibre ou perf");
                exit(2)
            };
            if let Err(e) = prereglage::enregistrer(&conf, n) {
                dire(&format!("choix non enregistré : {}", e));
                exit(1)
            }
            println!("{}\t{}", n.nom(), n.libelle());
        }
        Some("regler-jeu") => {
            let mot = |i: usize| args.get(i).and_then(|a| a.to_str()).unwrap_or("");
            let choix = Prereglage::lire(mot(2));
            if !prereglage::id_steam(mot(1)) || (choix.is_none() && mot(2) != "commun") {
                dire("attendu : regler-jeu <numéro Steam> <jeu|qualite|equilibre|perf|commun>");
                exit(2)
            }
            if let Err(e) = prereglage::enregistrer_pour(&conf, mot(1), choix) {
                dire(&format!("choix non enregistré : {}", e));
                exit(1)
            }
        }
        Some("steam") => {
            let propres: Vec<String> =
                prereglage::particuliers(&conf).into_iter().filter(|(_, p)| *p != Prereglage::Jeu).map(|(i, _)| i).collect();
            // choix commun : tous les jeux ; sinon seulement ceux qui ont le leur
            let seulement = (p == Prereglage::Jeu).then_some(&propres[..]);
            if seulement.is_none_or(|s| !s.is_empty()) && !steam::ouvert(&maison, Path::new("/proc")) {
                if let Some(d) = steam::dossier(&maison) {
                    match steam::preparer(&d, seulement) {
                        Ok(0) => {}
                        Ok(_) => dire("préréglage ajouté aux jeux Steam sans option de lancement"),
                        Err(e) => dire(&format!("jeux Steam non préparés : {}", e)),
                    }
                }
            }
            // les variables sont données à chaque jeu, pas à Steam lui-même
            let vrai = std::env::var_os("SMOKY_STEAM").unwrap_or_else(|| "/usr/bin/steam".into());
            let mut c = vec![vrai];
            c.extend_from_slice(&args[1..]);
            lancer(&c, Prereglage::Jeu)
        }
        Some("epic") => {
            let mut reste = 4000;
            // un jeu ouvert réécrirait son fichier en se fermant : il sera réglé au prochain lancement d'Epic
            let dossiers: &[&str] = if etat("GAME=1") { &[] } else { &["Games", ".local/share", ".config"] };
            for d in dossiers {
                for pfx in prereglage::prefixes(&maison.join(d), 5, &mut reste) {
                    prereglage::appliquer_unreal(&pfx, p, grosse_carte());
                }
            }
            for (k, v) in p.variables() {
                if std::env::var_os(k).is_none() {
                    println!("{}={}", k, v);
                }
            }
        }
        _ => {
            let p = id_du_jeu(&args).map_or(p, |i| prereglage::choisi_pour(&conf, &i));
            if let Some(d) = env_dossier("STEAM_COMPAT_DATA_PATH") {
                prereglage::appliquer_unreal(&d.join("pfx"), p, grosse_carte());
            }
            lancer(&args, p)
        }
    }
}
