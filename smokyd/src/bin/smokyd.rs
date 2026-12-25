//! smokyd : service système de SMOKY OS (root). C'est le « moteur » de SMOKY Helper.
//!
//!   smokyd          service permanent : lit le matériel, choisit le mode, applique le profil
//!                   d'énergie et les ventilateurs, répond aux commandes de SMOKY Helper
//!                   sur /run/smoky/control.sock (réservé au groupe wheel = administrateurs).
//!                   Réglages : profil, gpu, charge, ventilos, clavier (rétroéclairage 0 à 3), maj, sante.
//!   smokyd boot     lancé une fois au démarrage, AVANT l'écran de connexion : applique le mode
//!                   graphique choisi (Éco / Standard / Ultimate / XG Mobile) et la limite de charge.
//!   smokyd gpu-chaud standard   Éco → Standard sans redémarrer (smoky-gpu-chaud.service, sur demande).
//!   smokyd rendre   après un arrêt (ExecStopPost) : limites de puissance d'usine rendues.
//!   smokyd --once   une seule lecture, état affiché (tests, diagnostic).
//!
//! Le mode graphique n'est jamais changé pendant une session : il est enregistré, puis appliqué
//! au démarrage suivant (c'est la manière sûre de détacher une carte NVIDIA). Seule exception, à la demande :
//! Éco → Standard (gpu_chaud.rs), dans une unité à part pour ne jamais bloquer ce démon.

use smokyd::asus::{self, FanPreset, GpuMode};
use smokyd::clavier::{self, Clavier};
use smokyd::settings::{Settings, SETTINGS_FILE};
use smokyd::*;
use std::fs;
use std::io::Write;
use std::os::unix::fs::PermissionsExt;
use std::os::unix::net::UnixListener;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::{Arc, Mutex};
use std::thread::sleep;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

fn log(msg: &str) {
    // journalctl -u smokyd. Jamais `eprintln!` : il panique si le journal est fermé (systemd-journald arrêté).
    let _ = writeln!(std::io::stderr(), "{}", msg);
}

/// Temps maximal d'un outil externe (profil d'énergie, nvidia-smi, Plymouth) : bloqué, il figeait toute la boucle
/// (plus de changement de mode, de ventilateurs ni de PL1).
const DELAI_OUTIL: Duration = Duration::from_secs(10);

/// Lance un outil et attend sa fin, au plus `DELAI_OUTIL` ; ensuite il est tué. Un outil bloqué dans le noyau ne meurt
/// pas tout de suite : on ne l'attend pas davantage.
fn sortie(cmd: &str, args: &[&str]) -> std::io::Result<Output> {
    let mut fils = Command::new(cmd)
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()?;
    let fin = Instant::now() + DELAI_OUTIL;
    let mut pas = Duration::from_millis(5);
    while fils.try_wait()?.is_none() {
        if Instant::now() >= fin {
            let _ = fils.kill();
            sleep(Duration::from_millis(100));
            let _ = fils.try_wait();
            return Err(std::io::Error::new(std::io::ErrorKind::TimedOut,
                                           format!("sans réponse en {} s, arrêté", DELAI_OUTIL.as_secs())));
        }
        sleep(pas);
        pas = (pas * 2).min(Duration::from_millis(100));
    }
    fils.wait_with_output()
}

fn run(cmd: &str, args: &[&str]) -> bool {
    match sortie(cmd, args) {
        Ok(o) if o.status.success() => true,
        Ok(o) => {
            log(&format!("{} {} : échec ({})", cmd, args.join(" "), String::from_utf8_lossy(&o.stderr).trim()));
            false
        }
        Err(e) => {
            if e.kind() != std::io::ErrorKind::NotFound {
                log(&format!("{} {} : {}", cmd, args.join(" "), e));
            }
            false
        }
    }
}

/// Limites de la RTX 3050 Ti (nvidia-smi : la réveille une seconde si elle dormait).
fn limites_rtx(id: &str) -> Option<smokyd::gpu::Limites> {
    let o = sortie("nvidia-smi", &["-i", id, "--query-gpu=power.default_limit,power.max_limit,enforced.power.limit",
                                   "--format=csv,noheader,nounits"])
        .ok()
        .filter(|o| o.status.success())?;
    smokyd::gpu::lire_limites(&String::from_utf8_lossy(&o.stdout))
}

/// Résultat d'un réglage de la RTX : limite au-dessus de l'usine ou non, ou refus du pilote (avec son message).
enum Reglage {
    Fait(bool),
    Refuse(String),
}

/// RTX 3050 Ti interne : lit ses limites et règle celle du mode, puis la relit (v1.11 : le pilote peut refuser
/// en sortant avec 0, mesuré sur le Z13 en mode GPU Standard).
fn regler_rtx(slot: &str, mode: Mode, actif: bool, relevee: bool) -> Reglage {
    let id = smokyd::gpu::id_nvidia_smi(slot);
    let Some(l) = limites_rtx(&id) else {
        log("RTX 3050 Ti : limites illisibles (nvidia-smi), rien de changé");
        return Reglage::Fait(relevee);
    };
    let Some(w) = smokyd::gpu::cible(mode, actif, l) else {
        return Reglage::Fait(l.actuelle > l.defaut + 0.5);
    };
    let o = match sortie("nvidia-smi", &["-i", &id, "-pl", &format!("{:.0}", w)]) {
        Ok(o) => o,
        Err(e) => {
            log(&format!("RTX 3050 Ti : nvidia-smi : {}", e));
            return Reglage::Fait(relevee);
        }
    };
    let msg = format!("{} {}", String::from_utf8_lossy(&o.stdout), String::from_utf8_lossy(&o.stderr))
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ");
    let apres = limites_rtx(&id);
    if o.status.success() && !smokyd::gpu::refus_annonce(&msg) && smokyd::gpu::appliquee(apres, w) {
        log(&format!("RTX 3050 Ti : limite de puissance {:.0} W en {} (usine {:.0} W, maximum de la carte {:.0} W, relue)",
                     w, mode.name(), l.defaut, l.max));
        return Reglage::Fait(w > l.defaut + 0.5);
    }
    let relue = apres.map_or("illisible".to_string(), |a| format!("{:.2} W", a.actuelle));
    Reglage::Refuse(format!("limite {:.0} W refusée par le pilote (relue : {}) : {}", w, relue, msg))
}

