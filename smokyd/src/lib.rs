//! Cœur de smokyd : lecture de l'état du matériel (batterie, secteur, XG Mobile, CPU)
//! et choix du mode SMOKY (SILENT, SECTEUR, BEAST).
//!
//! Tout passe par `Sys`, qui lit /sys sous une racine configurable : en production la racine
//! est « / », dans les tests c'est un faux /sys construit dans un dossier temporaire.

use std::fs;
use std::path::{Path, PathBuf};

/// Dossier où smokyd publie son état (lisible par tous, écrit par root).
pub const RUN_DIR: &str = "/run/smoky";
/// Fichier de réglages.
pub const CONF_FILE: &str = "/etc/smoky/smokyd.conf";

pub mod asus;
pub mod carte;
pub mod centre;
pub mod clavier;
pub mod gpu;
pub mod gpu_chaud;
pub mod jeu;
pub mod json;
pub mod prereglage;
pub mod regul;
pub mod repos;
pub mod settings;
pub mod socket;
pub mod steam;
pub mod suivre;
pub mod top;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    /// Sur batterie, sans XG Mobile : autonomie d'abord.
    Silent,
    /// Sur secteur, sans XG Mobile : équilibré.
    Secteur,
    /// XG Mobile actif : performances.
    Beast,
}

impl Mode {
    pub fn name(self) -> &'static str {
        match self {
            Mode::Silent => "SILENT",
            Mode::Secteur => "SECTEUR",
            Mode::Beast => "BEAST",
        }
    }
    /// Profil power-profiles-daemon (ou tuned-ppd, même interface) associé au mode.
    pub fn power_profile(self) -> &'static str {
        match self {
            Mode::Silent => "power-saver",
            Mode::Secteur => "balanced",
            Mode::Beast => "performance",
        }
    }
    /// Profil asusctl équivalent, utilisé si powerprofilesctl n'est pas disponible.
    pub fn asus_profile(self) -> &'static str {
        match self {
            Mode::Silent => "Quiet",
            Mode::Secteur => "Balanced",
            Mode::Beast => "Performance",
        }
    }
    pub fn parse(s: &str) -> Option<Mode> {
        match s.trim().to_ascii_lowercase().as_str() {
            "silent" => Some(Mode::Silent),
            "secteur" => Some(Mode::Secteur),
            "beast" => Some(Mode::Beast),
            _ => None,
        }
    }
}

/// Ce que smokyd veut signaler à l'interface (le futur smoky-shell affichera une carte).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Hint {
    Rien,
    /// Le XG Mobile est branché et verrouillé, mais pas encore activé : proposer BEAST.
    XgDetecte,
    /// L'eGPU est activé alors que le XG Mobile n'est plus là : situation à corriger.
    XgAbsentMaisActive,
    /// v1.12 : BEAST choisi, puis chargeur débranché (ou démarrage sur batterie) sans XG Mobile : SMOKY est repassé
    /// en automatique (SILENT) pour l'autonomie.
    BeastRelache,
}

