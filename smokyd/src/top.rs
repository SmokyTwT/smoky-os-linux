//! Applis qui utilisent le plus le processeur, pour le panneau Énergie.
//! Honnête : Linux ne mesure pas la consommation par appli, on montre donc la part de processeur.
//! La part de chaque appli est celle de tout le temps écoulé depuis le relevé précédent.

use std::collections::HashMap;
use std::fs;
use std::os::raw::{c_int, c_long};
use std::path::PathBuf;

const TOP_BATTERIE: f64 = 30.0;
const TOP_SECTEUR: f64 = 10.0;

const NOMS: [(&str, &str); 20] = [
    ("firefox", "Navigateur"), ("firefox-bin", "Navigateur"), ("Isolated Web Co", "Navigateur"), ("Web Content", "Navigateur"),
    ("kwin_wayland", "Affichage (KWin)"), ("plasmashell", "Bureau (Plasma)"), ("konsole", "Terminal"), ("kate", "Éditeur"),
    ("steam", "Steam"), ("steamwebhelper", "Steam"), ("Xwayland", "Applis X11"), ("baloo_file", "Indexation"),
    ("systemsettings", "Paramètres"), ("discover", "Logithèque"), ("spectacle", "Capture d'écran"),
    ("smoky-moniteur", "SMOKY Moniteur"), ("smoky-budget", "SMOKY Budget"), ("smoky-jeux", "SMOKY Jeux"), ("smoky-musique", "SMOKY Musique"),
    ("smoky-nas", "SMOKY NAS"),
];
const SMOKY: [(&str, &str); 9] = [
    ("smoky_notes", "SMOKY Notes"), ("smoky_planner", "SMOKY Planner"), ("smoky_campus", "SMOKY Campus"),
    ("smoky_budget", "SMOKY Budget"), ("smoky_fichiers", "SMOKY Fichiers"), ("smoky_visionneuse", "SMOKY Visionneuse"),
    ("smoky-visionneuse", "SMOKY Visionneuse"), ("smoky_helper", "SMOKY Helper"), ("smoky-helper", "SMOKY Helper"),
];

#[repr(C)]
struct Timespec {
    s: c_long,
    ns: c_long,
}
extern "C" {
    fn clock_gettime(horloge: c_int, t: *mut Timespec) -> c_int;
    fn sysconf(nom: c_int) -> c_long;
}

/// Horloge qui ne compte pas la veille (CLOCK_MONOTONIC) : la part de processeur reste juste après un réveil.
fn horloge() -> f64 {
    let mut t = Timespec { s: 0, ns: 0 };
    unsafe { clock_gettime(1, &mut t) };
    t.s as f64 + t.ns as f64 / 1e9
}

fn proc_dir() -> PathBuf {
    PathBuf::from(std::env::var("SMOKY_PROC").unwrap_or_else(|_| "/proc".into()))
}

pub(crate) fn nom(pid: u32, comm: &str) -> String {
    let brut = fs::read(proc_dir().join(pid.to_string()).join("cmdline")).unwrap_or_default();
    let cmd = String::from_utf8_lossy(&brut).replace('\0', " ");
    if let Some((_, n)) = SMOKY.iter().find(|(k, _)| cmd.contains(k)) {
        return n.to_string();
    }
    if comm.starts_with("python") && !cmd.trim().is_empty() {
        let a: Vec<&str> = cmd.split_whitespace().collect();
        if let Some(m) = a.iter().position(|x| *x == "-m").and_then(|i| a.get(i + 1)) {
            return m.to_string();
        }
        let script = a.iter().skip(1).find(|x| x.ends_with(".py") || x.contains('/'));
        return script.map_or(comm, |s| s.trim_end_matches('/').rsplit('/').next().unwrap_or(s)).to_string();
    }
    NOMS.iter().find(|(k, _)| *k == comm).map_or(comm, |(_, n)| n).to_string()
}