/// Les deux noms D-Bus des profils d'énergie (power-profiles-daemon ou tuned-ppd : même interface).
const PROFILS: [(&str, &str); 2] = [("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles"),
                                    ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles")];

/// Profil d'énergie actif s'il n'est plus celui que SMOKY a mis : choisi à la main (icône batterie de Plasma, Fn+F5).
/// Lu seulement au début et à la fin d'un jeu. None aussi quand on ne sait pas.
fn profil_a_la_main(mis: Option<&str>) -> Option<String> {
    let mis = mis?;
    let lu = |cmd: &str, args: &[&str]| {
        let o = sortie(cmd, args).ok().filter(|o| o.status.success())?;
        let t = String::from_utf8_lossy(&o.stdout).into_owned();
        ["power-saver", "balanced", "performance"].into_iter().find(|p| t.contains(p))
    };
    let actif = lu("powerprofilesctl", &["get"]).or_else(|| {
        PROFILS.iter().find_map(|(service, chemin)| lu("busctl", &["get-property", service, chemin, service, "ActiveProfile"]))
    })?;
    (actif != mis).then(|| actif.to_string())
}

/// Profil d'énergie du mode ; rend celui qui a été mis, None si aucun service ne répond.
fn apply_profile(mode: Mode) -> Option<&'static str> {
    let p = mode.power_profile();
    let dbus = |service: &str, path: &str| {
        run("busctl", &["set-property", service, path, service, "ActiveProfile", "s", p])
    };
    if run("powerprofilesctl", &["set", p]) || PROFILS.iter().any(|(service, chemin)| dbus(service, chemin)) {
        log(&format!("profil d'énergie : {}", p));
        return Some(p);
    }
    log("aucun service de profils d'énergie joignable");
    None
}

/// Règle les ventilateurs ; renvoie faux s'il faut réessayer au prochain relevé. `muet` : déjà dit au relevé d'avant.
fn apply_fans(root: &Path, preset: FanPreset, mode: Mode, muet: bool) -> bool {
    let r = asus::apply_fans(root, preset, mode);
    if !muet {
        match &r {
            Ok(lines) => lines.iter().for_each(|l| log(l)),
            // noyau sans courbes de ventilateurs : la courbe d'usine reste, rien à signaler
            Err(_) if asus::fan_hwmon(root).is_none() => {}
            Err(e) => log(&format!("ventilateurs : {} ; nouvel essai à chaque relevé", e)),
        }
    }
    r.is_ok() || asus::fan_hwmon(root).is_none()
}

fn settings_path() -> PathBuf {
    PathBuf::from(std::env::var("SMOKY_SETTINGS").unwrap_or_else(|_| SETTINGS_FILE.to_string()))
}

fn run_dir() -> PathBuf {
    PathBuf::from(std::env::var("SMOKY_RUN_DIR").unwrap_or_else(|_| RUN_DIR.to_string()))
}

fn now() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

/// Matériel lu pour la partie « SMOKY Helper » de l'état : une seule lecture par relevé.
/// Avant v0.95, l'état JSON et l'état .env relisaient chacun le mode graphique (jusqu'à 3 appels ACPI/WMI
/// chacun) et la limite de charge, en plus de la vérification de la limite : tout est lu une fois ici.
/// v1.21 : egpu_enable et dgpu_disable viennent du relevé (lecture tenue, voir Suivi), sans second appel au micrologiciel.
struct HelperHw {
    gpu_current: Option<GpuMode>,
    gpu_supported: Vec<GpuMode>,
    charge_limit: Option<u8>,
    fan_curves: bool,
    armoury: bool,
    /// Rétroéclairage du clavier ASUS (None : pas de LED → Helper cache le réglage).
    clavier: Option<Clavier>,
}

/// Mode graphique, même règle qu'asus::current_gpu, sans nouvel appel au micrologiciel.
fn gpu_du_releve(s: &Snapshot) -> Option<GpuMode> {
    if s.egpu_enabled == Some(true) {
        return Some(GpuMode::Xg);
    }
    if s.mux_externe {
        return Some(GpuMode::Ultimate);
    }
    s.dgpu_disabled.map(|coupee| if coupee { GpuMode::Eco } else { GpuMode::Standard })
}

impl HelperHw {
    fn read(root: &Path, snap: &Snapshot, charge_limit: Option<u8>, clavier: Option<Clavier>) -> HelperHw {
        HelperHw {
            gpu_current: gpu_du_releve(snap),
            gpu_supported: asus::supported_gpu(root),
            charge_limit,
            fan_curves: asus::fan_hwmon(root).is_some(),
            armoury: root.join("sys/class/firmware-attributes/asus-armoury").exists(),
            clavier,
        }
    }
}

/// Partie « SMOKY Helper » de l'état publié.
fn helper_json(hw: &HelperHw, s: &Settings) -> String {
    let supported: Vec<String> = hw.gpu_supported.iter().map(|g| format!("\"{}\"", g.name())).collect();
    let pending = matches!((s.gpu, hw.gpu_current), (Some(t), Some(c)) if t != c);
    format!(
        "{{\"profile\":\"{}\",\"gpu_current\":{},\"gpu_target\":{},\"gpu_pending_reboot\":{},\"gpu_supported\":[{}],\
\"charge_limit\":{},\"fans\":\"{}\",\"fan_curves\":{},\"attributes\":\"{}\",\"kbd_backlight\":{}}}",
        s.profile.map(|m| m.name().to_lowercase()).unwrap_or_else(|| "auto".into()),
        hw.gpu_current.map(|g| format!("\"{}\"", g.name())).unwrap_or_else(|| "null".into()),
        s.gpu.map(|g| format!("\"{}\"", g.name())).unwrap_or_else(|| "null".into()),
        pending,
        supported.join(","),
        hw.charge_limit.map(|c| c.to_string()).unwrap_or_else(|| "null".into()),
        s.fans.name(),
        hw.fan_curves,
        if hw.armoury { "asus-armoury" } else { "asus-nb-wmi" },
        hw.clavier
            .as_ref()
            .map(|c| format!("{{\"level\":{},\"max\":{}}}", c.niveau, c.max))
            .unwrap_or_else(|| "null".into())
    )
}

