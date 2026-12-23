//! Moteur matériel ASUS de SMOKY OS (remplace asusctl et supergfxctl).
//!
//! Comme G-Helper sous Windows, on parle directement au firmware, ici par les fichiers du noyau :
//! - noyaux récents : /sys/class/firmware-attributes/asus-armoury/attributes/<nom>/current_value
//! - noyaux plus anciens : /sys/devices/platform/asus-nb-wmi/<nom>
//! - ventilateurs : capteur hwmon « asus_custom_fan_curve » (pwm1 = CPU, pwm2 = GPU, 8 points)
//! - limite de charge : /sys/class/power_supply/BAT*/charge_control_end_threshold
//!
//! Règle de sécurité : ce module ne change JAMAIS le mode de la carte graphique pendant une session.
//! Le choix est enregistré, puis appliqué au démarrage suivant, avant l'affichage graphique,
//! après avoir détaché la carte NVIDIA du pilote (comme le faisait supergfxd).
//! Seule exception, sur demande explicite : Éco → Standard (gpu_chaud.rs), qui ajoute une carte sans en retirer.

use crate::Mode;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::thread::sleep;
use std::time::Duration;

const ARMOURY: &str = "sys/class/firmware-attributes/asus-armoury/attributes";
const LEGACY: [&str; 2] = ["sys/devices/platform/asus-nb-wmi", "sys/bus/platform/devices/asus-nb-wmi"];

fn at(root: &Path, rel: &str) -> PathBuf {
    root.join(rel.trim_start_matches('/'))
}

fn read_trim(p: &Path) -> Option<String> {
    fs::read_to_string(p).ok().map(|s| s.trim().to_string())
}

/// Chemin du fichier qui porte la valeur d'un réglage ASUS, s'il existe sur ce noyau.
pub fn attr_path(root: &Path, name: &str) -> Option<PathBuf> {
    let armoury = at(root, ARMOURY).join(name).join("current_value");
    if armoury.exists() {
        return Some(armoury);
    }
    LEGACY.iter().map(|d| at(root, d).join(name)).find(|p| p.exists())
}

pub fn read_attr(root: &Path, name: &str) -> Option<String> {
    read_trim(&attr_path(root, name)?)
}

/// Interrupteur du firmware : « 1 », « 0 », ou None si la valeur est absente, vide ou absurde (jamais « non »).
pub fn read_flag(root: &Path, name: &str) -> Option<bool> {
    match read_attr(root, name)?.as_str() {
        "1" => Some(true),
        "0" => Some(false),
        _ => None,
    }
}

pub fn write_attr(root: &Path, name: &str, value: &str) -> io::Result<()> {
    let p = attr_path(root, name)
        .ok_or_else(|| io::Error::new(io::ErrorKind::NotFound, format!("réglage ASUS {} absent", name)))?;
    fs::write(&p, value)
}

// ---------------------------------------------------------------- Carte graphique

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GpuMode {
    /// RTX 3050 Ti coupée : autonomie maximale.
    Eco,
    /// RTX 3050 Ti disponible à la demande (hybride).
    Standard,
    /// Écran branché directement sur la NVIDIA (MUX), si le PC en a un.
    Ultimate,
    /// RTX 3080 du XG Mobile.
    Xg,
}

impl GpuMode {
    pub fn name(self) -> &'static str {
        match self {
            GpuMode::Eco => "eco",
            GpuMode::Standard => "standard",
            GpuMode::Ultimate => "ultimate",
            GpuMode::Xg => "xg",
        }
    }
    pub fn label(self) -> &'static str {
        match self {
            GpuMode::Eco => "Éco",
            GpuMode::Standard => "Standard",
            GpuMode::Ultimate => "Ultimate",
            GpuMode::Xg => "XG Mobile",
        }
    }
    pub fn parse(s: &str) -> Option<GpuMode> {
        match s.trim().to_ascii_lowercase().as_str() {
            "eco" | "éco" | "integrated" => Some(GpuMode::Eco),
            "standard" | "hybride" | "hybrid" => Some(GpuMode::Standard),
            "ultimate" => Some(GpuMode::Ultimate),
            "xg" | "beast" | "egpu" => Some(GpuMode::Xg),
            _ => None,
        }
    }
}

