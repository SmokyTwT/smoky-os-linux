//! Carte NVIDIA pour la barre du haut et le panneau Énergie, en BEAST (`smokyctl carte`, une ligne JSON).
//! Remplace depuis la v1.23 le script Python `/usr/libexec/smoky/stats`, relancé toutes les 10 à 30 s, y compris en jeu.
//!
//! Une carte endormie n'est jamais interrogée : `power/runtime_status` est lu dans /sys, ce qui ne réveille rien (v1.06).
//! Une carte éveillée mais inoccupée n'est réinterrogée qu'après 30 s, sinon les questions l'empêcheraient de se rendormir
//! (v1.10, mesuré sur le Z13) ; occupée, au plus toutes les 2,5 s.

use crate::gpu::id_nvidia_smi;
use crate::top::{nom, texte_json};
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::time::Duration;

const VEILLE: &str = "{\"name\":\"RTX en veille\",\"veille\":true,\"procs\":[]}";
const EN_CHARGE: Duration = Duration::from_millis(2500);
const AU_REPOS: Duration = Duration::from_secs(30);
const DELAI: Duration = Duration::from_secs(4);

/// (cartes NVIDIA éveillées, au format de nvidia-smi ; nombre de cartes NVIDIA).
fn cartes(pci: &Path) -> (Vec<String>, usize) {
    let mut d: Vec<PathBuf> = fs::read_dir(pci).into_iter().flatten().flatten().map(|e| e.path()).collect();
    d.sort();
    let lit = |p: PathBuf| fs::read_to_string(p).unwrap_or_default().trim().to_string();
    // la fonction son (0x0403) n'est pas une carte
    d.retain(|c| lit(c.join("vendor")) == "0x10de" && lit(c.join("class")).starts_with("0x03"));
    // sans gestion d'énergie (fichier absent) : toujours éveillée
    let eveillees = d.iter()
        .filter(|c| !matches!(lit(c.join("power/runtime_status")).as_str(), "suspended" | "suspending" | "error"))
        .filter_map(|c| c.file_name()?.to_str().map(id_nvidia_smi))
        .collect();
    (eveillees, d.len())
}

/// Contenu du premier élément `<nom …>…</nom>`. Suffit pour nvidia-smi : aucun élément lu n'en contient un du même nom.
fn element<'a>(xml: &'a str, nom: &str) -> Option<&'a str> {
    let (ouvre, ferme) = (format!("<{}", nom), format!("</{}>", nom));
    let debut = xml.match_indices(&ouvre).map(|(i, _)| i + ouvre.len())
        .find(|i| xml[*i..].starts_with(['>', ' ']))?;
    let r = &xml[debut..];
    let r = &r[r.find('>')? + 1..];
    Some(r[..r.find(&ferme)?].trim())
}

/// Tous les éléments `<nom …>` qui se suivent.
fn elements<'a>(xml: &'a str, nom: &str) -> Vec<&'a str> {
    let ferme = format!("</{}>", nom);
    xml.split_inclusive(&ferme).filter_map(|m| element(m, nom)).collect()
}

/// Nombre en tête d'un élément (« 61 C »), en suivant un chemin ; None si « N/A ».
fn nombre(xml: &str, chemin: &[&str]) -> Option<f64> {
    chemin.iter().try_fold(xml, |x, n| element(x, n))?.split_whitespace().next()?.parse().ok().filter(|v: &f64| v.is_finite())
}

fn decode(s: &str) -> String {
    s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", "\"").replace("&apos;", "'").replace("&amp;", "&")
}

