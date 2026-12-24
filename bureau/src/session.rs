//! Ouverture de la session « SMOKY (léger) » depuis l'écran de connexion. Plasma prend la place, dans la même connexion, après deux
//! échecs de suite : jamais d'écran noir sans issue.

use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode, Stdio};

pub const CIBLE: &str = "smoky-leger.target";
const ESSAIS: u32 = 2;

fn compteur() -> PathBuf {
    let maison = PathBuf::from(std::env::var_os("HOME").unwrap_or_default());
    std::env::var_os("XDG_STATE_HOME").map(PathBuf::from).filter(|p| p.is_absolute()).unwrap_or_else(|| maison.join(".local/state")).join("smoky/leger-echecs")
}

fn echecs(f: &Path) -> u32 {
    std::fs::read_to_string(f).ok().and_then(|t| t.trim().parse().ok()).unwrap_or(0)
}

/// La session tient, ou se ferme parce qu'on l'a demandé.
pub fn finie() {
    let _ = std::fs::remove_file(compteur());
}

fn systemctl(args: &[&str]) -> bool {
    Command::new("systemctl").arg("--user").args(args).stdin(Stdio::null()).status().is_ok_and(|s| s.success())
}

/// Ce que fait `startplasma-wayland` avant de lancer KWin, sans plasmashell ni ksmserver.
fn environnement(maison: &str, config: &str, existe: impl Fn(&str) -> bool) -> Vec<(&'static str, String)> {
    let xdg = if config.is_empty() { "/etc/xdg" } else { config };
    let defauts = format!("{maison}/.config/kdedefaults");
    let mut v = vec![
        ("SMOKY_LEGER", "1".into()),
        ("XDG_SESSION_TYPE", "wayland".into()),
        // portails, applis KDE et réglages de KWin restent ceux de la session Plasma
        ("XDG_CURRENT_DESKTOP", "KDE".into()),
        ("KDE_FULL_SESSION", "true".into()),
        ("KDE_SESSION_VERSION", "6".into()),
        ("QT_AUTO_SCREEN_SCALE_FACTOR", "0".into()),
        ("XDG_CONFIG_DIRS", if xdg.split(':').any(|x| x == defauts) { xdg.into() } else { format!("{defauts}:{xdg}") }),
    ];
    if !existe("/etc/xdg/menus/applications.menu") && let Some(p) = ["plasma-", "kf5-"].into_iter().find(|p| existe(&format!("/etc/xdg/menus/{p}applications.menu"))) {
        v.push(("XDG_MENU_PREFIX", p.into()));
    }
    v
}

pub fn ouvrir() -> ExitCode {
    let f = compteur();
    let var = |n: &str| std::env::var(n).unwrap_or_default();
    let env = environnement(&var("HOME"), &var("XDG_CONFIG_DIRS"), |p| Path::new(p).exists());
    let mut noms: Vec<&str> = env.iter().map(|e| e.0).collect();
    noms.extend(["PATH", "LANG", "XDG_SESSION_ID", "XDG_SEAT", "XDG_VTNR", "XDG_SESSION_CLASS", "XDG_DATA_DIRS", "XDG_RUNTIME_DIR"].into_iter().filter(|n| std::env::var_os(n).is_some()));
    while echecs(&f) < ESSAIS {
        let n = echecs(&f) + 1;
        if smoky_socle::fichiers::ecrire(&f, n.to_string().as_bytes()).is_err() {
            eprintln!("SMOKY : compteur d'échecs impossible à écrire, session Plasma");
            break;
        }
        systemctl(&["reset-failed"]);
        let pret = Command::new("dbus-update-activation-environment").arg("--systemd").args(&noms).envs(env.iter().map(|(a, b)| (a, b))).status().is_ok_and(|s| s.success());
        // --wait : rend la main quand la session se termine
        if pret {
            systemctl(&["--wait", "start", CIBLE]);
        }
        systemctl(&["stop", "graphical-session.target"]);
        systemctl(&["unset-environment", "SMOKY_LEGER", "WAYLAND_DISPLAY", "DISPLAY", "XAUTHORITY"]);
        if !f.exists() {
            return ExitCode::SUCCESS;
        }
        eprintln!("SMOKY : session légère arrêtée trop tôt (échec {n} sur {ESSAIS})");
    }
    finie();
    // dit une fois Plasma ouvert ; la session légère reste proposée à la prochaine connexion
    let _ = Command::new("systemd-run").args(["--user", "--quiet", "--collect", "--on-active=20", "notify-send", "--app-name=SMOKY",
        "Session Plasma ouverte", "SMOKY (léger) s'est arrêté deux fois de suite. Crée un rapport dans SMOKY Helper, page Système."]).status();
    let e = Command::new("startplasma-wayland").env_remove("SMOKY_LEGER").exec();
    eprintln!("SMOKY : Plasma introuvable ({e})");
    ExitCode::FAILURE
}

/// La barre ne tient pas : les fenêtres sont priées de se fermer, puis `ouvrir` passe à Plasma.
pub fn abandonner() -> ExitCode {
    let _ = smoky_socle::fichiers::ecrire(&compteur(), ESSAIS.to_string().as_bytes());
    if let Ok(rt) = tokio::runtime::Builder::new_current_thread().enable_all().build() {
        rt.block_on(async {
            if let Ok(bus) = zbus::Connection::session().await {
                // le temps d'enregistrer ; une fenêtre qui ne répond pas ne bloque pas la session
                let _ = tokio::time::timeout(std::time::Duration::from_secs(120), crate::kwin::fermer_les_fenetres(&bus)).await;
            }
        });
    }
    if systemctl(&["--no-block", "stop", CIBLE]) { ExitCode::SUCCESS } else { ExitCode::FAILURE }
}

#[test]
fn environnement_de_plasma() {
    let v = |c: &str| environnement("/home/x", c, |p| p.contains("kf5-"));
    let lire = |v: &[(&str, String)], n: &str| v.iter().find(|e| e.0 == n).map(|e| e.1.clone());
    assert_eq!(lire(&v(""), "XDG_CONFIG_DIRS").as_deref(), Some("/home/x/.config/kdedefaults:/etc/xdg"));
    assert_eq!(lire(&v("/home/x/.config/kdedefaults:/etc/xdg"), "XDG_CONFIG_DIRS").as_deref(), Some("/home/x/.config/kdedefaults:/etc/xdg"));
    assert_eq!(lire(&v(""), "XDG_MENU_PREFIX").as_deref(), Some("kf5-"));
}