/// Mode graphique actuel, déduit des réglages du firmware.
pub fn current_gpu(root: &Path) -> Option<GpuMode> {
    if read_flag(root, "egpu_enable") == Some(true) {
        return Some(GpuMode::Xg);
    }
    if read_attr(root, "gpu_mux_mode").as_deref() == Some("0") {
        return Some(GpuMode::Ultimate);
    }
    match read_flag(root, "dgpu_disable") {
        Some(true) => Some(GpuMode::Eco),
        Some(false) => Some(GpuMode::Standard),
        None => None,
    }
}

/// Modes possibles sur cette machine (Ultimate seulement s'il y a un MUX, XG si le firmware le gère).
pub fn supported_gpu(root: &Path) -> Vec<GpuMode> {
    let mut v = Vec::new();
    if attr_path(root, "dgpu_disable").is_some() {
        v.push(GpuMode::Eco);
        v.push(GpuMode::Standard);
    }
    if attr_path(root, "gpu_mux_mode").is_some() {
        v.push(GpuMode::Ultimate);
    }
    if attr_path(root, "egpu_enable").is_some() {
        v.push(GpuMode::Xg);
    }
    v
}

/// Détache du pilote toutes les cartes NVIDIA (vendeur 0x10de) en les retirant du bus PCI.
/// Fait au démarrage, quand aucune application ne les utilise encore.
fn remove_nvidia(root: &Path, log: &mut Vec<String>) {
    let bus = at(root, "sys/bus/pci/devices");
    let mut entries: Vec<PathBuf> = fs::read_dir(&bus)
        .map(|it| it.filter_map(|e| e.ok().map(|e| e.path())).collect())
        .unwrap_or_default();
    entries.sort();
    for dev in entries {
        if read_trim(&dev.join("vendor")).as_deref() == Some("0x10de") {
            let name = dev.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
            match fs::write(dev.join("remove"), "1") {
                Ok(()) => log.push(format!("carte NVIDIA {} retirée du bus", name)),
                Err(e) => log.push(format!("retrait de {} impossible : {}", name, e)),
            }
        }
    }
}

fn rescan_pci(root: &Path, log: &mut Vec<String>) {
    if let Err(e) = fs::write(at(root, "sys/bus/pci/rescan"), "1") {
        log.push(format!("nouvelle détection PCI impossible : {}", e));
    }
}

fn set_checked(root: &Path, name: &str, value: &str, log: &mut Vec<String>) -> bool {
    if read_attr(root, name).as_deref() == Some(value) {
        return true;
    }
    match write_attr(root, name, value) {
        Ok(()) => {
            log.push(format!("{} = {}", name, value));
            true
        }
        Err(e) => {
            log.push(format!("ÉCHEC {} = {} : {}", name, value, e));
            false
        }
    }
}

/// Applique un mode graphique. À appeler UNIQUEMENT au démarrage, avant l'écran de connexion.
/// Renvoie le journal des actions et le mode réellement obtenu.
/// Écran de démarrage pendant un changement de carte lent (le passage en BEAST prend ~25 s) :
/// statut envoyé à Plymouth (`plymouth update --status=…`), que le thème SMOKY affiche en image.
pub fn ecran_transition(now: Option<GpuMode>, target: GpuMode, xg_branche: Option<bool>) -> Option<&'static str> {
    if target == GpuMode::Xg && xg_branche != Some(false) && now != Some(GpuMode::Xg) {
        Some("smoky-rtx")
    } else if now == Some(GpuMode::Xg) && target != GpuMode::Xg {
        Some("smoky-eco")
    } else {
        None
    }
}