fn helper_env(hw: &HelperHw, s: &Settings) -> String {
    format!(
        "PROFILE={}\nGPU_CURRENT={}\nGPU_TARGET={}\nCHARGE_LIMIT={}\nFANS={}\nKBD_BACKLIGHT={}\nKBD_BACKLIGHT_MAX={}\n",
        s.profile.map(|m| m.name().to_lowercase()).unwrap_or_else(|| "auto".into()),
        hw.gpu_current.map(|g| g.name()).unwrap_or(""),
        s.gpu.map(|g| g.name()).unwrap_or(""),
        hw.charge_limit.map(|c| c.to_string()).unwrap_or_default(),
        s.fans.name(),
        hw.clavier.as_ref().map(|c| c.niveau.to_string()).unwrap_or_default(),
        hw.clavier.as_ref().map(|c| c.max.to_string()).unwrap_or_default()
    )
}

struct Shared {
    settings: Settings,
    state_json: String,
    /// mode appliqué au matériel (pour « ventilos auto ») : BEAST aussi pendant un jeu sur secteur
    mode: Mode,
    /// v1.28 : veille imminente, réglages de BEAST rendus jusqu'au réveil (depuis quand, déjà appliqué)
    veille: Option<(Instant, bool)>,
}

/// Réglages de BEAST repris au plus tard après ce temps ÉVEILLÉ, même si l'annonce du réveil n'arrive jamais (veille
/// annulée). `Instant` n'avance pas pendant la veille.
const VEILLE_MAX: Duration = Duration::from_secs(60);

/// « veille avant » : attend que la boucle ait mis les réglages de SECTEUR, 4 s au plus ; une veille n'est jamais empêchée.
/// « veille apres » : la boucle remet ceux de BEAST.
fn veille(arg: &str, shared: &Mutex<Shared>, wake: &Reveil) -> String {
    let quand = Instant::now();
    match arg {
        "avant" => shared.lock().unwrap().veille = Some((quand, false)),
        "apres" => shared.lock().unwrap().veille = None,
        _ => return "err veille avant | apres".into(),
    }
    wake.sonner();
    while arg == "avant" && quand.elapsed() < Duration::from_secs(4) {
        sleep(Duration::from_millis(50));
        if shared.lock().unwrap().veille.map_or(true, |(_, fait)| fait) {
            return "ok veille avant".into();
        }
    }
    if arg == "avant" { "err réglages de veille pas encore appliqués".into() } else { "ok veille apres".into() }
}

/// Traite une commande reçue sur le socket. Réponse sur une ligne : « ok … » ou « err … ».
fn handle(cmd: &str, root: &Path, shared: &Mutex<Shared>, wake: &Reveil) -> String {
    let mut parts = cmd.split_whitespace();
    let verb = parts.next().unwrap_or("");
    let arg = parts.next().unwrap_or("");
    if verb == "veille" {
        return veille(arg, shared, wake); // rien à enregistrer
    }
    let path = settings_path();
    let mut g = shared.lock().unwrap();

    let reply = match verb {
        "etat" | "état" | "status" => return g.state_json.trim_end().to_string(),
        "profil" => {
            if arg == "auto" {
                g.settings.profile = None;
            } else if let Some(m) = Mode::parse(arg) {
                g.settings.profile = Some(m);
            } else {
                return "err profil attendu : auto, silent, secteur ou beast".into();
            }
            format!("ok profil {}", arg)
        }
        "gpu" => {
            let Some(target) = GpuMode::parse(arg) else {
                return "err mode attendu : eco, standard, ultimate ou xg".into();
            };
            if !asus::supported_gpu(root).contains(&target) {
                return format!("err le mode {} n'est pas disponible sur ce PC", target.label());
            }
            if target == GpuMode::Xg && asus::read_flag(root, "egpu_connected") == Some(false) {
                return "err XG Mobile non branché : branche-le et ferme le verrou du câble".into();
            }
            g.settings.gpu = Some(target);
            if let Some(m) = asus::annuler_mux_en_attente(root, &run_dir(), target) {
                log(&m);
                if !m.starts_with("annulation") && asus::current_gpu(root) == Some(target) {
                    return format!("ok gpu {} (déjà actif, {})", target.name(), m);
                }
            }
            if asus::current_gpu(root) == Some(target) {
                format!("ok gpu {} (déjà actif)", target.name())
            } else {
                format!("ok gpu {} au prochain redémarrage", target.name())
            }
        }
        "gpu-chaud" => {
            let Some(cible) = GpuMode::parse(arg) else {
                return "err mode attendu : gpu-chaud standard".into();
            };
            if let Some(r) = gpu_chaud::refus_du_mode(cible) {
                return format!("err rien n'a changé : {}. Au prochain redémarrage : smokyctl gpu {}", r, cible.name());
            }
            let refus = gpu_chaud::refus(root, &run_dir());
            if !refus.is_empty() {
                return format!("err rien n'a changé : {}", refus.join(" ; "));
            }
            // D'abord le choix enregistré : quoi qu'il arrive, le prochain démarrage donne un Standard normal.
            let avant = g.settings.gpu.replace(cible);
            if let Err(e) = g.settings.save(&path) {
                g.settings.gpu = avant;
                return format!("err rien n'a changé, choix non enregistré : {}", e);
            }
            drop(g);
            let _ = fs::remove_file(run_dir().join(gpu_chaud::SUIVI)); // smokyctl ne doit pas lire l'ancien résultat
            if std::env::var("SMOKY_NO_REBOOT").is_err() && !run("systemctl", &["start", "--no-block", gpu_chaud::UNITE]) {
                return "err bascule non lancée ; mode Standard au prochain redémarrage".into();
            }
            log("commande : gpu-chaud standard → bascule lancée");
            wake.sonner();
            return "ok bascule lancée".into();
        }
        "charge" => match arg.parse::<u8>() {
            Ok(c) => match asus::set_charge_limit(root, c) {
                Ok(()) => {
                    g.settings.charge = Some(c);
                    format!("ok charge {}", c)
                }
                Err(e) => return format!("err {}", e),
            },
            Err(_) => return "err pourcentage attendu, par exemple : charge 80".into(),
        },
        "ventilos" => {
            let Some(p) = FanPreset::parse(arg) else {
                return "err préréglage attendu : auto, usine, silencieux ou perf".into();
            };
            if let Err(e) = asus::apply_fans(root, p, g.mode) {
                return format!("err {}", e);
            }
            g.settings.fans = p;
            format!("ok ventilos {}", p.name())
        }
        "clavier" => {
            // Seul le niveau vient du socket ; le fichier écrit est choisi par smokyd (liste blanche, clavier.rs).
            let Some(n) = arg.parse::<u8>().ok().filter(|n| *n <= clavier::NIVEAU_MAX) else {
                return "err niveau attendu : 0 (éteint) à 3, par exemple : clavier 2".into();
            };
            if let Err(e) = clavier::regler(root, n) {
                return format!("err {}", e);
            }
            g.settings.clavier = Some(n);
            format!("ok clavier {}", n)
        }
        "sante" => {
            drop(g);
            // Après un retour arrière automatique : l'utilisateur garde la version précédente ou réessaie.
            let action = match arg {
                "garder" | "reessayer" => arg,
                _ => return "err sante garder | reessayer".into(),
            };
            if std::env::var("SMOKY_NO_REBOOT").is_ok() {
                return format!("ok sante {}", action);
            }
            return match Command::new("/usr/libexec/smoky/sante").arg(action).output() {
                Ok(o) if o.status.success() => {
                    log(&format!("santé : {}", action));
                    format!("ok {}", String::from_utf8_lossy(&o.stdout).trim())
                }
                Ok(o) => format!("err {}", String::from_utf8_lossy(&o.stdout).trim()),
                Err(e) => format!("err {}", e),
            };
        }
        "maj" => {
            drop(g);
            // Le téléchargement est long : on lance le service et on répond tout de suite.
            // L'avancement est publié dans /run/smoky/update.json par /usr/libexec/smoky/maj.
            if std::env::var("SMOKY_NO_REBOOT").is_ok() {
                return "ok recherche de mise à jour lancée".into();
            }
            return match Command::new("systemctl").args(["start", "--no-block", "smoky-maj.service"]).status() {
                Ok(s) if s.success() => {
                    log("mise à jour : recherche lancée");
                    "ok recherche de mise à jour lancée".into()
                }
                _ => "err impossible de lancer smoky-maj.service".into(),
            };
        }
        _ => return "err commandes : etat, profil, gpu, gpu-chaud, charge, ventilos, clavier, maj, sante".into(),
    };

    if let Err(e) = g.settings.save(&path) {
        log(&format!("commande : {} {} ; enregistrement de {} impossible : {}", verb, arg, path.display(), e));
        return format!("err choix non enregistré, il sera perdu au redémarrage : {}", e);
    }
    log(&format!("commande : {} {} → {}", verb, arg, reply)); // jamais le texte reçu entier (caractères de contrôle)
    wake.sonner(); // tout réglage est publié tout de suite, même quand smokyd espace ses relevés (SILENT au repos)
    reply
}