impl Hint {
    pub fn code(self) -> &'static str {
        match self {
            Hint::Rien => "none",
            Hint::XgDetecte => "xg_detected",
            Hint::XgAbsentMaisActive => "xg_enabled_but_absent",
            Hint::BeastRelache => "beast_released",
        }
    }
    pub fn message(self) -> &'static str {
        match self {
            Hint::Rien => "",
            Hint::XgDetecte => "XG Mobile détecté : lance « smokyctl beast » pour passer en BEAST",
            Hint::XgAbsentMaisActive => {
                "eGPU activé mais XG Mobile absent : lance « smokyctl eco » puis redémarre la session"
            }
            Hint::BeastRelache => {
                "Sur batterie, BEAST est arrêté pour l'autonomie : mode automatique (SILENT). Pour le reprendre : « smokyctl profil beast »"
            }
        }
    }
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Battery {
    pub percent: u8,
    pub status: String,
    pub watts: Option<f32>,
    pub minutes_left: Option<u32>,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Snapshot {
    pub on_ac: bool,
    /// Même chose, mais None quand la prise est illisible (fichier vide, lecture refusée) : `on_ac` vaut alors faux
    /// sans que ce soit une mesure.
    pub ac_lu: Option<bool>,
    pub battery: Option<Battery>,
    /// XG Mobile physiquement branché et verrouillé (attribut egpu_connected).
    pub egpu_connected: Option<bool>,
    /// eGPU activé côté firmware (attribut egpu_enable, piloté par supergfxctl).
    pub egpu_enabled: Option<bool>,
    /// RTX 3050 Ti interne coupée (attribut dgpu_disable).
    pub dgpu_disabled: Option<bool>,
    /// Écran branché sur la carte NVIDIA (MUX, mode Ultimate).
    pub mux_externe: bool,
    pub cpu_temp_c: Option<f32>,
    pub cpu_mhz: Option<u32>,
    /// Compteur d'énergie du processeur (RAPL, µJ) et sa plage avant retour à zéro. Lisible par root
    /// seulement (Fedora) : smokyd, qui tourne en root, en tire une puissance moyenne publiée.
    pub cpu_energy_uj: Option<u64>,
    pub cpu_energy_range_uj: Option<u64>,
    /// Puissance moyenne du processeur entre deux relevés (W), calculée par le démon.
    pub cpu_watts: Option<f32>,
    /// Limite longue (PL1) en vigueur, en W.
    pub cpu_pl1_w: Option<u32>,
}

const RAPL_PL1: &str = "sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw";

/// Limite longue (PL1) actuelle du processeur, en W.
pub fn rapl_pl1(root: &Path) -> Option<u32> {
    let uw: f64 = fs::read_to_string(root.join(RAPL_PL1)).ok()?.trim().parse().ok()?;
    // 0 W n'est pas une limite : gardée comme « valeur d'avant SMOKY », elle serait rendue telle quelle ensuite
    Some((uw / 1e6).round() as u32).filter(|w| *w > 0)
}

/// Règle la limite longue (PL1). Réservé à root ; autorisé sous « lockdown=integrity » (pilote du noyau,
/// pas d'accès direct aux registres).
pub fn set_rapl_pl1(root: &Path, watts: u32) -> std::io::Result<()> {
    fs::write(root.join(RAPL_PL1), (watts as u64 * 1_000_000).to_string())
}

/// Puissance moyenne du processeur entre deux relevés RAPL. Moyenne sur au moins 0,5 s et arrondie à
/// 0,1 W : assez pour mesurer la chaleur, trop grossier pour une attaque par canal auxiliaire (PLATYPUS).
/// Gère le retour à zéro du compteur ; refuse les valeurs absurdes (> 300 W).
pub fn rapl_watts(prev_uj: u64, prev_s: f64, cur_uj: u64, cur_s: f64, range_uj: Option<u64>) -> Option<f32> {
    let dt = cur_s - prev_s;
    if dt < 0.5 {
        return None;
    }
    let delta = if cur_uj >= prev_uj { cur_uj - prev_uj } else { range_uj?.checked_sub(prev_uj)? + cur_uj };
    let w = delta as f64 / 1e6 / dt;
    if w > 300.0 {
        return None;
    }
    Some(((w * 10.0).round() / 10.0) as f32)
}

/// Accès en lecture à /sys sous une racine donnée.
pub struct Sys {
    root: PathBuf,
}

impl Sys {
    pub fn new<P: Into<PathBuf>>(root: P) -> Sys {
        Sys { root: root.into() }
    }

    /// Racine réelle, ou celle de la variable SMOKY_SYSFS_ROOT (tests, diagnostic).
    pub fn from_env() -> Sys {
        Sys::new(std::env::var("SMOKY_SYSFS_ROOT").unwrap_or_else(|_| "/".to_string()))
    }

    fn path(&self, rel: &str) -> PathBuf {
        self.root.join(rel.trim_start_matches('/'))
    }

    fn read(&self, p: &Path) -> Option<String> {
        fs::read_to_string(p).ok().map(|s| s.trim().to_string())
    }

    fn read_num(&self, p: &Path) -> Option<f64> {
        self.read(p)?.parse::<f64>().ok()
    }

    fn list(&self, rel: &str) -> Vec<PathBuf> {
        let mut v: Vec<PathBuf> = fs::read_dir(self.path(rel))
            .map(|it| it.filter_map(|e| e.ok().map(|e| e.path())).collect())
            .unwrap_or_default();
        v.sort();
        v
    }

    pub fn root(&self) -> &Path {
        &self.root
    }

    fn asus_flag(&self, name: &str) -> Option<bool> {
        asus::read_flag(&self.root, name)
    }

    /// Relevé où tout est relu.
    pub fn snapshot(&self) -> Snapshot {
        self.snapshot_avec(&mut Lents::default(), true)
    }

    /// Relevé de la boucle : les réglages ASUS lents ne sont relus que s'il le faut (voir `Lents`).
    pub fn snapshot_avec(&self, lents: &mut Lents, relire: bool) -> Snapshot {
        let mut s = Snapshot::default();
        let mut mains_online = false;
        let mut mains_illisible = false;

        for ps in self.list("sys/class/power_supply") {
            let kind = self.read(&ps.join("type")).unwrap_or_default();
            match kind.as_str() {
                "Mains" => {
                    match self.read(&ps.join("online")).as_deref() {
                        Some("1") => mains_online = true,
                        Some("0") => {}
                        _ => mains_illisible = true,
                    }
                }
                "Battery" if s.battery.is_none() => s.battery = Some(self.battery(&ps)),
                _ => {}
            }
        }

        // Sur secteur si une alimentation « Mains » est en ligne, ou si la batterie
        // ne se décharge pas (chargeur USB-C, qui n'apparaît pas toujours comme « Mains »).
        let charging = s
            .battery
            .as_ref()
            .map(|b| b.status != "Discharging" && b.status != "Unknown")
            .unwrap_or(false);
        s.on_ac = mains_online || charging;
        s.ac_lu = (s.on_ac || !mains_illisible).then_some(s.on_ac);

        s.egpu_connected = self.asus_flag("egpu_connected");
        lents.lire(self, s.egpu_connected, relire);
        s.egpu_enabled = lents.egpu;
        s.dgpu_disabled = lents.dgpu;
        s.mux_externe = lents.mux;

        for tz in self.list("sys/class/thermal") {
            if self.read(&tz.join("type")).as_deref() == Some("x86_pkg_temp") {
                s.cpu_temp_c = self.read_num(&tz.join("temp")).map(|m| (m / 1000.0) as f32);
                break;
            }
        }

        let freqs: Vec<f64> = self
            .list("sys/devices/system/cpu")
            .iter()
            .filter(|p| {
                p.file_name()
                    .and_then(|n| n.to_str())
                    .map(|n| n.starts_with("cpu") && n[3..].chars().all(|c| c.is_ascii_digit()) && n.len() > 3)
                    .unwrap_or(false)
            })
            .filter_map(|p| self.read_num(&p.join("cpufreq/scaling_cur_freq")))
            .collect();
        let rapl = "sys/class/powercap/intel-rapl:0";
        s.cpu_energy_uj = self.read_num(&self.path(&format!("{}/energy_uj", rapl))).map(|v| v as u64);
        s.cpu_energy_range_uj = self.read_num(&self.path(&format!("{}/max_energy_range_uj", rapl))).map(|v| v as u64);
        s.cpu_pl1_w = rapl_pl1(&self.root);
        if !freqs.is_empty() {
            let avg_khz = freqs.iter().sum::<f64>() / freqs.len() as f64;
            s.cpu_mhz = Some((avg_khz / 1000.0).round() as u32);
        }
        s
    }

    fn battery(&self, dir: &Path) -> Battery {
        let percent = self.read_num(&dir.join("capacity")).unwrap_or(0.0).clamp(0.0, 100.0) as u8;
        let status = self.read(&dir.join("status")).unwrap_or_else(|| "Unknown".to_string());

        // Puissance en µW : power_now, sinon courant (µA) × tension (µV).
        let volt = self.read_num(&dir.join("voltage_now"));
        let micro_w = self.read_num(&dir.join("power_now")).or_else(|| {
            let cur = self.read_num(&dir.join("current_now"))?;
            Some(cur * volt? / 1e6)
        });
        // Énergie restante en µWh : energy_now, sinon charge (µAh) × tension (µV).
        let micro_wh = self.read_num(&dir.join("energy_now")).or_else(|| {
            let ch = self.read_num(&dir.join("charge_now"))?;
            Some(ch * volt? / 1e6)
        });

        let watts = micro_w.filter(|w| *w > 0.0).map(|w| (w / 1e6) as f32);
        let minutes_left = match (status.as_str(), micro_w, micro_wh) {
            ("Discharging", Some(p), Some(e)) if p > 100_000.0 => Some((e / p * 60.0).round() as u32),
            _ => None,
        };
        Battery { percent, status, watts, minutes_left }
    }
}

/// Réglages ASUS qui ne changent que sur commande ou au démarrage (v1.28). Chaque lecture est un appel au micrologiciel :
/// 5 ms de processeur, mesuré le 24 déc. (20 ms pour quatre fichiers, l'essentiel des 17 ms de chaque relevé).
/// `egpu_connected` (câble du XG Mobile) reste lu à chaque relevé.
#[derive(Default)]
pub struct Lents {
    quand: Option<std::time::Instant>,
    branche: Option<bool>,
    egpu: Option<bool>,
    dgpu: Option<bool>,
    /// `gpu_mux_mode` à 0 : écran sur la carte NVIDIA (Ultimate)
    mux: bool,
}

impl Lents {
    /// Au plus tard, même sans raison.
    const AGE_MAX: std::time::Duration = std::time::Duration::from_secs(30);

    fn lire(&mut self, sys: &Sys, branche: Option<bool>, relire: bool) {
        let bon = self.egpu.is_some() && self.dgpu.is_some() && branche == self.branche && branche.is_some();
        if !relire && bon && self.quand.is_some_and(|t| t.elapsed() < Lents::AGE_MAX) {
            return;
        }
        *self = Lents {
            quand: Some(std::time::Instant::now()),
            branche,
            egpu: sys.asus_flag("egpu_enable"),
            dgpu: sys.asus_flag("dgpu_disable"),
            mux: asus::read_attr(&sys.root, "gpu_mux_mode").as_deref() == Some("0"),
        };
    }
}

/// Relevés illisibles de suite pendant lesquels la dernière valeur connue est gardée.
pub const TENUE_RELEVES: u8 = 3;

/// Dernière valeur connue d'un fichier du noyau. Une lecture ratée (contrôleur occupé, réveil, XG Mobile débranché en
/// pleine lecture) ne vaut pas « non » : sans cela, une seule lecture vide passait pour un chargeur ou un XG Mobile
/// débranché, faisait basculer le mode et effaçait un BEAST choisi. Bornée : au-delà, la valeur redevient inconnue.
#[derive(Default)]
pub struct Suivi {
    derniere: Option<bool>,
    rates: u8,
}

impl Suivi {
    pub fn suivre(&mut self, lue: Option<bool>) -> Option<bool> {
        if lue.is_some() {
            *self = Suivi { derniere: lue, rates: 0 };
        } else if self.rates < TENUE_RELEVES {
            self.rates += 1;
        } else {
            self.derniere = None;
        }
        self.derniere
    }
}

/// Le mode découle uniquement de l'état du matériel :
/// eGPU actif → BEAST ; sinon secteur → SECTEUR ; sinon SILENT.
pub fn decide(s: &Snapshot) -> Mode {
    if s.egpu_enabled == Some(true) && s.egpu_connected != Some(false) {
        Mode::Beast
    } else if s.on_ac {
        Mode::Secteur
    } else {
        Mode::Silent
    }
}

/// v1.12 : faut-il relâcher un BEAST choisi ? Mesuré sur le Z13 le 21 déc. : BEAST choisi sur secteur, resté actif
/// sur batterie (24 %, 28 W, ≈ 31 min, PL1 60 W). Un BEAST choisi ne suit donc pas sur batterie : au débranchement
/// du chargeur, ou au démarrage de smokyd sur batterie (`ac_prec` = None), SMOKY repasse en automatique. Jamais avec
/// le XG Mobile actif. Un BEAST choisi ensuite sur batterie est respecté jusqu'au prochain débranchement.
pub fn relacher_beast(profil: Option<Mode>, s: &Snapshot, ac_prec: Option<bool>) -> bool {
    let xg_actif = s.egpu_enabled == Some(true) && s.egpu_connected != Some(false);
    profil == Some(Mode::Beast) && !s.on_ac && ac_prec != Some(false) && !xg_actif
}

pub fn hint(s: &Snapshot) -> Hint {
    match (s.egpu_connected, s.egpu_enabled) {
        (Some(true), Some(false)) => Hint::XgDetecte,
        (Some(false), Some(true)) => Hint::XgAbsentMaisActive,
        _ => Hint::Rien,
    }
}

fn opt<T: ToString>(v: Option<T>) -> String {
    v.map(|x| x.to_string()).unwrap_or_else(|| "null".to_string())
}

fn json_str(s: &str) -> String {
    let mut o = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => o.push_str("\\\""),
            '\\' => o.push_str("\\\\"),
            '\n' => o.push_str("\\n"),
            c if (c as u32) < 0x20 => o.push_str(&format!("\\u{:04x}", c as u32)),
            c => o.push(c),
        }
    }
    o.push('"');
    o
}

