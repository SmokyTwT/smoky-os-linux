//! Relevés du système, en lecture seule : /proc et /sys, sans droit administrateur.
//!
//! Une RTX endormie n'est jamais réveillée : son état d'alimentation est lu dans /sys, et nvidia-smi n'est interrogé que si elle
//! est « active ». Mesuré sur le Z13 (v1.10) : elle s'endort ≈ 15 s après la dernière question. Au repos (utilisation < 1 %),
//! 30 s séparent donc deux questions ; en jeu, 2,5 s ; entre les deux, les dernières valeurs restent.
//!
//! `SMOKY_RACINE` remplace « / » et `SMOKY_NVIDIA_SMI` nvidia-smi (tests). Avec une fausse racine et sans faux nvidia-smi,
//! le vrai n'est jamais lancé.

use smokyd::json::{self, Val};
use std::collections::{HashMap, VecDeque};
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc::{Receiver, TryRecvError, channel};
use std::time::{Duration, Instant, SystemTime};

const REPOS: Duration = Duration::from_secs(30);
const JEU: Duration = Duration::from_millis(2500);
/// Courbes : 2 min à un relevé par seconde
pub const HISTO: usize = 120;
/// power_now saute beaucoup : moyenne glissante
const WATTS: usize = 10;

fn lire(p: impl AsRef<Path>) -> Option<String> {
    fs::read_to_string(p).ok().map(|t| t.trim().to_string())
}

fn entier(p: impl AsRef<Path>) -> Option<i64> {
    lire(p)?.parse().ok()
}

fn dossiers(p: &Path, debut: &str) -> Vec<PathBuf> {
    let mut d: Vec<PathBuf> = fs::read_dir(p)
        .into_iter()
        .flatten()
        .flatten()
        .filter(|e| e.file_name().to_string_lossy().starts_with(debut))
        .map(|e| e.path())
        .collect();
    d.sort();
    d
}