fn group_id(name: &str) -> Option<u32> {
    let text = fs::read_to_string("/etc/group").ok()?;
    text.lines().find_map(|l| {
        let mut f = l.split(':');
        if f.next()? == name {
            f.next();
            f.next()?.parse().ok()
        } else {
            None
        }
    })
}

fn serve(sock: PathBuf, root: PathBuf, shared: Arc<Mutex<Shared>>, wake: Arc<Reveil>) {
    let _ = fs::remove_file(&sock);
    let listener = match UnixListener::bind(&sock) {
        Ok(l) => l,
        Err(e) => {
            log(&format!("socket {} impossible : {}", sock.display(), e));
            return;
        }
    };
    // Accès réservé à root et au groupe wheel (comptes administrateurs).
    let _ = fs::set_permissions(&sock, fs::Permissions::from_mode(0o660));
    match group_id("wheel") {
        Some(gid) => {
            if let Err(e) = std::os::unix::fs::chown(&sock, None, Some(gid)) {
                log(&format!("socket : groupe wheel non appliqué ({})", e));
            }
        }
        None => log("socket : groupe wheel introuvable, accès root uniquement"),
    }
    for conn in listener.incoming() {
        let Ok(mut stream) = conn else { continue };
        // Une commande de 256 octets au plus, reçue en 2 s au total (audit v0.95 : un client au
        // compte-gouttes bloquait le socket et faisait grossir la mémoire du démon).
        if let Some(line) = smokyd::socket::lire_requete(&stream, smokyd::socket::TAILLE_MAX, smokyd::socket::DELAI) {
            let reply = handle(&line, &root, &shared, &wake);
            let _ = stream.set_write_timeout(Some(Duration::from_secs(2)));
            let _ = writeln!(stream, "{}", reply);
        }
    }
}

/// Démarrage : mode graphique et limite de charge, avant l'écran de connexion.
fn boot(root: &Path) {
    let s = Settings::load(&settings_path());
    // Le pilote ASUS peut arriver un peu après nous : on l'attend jusqu'à 15 s.
    let t0 = Instant::now();
    while asus::attr_path(root, "dgpu_disable").is_none() && t0.elapsed() < Duration::from_secs(15) {
        sleep(Duration::from_millis(250));
    }
    let mut lines = vec![format!("smokyd boot {}", env!("CARGO_PKG_VERSION"))];

    let target = s.gpu.or_else(|| asus::boot_sanity(root));
    if let Some(t) = target {
        if asus::boot_sanity(root).is_some() && s.gpu == Some(GpuMode::Xg) {
            lines.push("XG Mobile débranché pendant l'arrêt".into());
        }
        let ecran = asus::ecran_transition(asus::current_gpu(root), t, asus::read_flag(root, "egpu_connected"));
        if let Some(statut) = ecran {
            // sans Plymouth (démarrage en mode texte), la commande échoue sans conséquence
            run("plymouth", &["update", &format!("--status={}", statut)]);
        }
        let t1 = Instant::now();
        let (log_lines, got) = asus::apply_gpu_at_boot(root, t);
        asus::noter_mux_en_attente(root, &run_dir(), t, got);
        if ecran.is_some() {
            run("plymouth", &["update", "--status=smoky-fin"]);
        }
        lines.extend(log_lines);
        lines.push(format!(
            "mode graphique : {} (en {:.1} s, attente du pilote ASUS {:.1} s)",
            got.map(|g| g.label()).unwrap_or("inconnu"),
            t1.elapsed().as_secs_f32(),
            t1.duration_since(t0).as_secs_f32()
        ));
    } else {
        lines.push("aucun changement de mode graphique demandé".into());
    }

    if let Some(c) = s.charge {
        match asus::set_charge_limit(root, c) {
            Ok(()) => lines.push(format!("limite de charge : {} %", c)),
            // si tôt, la batterie n'a souvent pas encore son pilote (24 déc.) : la boucle de smokyd pose la limite dès qu'il est là
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                lines.push(format!("limite de charge : batterie pas encore prête, {} % posés par smokyd ensuite", c))
            }
            Err(e) => lines.push(format!("limite de charge : {}", e)),
        }
    }

    for l in &lines {
        log(l);
    }
    let dir = run_dir();
    let _ = fs::create_dir_all(&dir);
    let _ = fs::write(dir.join("boot.log"), lines.join("\n") + "\n");
}