pub fn apply_gpu_at_boot(root: &Path, target: GpuMode) -> (Vec<String>, Option<GpuMode>) {
    let mut log = Vec::new();
    let mut target = target;

    if target == GpuMode::Xg && read_flag(root, "egpu_connected") == Some(false) {
        log.push("XG Mobile demandé mais non branché : mode Standard à la place".to_string());
        target = GpuMode::Standard;
    }
    if target == GpuMode::Ultimate && attr_path(root, "gpu_mux_mode").is_none() {
        log.push("pas de MUX sur ce PC : mode Standard à la place".to_string());
        target = GpuMode::Standard;
    }

    let now = current_gpu(root);
    if now == Some(target) {
        log.push(format!("mode graphique déjà {}", target.label()));
        return (log, now);
    }

    // Changement d'état de cartes : on retire d'abord les cartes NVIDIA du bus.
    remove_nvidia(root, &mut log);

    let mux = attr_path(root, "gpu_mux_mode").is_some();
    let ok = match target {
        GpuMode::Xg => {
            (!mux || set_checked(root, "gpu_mux_mode", "1", &mut log))
                && set_checked(root, "egpu_enable", "1", &mut log)
        }
        GpuMode::Eco => {
            (attr_path(root, "egpu_enable").is_none() || set_checked(root, "egpu_enable", "0", &mut log))
                && (!mux || set_checked(root, "gpu_mux_mode", "1", &mut log))
                && set_checked(root, "dgpu_disable", "1", &mut log)
        }
        GpuMode::Standard => {
            (attr_path(root, "egpu_enable").is_none() || set_checked(root, "egpu_enable", "0", &mut log))
                && (!mux || set_checked(root, "gpu_mux_mode", "1", &mut log))
                && set_checked(root, "dgpu_disable", "0", &mut log)
        }
        GpuMode::Ultimate => {
            (attr_path(root, "egpu_enable").is_none() || set_checked(root, "egpu_enable", "0", &mut log))
                && set_checked(root, "dgpu_disable", "0", &mut log)
                && set_checked(root, "gpu_mux_mode", "0", &mut log)
        }
    };
    if target == GpuMode::Ultimate && ok {
        log.push("MUX changé : le firmware demande un redémarrage de plus".to_string());
    }

    // Les cartes disponibles réapparaissent et reçoivent leur pilote.
    sleep(Duration::from_millis(300));
    rescan_pci(root, &mut log);

    (log, current_gpu(root))
}

/// Repère (dans /run/smoky, effacé au redémarrage) : un passage du MUX en Ultimate a été écrit au démarrage et
/// n'agira qu'au redémarrage suivant. `gpu_mux_mode` se lit à sa valeur ACTIVE, pas à celle en attente (mesuré
/// sur le Z13 le 20 déc. : écrit à 0 à 17:45, relu à 1 ensuite).
pub const MUX_EN_ATTENTE: &str = "mux-ultimate-en-attente";

/// Après `apply_gpu_at_boot` : note le passage en Ultimate qui attend le prochain redémarrage.
pub fn noter_mux_en_attente(root: &Path, run_dir: &Path, cible: GpuMode, obtenu: Option<GpuMode>) {
    if cible == GpuMode::Ultimate && obtenu != Some(GpuMode::Ultimate) && attr_path(root, "gpu_mux_mode").is_some() {
        let _ = fs::create_dir_all(run_dir);
        let _ = fs::write(run_dir.join(MUX_EN_ATTENTE), "0\n");
    }
}

/// Choix d'un autre mode qu'Ultimate alors qu'un passage en Ultimate attend le redémarrage : on l'annule tout
/// de suite (MUX remis sur l'écran intégré), sinon le firmware passerait quand même en Ultimate au prochain
/// démarrage, contre le choix de l'utilisateur (vu le 20 déc. : Ultimate demandé à 17:45, Standard à 17:57).
pub fn annuler_mux_en_attente(root: &Path, run_dir: &Path, cible: GpuMode) -> Option<String> {
    let repere = run_dir.join(MUX_EN_ATTENTE);
    if cible == GpuMode::Ultimate || !repere.exists() {
        return None;
    }
    let r = match write_attr(root, "gpu_mux_mode", "1") {
        Ok(()) => "passage en Ultimate annulé (MUX remis sur l'écran intégré)".to_string(),
        Err(e) => format!("annulation du passage en Ultimate impossible : {}", e),
    };
    let _ = fs::remove_file(repere);
    Some(r)
}

/// Sécurité au démarrage : eGPU encore activé alors que le XG Mobile est débranché → Standard.
pub fn boot_sanity(root: &Path) -> Option<GpuMode> {
    if read_flag(root, "egpu_enable") == Some(true) && read_flag(root, "egpu_connected") == Some(false) {
        Some(GpuMode::Standard)
    } else {
        None
    }
}

// ---------------------------------------------------------------- Batterie

fn batteries(root: &Path) -> Vec<PathBuf> {
    let mut v: Vec<PathBuf> = fs::read_dir(at(root, "sys/class/power_supply"))
        .map(|it| it.filter_map(|e| e.ok().map(|e| e.path())).collect())
        .unwrap_or_default();
    v.retain(|p| read_trim(&p.join("type")).as_deref() == Some("Battery"));
    v.sort();
    v
}

pub fn charge_limit(root: &Path) -> Option<u8> {
    batteries(root)
        .iter()
        .find_map(|b| read_trim(&b.join("charge_control_end_threshold")))
        .and_then(|v| v.parse().ok())
}

