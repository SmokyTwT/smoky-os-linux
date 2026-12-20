//! Démon réel contre un faux /sys et un faux nvidia-smi : en BEAST, la RTX 3050 Ti reçoit sa limite maximale,
//! n'est jamais interrogée pendant sa veille, et la reçoit de nouveau à son réveil (v1.08 : mesuré sur le Z13,
//! la veille profonde D3cold remet la limite d'usine).
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::thread::sleep;
use std::time::{Duration, Instant};

fn put(root: &Path, rel: &str, v: &str) {
    let p = root.join(rel);
    fs::create_dir_all(p.parent().unwrap()).unwrap();
    fs::write(p, v).unwrap();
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
fn limite_rendue_a_chaque_reveil_jamais_pendant_la_veille() {
    let base: PathBuf = std::env::temp_dir().join(format!("smokyd-rtx-{}", std::process::id()));
    let _ = fs::remove_dir_all(&base);
    let (root, run, bin) = (base.join("root"), base.join("run"), base.join("bin"));
    put(&root, "sys/class/power_supply/AC0/type", "Mains");
    put(&root, "sys/class/power_supply/AC0/online", "1");
    let carte = "sys/bus/pci/devices/0000:01:00.0";
    put(&root, &format!("{}/vendor", carte), "0x10de\n");
    put(&root, &format!("{}/device", carte), "0x25a0\n");
    put(&root, &format!("{}/power/runtime_status", carte), "active\n");
    fs::create_dir_all(root.join("sys/bus/pci/drivers/nvidia")).unwrap();
    std::os::unix::fs::symlink(root.join("sys/bus/pci/drivers/nvidia"), root.join(carte).join("driver")).unwrap();

    // Faux nvidia-smi (commandes internes du shell seulement : PATH ne contient que lui) : note ses appels, garde la limite appliquée dans un fichier (35 W d'usine, 40 W maximum)
    let (journal, limite) = (base.join("appels"), base.join("limite"));
    fs::write(&limite, "35.00\n").unwrap();
    fs::create_dir_all(&bin).unwrap();
    let smi = bin.join("nvidia-smi");
    fs::write(&smi, format!(
        "#!/bin/sh\necho \"$*\" >> '{j}'\ncase \"$*\" in *-pl*) for a; do w=$a; done; echo \"$w.00\" > '{l}' ;;\n\
         *) read v < '{l}'; echo \"35.00, 40.00, $v\" ;; esac\n",
        j = journal.display(), l = limite.display())).unwrap();
    fs::set_permissions(&smi, fs::Permissions::from_mode(0o755)).unwrap();
    put(&base, "smokyd.conf", "poll_secs=1\n");
    put(&base, "settings.txt", "profile=beast\n");

    let _d = Demon(
        Command::new(env!("CARGO_BIN_EXE_smokyd"))
            .env("SMOKY_SYSFS_ROOT", &root)
            .env("SMOKY_RUN_DIR", &run)
            .env("SMOKY_CONF", base.join("smokyd.conf"))
            .env("SMOKY_SETTINGS", base.join("settings.txt"))
            .env("PATH", &bin)
            .spawn()
            .expect("smokyd"),
    );
    let lim = || fs::read_to_string(&limite).unwrap_or_default().trim().to_string();
    let appels = || fs::read_to_string(&journal).unwrap_or_default();

    // 1. BEAST, carte éveillée : 40 W
    assert!(attendre(|| lim() == "40.00"), "limite pas relevée en BEAST : {} / {}", lim(), appels());
    assert!(attendre(|| run.join("rtx_relevee").exists()));

    // 2. Veille profonde : le pilote repart à 35 W ; smokyd ne doit plus appeler nvidia-smi (il la réveillerait)
    put(&root, &format!("{}/power/runtime_status", carte), "suspended\n");
    fs::write(&limite, "35.00\n").unwrap();
    assert!(attendre(|| !run.join("rtx_relevee").exists()), "veille non vue");
    fs::write(&journal, "").unwrap();
    sleep(Duration::from_millis(2500));
    assert_eq!(appels(), "", "nvidia-smi appelé pendant la veille de la carte");

    // 3. Réveil (un jeu, une vidéo) : 40 W de nouveau
    put(&root, &format!("{}/power/runtime_status", carte), "active\n");
    assert!(attendre(|| lim() == "40.00"), "limite pas rendue au réveil : {} / {}", lim(), appels());
    assert!(attendre(|| run.join("rtx_relevee").exists()));
    let _ = fs::remove_dir_all(&base);
}