/// État publié pour l'interface, en JSON (écrit à la main : aucune dépendance).
pub fn state_json(s: &Snapshot, mode: Mode, forced: bool, h: Hint, unix_time: u64) -> String {
    let bat = match &s.battery {
        Some(b) => format!(
            "{{\"percent\":{},\"status\":{},\"watts\":{},\"minutes_left\":{}}}",
            b.percent,
            json_str(&b.status),
            opt(b.watts.map(|w| format!("{:.1}", w))),
            opt(b.minutes_left)
        ),
        None => "null".to_string(),
    };
    format!(
        "{{\"version\":1,\"time\":{},\"mode\":{},\"forced\":{},\"on_ac\":{},\"battery\":{},\
\"egpu_connected\":{},\"egpu_enabled\":{},\"dgpu_disabled\":{},\"cpu_temp_c\":{},\"cpu_mhz\":{},\
\"cpu_watts\":{},\"cpu_pl1_w\":{},\"hint\":{},\"hint_message\":{}}}\n",
        unix_time,
        json_str(mode.name()),
        forced,
        s.on_ac,
        bat,
        opt(s.egpu_connected),
        opt(s.egpu_enabled),
        opt(s.dgpu_disabled),
        opt(s.cpu_temp_c.map(|t| format!("{:.0}", t))),
        opt(s.cpu_mhz),
        opt(s.cpu_watts.map(|w| format!("{:.1}", w))),
        opt(s.cpu_pl1_w),
        json_str(h.code()),
        json_str(h.message())
    )
}