pub fn set_charge_limit(root: &Path, percent: u8) -> io::Result<()> {
    if !(20..=100).contains(&percent) {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "limite entre 20 et 100 %"));
    }
    let mut done = false;
    for b in batteries(root) {
        let p = b.join("charge_control_end_threshold");
        if p.exists() {
            fs::write(&p, percent.to_string())?;
            done = true;
        }
    }
    if done {
        Ok(())
    } else {
        Err(io::Error::new(io::ErrorKind::NotFound, "limite de charge non gérée par ce noyau"))
    }
}

// ---------------------------------------------------------------- Ventilateurs

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum FanPreset {
    /// Courbes SMOKY qui suivent le mode (défaut depuis la v0.87) : voir `courbe_mode`.
    Auto,
    /// Courbe d'usine ASUS du profil d'énergie actif (retour arrière, comportement d'avant la v0.87).
    Usine,
    /// Très calme quel que soit le mode (cours, lecture).
    Silencieux,
    /// Refroidit tôt et fort quel que soit le mode (jeux, rendu).
    Perf,
}

/// Courbes SMOKY, 8 points (température du processeur °C, vitesse %), pour les deux ventilateurs.
/// Mesures sur le Z13 (diag des 17-18 déc.) : en SECTEUR, la courbe d'usine laissait les ventilateurs
/// à 0 tr/min à 90 °C pendant que le processeur se bridait ; en BEAST ils tournaient à 6 400 tr/min.
/// Règles communes : croissantes, 100 % au plus tard à 92 °C (le processeur se bride à 100 °C).
///
/// SILENT (batterie : cours, lecture, prise de notes) : arrêtés tant que le processeur reste tiède,
/// souffle discret ensuite, plein régime seulement si ça chauffe vraiment.
pub const COURBE_SILENT: [(u8, u8); 8] = [(40, 0), (55, 0), (62, 15), (70, 28), (77, 45), (83, 65), (88, 85), (92, 100)];
/// SECTEUR (branché : cours, navigateur, appels) : démarrent doucement dès 50 °C pour ne jamais laisser
/// monter à 90 °C ventilateurs arrêtés ; restent bas tant que la charge est légère.
pub const COURBE_SECTEUR: [(u8, u8); 8] = [(40, 0), (50, 12), (58, 22), (65, 32), (72, 45), (78, 62), (84, 80), (90, 100)];
/// BEAST (jeu, XG Mobile) : tournent toujours un peu, montent tôt et fort pour garder les fréquences.
pub const COURBE_BEAST: [(u8, u8); 8] = [(35, 20), (45, 30), (55, 42), (62, 55), (68, 68), (74, 82), (80, 95), (86, 100)];

pub fn courbe_mode(mode: Mode) -> [(u8, u8); 8] {
    match mode {
        Mode::Silent => COURBE_SILENT,
        Mode::Secteur => COURBE_SECTEUR,
        Mode::Beast => COURBE_BEAST,
    }
}

impl FanPreset {
    pub fn name(self) -> &'static str {
        match self {
            FanPreset::Auto => "auto",
            FanPreset::Usine => "usine",
            FanPreset::Silencieux => "silencieux",
            FanPreset::Perf => "perf",
        }
    }
    pub fn parse(s: &str) -> Option<FanPreset> {
        match s.trim().to_ascii_lowercase().as_str() {
            "auto" | "smoky" => Some(FanPreset::Auto),
            "usine" | "factory" | "asus" => Some(FanPreset::Usine),
            "silencieux" | "silent" | "quiet" => Some(FanPreset::Silencieux),
            "perf" | "performance" | "turbo" => Some(FanPreset::Perf),
            _ => None,
        }
    }
    /// Courbe à appliquer dans ce mode ; None = courbe d'usine.
    pub fn curve(self, mode: Mode) -> Option<[(u8, u8); 8]> {
        match self {
            FanPreset::Auto => Some(courbe_mode(mode)),
            FanPreset::Usine => None,
            FanPreset::Silencieux => Some([(30, 0), (45, 0), (55, 10), (62, 20), (70, 35), (78, 55), (85, 75), (90, 100)]),
            FanPreset::Perf => Some([(30, 15), (40, 25), (50, 35), (60, 50), (68, 65), (75, 80), (82, 95), (90, 100)]),
        }
    }
}

