//! Démon réel contre un faux /sys : la PL2 suit la température, l'usine est rendue, même après un redémarrage de smokyd.
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::thread::sleep;
use std::time::{Duration, Instant};

const PL1: &str = "sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw";
const PL2: &str = "sys/class/powercap/intel-rapl:0/constraint_1_power_limit_uw";
const TEMP: &str = "sys/class/thermal/thermal_zone0/temp";

fn put(root: &Path, rel: &str, v: &str) {
    let p = root.join(rel);
    fs::create_dir_all(p.parent().unwrap()).unwrap();
    fs::write(p, v).unwrap();
}

fn watts(root: &Path, rel: &str) -> u64 {
    // le démon peut être en train d'écrire (fichier ordinaire, vidé puis rempli)
    fs::read_to_string(root.join(rel)).ok().and_then(|t| t.trim().parse::<u64>().ok()).unwrap_or(0) / 1_000_000
}

fn attendre(mut ok: impl FnMut() -> bool) -> bool {
    let t = Instant::now();
    while t.elapsed() < Duration::from_secs(20) {
        if ok() {
            return true;
        }
        sleep(Duration::from_millis(50));
    }
    false
}

struct Demon(Child);
impl Drop for Demon {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

struct Banc {
    base: PathBuf,
    root: PathBuf,
    run: PathBuf,
}

impl Banc {
    fn nouveau(nom: &str, conf: &str) -> Banc {
        let base = std::env::temp_dir().join(format!("smokyd-chaleur-{}-{}", nom, std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let b = Banc { root: base.join("root"), run: base.join("run"), base };
        b.put("sys/class/power_supply/AC0/type", "Mains");
        b.put("sys/class/power_supply/AC0/online", "1");
        b.put("sys/class/power_supply/BAT0/type", "Battery");
        b.put("sys/class/power_supply/BAT0/capacity", "60");
        b.put("sys/class/power_supply/BAT0/status", "Not charging");
        b.put("sys/class/thermal/thermal_zone0/type", "x86_pkg_temp");
        b.put(TEMP, "60000");
        b.put(PL1, "60000000");
        b.put(PL2, "115000000");
        b.put("sys/class/powercap/intel-rapl:0/constraint_1_name", "short_term");
        put(&b.base, "smokyd.conf", &format!("poll_secs=1\n{}", conf));
        b
    }
    fn put(&self, rel: &str, v: &str) {
        put(&self.root, rel, v)
    }
    fn demon(&self) -> Demon {
        Demon(
            Command::new(env!("CARGO_BIN_EXE_smokyd"))
                .env("SMOKY_SYSFS_ROOT", &self.root)
                .env("SMOKY_RUN_DIR", &self.run)
                .env("SMOKY_CONF", self.base.join("smokyd.conf"))
                .env("SMOKY_SETTINGS", self.base.join("settings.json"))
                .env("PATH", "/nonexistent")
                .stderr(Stdio::null())
                .spawn()
                .expect("smokyd"),
        )
    }
    fn etat(&self) -> String {
        fs::read_to_string(self.run.join("state.json")).unwrap_or_default()
    }
}

impl Drop for Banc {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.base);
    }
}

#[test]
fn chaud_limite_puis_usine_rendue() {
    // PL1 d'usine, comme en BEAST
    let b = Banc::nouveau("cycle", "pl1_secteur=usine\n");
    let _d = b.demon();
    assert!(attendre(|| b.etat().contains("\"thermal_limit_w\":null")));
    assert_eq!((watts(&b.root, PL1), watts(&b.root, PL2)), (60, 115), "à froid, rien ne change");

    b.put(TEMP, "97000");
    assert!(attendre(|| (1..=50).contains(&watts(&b.root, PL2))), "PL2 : {} W", watts(&b.root, PL2));
    assert!(attendre(|| (1..=50).contains(&watts(&b.root, PL1))), "PL1 : {} W", watts(&b.root, PL1));
    assert!(attendre(|| !b.etat().contains("\"thermal_limit_w\":null")));
    assert!(fs::read_to_string(b.run.join("pl2_avant")).unwrap().starts_with("115 "));

    // SILENT : la limite d'usine revient tout de suite
    b.put(TEMP, "60000");
    b.put("sys/class/power_supply/AC0/online", "0");
    b.put("sys/class/power_supply/BAT0/status", "Discharging");
    assert!(attendre(|| watts(&b.root, PL2) == 115 && watts(&b.root, PL1) == 60),
            "pas rendues : {} / {}", watts(&b.root, PL1), watts(&b.root, PL2));
    assert!(attendre(|| !b.run.join("pl2_avant").exists() && !b.run.join("pl1_avant").exists()));
}

#[test]
fn redemarrage_de_smokyd_rend_l_usine() {
    let b = Banc::nouveau("reprise", "");
    let d = b.demon();
    b.put(TEMP, "97000");
    assert!(attendre(|| (1..=50).contains(&watts(&b.root, PL2))));
    drop(d); // tué net, limite posée
    b.put(TEMP, "50000");
    let _d = b.demon();
    assert!(attendre(|| watts(&b.root, PL2) == 115), "PL2 d'usine perdue : {} W", watts(&b.root, PL2));
}

#[test]
fn coupe_dans_smokyd_conf() {
    let b = Banc::nouveau("coupe", "temp_max=0\npl1_secteur=usine\n");
    b.put(TEMP, "97000");
    let _d = b.demon();
    assert!(attendre(|| b.etat().contains("\"cpu_temp_c\":97")));
    sleep(Duration::from_secs(3));
    assert_eq!((watts(&b.root, PL1), watts(&b.root, PL2)), (60, 115));
}

#[test]
fn valeur_du_micrologiciel_gardee_au_debranchement() {
    let b = Banc::nouveau("firmware", "");
    let _d = b.demon();
    b.put(TEMP, "97000");
    assert!(attendre(|| (1..=50).contains(&watts(&b.root, PL2))));
    // le micrologiciel pose sa valeur « batterie » en même temps que le chargeur part
    b.put("sys/class/power_supply/BAT0/status", "Discharging");
    b.put("sys/class/power_supply/AC0/online", "0");
    b.put(PL2, "64000000");
    b.put(TEMP, "60000");
    assert!(attendre(|| !b.run.join("pl2_avant").exists()));
    assert_eq!(watts(&b.root, PL2), 64);
}

#[test]
fn arret_de_smokyd_rend_l_usine() {
    // systemd lance « smokyd rendre » après chaque arrêt, plantage compris : sinon 28 W jusqu'au redémarrage du PC
    let unite = fs::read_to_string(Path::new(env!("CARGO_MANIFEST_DIR")).join("../system/usr/lib/systemd/system/smokyd.service"));
    if let Ok(u) = unite {
        assert!(u.lines().any(|l| l == "ExecStopPost=-/usr/bin/smokyd rendre"));
    }
    let b = Banc::nouveau("arret", "");
    let d = b.demon();
    b.put(TEMP, "97000");
    assert!(attendre(|| (1..=50).contains(&watts(&b.root, PL2)) && watts(&b.root, PL1) <= 35));
    drop(d);
    let ok = Command::new(env!("CARGO_BIN_EXE_smokyd")).arg("rendre")
        .env("SMOKY_SYSFS_ROOT", &b.root).env("SMOKY_RUN_DIR", &b.run).stderr(Stdio::null()).status().unwrap();
    assert!(ok.success());
    assert_eq!((watts(&b.root, PL1), watts(&b.root, PL2)), (60, 115));
    assert!(!b.run.join("pl1_avant").exists() && !b.run.join("pl2_avant").exists());
}

#[test]
fn pl1_du_micrologiciel_gardee_au_debranchement() {
    let b = Banc::nouveau("firmware-pl1", "pl1_secteur=usine\n");
    let _d = b.demon();
    b.put(TEMP, "97000");
    assert!(attendre(|| (1..=50).contains(&watts(&b.root, PL1))));
    b.put("sys/class/power_supply/BAT0/status", "Discharging");
    b.put(PL1, "55000000");
    b.put("sys/class/power_supply/AC0/online", "0");
    b.put(TEMP, "60000");
    assert!(attendre(|| b.etat().contains("SILENT") && !b.run.join("pl1_avant").exists()));
    assert_eq!(watts(&b.root, PL1), 55, "la valeur sur batterie du micrologiciel est écrasée");
}

#[test]
fn capteur_apparu_apres_smokyd() {
    let b = Banc::nouveau("tard", "");
    fs::remove_dir_all(b.root.join("sys/class/thermal/thermal_zone0")).unwrap();
    let _d = b.demon();
    assert!(attendre(|| b.etat().contains("\"cpu_temp_c\":null")));
    b.put("sys/class/thermal/thermal_zone3/type", "x86_pkg_temp");
    b.put("sys/class/thermal/thermal_zone3/temp", "97000");
    assert!(attendre(|| (1..=50).contains(&watts(&b.root, PL2))), "régulateur coupé pour toute la session");
}

#[test]
fn capteur_perdu_ou_absurde() {
    let b = Banc::nouveau("perdu", "");
    // 250 °C : lecture fausse, rien à limiter
    b.put(TEMP, "250000");
    let _d = b.demon();
    assert!(attendre(|| b.etat().contains("\"thermal_limit_w\":null")));
    sleep(Duration::from_secs(4));
    assert_eq!(watts(&b.root, PL2), 115);
    b.put(TEMP, "97000");
    assert!(attendre(|| (1..=50).contains(&watts(&b.root, PL2))));
    // plus de capteur : la limite ne reste pas pour toujours, le micrologiciel a ses propres protections
    fs::remove_dir_all(b.root.join("sys/class/thermal/thermal_zone0")).unwrap();
    assert!(attendre(|| watts(&b.root, PL2) == 115), "limite gardée sans capteur : {} W", watts(&b.root, PL2));
}