/// Régulateur thermique et son journal : une ligne au début et une à la fin, au plus toutes les 5 min.
struct Chaleur {
    th: smokyd::regul::Thermique,
    /// limite en cours au relevé d'avant
    suivait: bool,
    depuis: Option<f64>,
    min_w: u32,
    dit: Option<f64>,
    erreur_dite: bool,
}

impl Chaleur {
    fn nouvelle(root: &Path, run: &Path) -> Chaleur {
        Chaleur { th: smokyd::regul::Thermique::nouveau(root, run), suivait: false, depuis: None, min_w: 0, dit: None,
                  erreur_dite: false }
    }

    fn pas(&mut self, temp_max: Option<f32>, t: f64) {
        match self.th.pas(temp_max, t) {
            Ok(Some(w)) => {
                self.erreur_dite = false;
                if self.depuis.is_none() {
                    self.depuis = Some(t);
                    self.min_w = w;
                    if self.dit.map_or(true, |d| t - d > 300.0) {
                        self.dit = Some(t);
                        log(&format!("processeur à {:.0} °C : puissance limitée à {} W pour tenir {:.0} °C",
                                     self.th.temperature().unwrap_or(0.0), w, temp_max.unwrap_or(0.0)));
                    }
                }
                self.min_w = self.min_w.min(w);
            }
            Ok(None) => {
                self.erreur_dite = false;
                if let Some(d) = self.depuis.take().filter(|d| self.dit == Some(*d)) {
                    log(&format!("processeur : limite d'usine rendue après {:.0} s (au plus bas : {} W)", t - d, self.min_w));
                }
            }
            Err(e) => {
                if !self.erreur_dite {
                    log(&format!("régulateur thermique : {} ; nouvel essai au prochain relevé", e));
                    self.erreur_dite = true;
                }
            }
        }
    }
}