/// Même état en « clé=valeur », facile à lire depuis un script ou smokyctl.
pub fn state_env(s: &Snapshot, mode: Mode, forced: bool, h: Hint) -> String {
    let b = s.battery.clone().unwrap_or_default();
    let yn = |v: Option<bool>| match v {
        Some(true) => "1",
        Some(false) => "0",
        None => "?",
    };
    format!(
        "MODE={}\nFORCED={}\nON_AC={}\nBATTERY_PERCENT={}\nBATTERY_STATUS={}\nBATTERY_WATTS={}\n\
MINUTES_LEFT={}\nEGPU_CONNECTED={}\nEGPU_ENABLED={}\nDGPU_DISABLED={}\nCPU_TEMP_C={}\nCPU_MHZ={}\nHINT={}\n",
        mode.name(),
        if forced { 1 } else { 0 },
        if s.on_ac { 1 } else { 0 },
        b.percent,
        b.status,
        b.watts.map(|w| format!("{:.1}", w)).unwrap_or_default(),
        b.minutes_left.map(|m| m.to_string()).unwrap_or_default(),
        yn(s.egpu_connected),
        yn(s.egpu_enabled),
        yn(s.dgpu_disabled),
        s.cpu_temp_c.map(|t| format!("{:.0}", t)).unwrap_or_default(),
        s.cpu_mhz.map(|m| m.to_string()).unwrap_or_default(),
        h.code()
    )
}

/// Réglages de /etc/smoky/smokyd.conf (format clé=valeur, lignes # ignorées).
#[derive(Clone, Debug, PartialEq)]
pub struct Config {
    pub poll_secs: u64,
    /// Appliquer les profils d'énergie automatiquement (sinon smokyd observe seulement).
    pub apply_profiles: bool,
    /// Limite de puissance longue du processeur (RAPL PL1, en W) par mode ; None = celle du micrologiciel.
    pub pl1_silent: Option<u32>,
    pub pl1_secteur: Option<u32>,
    pub pl1_beast: Option<u32>,
    /// BEAST : limite maximale de la RTX 3050 Ti interne (40 W au lieu de 35 W, v1.04).
    pub rtx_max_beast: bool,
    /// Reconnaître un jeu et, en mode automatique sur secteur, passer le matériel en réglage « jeu » (v1.18).
    pub jeu_auto: bool,
    /// PL1 pendant un jeu, sur secteur et en automatique.
    pub pl1_jeu: Option<u32>,
    /// Température tenue par le régulateur hors SILENT (°C) ; None : pas de régulateur (v1.22).
    pub temp_max: Option<f32>,
    /// Rendre les réglages de BEAST le temps d'une veille (v1.28).
    pub veille_calme: bool,
}

/// PL1 par défaut en SECTEUR. Mesure du 17 déc. (smoky-chaleur, 30 s à fond, SECTEUR) avec la limite du
/// micrologiciel (60 W) : 49,4 W, 96 °C, 2 497 MHz et 2 028 bridages thermiques en 10 s → le processeur
/// tape sa température maximale et se bride. 35 W : premier palier à mesurer avec le même essai.
pub const PL1_SECTEUR_DEFAUT: u32 = 35;
/// PL1 par défaut pendant un jeu : la seule valeur mesurée stable (19 déc. : 85–89 °C, 0 bridage). À 60 W (usine) le
/// processeur atteint 96 °C et se bride ; le ventilateur du processeur refroidit aussi la RTX 3050 Ti, qui paierait.
pub const PL1_JEU_DEFAUT: u32 = 35;

impl Default for Config {
    fn default() -> Self {
        Config { poll_secs: 3, apply_profiles: true, pl1_silent: None, pl1_secteur: Some(PL1_SECTEUR_DEFAUT), pl1_beast: None, rtx_max_beast: true,
                 jeu_auto: true, pl1_jeu: Some(PL1_JEU_DEFAUT), temp_max: Some(regul::TEMP_MAX_DEFAUT), veille_calme: true }
    }
}

/// « 35 » → Some(35) (borné de 10 à 90 W) ; « 0 », « usine », « auto » → None (limite du micrologiciel).
fn parse_pl1(v: &str) -> Option<Option<u32>> {
    match v {
        "0" | "usine" | "auto" | "micrologiciel" => Some(None),
        _ => v.parse::<u32>().ok().map(|w| Some(w.clamp(10, 90))),
    }
}

