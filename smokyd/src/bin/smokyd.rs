//! smokyd : service système (root) qui surveille le matériel toutes les quelques secondes,
//! choisit le mode SMOKY et applique le profil d'énergie correspondant.
//!
//! Ce qu'il fait :            ce qu'il ne fait JAMAIS tout seul :
//! - lire batterie, secteur,   - changer le mode de la carte graphique (supergfxctl),
//!   XG Mobile, CPU             car cela demande de fermer la session : c'est
//! - appliquer power-saver /    toujours l'utilisateur qui décide (smokyctl beast/eco).
//!   balanced / performance
//! - publier l'état dans /run/smoky/

use smokyd::*;
use std::fs;
use std::path::Path;
use std::process::Command;
use std::thread::sleep;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

fn log(msg: &str) {
    // journald récupère la sortie d'erreur : `journalctl -u smokyd`
    eprintln!("{}", msg);
}

fn run(cmd: &str, args: &[&str]) -> bool {
    match Command::new(cmd).args(args).output() {
        Ok(o) if o.status.success() => true,
        Ok(o) => {
            log(&format!(
                "{} {} : échec ({})",
                cmd,
                args.join(" "),
                String::from_utf8_lossy(&o.stderr).trim()
            ));
            false
        }
        Err(e) => {
            log(&format!("{} introuvable : {}", cmd, e));
            false
        }
    }
}

fn apply_profile(mode: Mode) {
    let p = mode.power_profile();
    // 1) powerprofilesctl (power-profiles-daemon) ; 2) même réglage par D-Bus avec busctl,
    // qui marche aussi avec tuned-ppd (Fedora KDE) ; 3) asusctl en dernier recours.
    let dbus = |service: &str, path: &str| {
        run("busctl", &["set-property", service, path, service, "ActiveProfile", "s", p])
    };
    if run("powerprofilesctl", &["set", p])
        || dbus("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles")
        || dbus("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles")
    {
        log(&format!("profil d'énergie : {}", p));
    } else if run("asusctl", &["profile", "-P", mode.asus_profile()]) {
        log(&format!("profil asusctl : {}", mode.asus_profile()));
    } else {
        log("aucun outil de profil d'énergie disponible");
    }
}

/// Mode forcé par l'utilisateur (`smokyctl profil beast`), sinon None = automatique.
fn read_override(dir: &Path) -> Option<Mode> {
    fs::read_to_string(dir.join("override")).ok().and_then(|s| Mode::parse(&s))
}

fn main() {
    let once = std::env::args().any(|a| a == "--once");
    let conf = Config::load(CONF_FILE);
    let sys = Sys::from_env();
    let run_dir = std::env::var("SMOKY_RUN_DIR").unwrap_or_else(|_| RUN_DIR.to_string());
    let run_dir = Path::new(&run_dir);
    if let Err(e) = fs::create_dir_all(run_dir) {
        log(&format!("impossible de créer {} : {}", run_dir.display(), e));
    }

    log(&format!(
        "smokyd {} démarré (toutes les {} s, profils {})",
        env!("CARGO_PKG_VERSION"),
        conf.poll_secs,
        if conf.apply_profiles { "appliqués" } else { "observés seulement" }
    ));

    let mut last_mode: Option<Mode> = None;
    let mut last_hint = Hint::Rien;

    loop {
        let snap = sys.snapshot();
        let forced = read_override(run_dir);
        let mode = forced.unwrap_or_else(|| decide(&snap));
        let h = hint(&snap);

        if last_mode != Some(mode) {
            log(&format!(
                "mode {} → {}{}",
                last_mode.map(|m| m.name()).unwrap_or("(démarrage)"),
                mode.name(),
                if forced.is_some() { " (forcé)" } else { "" }
            ));
            if conf.apply_profiles {
                apply_profile(mode);
            }
            last_mode = Some(mode);
        }
        if h != last_hint {
            if h != Hint::Rien {
                log(h.message());
            }
            last_hint = h;
        }

        let now = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
        let json = state_json(&snap, mode, forced.is_some(), h, now);
        let env = state_env(&snap, mode, forced.is_some(), h);
        if let Err(e) = write_atomic(&run_dir.join("state.json"), &json)
            .and_then(|_| write_atomic(&run_dir.join("state.env"), &env))
        {
            log(&format!("écriture de l'état impossible : {}", e));
        }

        if once {
            print!("{}", json);
            break;
        }
        sleep(Duration::from_secs(conf.poll_secs));
    }
}