fn pourcent(part: f64, tout: f64) -> i32 {
    if tout > 0.0 { (100.0 * part / tout).round_ties_even() as i32 } else { 0 }
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Memoire {
    pub total: u64,
    pub utilise: u64,
    pub swap: u64,
    pub pourcent: i32,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Batterie {
    pub pourcent: Option<i64>,
    pub etat: String,
    pub watts: Option<f64>,
    /// Wh
    pub energie: f64,
    pub plein: f64,
    pub sante: Option<i32>,
    pub limite: Option<i64>,
    pub reste: Option<String>,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Carte {
    pub nom: &'static str,
    pub rtx: bool,
    pub eveillee: bool,
    pub charge: Option<i64>,
    pub degres: Option<i64>,
    pub watts: Option<f64>,
    pub mhz: Option<i64>,
}

impl Carte {
    /// Éveillée sans rien faire : relue toutes les 30 s seulement
    pub fn repos(&self) -> bool {
        self.rtx && self.eveillee && self.charge.unwrap_or(0) < 1
    }
}

/// Ce que smokyd publie dans /run/smoky/state.json. Clé absente, nulle ou mal formée : `None`.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Smokyd {
    pub present: bool,
    pub mode: String,
    /// Profil choisi dans Helper
    pub choisi: Option<bool>,
    pub cpu_watts: Option<f64>,
    pub cpu_pl1_w: Option<i64>,
    pub minutes: Option<i64>,
    pub avis_titre: String,
    pub avis_message: String,
    pub avis_alerte: bool,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Programme {
    pub nom: String,
    pub pid: u32,
    pub cpu: f64,
    pub memoire: u64,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Releve {
    pub cpu: i32,
    pub coeurs: Vec<i32>,
    pub mhz: Option<i64>,
    pub memoire: Memoire,
    pub batterie: Option<Batterie>,
    pub secteur: bool,
    /// La plus chaude d'abord
    pub temperatures: Vec<(String, i64)>,
    pub ventilateurs: Vec<(String, i64)>,
    pub cartes: Vec<Carte>,
    /// (utilisé, total)
    pub disque: (u64, u64),
    pub smokyd: Smokyd,
    pub programmes: Vec<Programme>,
}

impl Releve {
    pub fn chaleur(&self) -> Option<i64> {
        self.temperatures.first().map(|t| t.1)
    }
}

type Valeurs = (Option<i64>, Option<i64>, Option<f64>);

/// Une carte NVIDIA éveillée
struct Question {
    prochaine: Instant,
    valeurs: Valeurs,
    attente: Option<Receiver<(Valeurs, Duration)>>,
}

type Processus = HashMap<u32, (String, u64, u64)>;

pub struct Moniteur {
    racine: PathBuf,
    nvidia: Option<PathBuf>,
    /// La question à la carte attend sa réponse (`--texte`, tests) au lieu de passer par un autre fil
    pub attendre: bool,
    /// cpu, mémoire, watts, chaleur
    pub histo: [VecDeque<f64>; 4],
    watts: VecDeque<f64>,
    rtx: HashMap<String, Question>,
    hz: f64,
    page: u64,
    cpu_avant: Vec<(u64, u64)>,
    proc_avant: Processus,
    t_avant: Instant,
    programmes: Option<Vec<Programme>>,
}

impl Moniteur {
    pub fn du_systeme() -> Self {
        let racine = std::env::var_os("SMOKY_RACINE").map(PathBuf::from);
        let faux = std::env::var_os("SMOKY_NVIDIA_SMI").map(PathBuf::from);
        let nvidia = faux.or_else(|| racine.is_none().then(|| "nvidia-smi".into()));
        Self::nouveau(racine.unwrap_or_else(|| "/".into()), nvidia, Instant::now())
    }

    pub fn nouveau(racine: PathBuf, nvidia: Option<PathBuf>, maintenant: Instant) -> Self {
        let mut m = Moniteur {
            racine,
            nvidia,
            attendre: false,
            histo: Default::default(),
            watts: Default::default(),
            rtx: Default::default(),
            hz: rustix::param::clock_ticks_per_second() as f64,
            page: rustix::param::page_size() as u64,
            cpu_avant: vec![],
            proc_avant: Default::default(),
            t_avant: maintenant,
            programmes: None,
        };
        m.repartir(maintenant);
        m
    }

    /// Nouveau départ après une pause (fenêtre cachée) : ni moyenne sur toute la pause, ni courbe qui relie des points vieux de
    /// plusieurs minutes.
    pub fn repartir(&mut self, maintenant: Instant) {
        self.histo.iter_mut().for_each(VecDeque::clear);
        self.watts.clear();
        self.cpu_avant = self.temps_cpu();
        self.proc_avant = self.processus();
        self.t_avant = maintenant;
        self.programmes = None;
    }

    /// Sans `programmes`, la liste du relevé précédent est gardée : /proc/<pid> n'est pas relu quand la fenêtre ne la montre pas.
    pub fn releve(&mut self, programmes: bool, maintenant: Instant) -> Releve {
        let cpu = self.temps_cpu();
        let mut coeurs: Vec<i32> = cpu
            .iter()
            .zip(&self.cpu_avant)
            .map(|(n, a)| if n.1 > a.1 { pourcent(n.0 as f64 - a.0 as f64, (n.1 - a.1) as f64) } else { 0 })
            .collect();
        self.cpu_avant = cpu;
        let total = if coeurs.is_empty() { 0 } else { coeurs.remove(0) };
        if programmes || self.programmes.is_none() {
            self.relire_programmes(maintenant);
        }
        let memoire = self.memoire();
        let smokyd = self.smokyd();
        let mut batterie = self.batterie();
        if let Some(b) = &mut batterie {
            if let Some(w) = b.watts {
                pousser(&mut self.watts, w, WATTS);
            }
            b.watts = (!self.watts.is_empty())
                .then(|| (self.watts.iter().sum::<f64>() / self.watts.len() as f64 * 10.0).round_ties_even() / 10.0);
            b.reste = reste(b, &smokyd);
        }
        let (temperatures, ventilateurs) = self.capteurs();
        let r = Releve {
            cpu: total,
            coeurs,
            mhz: self.mhz(),
            batterie,
            secteur: self.secteur(),
            temperatures,
            ventilateurs,
            cartes: self.cartes(maintenant),
            disque: self.disque(),
            smokyd,
            programmes: self.programmes.clone().unwrap_or_default(),
            memoire,
        };
        let watts = r.batterie.as_ref().and_then(|b| b.watts).unwrap_or(0.0);
        for (h, v) in self.histo.iter_mut().zip([r.cpu as f64, r.memoire.pourcent as f64, watts, r.chaleur().unwrap_or(0) as f64]) {
            pousser(h, v, HISTO);
        }
        r
    }

    // ---------------------------------------------------------------- processeur, programmes

    /// (occupé, total) par ligne « cpu » ; la première est la somme. Attendre le disque, c'est être au repos.
    fn temps_cpu(&self) -> Vec<(u64, u64)> {
        let t = lire(self.racine.join("proc/stat")).unwrap_or_default();
        t.lines()
            .take_while(|l| l.starts_with("cpu"))
            .map(|l| {
                // sans « guest », déjà compté dans « user »
                let v: Vec<u64> = l.split_whitespace().skip(1).take(8).map(|x| x.parse().unwrap_or(0)).collect();
                let total = v.iter().sum::<u64>();
                (total - v.get(3).unwrap_or(&0) - v.get(4).unwrap_or(&0), total)
            })
            .collect()
    }

    fn mhz(&self) -> Option<i64> {
        let f: Vec<f64> = dossiers(&self.racine.join("sys/devices/system/cpu"), "cpu")
            .iter()
            .filter_map(|d| entier(d.join("cpufreq/scaling_cur_freq")))
            .filter(|f| *f > 0)
            .map(|f| f as f64)
            .collect();
        (!f.is_empty()).then(|| (f.iter().sum::<f64>() / f.len() as f64 / 1000.0).round_ties_even() as i64)
    }

    fn processus(&self) -> Processus {
        let mut out = HashMap::new();
        let mut lu = Vec::with_capacity(1024);
        for e in fs::read_dir(self.racine.join("proc")).into_iter().flatten().flatten() {
            let Some(pid) = e.file_name().to_str().and_then(|n| n.parse::<u32>().ok()) else { continue };
            lu.clear();
            // fini entre-temps : ignoré
            if fs::File::open(e.path().join("stat")).and_then(|mut f| f.read_to_end(&mut lu)).is_ok()
                && let Some((nom, ticks, pages)) = ligne_stat(&String::from_utf8_lossy(&lu))
            {
                out.insert(pid, (nom, ticks, pages * self.page));
            }
        }
        out
    }

    fn relire_programmes(&mut self, maintenant: Instant) {
        let dt = maintenant.duration_since(self.t_avant).as_secs_f64().max(1e-3);
        let coeurs = self.cpu_avant.len().saturating_sub(1).max(1) as f64;
        let neufs = self.processus();
        let mut top: Vec<Programme> = neufs
            .iter()
            .filter_map(|(pid, (nom, ticks, memoire))| {
                let avant = self.proc_avant.get(pid).filter(|a| a.0 == *nom)?;
                let cpu = 100.0 * (*ticks as f64 - avant.1 as f64) / self.hz / dt / coeurs;
                Some(Programme { nom: nom.clone(), pid: *pid, cpu: (cpu * 10.0).round_ties_even() / 10.0, memoire: *memoire })
            })
            .collect();
        top.sort_by(|a, b| b.cpu.total_cmp(&a.cpu).then(b.memoire.cmp(&a.memoire)).then(a.pid.cmp(&b.pid)));
        top.truncate(8);
        self.proc_avant = neufs;
        self.t_avant = maintenant;
        self.programmes = Some(top);
    }

    // ---------------------------------------------------------------- mémoire, énergie, disque

    fn memoire(&self) -> Memoire {
        let t = lire(self.racine.join("proc/meminfo")).unwrap_or_default();
        let info: HashMap<&str, u64> = t
            .lines()
            .filter_map(|l| {
                let (k, v) = l.split_once(':')?;
                Some((k, v.split_whitespace().next()?.parse::<u64>().ok()? * 1024))
            })
            .collect();
        let v = |k: &str| info.get(k).copied();
        let total = v("MemTotal").unwrap_or(0);
        let dispo = v("MemAvailable").or(v("MemFree")).unwrap_or(0);
        let utilise = total.saturating_sub(dispo);
        let swap = v("SwapTotal").unwrap_or(0).saturating_sub(v("SwapFree").unwrap_or(0));
        Memoire { total, utilise, swap, pourcent: pourcent(utilise as f64, total as f64) }
    }

    fn alimentations(&self) -> Vec<PathBuf> {
        dossiers(&self.racine.join("sys/class/power_supply"), "")
    }

    fn secteur(&self) -> bool {
        self.alimentations().iter().any(|d| {
            matches!(lire(d.join("type")).as_deref(), Some("Mains" | "USB")) && lire(d.join("online")).as_deref() == Some("1")
        })
    }

    fn batterie(&self) -> Option<Batterie> {
        let d = self
            .alimentations()
            .into_iter()
            .find(|d| lire(d.join("type")).as_deref() == Some("Battery") && lire(d.join("present")).as_deref() != Some("0"))?;
        let v = |f: &str| entier(d.join(f)).map(|v| v as f64);
        let watts = v("power_now").map(|p| p / 1e6).or_else(|| Some(v("current_now")? * v("voltage_now")? / 1e12));
        let (plein, neuf) = (v("energy_full").unwrap_or(0.0), v("energy_full_design").unwrap_or(0.0));
        Some(Batterie {
            pourcent: entier(d.join("capacity")),
            etat: lire(d.join("status")).unwrap_or_else(|| "Unknown".into()),
            watts: watts.map(f64::abs),
            energie: v("energy_now").unwrap_or(0.0) / 1e6,
            plein: plein / 1e6,
            sante: (plein != 0.0 && neuf != 0.0).then(|| pourcent(plein, neuf)),
            limite: entier(d.join("charge_control_end_threshold")),
            reste: None,
        })
    }

    fn disque(&self) -> (u64, u64) {
        ["var/home", "home", ""]
            .iter()
            .map(|d| self.racine.join(d))
            .filter(|d| d.is_dir())
            .find_map(|d| rustix::fs::statvfs(&d).ok())
            .map_or((0, 0), |s| ((s.f_blocks - s.f_bfree) * s.f_frsize, s.f_blocks * s.f_frsize))
    }

    // ---------------------------------------------------------------- capteurs

    fn capteurs(&self) -> (Vec<(String, i64)>, Vec<(String, i64)>) {
        let mut temps: Vec<(String, f64)> = vec![];
        let mut fans: Vec<(String, i64)> = vec![];
        for h in dossiers(&self.racine.join("sys/class/hwmon"), "hwmon") {
            let puce = lire(h.join("name")).or_else(|| Some(h.file_name()?.to_str()?.to_string())).unwrap_or_default();
            let chaud = dossiers(&h, "temp")
                .iter()
                .filter(|f| f.to_string_lossy().ends_with("_input"))
                .filter_map(entier)
                .filter(|t| (1..150_000).contains(t))
                .max();
            if let Some(t) = chaud {
                let (nom, t) = (nom_capteur(&puce), t as f64 / 1000.0);
                match temps.iter_mut().find(|(n, _)| n == nom) {
                    Some((_, v)) => *v = v.max(t),
                    None => temps.push((nom.into(), t)),
                }
            }
            for f in dossiers(&h, "fan") {
                let Some(base) = f.to_str().and_then(|f| f.strip_suffix("_input")) else { continue };
                if let Some(v) = entier(&f) {
                    let nom = match lire(format!("{base}_label")).as_deref() {
                        Some("cpu_fan") => "Ventilateur processeur".into(),
                        Some("gpu_fan") => "Ventilateur graphique".into(),
                        Some("mid_fan") => "Ventilateur central".into(),
                        Some(e) if !e.is_empty() => e.into(),
                        _ => format!("Ventilateur {}", fans.len() + 1),
                    };
                    fans.push((nom, v));
                }
            }
        }
        temps.sort_by(|a, b| b.1.total_cmp(&a.1));
        (temps.into_iter().map(|(n, t)| (n, t.round_ties_even() as i64)).collect(), fans)
    }

    // ---------------------------------------------------------------- cartes graphiques

    fn cartes(&mut self, maintenant: Instant) -> Vec<Carte> {
        let pci = self.racine.join("sys/bus/pci/devices");
        let mut out = vec![];
        let mut eveillees = vec![];
        for d in dossiers(&pci, "") {
            if !lire(d.join("class")).is_some_and(|c| c.starts_with("0x03")) {
                continue;
            }
            match lire(d.join("vendor")).as_deref() {
                Some("0x10de") => {
                    let adresse = d.file_name().unwrap_or_default().to_string_lossy().into_owned();
                    let eveillee = lire(d.join("power/runtime_status")).as_deref() == Some("active");
                    if eveillee {
                        eveillees.push((out.len(), adresse));
                    } else {
                        // ni question, ni réponse en retard, ni valeur périmée au réveil
                        self.rtx.remove(&adresse);
                    }
                    out.push(Carte { nom: "RTX (NVIDIA)", rtx: true, eveillee, ..Default::default() });
                }
                Some("0x8086") => {
                    let mhz = dossiers(&d.join("drm"), "card").iter().find_map(|c| {
                        entier(c.join("gt_act_freq_mhz")).filter(|f| *f != 0).or_else(|| entier(c.join("gt_cur_freq_mhz")))
                    });
                    out.push(Carte { nom: "Intel Iris Xe", eveillee: true, mhz, ..Default::default() });
                }
                Some("0x1002") => {
                    let charge = entier(d.join("gpu_busy_percent"));
                    out.push(Carte { nom: "AMD Radeon", eveillee: true, charge, ..Default::default() });
                }
                _ => {}
            }
        }
        let seule = eveillees.len() == 1;
        for (i, adresse) in eveillees {
            (out[i].charge, out[i].degres, out[i].watts) = self.interroger(adresse, seule, &pci, maintenant);
        }
        out
    }

    fn interroger(&mut self, adresse: String, seule: bool, pci: &Path, maintenant: Instant) -> Valeurs {
        let Some(smi) = &self.nvidia else { return Default::default() };
        let q = self.rtx.entry(adresse.clone()).or_insert_with(|| Question {
            prochaine: maintenant,
            valeurs: Default::default(),
            attente: None,
        });
        if q.attente.is_none() && maintenant >= q.prochaine {
            let (tx, rx) = channel();
            let (smi, pci) = (smi.clone(), pci.to_path_buf());
            // le pilote peut mettre une seconde à répondre : jamais dans le fil de l'écran
            let fil = std::thread::spawn(move || {
                let _ = tx.send(if seule { par_smokyd(&pci) } else { par_carte(&smi, &adresse) });
            });
            if self.attendre {
                let _ = fil.join();
            }
            q.attente = Some(rx);
        }
        if let Some(rx) = &q.attente {
            match rx.try_recv() {
                Ok((valeurs, age)) => {
                    let garde = if valeurs.0.unwrap_or(0) < 1 { REPOS } else { JEU };
                    (q.valeurs, q.prochaine, q.attente) = (valeurs, maintenant + garde.saturating_sub(age), None);
                }
                Err(TryRecvError::Disconnected) => (q.prochaine, q.attente) = (maintenant + REPOS, None),
                Err(TryRecvError::Empty) => {}
            }
        }
        q.valeurs
    }

    // ---------------------------------------------------------------- smokyd

    pub fn smokyd(&self) -> Smokyd {
        let lu = lire(self.racine.join("run/smoky/state.json")).and_then(|t| json::lire(&t));
        let Some(e @ Val::Objet(cles)) = &lu else { return Smokyd::default() };
        let nombre = |v: Option<&Val>| v.and_then(Val::nombre).filter(|n| *n >= 0.0);
        let texte = |c: &str| e.get(c).and_then(Val::texte).unwrap_or_default().to_string();
        let avis = texte("hint");
        let avis = if avis == "none" { "" } else { &avis };
        let avis_message = texte("hint_message");
        Smokyd {
            present: !cles.is_empty(),
            mode: texte("mode").to_uppercase(),
            choisi: if let Some(Val::Bool(b)) = e.get("forced") { Some(*b) } else { None },
            cpu_watts: nombre(e.get("cpu_watts")),
            cpu_pl1_w: nombre(e.get("cpu_pl1_w")).map(|w| w.round_ties_even() as i64),
            minutes: nombre(e.get("battery").and_then(|b| b.get("minutes_left"))).map(|m| m.round_ties_even() as i64),
            avis_titre: match avis {
                "beast_released" => "BEAST arrêté sur batterie",
                "xg_detected" => "XG Mobile détecté",
                "xg_enabled_but_absent" => "XG Mobile absent",
                "" if avis_message.is_empty() => "",
                _ => "Avis de smokyd",
            }
            .into(),
            avis_message,
            avis_alerte: avis == "xg_enabled_but_absent",
        }
    }
}

fn pousser(h: &mut VecDeque<f64>, v: f64, max: usize) {
    if h.len() == max {
        h.pop_front();
    }
    h.push_back(v);
}

/// « 202 (nom (avec) espaces) S 1 … » : nom, temps CPU en ticks, pages en mémoire
fn ligne_stat(l: &str) -> Option<(String, u64, u64)> {
    let (debut, fin) = (l.find('(')?, l.rfind(')')?);
    let c: Vec<&str> = l.get(fin + 2..)?.split_whitespace().collect();
    let n = |i: usize| c.get(i)?.parse::<u64>().ok();
    Some((l.get(debut + 1..fin)?.to_string(), n(11)? + n(12)?, n(21)?))
}

fn nom_capteur(puce: &str) -> &str {
    match puce {
        "coretemp" | "k10temp" | "zenpower" => "Processeur",
        "acpitz" => "Carte mère",
        "nvme" => "SSD",
        "iwlwifi_1" => "Wi-Fi",
        "asus" => "ASUS",
        "nvidia" => "RTX",
        "pch_cannonlake" | "pch_tigerlake" | "pch_alderlake" => "Chipset",
        "spd5118" => "Mémoire",
        "BAT0" | "BAT1" => "Batterie",
        p => p,
    }
}

fn duree(secondes: f64) -> String {
    let m = (secondes / 60.0).round_ties_even() as i64;
    if m >= 60 { format!("{} h {:02}", m / 60, m % 60) } else { format!("{m} min") }
}

fn reste(b: &Batterie, s: &Smokyd) -> Option<String> {
    let watts = b.watts.filter(|w| *w > 0.5);
    match (b.etat.as_str(), s.minutes, watts) {
        // le même chiffre que la barre et le panneau Énergie
        ("Discharging", Some(m), _) => Some(duree(m as f64 * 60.0)),
        ("Discharging", _, Some(w)) if b.energie != 0.0 => Some(duree(b.energie / w * 3600.0)),
        ("Charging", _, Some(w)) => {
            let cible = b.plein * b.limite.filter(|l| *l != 0).unwrap_or(100) as f64 / 100.0;
            (cible > b.energie).then(|| duree((cible - b.energie) / w * 3600.0))
        }
        _ => None,
    }
}

/// La seule carte éveillée : même relevé, et même dernier relevé, que la barre et le panneau Énergie. Deux questions décalées
/// de 15 s empêcheraient la carte de s'endormir. Rend aussi l'âge de la réponse.
fn par_smokyd(pci: &Path) -> (Valeurs, Duration) {
    let lu = json::lire(&smokyd::carte::releve(pci));
    let v = |c: &str| lu.as_ref().and_then(|g| g.get(c)).and_then(Val::nombre);
    let age = smokyd::carte::garde()
        .and_then(|f| SystemTime::now().duration_since(fs::metadata(f).ok()?.modified().ok()?).ok())
        .unwrap_or_default();
    ((v("util").map(|u| u as i64), v("temp").map(|t| t as i64), v("power")), if lu.is_some() { age } else { Duration::ZERO })
}

/// Plusieurs cartes éveillées (XG Mobile) : chacune sa question
fn par_carte(smi: &Path, adresse: &str) -> (Valeurs, Duration) {
    let lu = || {
        let mut p = Command::new(smi)
            .args(["-i", &format!("0000{adresse}"), "--query-gpu=utilization.gpu,temperature.gpu,power.draw"])
            .arg("--format=csv,noheader,nounits")
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .ok()?;
        let limite = Instant::now() + Duration::from_secs(3);
        while p.try_wait().ok()?.is_none() {
            if Instant::now() > limite {
                let _ = p.kill(); // sans l'attendre : figé dans le pilote, il nous figerait aussi
                return None;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        let mut t = String::new();
        p.stdout.take()?.read_to_string(&mut t).ok()?;
        let v: Vec<f64> = t.lines().next()?.split(',').map(|x| x.trim().parse()).collect::<Result<_, _>>().ok()?;
        let [u, t, w] = v[..] else { return None };
        Some((Some(u as i64), Some(t as i64), Some(w)))
    };
    (lu().unwrap_or_default(), Duration::ZERO)
}

// -------------------------------------------------------------------- texte

pub fn virgule(v: f64, decimales: usize) -> String {
    format!("{v:.decimales$}").replace('.', ",")
}

pub fn octets(n: u64) -> String {
    let mut n = n as f64;
    for (i, unite) in ["o", "Ko", "Mo", "Go", "To"].into_iter().enumerate() {
        if n < 1024.0 || unite == "To" {
            return format!("{} {unite}", virgule(n, if i < 2 { 0 } else { 1 }));
        }
        n /= 1024.0;
    }
    unreachable!()
}

/// Résumé pour un terminal ou un rapport (`--texte`).
pub fn texte(r: &Releve) -> String {
    let s = &r.smokyd;
    let ou = |t: &str, defaut: &str| if t.is_empty() { defaut.to_string() } else { t.to_string() };
    let mut l = vec![
        format!("Mode : {} · {}", ou(&s.mode, "inconnu"), if r.secteur { "secteur" } else { "batterie" }),
        format!("Processeur : {} %", r.cpu) + &r.mhz.map(|m| format!(" · {m} MHz")).unwrap_or_default(),
        format!("Mémoire : {} / {} ({} %)", octets(r.memoire.utilise), octets(r.memoire.total), r.memoire.pourcent),
    ];
    if let Some(b) = &r.batterie {
        let mut t = format!("Batterie : {} % · {}", b.pourcent.map_or("—".into(), |p| p.to_string()), b.etat);
        t += &b.watts.map(|w| format!(" · {} W", virgule(w, 1))).unwrap_or_default();
        t += &b.reste.as_ref().map(|r| format!(" · {r}")).unwrap_or_default();
        l.push(t);
    }
    if s.present {
        let mut t = format!("smokyd : {}", ou(&s.mode, "mode inconnu"));
        t += s.choisi.map_or("", |c| if c { " · choisi dans Helper" } else { " · automatique" });
        t += &s.cpu_watts.map(|w| format!(" · processeur {} W", virgule(w, 1))).unwrap_or_default();
        t += &s.cpu_pl1_w.map(|w| format!(" · PL1 {w} W")).unwrap_or_default();
        l.push(t);
        if !s.avis_titre.is_empty() {
            let detail = if s.avis_message.is_empty() { String::new() } else { format!(" ({})", s.avis_message) };
            l.push(format!("Avis : {}{detail}", s.avis_titre));
        }
    } else {
        l.push("smokyd : ne répond pas (/run/smoky/state.json absent)".into());
    }
    l.extend(r.temperatures.iter().map(|(n, t)| format!("Température {n} : {t} °C")));
    l.extend(r.ventilateurs.iter().map(|(n, t)| format!("{n} : {t} tr/min")));
    for c in &r.cartes {
        let mut t = format!("{} : {}", c.nom, if c.eveillee { "réveillée" } else { "endormie" });
        if let Some(u) = c.charge {
            t += &format!(" · {u} %");
            t += &c.degres.map(|d| format!(" · {d} °C")).unwrap_or_default();
        }
        l.push(t);
    }
    l.push(format!("Disque : {} / {}", octets(r.disque.0), octets(r.disque.1)));
    let actifs: Vec<String> = r.programmes.iter().take(5).map(|p| format!("{} {:.0} %", p.nom, p.cpu)).collect();
    l.push(format!("Programmes les plus actifs : {}", actifs.join(", ")));
    l.join("\n")
}