impl Config {
    pub fn parse(text: &str) -> Config {
        let mut c = Config::default();
        for line in text.lines() {
            let line = line.trim();
            if line.starts_with('#') {
                continue;
            }
            if let Some((k, v)) = line.split_once('=') {
                match (k.trim(), v.trim()) {
                    ("poll_secs", v) => {
                        if let Ok(n) = v.parse::<u64>() {
                            c.poll_secs = n.clamp(1, 60);
                        }
                    }
                    ("apply_profiles", v) => c.apply_profiles = !matches!(v, "0" | "false" | "non" | "no"),
                    ("pl1_silent", v) => c.pl1_silent = parse_pl1(v).unwrap_or(c.pl1_silent),
                    ("pl1_secteur", v) => c.pl1_secteur = parse_pl1(v).unwrap_or(c.pl1_secteur),
                    ("pl1_beast", v) => c.pl1_beast = parse_pl1(v).unwrap_or(c.pl1_beast),
                    ("rtx_max_beast", v) => c.rtx_max_beast = !matches!(v, "0" | "false" | "non" | "no"),
                    ("jeu_auto", v) => c.jeu_auto = !matches!(v, "0" | "false" | "non" | "no"),
                    ("pl1_jeu", v) => c.pl1_jeu = parse_pl1(v).unwrap_or(c.pl1_jeu),
                    ("veille_calme", v) => c.veille_calme = !matches!(v, "0" | "false" | "non" | "no"),
                    ("temp_max", v) => {
                        c.temp_max = match v {
                            "0" | "non" | "usine" => None,
                            _ => v.parse::<f32>().ok().filter(|t| t.is_finite()).map(|t| t.clamp(75.0, 95.0)).or(c.temp_max),
                        }
                    }
                    _ => {}
                }
            }
        }
        c
    }

    /// PL1 voulue pour ce mode (None : ne rien imposer, garder celle du micrologiciel).
    pub fn pl1(&self, m: Mode) -> Option<u32> {
        match m {
            Mode::Silent => self.pl1_silent,
            Mode::Secteur => self.pl1_secteur,
            Mode::Beast => self.pl1_beast,
        }
    }

    pub fn load(path: &str) -> Config {
        fs::read_to_string(path).map(|t| Config::parse(&t)).unwrap_or_default()
    }
}

/// Réglage « jeu » du matériel : seulement en automatique (un mode choisi dans Helper passe avant) et en SECTEUR. Sur
/// batterie, rien n'augmente ; avec le XG Mobile, BEAST fait déjà mieux.
pub fn reglage_jeu(en_jeu: bool, profil: Option<Mode>, mode: Mode, conf: &Config) -> bool {
    en_jeu && conf.jeu_auto && conf.apply_profiles && profil.is_none() && mode == Mode::Secteur
}

/// Réveil de la boucle principale par une commande de SMOKY Helper (profil changé, etc.).
///
/// Avant v0.95 la boucle vérifiait un drapeau toutes les 200 ms : 5 réveils du processeur par seconde,
/// même sur batterie et sans rien à faire. Ici l'attente dort jusqu'à la fin de la période OU jusqu'à
/// `sonner()` : la réaction à une commande reste immédiate, sans réveil inutile.
/// Une sonnerie arrivée pendant le relevé n'est pas perdue : elle écourte l'attente suivante.
#[derive(Default)]
pub struct Reveil {
    sonne: std::sync::Mutex<bool>,
    /// dernière sonnerie : un réglage vient peut-être de changer
    derniere: std::sync::Mutex<Option<std::time::Instant>>,
    cv: std::sync::Condvar,
}

impl Reveil {
    pub fn new() -> Reveil {
        Reveil::default()
    }

    /// Demande un nouveau relevé tout de suite (appelé par le fil du socket de commandes).
    pub fn sonner(&self) {
        *self.derniere.lock().unwrap_or_else(|e| e.into_inner()) = Some(std::time::Instant::now());
        let mut s = self.sonne.lock().unwrap_or_else(|e| e.into_inner());
        *s = true;
        self.cv.notify_all();
    }

    /// Une commande est-elle arrivée depuis moins de `duree` ?
    pub fn recente(&self, duree: std::time::Duration) -> bool {
        self.derniere.lock().unwrap_or_else(|e| e.into_inner()).is_some_and(|t| t.elapsed() < duree)
    }

    /// Dort au plus `duree`. Renvoie vrai si `sonner()` a écourté l'attente (la sonnerie est alors consommée).
    pub fn attendre(&self, duree: std::time::Duration) -> bool {
        let fin = std::time::Instant::now() + duree;
        let mut s = self.sonne.lock().unwrap_or_else(|e| e.into_inner());
        // boucle : un réveil « parasite » de la variable de condition ne raccourcit pas la période
        while !*s {
            let reste = fin.saturating_duration_since(std::time::Instant::now());
            if reste.is_zero() {
                return false;
            }
            s = self.cv.wait_timeout(s, reste).unwrap_or_else(|e| e.into_inner()).0;
        }
        *s = false;
        true
    }
}

/// Écrit un fichier de façon atomique (fichier temporaire, mis sur le disque, puis renommage). Sans `sync_all`, btrfs
/// peut enregistrer le renommage avant le contenu : une coupure laisse un fichier vide. Sans effet dans /run (tmpfs).
pub fn write_atomic(path: &Path, content: &str) -> std::io::Result<()> {
    let tmp = path.with_extension("tmp");
    let mut f = fs::File::create(&tmp)?;
    std::io::Write::write_all(&mut f, content.as_bytes())?;
    f.sync_all()?;
    fs::rename(&tmp, path)
}

#[cfg(test)]
mod tests {
    use super::*;

    struct FakeSys {
        dir: PathBuf,
    }