/// Dossier hwmon des courbes de ventilateurs ASUS.
pub fn fan_hwmon(root: &Path) -> Option<PathBuf> {
    let mut v: Vec<PathBuf> = fs::read_dir(at(root, "sys/class/hwmon"))
        .map(|it| it.filter_map(|e| e.ok().map(|e| e.path())).collect())
        .unwrap_or_default();
    v.sort();
    v.into_iter().find(|h| read_trim(&h.join("name")).as_deref() == Some("asus_custom_fan_curve"))
}

/// Applique un préréglage de ventilateurs aux deux ventilateurs (CPU = pwm1, GPU = pwm2) pour ce mode.
/// À refaire après chaque changement de profil d'énergie : le noyau remet alors la courbe d'usine.
/// Retour arrière : préréglage « usine » (Helper → Ventilateurs → Usine, ou smokyctl ventilos usine).
/// Un ventilateur refusé n'empêche pas de régler l'autre ; l'erreur est rendue quand même.
pub fn apply_fans(root: &Path, preset: FanPreset, mode: Mode) -> io::Result<Vec<String>> {
    let h = fan_hwmon(root)
        .ok_or_else(|| io::Error::new(io::ErrorKind::NotFound, "courbes de ventilateurs non gérées par ce noyau"))?;
    let mut log = Vec::new();
    let mut erreur = None;
    for fan in [1u8, 2u8] {
        if !h.join(format!("pwm{}_enable", fan)).exists() {
            continue;
        }
        match regler_ventilateur(&h, fan, preset, mode) {
            Ok(l) => log.push(l),
            Err(e) => erreur = erreur.or(Some(io::Error::new(e.kind(), format!("ventilateur {} : {}", fan, e)))),
        }
    }
    erreur.map_or(Ok(log), Err)
}

fn regler_ventilateur(h: &Path, fan: u8, preset: FanPreset, mode: Mode) -> io::Result<String> {
    let enable = h.join(format!("pwm{}_enable", fan));
    let Some(points) = preset.curve(mode) else {
        fs::write(&enable, "2")?; // 2 = courbe d'usine
        return Ok(format!("ventilateur {} : courbe d'usine", fan));
    };
    for (i, (t, pct)) in points.iter().enumerate() {
        let n = i + 1;
        fs::write(h.join(format!("pwm{}_auto_point{}_temp", fan, n)), t.to_string())?;
        let pwm = (*pct as u32 * 255 / 100).to_string();
        fs::write(h.join(format!("pwm{}_auto_point{}_pwm", fan, n)), pwm)?;
    }
    fs::write(&enable, "1")?; // 1 = courbe personnalisée active
    Ok(format!("ventilateur {} : courbe {} ({})", fan, preset.name(), mode.name()))
}

/// La courbe SMOKY voulue a-t-elle été coupée ? Le noyau (asus-wmi, `throttle_thermal_policy_write`) la désactive à
/// chaque changement de profil, même décidé ailleurs (Fn+F5, curseur d'énergie de KDE, tuned) : `pwmN_enable` se relit
/// alors à 2 (lecture en mémoire du noyau, aucun appel au firmware). « usine » : rien à remettre.
pub fn courbe_perdue(root: &Path, preset: FanPreset) -> bool {
    preset != FanPreset::Usine && fan_hwmon(root).is_some_and(|h| courbe_coupee(&h))
}