/// « smokyd rendre », lancé par systemd après chaque arrêt de smokyd, plantage compris : sans démon, plus personne ne
/// remonterait une limite thermique, et le processeur resterait bridé jusqu'au redémarrage du PC.
fn rendre(root: &Path) {
    let dir = run_dir();
    if let Err(e) = smokyd::regul::Thermique::nouveau(root, &dir).pas(None, 0.0) {
        log(&format!("limite courte (PL2) d'usine non rendue : {}", e));
    }
    let avant = dir.join("pl1_avant");
    if let Some(w) = fs::read_to_string(&avant).ok().and_then(|t| t.trim().parse::<u32>().ok()).filter(|w| *w > 0) {
        match smokyd::set_rapl_pl1(root, w) {
            Ok(()) => drop(fs::remove_file(&avant)),
            Err(e) => log(&format!("limite longue (PL1) d'usine non rendue : {}", e)),
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let sys = Sys::from_env();
    let root = sys.root().to_path_buf();

    if args.first().map(|s| s.as_str()) == Some("boot") {
        boot(&root);
        return;
    }
    if args.first().map(|s| s.as_str()) == Some("rendre") {
        rendre(&root);
        return;
    }
    if args.first().map(|s| s.as_str()) == Some("gpu-chaud") {
        // un seul mode : un argument absent ou autre ne doit rien faire
        if args.get(1).and_then(|a| GpuMode::parse(a)) != Some(GpuMode::Standard) {
            log("usage : smokyd gpu-chaud standard");
            std::process::exit(2);
        }
        let durable = std::env::var("SMOKY_GPU_CHAUD_JOURNAL").unwrap_or_else(|_| gpu_chaud::JOURNAL.to_string());
        let machine = gpu_chaud::Reelle { delai: gpu_chaud::DELAI_ECRITURE };
        let r = gpu_chaud::basculer(&root, &run_dir(), Path::new(&durable), &machine);
        std::process::exit(if r.is_ok() { 0 } else { 1 });
    }

    let once = args.iter().any(|a| a == "--once");
    let conf = Config::load(&std::env::var("SMOKY_CONF").unwrap_or_else(|_| CONF_FILE.to_string()));
    let dir = run_dir();
    if let Err(e) = fs::create_dir_all(&dir) {
        log(&format!("impossible de créer {} : {}", dir.display(), e));
    }

    let settings = Settings::load(&settings_path());
    let shared = Arc::new(Mutex::new(Shared { settings, state_json: String::new(), mode: Mode::Secteur, veille: None }));
    let wake = Arc::new(Reveil::new());

    if !once {
        log(&format!(
            "smokyd {} démarré (toutes les {} s, profils {})",
            env!("CARGO_PKG_VERSION"),
            conf.poll_secs,
            if conf.apply_profiles { "appliqués" } else { "observés seulement" }
        ));
        let (sock, r, sh, w) = (dir.join("control.sock"), root.clone(), shared.clone(), wake.clone());
        std::thread::spawn(move || serve(sock, r, sh, w));
    }

    let mut last_mode: Option<Mode> = None;
    let mut last_fans: Option<FanPreset> = None;
    // Ventilateurs : dernier réglage refusé, et courbe déjà trouvée coupée au relevé d'avant (dit une seule fois)
    let mut fans_echec = false;
    let mut fans_perdue_prec = false;
    let mut last_hint = Hint::Rien;
    let mut charge_warned = false;
    let t_depart = Instant::now();
    // PL1 trouvée juste avant que SMOKY ne la change, gardée dans /run (tmpfs : oubliée au redémarrage,
    // comme le réglage lui-même). On la rend une seule fois en quittant un mode réglé ; les modes « usine »
    // ne réaffirment rien (le micrologiciel peut avoir sa propre valeur sur batterie : on n'y touche pas).
    let avant_path = dir.join("pl1_avant");
    let mut pl1_avant: Option<u32> = fs::read_to_string(&avant_path).ok().and_then(|t| t.trim().parse().ok()).filter(|w| *w > 0);
    // Dernière PL1 posée par ce smokyd ; une autre valeur vient du micrologiciel
    let mut pl1_posee: Option<u32> = None;
    let mut pl1_echec_signale = false;
    let mut rapl_prec: Option<(u64, f64)> = None;
    let mut chaleur = Chaleur::nouvelle(&root, &dir);
    // RTX 3050 Ti : limite relevée par SMOKY (gardée dans /run comme la PL1 : rendue après un redémarrage de smokyd)
    let rtx_path = dir.join("rtx_relevee");
    let mut rtx_relevee = rtx_path.exists();
    let mut rtx_prec: Option<String> = None;
    let mut rtx_eveil_prec = false;
    // v1.11 : refus du pilote (mode GPU Standard) gardé dans /run jusqu'au redémarrage : plus aucun essai, donc plus
    // aucun appel à nvidia-smi qui garderait la carte éveillée pour rien.
    let refus_path = dir.join("rtx_refusee");
    let mut rtx_refusee = refus_path.exists();
    let mut ac_prec: Option<bool> = None;
    let (mut suivi_ac, mut suivi_xg, mut suivi_egpu) = (Suivi::default(), Suivi::default(), Suivi::default());
    let mut beast_relache = false;
    // Le niveau choisi dans Helper est rendu quand la LED apparaît (au démarrage sur le Z13, où elle ne part jamais).
    // None : premier relevé de ce smokyd.
    let mut clavier_present: Option<bool> = None;
    let mut publie = smokyd::repos::Publie::default();
    let mut detecteur = smokyd::jeu::Detecteur::nouveau(&root);
    let mut partie = smokyd::jeu::Partie::default();
    let mut nom_prec: Option<String> = None;
    let mut mat_prec: Option<Mode> = None;
    let mut profil_mis: Option<&str> = None;
    // Réglage « jeu » permis au relevé d'avant ; laissé de côté pour cette partie (profil d'énergie choisi à la main)
    let (mut permis_prec, mut jeu_refuse) = (false, false);
    let mut dort_prec = false;
    let mut lents = Lents::default();

    loop {
        // un réglage demandé il y a peu peut encore s'appliquer (bascule de carte) : tout est relu pendant une minute
        let mut snap = sys.snapshot_avec(&mut lents, wake.recente(Duration::from_secs(60)));
        // Une lecture ratée n'est pas un débranchement : la dernière valeur connue tient quelques relevés.
        let ac = suivi_ac.suivre(snap.ac_lu);
        snap.on_ac = ac.unwrap_or(snap.on_ac);
        snap.egpu_connected = suivi_xg.suivre(snap.egpu_connected);
        snap.egpu_enabled = suivi_egpu.suivre(snap.egpu_enabled);
        // Puissance du processeur entre ce relevé et le précédent (RAPL, lisible par root seulement)
        let t = t_depart.elapsed().as_secs_f64();
        if let Some(uj) = snap.cpu_energy_uj {
            if let Some((p_uj, p_t)) = rapl_prec {
                snap.cpu_watts = smokyd::rapl_watts(p_uj, p_t, uj, t, snap.cpu_energy_range_uj);
            }
            rapl_prec = Some((uj, t));
        }
        // v1.12 : un BEAST choisi ne suit pas sur batterie (mesuré : 24 %, 28 W, ≈ 31 min restantes, PL1 60 W).
        {
            let mut g = shared.lock().unwrap();
            if conf.apply_profiles && !once && ac.is_some() && smokyd::relacher_beast(g.settings.profile, &snap, ac_prec) {
                g.settings.profile = None;
                if let Err(e) = g.settings.save(&settings_path()) {
                    log(&format!("enregistrement de {} impossible : {}", settings_path().display(), e));
                }
                log(&format!("BEAST choisi mais {} sans XG Mobile : retour au mode automatique pour l'autonomie",
                             if ac_prec.is_none() { "démarrage sur batterie" } else { "chargeur débranché" }));
                beast_relache = true;
            }
            if snap.on_ac || g.settings.profile.is_some() {
                beast_relache = false; // rebranché, ou un mode choisi ensuite : l'avis n'a plus lieu d'être
            }
        }
        ac_prec = ac.or(ac_prec);
        let settings = shared.lock().unwrap().settings.clone();
        let mode = settings.profile.unwrap_or_else(|| decide(&snap));
        let forced = settings.profile.is_some();
        let h = match hint(&snap) {
            Hint::Rien if beast_relache => Hint::BeastRelache,
            autre => autre,
        };

        // Jeu (v1.18). `mode` ne change pas : BEAST ferait changer le fond, le thème de la barre et la notification en plein
        // lancement. Seul le matériel suit : profil d'énergie et ventilateurs de BEAST, PL1 propre au jeu.
        let vu = if conf.jeu_auto { detecteur.voir() } else { None };
        let jeu_vu = vu.is_some();
        let nom_jeu = if once { vu } else { partie.suivre(vu, Instant::now()).map(str::to_string) };
        let permis = smokyd::reglage_jeu(nom_jeu.is_some(), settings.profile, mode, &conf);
        if permis && !permis_prec {
            // un changement de mode au même moment est plus récent que ce choix-là
            let choisi = if last_mode == Some(mode) && !once { profil_a_la_main(profil_mis) } else { None };
            if let Some(p) = &choisi {
                log(&format!("profil d'énergie {} choisi à la main : gardé, pas de réglage « jeu » pour cette partie", p));
            }
            jeu_refuse = choisi.is_some();
        }
        permis_prec = permis;
        let en_jeu = permis && !jeu_refuse;
        // v1.28 : trois veilles en BEAST mesurées à 7-8 % de veille matérielle, contre 99-100 % en SECTEUR et SILENT. Le mode
        // affiché, le choix de l'utilisateur et le XG Mobile ne bougent pas : seulement profil d'énergie, ventilateurs, PL1.
        let annonce = {
            let mut g = shared.lock().unwrap();
            if g.veille.is_some_and(|(t, _)| t.elapsed() > VEILLE_MAX) {
                g.veille = None;
            }
            g.veille.is_some()
        };
        let dort = annonce && conf.veille_calme;
        let materiel = match if en_jeu { Mode::Beast } else { mode } {
            Mode::Beast if dort => Mode::Secteur,
            m => m,
        };
        if dort != dort_prec && (en_jeu || mode == Mode::Beast) {
            log(if dort { "veille : réglages de SECTEUR jusqu'au réveil" } else { "réveil : réglages de BEAST remis" });
        }
        dort_prec = dort;
        if nom_jeu != nom_prec {
            match &nom_jeu {
                Some(n) => log(&format!("jeu : {} ({})", n, if en_jeu {
                    "performances et ventilateurs de BEAST"
                } else {
                    "réglages du mode gardés"
                })),
                None => log("jeu terminé"),
            }
            nom_prec = nom_jeu.clone();
        }

        let mode_changed = last_mode != Some(mode);
        let materiel_change = mat_prec != Some(materiel);
        if mode_changed {
            log(&format!(
                "mode {} → {}{}",
                last_mode.map(|m| m.name()).unwrap_or("(démarrage)"),
                mode.name(),
                if forced { " (choisi dans SMOKY Helper)" } else { "" }
            ));
            last_mode = Some(mode);
        }
        if materiel_change {
            if conf.apply_profiles && !once {
                // fin du réglage « jeu », même mode : un profil choisi à la main pendant la partie reste
                match if mode_changed { None } else { profil_a_la_main(profil_mis) } {
                    Some(p) => log(&format!("profil d'énergie {} choisi à la main : gardé", p)),
                    None => profil_mis = apply_profile(materiel),
                }
            }
            shared.lock().unwrap().mode = materiel;
            mat_prec = Some(materiel);
        }
        // Le noyau remet la courbe d'usine à chaque changement de profil : on réapplique la nôtre.
        // « auto » = courbes SMOKY du mode (v0.87) ; « usine » laisse celle d'ASUS.
        if !once && (materiel_change || last_fans != Some(settings.fans)) {
            let was_custom = last_fans.is_some_and(|f| f != FanPreset::Usine);
            if settings.fans != FanPreset::Usine || was_custom {
                if materiel_change {
                    sleep(Duration::from_millis(500));
                }
                fans_echec = !apply_fans(&root, settings.fans, materiel, false);
            }
            last_fans = Some(settings.fans);
        } else if !once {
            // Courbe coupée par un changement de profil venu d'ailleurs, pilote arrivé après smokyd ou écriture refusée :
            // remise au relevé suivant, sous le verrou pour ne pas croiser une commande « ventilos ».
            let g = shared.lock().unwrap();
            let perdue = asus::courbe_perdue(&root, g.settings.fans);
            if perdue || fans_echec {
                let muet = fans_echec || fans_perdue_prec;
                if !muet {
                    log("ventilateurs : courbe d'usine trouvée (profil d'énergie changé hors de SMOKY ?), courbe SMOKY remise");
                }
                fans_echec = !apply_fans(&root, g.settings.fans, materiel, muet);
            }
            fans_perdue_prec = perdue;
        }
        if h != last_hint {
            if h != Hint::Rien {
                log(h.message());
            }
            last_hint = h;
        }
        // Limite de charge : le micrologiciel ASUS la remet parfois à 100 % (démarrage trop tôt pour le
        // pilote de batterie, veille, coupure). On la réaffirme dès qu'elle diffère du choix enregistré.
        let mut charge_lue = smokyd::asus::charge_limit(&root);
        if !once {
            if let Some(c) = settings.charge {
                if let Some(cur) = charge_lue {
                    if cur != c {
                        match smokyd::asus::set_charge_limit(&root, c) {
                            Ok(()) => {
                                log(&format!("limite de charge remise à {} % (trouvée à {} %)", c, cur));
                                charge_lue = Some(c);
                            }
                            Err(e) => {
                                if !charge_warned {
                                    log(&format!("limite de charge : impossible de remettre {} % : {}", c, e));
                                    charge_warned = true;
                                }
                            }
                        }
                    }
                }
            }
        }

        // Limite longue du processeur selon le mode (réaffirmée : le micrologiciel la remet parfois)
        let pl1_mode = if dort { conf.pl1(materiel) } else if en_jeu { conf.pl1_jeu } else { conf.pl1(mode) };
        // Régulateur thermique (v1.22) : la PL1 descend avec la PL2, jamais au-dessus de celle du mode
        let temp_max = smokyd::regul::temp_max(mode, conf.temp_max).filter(|_| conf.apply_profiles);
        if !once {
            chaleur.pas(temp_max, t_depart.elapsed().as_secs_f64());
        }
        let limite_chaleur = chaleur.th.limite();
        let pl1_voulue = smokyd::regul::pl1_effective(pl1_mode, limite_chaleur, pl1_avant.or(snap.cpu_pl1_w));
        if conf.apply_profiles && !once && snap.cpu_pl1_w.is_some() {
            let (cible, rendre) = match (pl1_voulue, pl1_avant) {
                (Some(w), _) => (Some(w), false),
                // le micrologiciel a déjà mis la sienne (chargeur débranché) : gardée, comme pour la PL2
                (None, Some(w)) => (if pl1_posee.is_some_and(|p| snap.cpu_pl1_w != Some(p)) { snap.cpu_pl1_w } else { Some(w) }, true),
                (None, None) => (None, false),
            };
            if let Some(cible) = cible.filter(|c| snap.cpu_pl1_w != Some(*c)) {
                if !rendre && pl1_avant.is_none() {
                    pl1_avant = snap.cpu_pl1_w;
                    let _ = write_atomic(&avant_path, &format!("{}\n", snap.cpu_pl1_w.unwrap_or(0)));
                }
                let ecrit = smokyd::set_rapl_pl1(&root, cible);
                if ecrit.is_ok() {
                    pl1_posee = Some(cible);
                }
                match ecrit {
                    // suivi de la température : dit une fois par le régulateur, pas à chaque watt
                    Ok(()) if chaleur.suivait || limite_chaleur.is_some() => {
                        snap.cpu_pl1_w = Some(cible);
                        pl1_echec_signale = false;
                    }
                    Ok(()) => {
                        log(&format!(
                            "limite processeur (PL1) : {} W en {}{} (trouvée à {} W)",
                            cible,
                            if en_jeu { "jeu" } else { mode.name() },
                            if rendre { ", valeur d'avant SMOKY rendue" } else { "" },
                            snap.cpu_pl1_w.unwrap_or(0)
                        ));
                        snap.cpu_pl1_w = Some(cible);
                        pl1_echec_signale = false;
                    }
                    Err(e) => {
                        if !pl1_echec_signale {
                            log(&format!("limite processeur (PL1) : impossible de régler {} W : {}", cible, e));
                            pl1_echec_signale = true;
                        }
                    }
                }
            }
            if rendre && snap.cpu_pl1_w == cible {
                (pl1_avant, pl1_posee) = (None, None);
                let _ = fs::remove_file(&avant_path);
            }
        }
        chaleur.suivait = limite_chaleur.is_some();
        if annonce {
            if let Some(v) = shared.lock().unwrap().veille.as_mut() {
                v.1 = true; // « smokyctl veille avant » attendait ceci
            }
        }

        // RTX 3050 Ti interne : limite maximale en BEAST, celle d'usine ailleurs (v1.04). sysfs seulement à chaque
        // relevé ; nvidia-smi seulement si elle est déjà éveillée, à un changement de mode, quand elle apparaît ou
        // quand elle se réveille (v1.08 : sa veille profonde la remet à la limite d'usine, mesuré sur le Z13).
        if conf.apply_profiles && !once {
            let slot = smokyd::gpu::rtx_interne(&root);
            let apparue = slot.is_some() && slot != rtx_prec;
            let eveil = slot.as_deref().is_some_and(|s| smokyd::gpu::eveillee(&root, s));
            let reveillee = eveil && !rtx_eveil_prec;
            rtx_eveil_prec = eveil;
            match &slot {
                Some(_) if !eveil => rtx_relevee = false, // endormie : elle repartira avec sa limite d'usine
                Some(s) if !rtx_refusee
                    && smokyd::gpu::faut_regarder(mode, conf.rtx_max_beast, mode_changed || apparue || reveillee,
                                                  rtx_relevee) =>
                {
                    match regler_rtx(s, mode, conf.rtx_max_beast, rtx_relevee) {
                        Reglage::Fait(r) => rtx_relevee = r,
                        Reglage::Refuse(pourquoi) => {
                            log(&format!("RTX 3050 Ti : {} ; limite d'usine gardée, plus d'essai avant le prochain \
                                          démarrage (en mode GPU Standard, le pilote ne permet pas de la changer)",
                                         pourquoi));
                            let _ = write_atomic(&refus_path, &format!("{}\n", pourquoi));
                            rtx_refusee = true;
                            rtx_relevee = false;
                        }
                    }
                }
                Some(_) => {}
                None => rtx_relevee = false, // carte retirée ou coupée : elle repartira avec sa limite d'usine
            }
            if rtx_relevee != rtx_path.exists() {
                let _ = if rtx_relevee { write_atomic(&rtx_path, "1\n") } else { fs::remove_file(&rtx_path) };
            }
            rtx_prec = slot;
        }

        let mut clavier_lu = clavier::lire(&root);
        if !once {
            if let Some(n) = clavier::a_reappliquer(settings.clavier, clavier_present == Some(true), clavier_lu.as_ref()) {
                match clavier::regler(&root, n) {
                    Ok(()) => {
                        log(&format!("rétroéclairage du clavier : niveau {} rendu (clavier {})", n,
                                     if clavier_present.is_none() { "trouvé au démarrage" } else { "réapparu" }));
                        clavier_lu = clavier::lire(&root);
                    }
                    Err(e) => log(&format!("rétroéclairage du clavier : niveau {} impossible : {}", n, e)),
                }
            }
        }
        clavier_present = Some(clavier_lu.is_some());

        // SILENT au repos (autonomie) : relevé complet espacé, état écrit seulement s'il a changé. Tout ce qui est encore
        // à régler ou à réessayer (ventilateurs, PL1, limite de charge) garde la cadence normale.
        let en_attente = fans_echec
            || fans_perdue_prec
            || pl1_avant.is_some()
            || chaleur.th.en_attente()
            || rtx_relevee
            || (conf.apply_profiles && pl1_voulue.is_some())
            || partie.en_attente()
            || settings.charge.is_some_and(|c| charge_lue.is_some_and(|l| l != c))
            || h != Hint::Rien;
        let repos = !once && smokyd::repos::au_repos(&snap, mode, en_attente);

        let mut json = state_json(&snap, mode, forced, h, now());
        let hw = HelperHw::read(&root, &snap, charge_lue, clavier_lu);
        let helper = helper_json(&hw, &settings);
        let jeu_json = smokyd::jeu::json(nom_jeu.as_deref());
        let exact = state_json(&smokyd::repos::Publie::sans_mesures(&snap), mode, forced, h, 0) + &helper + &jeu_json;
        if json.ends_with("}\n") {
            json.truncate(json.len() - 2);
            json.push_str(&format!(",\"thermal_limit_w\":{},\"game\":{},\"helper\":{}}}\n",
                                   limite_chaleur.map_or("null".to_string(), |w| w.to_string()), jeu_json, helper));
        }
        let env = state_env(&snap, mode, forced, h)
            + &helper_env(&hw, &settings)
            + &format!("GAME={}\nGAME_BOOST={}\nTHERMAL_LIMIT_W={}\n", nom_jeu.is_some() as u8, en_jeu as u8,
                       limite_chaleur.map(|w| w.to_string()).unwrap_or_default());
        shared.lock().unwrap().state_json = json.clone();
        if publie.a_ecrire(&snap, exact, repos) {
            if let Err(e) = write_atomic(&dir.join("state.json"), &json).and_then(|_| write_atomic(&dir.join("state.env"), &env)) {
                log(&format!("écriture de l'état impossible : {}", e));
                publie = smokyd::repos::Publie::default(); // réessayé au relevé suivant
            }
        }

        if once {
            print!("{}", json);
            break;
        }
        // Attente jusqu'au prochain relevé, écourtée par une commande de SMOKY Helper (prise en compte tout
        // de suite) ; aucun réveil du processeur entre les deux (avant v0.95 : un toutes les 200 ms).
        let pas = Duration::from_secs(conf.poll_secs);
        if repos {
            smokyd::repos::attendre(&sys, &wake, settings.fans, pas, || conf.jeu_auto && detecteur.voir().is_some() != jeu_vu);
        } else {
            // Processeur chaud ou limite en cours : un pas de régulation par seconde (une température et un compteur lus) ;
            // au frais, rien de plus qu'avant. Jamais en SILENT.
            let fin = Instant::now() + pas;
            while !wake.attendre(if temp_max.is_some() && chaleur.th.de_pres() { pas.min(Duration::from_secs(1)) } else { pas }
                                     .min(fin.saturating_duration_since(Instant::now())))
                && fin > Instant::now() + Duration::from_millis(100)
            {
                chaleur.pas(temp_max, t_depart.elapsed().as_secs_f64());
            }
        }
    }
}