/// Réponse de « nvidia-smi -q -x » en JSON ; None si elle est incomplète ou sans carte. Le XG Mobile passe devant la 3050 Ti.
fn lire(xml: &str) -> Option<String> {
    let journal = element(xml, "nvidia_smi_log")?;
    let gpus = elements(journal, "gpu");
    let g = *gpus.iter().rfind(|g| element(g, "product_name").is_some_and(|n| n.contains("3080"))).or(gpus.first())?;

    let mut applis: Vec<(String, f64)> = Vec::new();
    for p in elements(element(g, "processes").unwrap_or(""), "process_info") {
        let chemin = decode(element(p, "process_name").filter(|n| !n.is_empty()).unwrap_or("?"));
        let court = chemin.trim_end_matches('/').rsplit('/').next().unwrap_or("?");
        let n = nom(element(p, "pid").and_then(|v| v.parse().ok()).unwrap_or(0), court);
        let mio = nombre(p, &["used_memory"]).unwrap_or(0.0);
        match applis.iter_mut().find(|(x, _)| *x == n) {
            Some((_, m)) => *m += mio,
            None => applis.push((n, mio)),
        }
    }
    applis.sort_by(|a, b| b.1.total_cmp(&a.1));
    let applis: Vec<String> = applis.iter().take(3).map(|(n, m)| {
        let val = if *m >= 1024.0 { format!("{:.1} Go", m / 1024.0).replace('.', ",") } else { format!("{:.0} Mo", m) };
        format!("{{\"name\":{},\"val\":\"{}\"}}", texte_json(n), val)
    }).collect();

    let num = |c: &[&str]| nombre(g, c).map_or("null".to_string(), |v| v.to_string());
    let watts = ["power_draw", "instant_power_draw", "average_power_draw"].iter()
        .flat_map(|d| ["gpu_power_readings", "power_readings"].map(|b| [b, *d]))
        .find_map(|c| nombre(g, &c)).map_or("null".to_string(), |v| v.to_string());
    Some(format!(
        "{{\"name\":{},\"temp\":{},\"power\":{},\"clock\":{},\"util\":{},\"mem_used\":{},\"mem_total\":{},\"procs\":[{}]}}",
        texte_json(&decode(element(g, "product_name").unwrap_or("GPU")).replace("NVIDIA GeForce ", "")),
        num(&["temperature", "gpu_temp"]), watts, num(&["clocks", "graphics_clock"]), num(&["utilization", "gpu_util"]),
        num(&["fb_memory_usage", "used"]), num(&["fb_memory_usage", "total"]), applis.join(",")))
}

/// Sortie de nvidia-smi, abandonné s'il ne répond pas à temps (pilote figé) : la barre ne doit pas s'accumuler derrière lui.
fn interroger(ids: &[String]) -> Option<String> {
    let smi = std::env::var("SMOKY_NVIDIA_SMI").unwrap_or_else(|_| "nvidia-smi".into());
    let mut p = Command::new(smi).args(["-q", "-x", "-i", &ids.join(",")])
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().ok()?;
    let mut sortie = p.stdout.take()?;
    let (tx, rx) = mpsc::channel();
    std::thread::spawn(move || {
        let mut b = Vec::new();
        let _ = sortie.read_to_end(&mut b);
        let _ = tx.send(b);
    });
    let recu = rx.recv_timeout(DELAI).ok();
    if recu.is_none() {
        let _ = p.kill();       // pas de wait : bloqué dans le pilote, il nous bloquerait aussi
        return None;
    }
    let _ = p.wait();
    recu.map(|b| String::from_utf8_lossy(&b).into_owned())
}

/// Combien de temps garder cette réponse.
fn validite(g: &str) -> Duration {
    let charge = g.split_once("\"util\":").and_then(|(_, r)| r.split([',', '}']).next()?.trim().parse::<f64>().ok());
    if g.starts_with('{') && charge.unwrap_or(0.0) < 1.0 { AU_REPOS } else { EN_CHARGE }
}

/// Dernière réponse, partagée par la barre, le panneau Énergie et SMOKY Moniteur : une carte au repos n'est interrogée qu'une fois.
pub fn garde() -> Option<PathBuf> {
    std::env::var_os("XDG_RUNTIME_DIR").filter(|v| !v.is_empty()).map(|d| PathBuf::from(d).join("smoky-carte.json"))
}