/// Même question, dossier des ventilateurs déjà trouvé (relevé léger de smokyd : pas de recherche toutes les 3 s).
pub fn courbe_coupee(hwmon: &Path) -> bool {
    [1u8, 2u8].iter().any(|f| read_trim(&hwmon.join(format!("pwm{}_enable", f))).is_some_and(|v| v != "1"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ecran_de_transition() {
        use GpuMode::*;
        assert_eq!(ecran_transition(Some(Eco), Xg, Some(true)), Some("smoky-rtx"));
        assert_eq!(ecran_transition(None, Xg, None), Some("smoky-rtx"));
        assert_eq!(ecran_transition(Some(Eco), Xg, Some(false)), None); // XG absent : Standard, rapide
        assert_eq!(ecran_transition(Some(Xg), Xg, Some(true)), None);   // déjà en BEAST
        assert_eq!(ecran_transition(Some(Xg), Eco, Some(true)), Some("smoky-eco"));
        assert_eq!(ecran_transition(Some(Eco), Standard, Some(false)), None);
    }

    struct Fake(PathBuf);
    impl Fake {
        fn new(n: &str) -> Fake {
            let d = std::env::temp_dir().join(format!("smoky-asus-{}-{}", n, std::process::id()));
            let _ = fs::remove_dir_all(&d);
            fs::create_dir_all(&d).unwrap();
            Fake(d)
        }
        fn put(&self, rel: &str, v: &str) {
            let p = self.0.join(rel);
            fs::create_dir_all(p.parent().unwrap()).unwrap();
            fs::write(p, format!("{}\n", v)).unwrap();
        }
        fn get(&self, rel: &str) -> String {
            fs::read_to_string(self.0.join(rel)).unwrap().trim().to_string()
        }
        fn armoury(&self, name: &str, v: &str) {
            self.put(&format!("{}/{}/current_value", ARMOURY, name), v);
        }
        fn nvidia(&self, slot: &str) {
            self.put(&format!("sys/bus/pci/devices/{}/vendor", slot), "0x10de");
            self.put(&format!("sys/bus/pci/devices/{}/remove", slot), "0");
        }
    }
    impl Drop for Fake {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn armoury_prioritaire_sur_ancien_chemin() {
        let f = Fake::new("prio");
        f.put("sys/devices/platform/asus-nb-wmi/dgpu_disable", "0");
        f.armoury("dgpu_disable", "1");
        assert_eq!(read_flag(&f.0, "dgpu_disable"), Some(true));
        write_attr(&f.0, "dgpu_disable", "0").unwrap();
        assert_eq!(f.get(&format!("{}/dgpu_disable/current_value", ARMOURY)), "0");
    }

    #[test]
    fn mode_gpu_courant() {
        let f = Fake::new("cur");
        f.armoury("dgpu_disable", "1");
        f.armoury("egpu_enable", "0");
        assert_eq!(current_gpu(&f.0), Some(GpuMode::Eco));
        f.armoury("egpu_enable", "1");
        assert_eq!(current_gpu(&f.0), Some(GpuMode::Xg));
        assert_eq!(supported_gpu(&f.0), vec![GpuMode::Eco, GpuMode::Standard, GpuMode::Xg]);
    }

    #[test]
    fn passage_eco_retire_nvidia_et_coupe() {
        let f = Fake::new("eco");
        f.armoury("dgpu_disable", "0");
        f.armoury("egpu_enable", "0");
        f.nvidia("0000:01:00.0");
        f.put("sys/bus/pci/devices/0000:00:02.0/vendor", "0x8086");
        f.put("sys/bus/pci/rescan", "0");
        let (log, now) = apply_gpu_at_boot(&f.0, GpuMode::Eco);
        assert_eq!(now, Some(GpuMode::Eco), "{:?}", log);
        assert_eq!(f.get("sys/bus/pci/devices/0000:01:00.0/remove"), "1");
        assert!(!f.0.join("sys/bus/pci/devices/0000:00:02.0/remove").exists());
        assert_eq!(f.get("sys/bus/pci/rescan"), "1");
    }

    #[test]
    fn xg_demande_mais_absent_donne_standard() {
        let f = Fake::new("xgabs");
        f.armoury("dgpu_disable", "1");
        f.armoury("egpu_enable", "0");
        f.armoury("egpu_connected", "0");
        let (_, now) = apply_gpu_at_boot(&f.0, GpuMode::Xg);
        assert_eq!(now, Some(GpuMode::Standard));
    }

    #[test]
    fn xg_branche_active_egpu() {
        let f = Fake::new("xg");
        f.armoury("dgpu_disable", "0");
        f.armoury("egpu_enable", "0");
        f.armoury("egpu_connected", "1");
        let (_, now) = apply_gpu_at_boot(&f.0, GpuMode::Xg);
        assert_eq!(now, Some(GpuMode::Xg));
    }

    #[test]
    fn ultimate_sans_mux_donne_standard() {
        let f = Fake::new("mux");
        f.armoury("dgpu_disable", "1");
        let (_, now) = apply_gpu_at_boot(&f.0, GpuMode::Ultimate);
        assert_eq!(now, Some(GpuMode::Standard));
    }

    #[test]
    fn ultimate_en_attente_puis_standard_annule_le_mux() {
        let f = Fake::new("muxattente");
        let run = f.0.join("run");
        f.armoury("dgpu_disable", "1");
        f.armoury("gpu_mux_mode", "1");
        f.put("sys/bus/pci/rescan", "0");
        // le faux firmware garde la valeur écrite ; le vrai relit la valeur active : on simule ce dernier
        let (_, now) = apply_gpu_at_boot(&f.0, GpuMode::Ultimate);
        assert_eq!(f.get(&format!("{}/gpu_mux_mode/current_value", ARMOURY)), "0");
        f.armoury("gpu_mux_mode", "1");
        let now = if now == Some(GpuMode::Ultimate) { current_gpu(&f.0) } else { now };
        noter_mux_en_attente(&f.0, &run, GpuMode::Ultimate, now);
        assert!(run.join(MUX_EN_ATTENTE).exists());
        // un « 0 » est encore en attente dans le firmware : le choix de Standard doit l'écraser
        f.armoury("gpu_mux_mode", "0");
        let msg = annuler_mux_en_attente(&f.0, &run, GpuMode::Standard).unwrap();
        assert!(msg.contains("annulé"), "{}", msg);
        assert_eq!(f.get(&format!("{}/gpu_mux_mode/current_value", ARMOURY)), "1");
        assert!(!run.join(MUX_EN_ATTENTE).exists());
        assert_eq!(annuler_mux_en_attente(&f.0, &run, GpuMode::Standard), None);   // une seule fois
    }

    #[test]
    fn ultimate_redemande_ou_sans_attente_ne_touche_pas_au_mux() {
        let f = Fake::new("muxrien");
        let run = f.0.join("run");
        f.armoury("gpu_mux_mode", "0");
        assert_eq!(annuler_mux_en_attente(&f.0, &run, GpuMode::Eco), None);         // rien en attente
        fs::create_dir_all(&run).unwrap();
        fs::write(run.join(MUX_EN_ATTENTE), "0").unwrap();
        assert_eq!(annuler_mux_en_attente(&f.0, &run, GpuMode::Ultimate), None);    // toujours voulu
        assert_eq!(f.get(&format!("{}/gpu_mux_mode/current_value", ARMOURY)), "0");
        assert!(run.join(MUX_EN_ATTENTE).exists());
        noter_mux_en_attente(&f.0, &f.0.join("run2"), GpuMode::Standard, Some(GpuMode::Standard));
        assert!(!f.0.join("run2").exists());
    }

    #[test]
    fn securite_demarrage() {
        let f = Fake::new("sanity");
        f.armoury("egpu_enable", "1");
        f.armoury("egpu_connected", "0");
        assert_eq!(boot_sanity(&f.0), Some(GpuMode::Standard));
        f.armoury("egpu_connected", "1");
        assert_eq!(boot_sanity(&f.0), None);
    }

    #[test]
    fn deja_dans_le_bon_mode_ne_touche_a_rien() {
        let f = Fake::new("same");
        f.armoury("dgpu_disable", "1");
        f.nvidia("0000:01:00.0");
        let (_, now) = apply_gpu_at_boot(&f.0, GpuMode::Eco);
        assert_eq!(now, Some(GpuMode::Eco));
        assert_eq!(f.get("sys/bus/pci/devices/0000:01:00.0/remove"), "0");
    }

    #[test]
    fn limite_de_charge() {
        let f = Fake::new("charge");
        f.put("sys/class/power_supply/BAT0/type", "Battery");
        f.put("sys/class/power_supply/BAT0/charge_control_end_threshold", "100");
        f.put("sys/class/power_supply/AC0/type", "Mains");
        assert_eq!(charge_limit(&f.0), Some(100));
        set_charge_limit(&f.0, 80).unwrap();
        assert_eq!(charge_limit(&f.0), Some(80));
        assert!(set_charge_limit(&f.0, 5).is_err());
    }

    #[test]
    fn courbes_ventilateurs() {
        let f = Fake::new("fans");
        f.put("sys/class/hwmon/hwmon3/name", "coretemp");
        f.put("sys/class/hwmon/hwmon6/name", "asus_custom_fan_curve");
        f.put("sys/class/hwmon/hwmon6/pwm1_enable", "2");
        f.put("sys/class/hwmon/hwmon6/pwm2_enable", "2");
        apply_fans(&f.0, FanPreset::Silencieux, Mode::Secteur).unwrap();
        assert_eq!(f.get("sys/class/hwmon/hwmon6/pwm1_enable"), "1");
        assert_eq!(f.get("sys/class/hwmon/hwmon6/pwm2_auto_point8_pwm"), "255");
        assert_eq!(f.get("sys/class/hwmon/hwmon6/pwm1_auto_point3_temp"), "55");
        apply_fans(&f.0, FanPreset::Usine, Mode::Secteur).unwrap();
        assert_eq!(f.get("sys/class/hwmon/hwmon6/pwm2_enable"), "2");
    }

    #[test]
    fn courbe_perdue_seulement_si_smoky_en_veut_une() {
        let f = Fake::new("fans-perdue");
        assert!(!courbe_perdue(&f.0, FanPreset::Auto)); // noyau sans courbes
        f.put("sys/class/hwmon/hwmon6/name", "asus_custom_fan_curve");
        f.put("sys/class/hwmon/hwmon6/pwm1_enable", "2");
        assert!(courbe_perdue(&f.0, FanPreset::Auto));
        assert!(!courbe_perdue(&f.0, FanPreset::Usine));
        apply_fans(&f.0, FanPreset::Auto, Mode::Secteur).unwrap(); // un seul ventilateur : l'absent ne compte pas
        assert!(!courbe_perdue(&f.0, FanPreset::Auto));
    }

    #[test]
    fn interrupteur_vide_ou_absurde_inconnu() {
        let f = Fake::new("flag");
        for (v, attendu) in [("1", Some(true)), ("0", Some(false)), ("", None), ("255", None), ("-19", None)] {
            f.armoury("egpu_connected", v);
            assert_eq!(read_flag(&f.0, "egpu_connected"), attendu, "{:?}", v);
        }
        // au démarrage : une lecture vide ne fait pas quitter le XG Mobile
        f.armoury("egpu_enable", "1");
        f.armoury("egpu_connected", "");
        assert_eq!(boot_sanity(&f.0), None);
    }

    #[test]
    fn auto_suit_le_mode() {
        let f = Fake::new("fans-mode");
        f.put("sys/class/hwmon/hwmon6/name", "asus_custom_fan_curve");
        f.put("sys/class/hwmon/hwmon6/pwm1_enable", "2");
        f.put("sys/class/hwmon/hwmon6/pwm2_enable", "2");
        // SECTEUR : ventilateurs en route dès 50 °C (12 % = 30/255), plus jamais 0 tr/min à 90 °C
        apply_fans(&f.0, FanPreset::Auto, Mode::Secteur).unwrap();
        assert_eq!(f.get("sys/class/hwmon/hwmon6/pwm1_enable"), "1");
        assert_eq!(f.get("sys/class/hwmon/hwmon6/pwm1_auto_point2_temp"), "50");
        assert_eq!(f.get("sys/class/hwmon/hwmon6/pwm1_auto_point2_pwm"), "30");
        assert_eq!(f.get("sys/class/hwmon/hwmon6/pwm1_auto_point8_temp"), "90");
        // SILENT : arrêtés jusqu'à 55 °C
        apply_fans(&f.0, FanPreset::Auto, Mode::Silent).unwrap();
        assert_eq!(f.get("sys/class/hwmon/hwmon6/pwm2_auto_point2_pwm"), "0");
        assert_eq!(f.get("sys/class/hwmon/hwmon6/pwm2_auto_point2_temp"), "55");
        // BEAST : 20 % même à froid, 100 % dès 86 °C
        apply_fans(&f.0, FanPreset::Auto, Mode::Beast).unwrap();
        assert_eq!(f.get("sys/class/hwmon/hwmon6/pwm1_auto_point1_pwm"), "51");
        assert_eq!(f.get("sys/class/hwmon/hwmon6/pwm1_auto_point8_temp"), "86");
    }

    #[test]
    fn courbes_croissantes_et_sures() {
        for preset in [FanPreset::Auto, FanPreset::Silencieux, FanPreset::Perf] {
            for mode in [Mode::Silent, Mode::Secteur, Mode::Beast] {
                let c = preset.curve(mode).unwrap();
                for w in c.windows(2) {
                    assert!(w[0].0 < w[1].0 && w[0].1 <= w[1].1, "{:?} {:?}", preset, mode);
                }
                assert_eq!(c[7].1, 100, "{:?} {:?} : 100 % en haut", preset, mode);
                assert!(c[7].0 <= 92, "{:?} {:?} : plein régime au plus tard à 92 °C", preset, mode);
                assert!(c.iter().all(|&(t, p)| t < 80 || p >= 45), "{:?} {:?} : au moins 45 % dès 80 °C", preset, mode);
            }
        }
        assert_eq!(FanPreset::parse("usine"), Some(FanPreset::Usine));
        assert!(FanPreset::Usine.curve(Mode::Beast).is_none());
    }
}
