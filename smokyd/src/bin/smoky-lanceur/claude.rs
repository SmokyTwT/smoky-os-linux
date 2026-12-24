//! smoky-claude : ouvre un terminal sur le dossier donné (ou le dossier personnel) et lance Claude Code.
//!
//! Au premier lancement, installe Claude Code avec l'installateur natif officiel d'Anthropic, pour ce compte seulement
//! (~/.local/bin/claude, mises à jour automatiques en arrière-plan).

use crate::commun::*;
use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::process::Command;

pub const DANS_LE_TERMINAL: &str = "claude-terminal";
const INSTALLATEUR: &str = "https://claude.ai/install.sh"; // renvoie vers downloads.claude.ai
const INSTALLATEUR_MAX: u64 = 10 << 20;

pub fn principal(args: &[OsString]) -> i32 {
    let dossier = args.first().filter(|a| !a.is_empty()).map(PathBuf::from).filter(|d| d.is_dir()).unwrap_or_else(maison);
    let moi = std::env::current_exe().unwrap_or_else(|_| "/usr/bin/smoky-lanceur".into());
    // bash -l : le terminal a les réglages du compte (~/.bash_profile), comme avant ; la commande est fixe
    let suite: [OsString; 5] =
        ["bash".into(), "-lc".into(), "exec \"$0\" \"$1\"".into(), moi.into(), DANS_LE_TERMINAL.into()];
    if dans_le_path("konsole") {
        remplacer(Command::new("konsole").arg("--workdir").arg(&dossier).args(["-p", "tabtitle=Claude Code", "-e"]).args(&suite))
    }
    if let Err(e) = std::env::set_current_dir(&dossier) {
        eprintln!("{} : {}", dossier.display(), e);
        return 1;
    }
    remplacer(Command::new(&suite[0]).args(&suite[1..]))
}

/// L'installateur n'est lancé que s'il est arrivé en entier : avec « curl | bash », une connexion coupée exécutait le début.
fn installer() -> bool {
    let Ok((tmp, _)) = Temp::creer(&std::env::temp_dir(), "smoky-claude.") else { return false };
    let ok = |c: &mut Command| executer(c).is_ok_and(|s| s.success());
    ok(&mut curl(&tmp.chemin, INSTALLATEUR.as_ref(), INSTALLATEUR_MAX, true)) && arrete().is_none() && ok(Command::new("bash").arg(&tmp.chemin))
}

pub fn dans_le_terminal() -> i32 {
    let mut chemin = maison().join(".local/bin").into_os_string();
    if let Some(p) = variable("PATH") {
        chemin.push(":");
        chemin.push(p);
    }
    std::env::set_var("PATH", chemin);
    if !dans_le_path("claude") {
        println!("\n  Installation de Claude Code (installateur officiel d’Anthropic)…\n");
        surveiller_l_arret();
        let fait = installer();
        if let Some(code) = arrete() {
            return code;
        }
        ne_plus_surveiller();
        if !fait {
            println!("\n  Échec de l’installation : vérifie la connexion Internet puis relance Claude Code.");
            eprint!("  Entrée pour fermer ");
            let _ = std::io::stdin().read_line(&mut String::new());
            return 1;
        }
    }
    laisser_ctrl_c_au_programme();
    if let Err(e) = Command::new("claude").status() {
        eprintln!("claude : {}", e);
    }
    remplacer(Command::new(Path::new("bash")).arg("-l"))
}
