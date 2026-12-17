//! Démon réel contre un faux /sys : PL1 à 35 W en SECTEUR, valeur d'avant rendue en SILENT.
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::thread::sleep;
use std::time::{Duration, Instant};

fn put(root: &Path, rel: &str, v: &str) {
    let p = root.join(rel);
    fs::create_dir_all(p.parent().unwrap()).unwrap();
    fs::write(p, v).unwrap();
}

fn pl1(root: &Path) -> String {
    fs::read_to_string(root.join("sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw")).unwrap()
}

fn attendre(mut ok: impl FnMut() -> bool) -> bool {
    let t = Instant::now();
    while t.elapsed() < Duration::from_secs(10) {
        if ok() {
            return true;
        }
        sleep(Duration::from_millis(100));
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

#[test]
fn pl1_secteur_puis_rendue_sur_batterie() {
    let base: PathBuf = std::env::temp_dir().join(format!("smokyd-pl1-{}", std::process::id()));
    let _ = fs::remove_dir_all(&base);
    let (root, run) = (base.join("root"), base.join("run"));
    put(&root, "sys/class/power_supply/AC0/type", "Mains");
    put(&root, "sys/class/power_supply/AC0/online", "1");
    put(&root, "sys/class/power_supply/BAT0/type", "Battery");
    put(&root, "sys/class/power_supply/BAT0/capacity", "60");
    put(&root, "sys/class/power_supply/BAT0/status", "Not charging");
    put(&root, "sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw", "60000000");
    put(&base, "smokyd.conf", "poll_secs=1\npl1_secteur=35\npl1_silent=usine\n");

    let _d = Demon(
        Command::new(env!("CARGO_BIN_EXE_smokyd"))
            .env("SMOKY_SYSFS_ROOT", &root)
            .env("SMOKY_RUN_DIR", &run)
            .env("SMOKY_CONF", base.join("smokyd.conf"))
            .env("SMOKY_SETTINGS", base.join("settings.json"))
            .env("PATH", "/nonexistent")
            .spawn()
            .expect("smokyd"),
    );

    assert!(attendre(|| pl1(&root) == "35000000"), "PL1 pas réglée à 35 W en SECTEUR : {}", pl1(&root));
    assert_eq!(fs::read_to_string(run.join("pl1_avant")).unwrap().trim(), "60");
    assert!(attendre(|| fs::read_to_string(run.join("state.json")).map(|s| s.contains("\"cpu_pl1_w\":35")).unwrap_or(false)));

    // Le micrologiciel remet sa valeur : smokyd réaffirme 35 W
    put(&root, "sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw", "60000000");
    assert!(attendre(|| pl1(&root) == "35000000"));

    // Débranché → SILENT (« usine ») : la valeur d'avant est rendue une fois, puis plus rien n'est imposé
    put(&root, "sys/class/power_supply/AC0/online", "0");
    put(&root, "sys/class/power_supply/BAT0/status", "Discharging");
    assert!(attendre(|| pl1(&root) == "60000000"), "PL1 d'avant pas rendue : {}", pl1(&root));
    assert!(attendre(|| !run.join("pl1_avant").exists()));
    put(&root, "sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw", "28000000"); // valeur batterie du micrologiciel
    sleep(Duration::from_millis(2500));
    assert_eq!(pl1(&root), "28000000", "smokyd ne doit pas toucher à la valeur du micrologiciel en SILENT");
    let _ = fs::remove_dir_all(&base);
}