/// La carte, « RTX en veille », ou null sans carte NVIDIA.
pub fn releve(pci: &Path) -> String {
    let (eveillees, toutes) = cartes(pci);
    if eveillees.is_empty() {
        return if toutes > 0 { VEILLE } else { "null" }.to_string();
    }
    let garde = garde();
    let recente = garde.as_ref().and_then(|f| {
        let age = fs::metadata(f).ok()?.modified().ok()?.elapsed().ok()?;
        fs::read_to_string(f).ok().filter(|g| !g.is_empty() && age < validite(g))
    });
    recente.unwrap_or_else(|| {
        let g = interroger(&eveillees).as_deref().and_then(lire).unwrap_or_else(|| "null".to_string());
        if let Some(f) = garde {
            let _ = crate::write_atomic(&f, &g);
        }
        g
    })
}

/// `{"gpu": …}`
pub fn json() -> String {
    let pci = PathBuf::from(std::env::var("SMOKY_PCI").unwrap_or_else(|_| "/sys/bus/pci/devices".into()));
    format!("{{\"gpu\":{}}}", releve(&pci))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn gpu(nom: &str, util: &str, applis: &str) -> String {
        format!("<gpu id=\"00000000:01:00.0\"><product_name>{nom}</product_name><fb_memory_usage><total>4096 MiB</total>\
                 <used>12 MiB</used></fb_memory_usage><utilization><gpu_util>{util}</gpu_util></utilization><temperature>\
                 <gpu_temp>61 C</gpu_temp></temperature><gpu_power_readings><power_state>P8</power_state><power_draw>N/A</power_draw>\
                 <instant_power_draw>9.50 W</instant_power_draw></gpu_power_readings><clocks_event_reasons><x>1</x></clocks_event_reasons>\
                 <clocks><graphics_clock>1035 MHz</graphics_clock></clocks><processes>{applis}</processes></gpu>")
    }
    fn journal(g: &str) -> String {
        format!("<?xml version=\"1.0\"?>\n<!DOCTYPE nvidia_smi_log SYSTEM \"nvsmi_device_v12.dtd\">\n<nvidia_smi_log>{g}</nvidia_smi_log>")
    }
    fn appli(nom: &str, mio: &str) -> String {
        format!("<process_info><pid>0</pid><process_name>{nom}</process_name><used_memory>{mio}</used_memory></process_info>")
    }

    #[test]
    fn mesures_et_applis() {
        std::env::set_var("SMOKY_PROC", "/nulle-part");
        let a = appli("/opt/a &amp; b\"", "300 MiB") + &appli("/usr/bin/kwin_wayland", "1 MiB") + &appli("/usr/bin/steam", "900 MiB")
            + &appli("steamwebhelper", "2048 MiB") + &appli("x", "N/A");
        assert_eq!(lire(&journal(&gpu("NVIDIA GeForce RTX 3050 Ti Laptop GPU", "3 %", &a))).unwrap(),
                   "{\"name\":\"RTX 3050 Ti Laptop GPU\",\"temp\":61,\"power\":9.5,\"clock\":1035,\"util\":3,\"mem_used\":12,\
                    \"mem_total\":4096,\"procs\":[{\"name\":\"Steam\",\"val\":\"2,9 Go\"},{\"name\":\"a & b\\\"\",\"val\":\"300 Mo\"},\
                    {\"name\":\"Affichage (KWin)\",\"val\":\"1 Mo\"}]}");
    }

    #[test]
    fn xg_mobile_d_abord_et_reponse_incomplete() {
        let deux = journal(&(gpu("RTX 3050 Ti", "0 %", "") + &gpu("NVIDIA GeForce RTX 3080", "N/A", "")));
        let j = lire(&deux).unwrap();
        assert!(j.contains("\"name\":\"RTX 3080\"") && j.contains("\"util\":null"), "{j}");
        for n in 0..deux.len() {
            assert_eq!(lire(&deux[..n]), None, "réponse coupée à {n}");
        }
        assert_eq!(lire("No devices were found"), None);
        assert_eq!(lire(&journal("")), None);
    }

    #[test]
    fn duree_de_garde() {
        assert_eq!(validite("{\"util\":0,\"x\":1}"), AU_REPOS);
        assert_eq!(validite("{\"util\":null}"), AU_REPOS);
        assert_eq!(validite("{\"util\":87}"), EN_CHARGE);
        assert_eq!(validite("null"), EN_CHARGE);
    }
}