/// (nom court, tics de processeur) de chaque processus.
fn releve() -> HashMap<u32, (String, u64)> {
    let mut m = HashMap::new();
    for e in fs::read_dir(proc_dir()).into_iter().flatten().flatten() {
        let Some(pid) = e.file_name().to_str().and_then(|n| n.parse::<u32>().ok()) else { continue };
        let Ok(brut) = fs::read(e.path().join("stat")) else { continue };
        let t = String::from_utf8_lossy(&brut);
        let (Some(a), Some(b)) = (t.find('('), t.rfind(')')) else { continue };
        let f: Vec<&str> = t[b + 1..].split_whitespace().collect();
        let tics = |i: usize| f.get(i).and_then(|v| v.parse::<u64>().ok());
        if let (Some(u), Some(s)) = (tics(11), tics(12)) {
            m.insert(pid, (t[a + 1..b].to_string(), u + s));
        }
    }
    m
}

pub(crate) fn texte_json(s: &str) -> String {
    let mut o = String::from("\"");
    for c in s.chars() {
        match c {
            '"' | '\\' => o.extend(['\\', c]),
            c if (c as u32) < 0x20 => o.push_str(&format!("\\u{:04x}", c as u32)),
            c => o.push(c),
        }
    }
    o + "\""
}

/// Les 3 premières applis en JSON, si le relevé précédent est assez vieux ; None : rien de nouveau à montrer.
pub fn si_du(secteur: bool) -> Option<String> {
    let dossier = std::env::var_os("XDG_RUNTIME_DIR").filter(|v| !v.is_empty())?;
    let garde = PathBuf::from(dossier).join("smoky-top");
    let t = horloge();
    let avant = fs::read_to_string(&garde).unwrap_or_default();
    let mut lignes = avant.lines();
    let t0: Option<f64> = lignes.next().and_then(|l| l.parse().ok()).filter(|x| *x <= t);
    // un peu moins que la période : les deux cadences (15 et 30 s) ne tombent pas à la milliseconde près
    if t0.is_some_and(|x| t - x < if secteur { TOP_SECTEUR } else { TOP_BATTERIE } - 1.0) {
        return None;
    }
    let vus: HashMap<u32, u64> = lignes.filter_map(|l| l.split_once(' ')).filter_map(|(p, n)| Some((p.parse().ok()?, n.parse().ok()?))).collect();
    let m = releve();
    let mut s = format!("{}\n", t);
    for (p, (_, n)) in &m {
        s.push_str(&format!("{} {}\n", p, n));
    }
    let tmp = garde.with_extension("tmp");
    let _ = fs::write(&tmp, s).and_then(|_| fs::rename(&tmp, &garde));
    let dt = t - t0?;
    let hz = unsafe { sysconf(2) }.max(1) as f64;                 // _SC_CLK_TCK
    let coeurs = unsafe { sysconf(84) }.max(1) as f64;            // _SC_NPROCESSORS_ONLN
    let mut parts: HashMap<String, f64> = HashMap::new();
    for (p, (comm, n)) in &m {
        if let Some(d) = vus.get(p).and_then(|v| n.checked_sub(*v)).filter(|d| *d > 0) {
            *parts.entry(nom(*p, comm)).or_default() += d as f64 / hz / dt / coeurs * 100.0;
        }
    }
    let mut v: Vec<(String, f64)> = parts.into_iter().filter(|(_, x)| *x >= 0.1).collect();
    v.sort_by(|a, b| b.1.total_cmp(&a.1).then_with(|| a.0.cmp(&b.0)));
    let l: Vec<String> = v.iter().take(3).map(|(k, x)| {
        let val = if *x < 10.0 { format!("{:.1}", x).replace('.', ",") } else { format!("{:.0}", x) };
        format!("{{\"name\":{},\"val\":\"{} %\"}}", texte_json(k), val)
    }).collect();
    Some(format!("[{}]", l.join(",")))
}