    impl FakeSys {
        fn new(name: &str) -> FakeSys {
            let dir = std::env::temp_dir().join(format!("smokyd-test-{}-{}", name, std::process::id()));
            let _ = fs::remove_dir_all(&dir);
            fs::create_dir_all(&dir).unwrap();
            FakeSys { dir }
        }
        fn put(&self, rel: &str, val: &str) {
            let p = self.dir.join(rel);
            fs::create_dir_all(p.parent().unwrap()).unwrap();
            fs::write(p, format!("{}\n", val)).unwrap();
        }
        fn sys(&self) -> Sys {
            Sys::new(&self.dir)
        }
        fn z13_on_battery(&self) {
            self.put("sys/class/power_supply/AC0/type", "Mains");
            self.put("sys/class/power_supply/AC0/online", "0");
            self.put("sys/class/power_supply/BAT0/type", "Battery");
            self.put("sys/class/power_supply/BAT0/capacity", "78");
            self.put("sys/class/power_supply/BAT0/status", "Discharging");
            self.put("sys/class/power_supply/BAT0/power_now", "8000000"); // 8 W
            self.put("sys/class/power_supply/BAT0/energy_now", "40000000"); // 40 Wh
            self.put("sys/devices/platform/asus-nb-wmi/egpu_connected", "0");
            self.put("sys/devices/platform/asus-nb-wmi/egpu_enable", "0");
            self.put("sys/devices/platform/asus-nb-wmi/dgpu_disable", "1");
            self.put("sys/class/thermal/thermal_zone0/type", "acpitz");
            self.put("sys/class/thermal/thermal_zone0/temp", "30000");
            self.put("sys/class/thermal/thermal_zone5/type", "x86_pkg_temp");
            self.put("sys/class/thermal/thermal_zone5/temp", "46000");
            self.put("sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq", "1200000");
            self.put("sys/devices/system/cpu/cpu1/cpufreq/scaling_cur_freq", "1600000");
            self.put("sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq", "9999999");
        }
    }

    impl Drop for FakeSys {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.dir);
        }
    }

    #[test]
    fn reglages_asus_lents_relus_seulement_au_besoin() {
        let f = FakeSys::new("lents");
        let a = |n: &str, v: &str| f.put(&format!("sys/devices/platform/asus-nb-wmi/{}", n), v);
        for (n, v) in [("egpu_connected", "0"), ("egpu_enable", "0"), ("dgpu_disable", "0"), ("gpu_mux_mode", "1")] {
            a(n, v);
        }
        let (sys, mut l) = (f.sys(), Lents::default());
        assert_eq!(sys.snapshot_avec(&mut l, false).dgpu_disabled, Some(false));
        a("dgpu_disable", "1");
        assert_eq!(sys.snapshot_avec(&mut l, false).dgpu_disabled, Some(false), "relu sans raison");
        assert_eq!(sys.snapshot_avec(&mut l, true).dgpu_disabled, Some(true), "après une commande");
        // XG Mobile branché ou débranché : tout est relu
        a("gpu_mux_mode", "0");
        a("egpu_enable", "1");
        a("egpu_connected", "1");
        let s = sys.snapshot_avec(&mut l, false);
        assert_eq!((s.egpu_connected, s.egpu_enabled, s.mux_externe), (Some(true), Some(true), true));
        // une lecture ratée n'est jamais gardée
        a("egpu_enable", "");
        assert_eq!(sys.snapshot_avec(&mut l, true).egpu_enabled, None);
        a("egpu_enable", "0");
        assert_eq!(sys.snapshot_avec(&mut l, false).egpu_enabled, Some(false));
    }

    #[test]
    fn limite_pl1_par_mode() {
        let d = Config::default();
        assert_eq!((d.pl1(Mode::Silent), d.pl1(Mode::Secteur), d.pl1(Mode::Beast)), (None, Some(PL1_SECTEUR_DEFAUT), None));
        let c = Config::parse("pl1_secteur=usine\npl1_beast=45\npl1_silent=5\n");
        assert_eq!((c.pl1(Mode::Silent), c.pl1(Mode::Secteur), c.pl1(Mode::Beast)), (Some(10), None, Some(45)));
        let c = Config::parse("pl1_secteur=n'importe\npl1_beast=200\n");
        assert_eq!((c.pl1(Mode::Secteur), c.pl1(Mode::Beast)), (Some(PL1_SECTEUR_DEFAUT), Some(90)));
    }

    #[test]
    fn reglages_du_jeu() {
        let d = Config::default();
        assert_eq!((d.jeu_auto, d.pl1_jeu), (true, Some(35)));
        let c = Config::parse("jeu_auto=0\npl1_jeu=usine\n");
        assert_eq!((c.jeu_auto, c.pl1_jeu), (false, None));
        assert_eq!(Config::parse("jeu_auto=1\npl1_jeu=n'importe\n"), d);
        assert_eq!(Config::parse("pl1_jeu=45\n").pl1_jeu, Some(45));
        assert!(reglage_jeu(true, None, Mode::Secteur, &d));
        assert!(!reglage_jeu(false, None, Mode::Secteur, &d));
        assert!(!reglage_jeu(true, None, Mode::Silent, &d)); // batterie
        assert!(!reglage_jeu(true, None, Mode::Beast, &d)); // XG Mobile
        assert!(!reglage_jeu(true, Some(Mode::Secteur), Mode::Secteur, &d)); // choisi dans Helper
        assert!(!reglage_jeu(true, None, Mode::Secteur, &c));
        assert!(!reglage_jeu(true, None, Mode::Secteur, &Config::parse("apply_profiles=0\n")));
    }

    #[test]
    fn pl1_lue_reglee_et_publiee() {
        let f = FakeSys::new("pl1");
        f.z13_on_battery();
        f.put("sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw", "60000000");
        let root = f.sys().root().to_path_buf();
        assert_eq!(rapl_pl1(&root), Some(60));
        set_rapl_pl1(&root, 35).unwrap();
        assert_eq!(std::fs::read_to_string(root.join("sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw")).unwrap(), "35000000");
        let snap = f.sys().snapshot();
        assert_eq!(snap.cpu_pl1_w, Some(35));
        assert!(state_json(&snap, Mode::Secteur, false, Hint::Rien, 0).contains("\"cpu_pl1_w\":35"));
    }

    #[test]
    fn puissance_rapl() {
        // 12 J en 2 s → 6 W
        assert_eq!(rapl_watts(1_000_000, 10.0, 13_000_000, 12.0, None), Some(6.0));
        // retour à zéro du compteur (plage 262 J)
        assert_eq!(rapl_watts(261_000_000, 0.0, 9_000_000, 1.0, Some(262_000_000)), Some(10.0));
        // retour à zéro sans plage connue, intervalle trop court, valeur absurde : rien
        assert_eq!(rapl_watts(261_000_000, 0.0, 9_000_000, 1.0, None), None);
        assert_eq!(rapl_watts(0, 0.0, 1_000_000, 0.2, None), None);
        assert_eq!(rapl_watts(0, 0.0, 900_000_000, 1.0, None), None);
    }

    #[test]
    fn energie_rapl_lue_et_puissance_publiee() {
        let f = FakeSys::new("rapl");
        f.z13_on_battery();
        f.put("sys/class/powercap/intel-rapl:0/energy_uj", "123456789");
        f.put("sys/class/powercap/intel-rapl:0/max_energy_range_uj", "262143328850");
        let mut snap = f.sys().snapshot();
        assert_eq!(snap.cpu_energy_uj, Some(123_456_789));
        assert_eq!(snap.cpu_energy_range_uj, Some(262_143_328_850));
        assert!(state_json(&snap, Mode::Silent, false, Hint::Rien, 0).contains("\"cpu_watts\":null"));
        snap.cpu_watts = Some(17.3);
        assert!(state_json(&snap, Mode::Silent, false, Hint::Rien, 0).contains("\"cpu_watts\":17.3"));
    }

    #[test]
    fn batterie_donne_silent() {
        let f = FakeSys::new("bat");
        f.z13_on_battery();
        let s = f.sys().snapshot();
        assert!(!s.on_ac);
        let b = s.battery.clone().unwrap();
        assert_eq!(b.percent, 78);
        assert_eq!(b.minutes_left, Some(300));
        assert_eq!(b.watts, Some(8.0));
        assert_eq!(s.cpu_temp_c, Some(46.0));
        assert_eq!(s.cpu_mhz, Some(1400));
        assert_eq!(s.dgpu_disabled, Some(true));
        assert_eq!(decide(&s), Mode::Silent);
        assert_eq!(hint(&s), Hint::Rien);
    }

    #[test]
    fn secteur_donne_secteur() {
        let f = FakeSys::new("ac");
        f.z13_on_battery();
        f.put("sys/class/power_supply/AC0/online", "1");
        f.put("sys/class/power_supply/BAT0/status", "Charging");
        let s = f.sys().snapshot();
        assert!(s.on_ac);
        assert_eq!(s.battery.unwrap().minutes_left, None);
        assert_eq!(decide(&f.sys().snapshot()), Mode::Secteur);
    }

    #[test]
    fn chargeur_usb_c_sans_mains() {
        let f = FakeSys::new("usbc");
        f.z13_on_battery();
        f.put("sys/class/power_supply/BAT0/status", "Not charging");
        assert!(f.sys().snapshot().on_ac);
    }

    #[test]
    fn xg_branche_non_active_propose_beast() {
        let f = FakeSys::new("xg1");
        f.z13_on_battery();
        f.put("sys/devices/platform/asus-nb-wmi/egpu_connected", "1");
        let s = f.sys().snapshot();
        assert_eq!(hint(&s), Hint::XgDetecte);
        assert_eq!(decide(&s), Mode::Silent);
    }

    #[test]
    fn xg_active_donne_beast() {
        let f = FakeSys::new("xg2");
        f.z13_on_battery();
        f.put("sys/class/power_supply/AC0/online", "1");
        f.put("sys/devices/platform/asus-nb-wmi/egpu_connected", "1");
        f.put("sys/devices/platform/asus-nb-wmi/egpu_enable", "1");
        let s = f.sys().snapshot();
        assert_eq!(decide(&s), Mode::Beast);
        assert_eq!(hint(&s), Hint::Rien);
    }

    #[test]
    fn egpu_active_mais_absent_ne_donne_pas_beast() {
        let f = FakeSys::new("xg3");
        f.z13_on_battery();
        f.put("sys/devices/platform/asus-nb-wmi/egpu_enable", "1");
        let s = f.sys().snapshot();
        assert_eq!(decide(&s), Mode::Silent);
        assert_eq!(hint(&s), Hint::XgAbsentMaisActive);
    }

    #[test]
    fn beast_choisi_ne_suit_pas_sur_batterie() {
        let f = FakeSys::new("relache");
        f.z13_on_battery();
        let batterie = f.sys().snapshot();
        let beast = Some(Mode::Beast);
        assert!(relacher_beast(beast, &batterie, Some(true))); // chargeur débranché
        assert!(relacher_beast(beast, &batterie, None)); // démarrage de smokyd sur batterie
        assert!(!relacher_beast(beast, &batterie, Some(false))); // choisi sur batterie : respecté
        assert!(!relacher_beast(Some(Mode::Silent), &batterie, Some(true)));
        assert!(!relacher_beast(None, &batterie, Some(true)));
        f.put("sys/class/power_supply/AC0/online", "1");
        assert!(!relacher_beast(beast, &f.sys().snapshot(), Some(true))); // sur secteur : jamais
        f.put("sys/class/power_supply/AC0/online", "0");
        f.put("sys/devices/platform/asus-nb-wmi/egpu_connected", "1");
        f.put("sys/devices/platform/asus-nb-wmi/egpu_enable", "1");
        assert!(!relacher_beast(beast, &f.sys().snapshot(), Some(true))); // XG Mobile actif : jamais
        assert_eq!(Hint::BeastRelache.code(), "beast_released");
        assert!(Hint::BeastRelache.message().contains("smokyctl profil beast"));
    }

    #[test]
    fn chemin_asus_alternatif() {
        let f = FakeSys::new("alt");
        f.put("sys/bus/platform/devices/asus-nb-wmi/egpu_connected", "1");
        assert_eq!(f.sys().snapshot().egpu_connected, Some(true));
    }

    #[test]
    fn machine_sans_attributs_asus() {
        let f = FakeSys::new("vide");
        let s = f.sys().snapshot();
        assert_eq!(s.egpu_connected, None);
        assert_eq!(s.battery, None);
        assert_eq!(decide(&s), Mode::Silent);
    }

    #[test]
    fn courant_et_charge_au_lieu_de_puissance() {
        let f = FakeSys::new("charge");
        f.put("sys/class/power_supply/BAT1/type", "Battery");
        f.put("sys/class/power_supply/BAT1/status", "Discharging");
        f.put("sys/class/power_supply/BAT1/capacity", "50");
        f.put("sys/class/power_supply/BAT1/current_now", "1000000"); // 1 A
        f.put("sys/class/power_supply/BAT1/voltage_now", "15000000"); // 15 V
        f.put("sys/class/power_supply/BAT1/charge_now", "2000000"); // 2 Ah
        let b = f.sys().snapshot().battery.unwrap();
        assert_eq!(b.watts, Some(15.0));
        assert_eq!(b.minutes_left, Some(120));
    }

    #[test]
    fn json_et_env() {
        let f = FakeSys::new("json");
        f.z13_on_battery();
        let s = f.sys().snapshot();
        let j = state_json(&s, Mode::Silent, false, Hint::Rien, 42);
        assert!(j.contains("\"mode\":\"SILENT\""));
        assert!(j.contains("\"minutes_left\":300"));
        assert!(j.contains("\"egpu_connected\":false"));
        let e = state_env(&s, Mode::Silent, false, Hint::Rien);
        assert!(e.contains("MODE=SILENT\n"));
        assert!(e.contains("MINUTES_LEFT=300\n"));
        assert_eq!(json_str("a\"b\\c\n"), "\"a\\\"b\\\\c\\n\"");
    }

    #[test]
    fn config() {
        let c = Config::parse("# commentaire\npoll_secs = 10\napply_profiles=non\nautre=1\n");
        assert_eq!(c, Config { poll_secs: 10, apply_profiles: false, ..Config::default() });
        assert_eq!(Config::parse("poll_secs=0").poll_secs, 1);
        assert_eq!(Config::parse("poll_secs=abc"), Config::default());
        assert!(Config::default().rtx_max_beast);
        assert!(!Config::parse("rtx_max_beast=0").rtx_max_beast);
        assert!(Config::parse("rtx_max_beast=1").rtx_max_beast);
        // le fichier livré dans l'image garde l'option active
        let livre = Path::new(env!("CARGO_MANIFEST_DIR")).join("../system/etc/smoky/smokyd.conf");
        if let Ok(t) = fs::read_to_string(livre) {
            assert!(Config::parse(&t).rtx_max_beast);
        }
    }

    #[test]
    fn modes() {
        assert_eq!(Mode::parse(" Beast "), Some(Mode::Beast));
        assert_eq!(Mode::parse("auto"), None);
        assert_eq!(Mode::Silent.power_profile(), "power-saver");
    }

    #[test]
    fn reveil_attend_toute_la_periode_sans_sonnerie() {
        use std::time::{Duration, Instant};
        let r = Reveil::new();
        let t = Instant::now();
        assert!(!r.attendre(Duration::from_millis(150)));
        assert!(t.elapsed() >= Duration::from_millis(150));
    }

    #[test]
    fn suivi_garde_la_derniere_valeur_puis_l_oublie() {
        let mut s = Suivi::default();
        assert_eq!(s.suivre(None), None); // jamais lue : inconnue
        assert_eq!(s.suivre(Some(true)), Some(true));
        for _ in 0..TENUE_RELEVES {
            assert_eq!(s.suivre(None), Some(true));
        }
        assert_eq!(s.suivre(None), None);
        assert_eq!(s.suivre(Some(false)), Some(false)); // une vraie lecture compte tout de suite
        assert_eq!(s.suivre(None), Some(false));
        assert_eq!(s.suivre(Some(true)), Some(true));
    }

    #[test]
    fn prise_illisible_n_est_pas_un_debranchement() {
        let f = FakeSys::new("ac-illisible");
        f.z13_on_battery();
        assert_eq!(f.sys().snapshot().ac_lu, Some(false));
        for v in ["", "-1", "oui"] {
            f.put("sys/class/power_supply/AC0/online", v);
            let s = f.sys().snapshot();
            assert_eq!((s.ac_lu, s.on_ac), (None, false), "{:?}", v);
        }
        f.put("sys/class/power_supply/BAT0/status", "Charging"); // la batterie se charge : le chargeur est là
        assert_eq!(f.sys().snapshot().ac_lu, Some(true));
    }

    #[test]
    fn reveil_sonnerie_avant_l_attente_n_est_pas_perdue() {
        use std::time::{Duration, Instant};
        let r = Reveil::new();
        r.sonner();
        let t = Instant::now();
        assert!(r.attendre(Duration::from_secs(5)));
        assert!(t.elapsed() < Duration::from_secs(1));
        // consommée : l'attente suivante dort de nouveau
        assert!(!r.attendre(Duration::from_millis(50)));
    }

    #[test]
    fn reveil_sonnerie_d_un_autre_fil_ecourte_l_attente() {
        use std::sync::Arc;
        use std::time::{Duration, Instant};
        let r = Arc::new(Reveil::new());
        let r2 = r.clone();
        let fil = std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(100));
            r2.sonner();
        });
        let t = Instant::now();
        assert!(r.attendre(Duration::from_secs(10)));
        let d = t.elapsed();
        assert!(d >= Duration::from_millis(90) && d < Duration::from_secs(3), "{:?}", d);
        fil.join().unwrap();
    }
}
