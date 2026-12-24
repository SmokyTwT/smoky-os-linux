//! Un faux Z13 (/proc et /sys inventés) et ses écrans, dessinés sans bureau : tests, `verifier-image.sh`, captures.

use crate::interface::Interface;
use crate::releves::Moniteur;
use smoky_socle::capture::{SansEcran, polices_du_depot, sans_ecran};
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::rc::Rc;
use std::time::{Duration, Instant};

pub const ECRANS: [&str; 6] = ["bureau", "beast", "avis", "repos", "sans-smokyd", "vide"];

/// Dossier provisoire, effacé avec lui.
pub struct Banc(pub PathBuf);

impl Drop for Banc {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

impl Banc {
    pub fn vide() -> Self {
        static N: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
        let n = N.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let d = std::env::temp_dir().join(format!("smoky-moniteur-{}-{n}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        Banc(d)
    }

    pub fn ecrire(&self, chemin: &str, texte: impl ToString) {
        let f = self.0.join(chemin);
        let _ = std::fs::create_dir_all(f.parent().expect("dossier"));
        let _ = std::fs::write(f, texte.to_string() + "\n");
    }

    /// Ce que montre le Z13 sur batterie, RTX endormie.
    pub fn z13() -> Self {
        let b = Self::vide();
        b.cpu(1000, 500);
        b.ecrire("proc/meminfo", "MemTotal: 16000000 kB\nMemFree: 2000000 kB\nMemAvailable: 8000000 kB\nSwapTotal: 8000000 kB\nSwapFree: 7000000 kB");
        for i in 0..4 {
            b.ecrire(&format!("sys/devices/system/cpu/cpu{i}/cpufreq/scaling_cur_freq"), 2_400_000);
        }
        b.alimentation(true);
        for (f, v) in [
            ("hwmon0/name", "coretemp"),
            ("hwmon0/temp1_input", "52000"),
            ("hwmon0/temp2_input", "61000"),
            ("hwmon1/name", "nvme"),
            ("hwmon1/temp1_input", "38000"),
            ("hwmon2/name", "asus"),
            ("hwmon2/fan1_input", "2600"),
            ("hwmon2/fan1_label", "cpu_fan"),
        ] {
            b.ecrire(&format!("sys/class/hwmon/{f}"), v);
        }
        b.ecrire("sys/bus/pci/devices/0000:01:00.0/class", "0x030200");
        b.ecrire("sys/bus/pci/devices/0000:01:00.0/vendor", "0x10de");
        b.rtx("suspended");
        b.ecrire("sys/bus/pci/devices/0000:00:02.0/class", "0x030000");
        b.ecrire("sys/bus/pci/devices/0000:00:02.0/vendor", "0x8086");
        b.ecrire("sys/bus/pci/devices/0000:00:02.0/drm/card1/gt_act_freq_mhz", 300);
        b.ecrire("run/smoky/state.json", r#"{"mode": "silent"}"#);
        for (pid, nom, ticks) in [(101, "plasmashell", 50), (202, "firefox", 400), (303, "smokyd", 5)] {
            b.programme(pid, nom, ticks);
        }
        let _ = std::fs::create_dir_all(b.0.join("var/home"));
        b
    }

    pub fn alimentation(&self, decharge: bool) {
        for (f, v) in [
            ("BAT0/type", "Battery"),
            ("BAT0/present", "1"),
            ("BAT0/capacity", "58"),
            ("BAT0/status", if decharge { "Discharging" } else { "Charging" }),
            ("BAT0/power_now", "6000000"),
            ("BAT0/energy_now", "31000000"),
            ("BAT0/energy_full", "52000000"),
            ("BAT0/energy_full_design", "56000000"),
            ("BAT0/charge_control_end_threshold", "60"),
            ("AC0/type", "Mains"),
            ("AC0/online", if decharge { "0" } else { "1" }),
        ] {
            self.ecrire(&format!("sys/class/power_supply/{f}"), v);
        }
    }

    pub fn rtx(&self, etat: &str) {
        self.ecrire("sys/bus/pci/devices/0000:01:00.0/power/runtime_status", etat);
    }

    pub fn cpu(&self, occupe: u64, repos: u64) {
        let mut l = format!("cpu  {occupe} 0 0 {repos} 0 0 0 0 0 0\n");
        (0..4).for_each(|i| l += &format!("cpu{i} {} 0 0 {} 0 0 0 0 0 0\n", occupe / 4, repos / 4));
        self.ecrire("proc/stat", l + "intr 0");
    }

    pub fn programme(&self, pid: u32, nom: &str, ticks: u64) {
        self.ecrire(&format!("proc/{pid}/stat"), format!("{pid} ({nom}) S 1 1 1 0 -1 0 0 0 0 0 {ticks} 0 0 0 20 0 1 0 0 0 25000 0"));
    }

    /// Le PC d'un écran de démonstration. `None` : écran inconnu.
    pub fn nouveau(ecran: &str) -> Option<Self> {
        let b = match ecran {
            _ if !ECRANS.contains(&ecran) => return None,
            "vide" => return Some(Self::vide()),
            _ => Self::z13(),
        };
        let etat = |mode: &str, forced: bool, watts: f64, pl1: u32, avis: &str, message: &str| {
            format!(
                r#"{{"mode":"{mode}","forced":{forced},"battery":{{"minutes_left":287}},"cpu_watts":{watts},"cpu_pl1_w":{pl1},"hint":"{avis}","hint_message":"{message}"}}"#
            )
        };
        b.programme(404, "WebKitWebProcess-epic-games-launcher", 900);
        for (i, nom) in ["kwin_wayland", "smoky-notes", "pipewire", "systemd", "kworker/u40:2-events"].iter().enumerate() {
            b.programme(500 + i as u32, nom, 10);
        }
        match ecran {
            "bureau" => b.ecrire("run/smoky/state.json", etat("SILENT", false, 6.4, 25, "none", "")),
            "beast" => {
                b.alimentation(false);
                b.ecrire("sys/class/hwmon/hwmon0/temp2_input", 91_000);
                b.ecrire("sys/class/hwmon/hwmon2/fan1_input", 6400);
                b.ecrire("run/smoky/state.json", etat("BEAST", true, 58.2, 60, "xg_enabled_but_absent", "La station est activée mais débranchée : rebranche-la, puis redémarre."));
            }
            "avis" => b.ecrire(
                "run/smoky/state.json",
                etat("SECTEUR", true, 12.4, 35, "beast_released", "Sur batterie, BEAST est arrêté pour l'autonomie : mode automatique (SILENT). Pour le reprendre : « smokyctl profil beast »"),
            ),
            "repos" => b.rtx("active"),
            "sans-smokyd" => std::fs::remove_file(b.0.join("run/smoky/state.json")).ok()?,
            _ => {}
        }
        Some(b)
    }

    pub fn moniteur(&self) -> Moniteur {
        Moniteur::nouveau(self.0.clone(), None, Instant::now())
    }
}

/// L'interface, deux minutes après son ouverture. `None` : écran inconnu.
pub fn installer(ecran: &str) -> Option<(Rc<Interface>, Banc)> {
    let b = Banc::nouveau(ecran)?;
    let i = Interface::nouvelle(b.moniteur()).expect("fenêtre");
    let mut t = Instant::now();
    if ecran != "vide" {
        let (mut occupe, mut repos) = (1000, 500);
        for n in 0..125u64 {
            t += Duration::from_secs(1);
            let charge = 30 + (n * 7 % 23) + if n % 40 > 28 { 45 } else { 0 };
            occupe += charge * 4;
            repos += (100 - charge) * 4;
            b.cpu(occupe, repos);
            b.programme(202, "firefox", 400 + n * 160);
            b.programme(404, "WebKitWebProcess-epic-games-launcher", 900 + n * 50);
            b.programme(500, "kwin_wayland", 10 + n * 12);
            b.ecrire("sys/class/power_supply/BAT0/power_now", 6_000_000 + n * n % 7 * 900_000);
            if ecran != "beast" {
                b.ecrire("sys/class/hwmon/hwmon0/temp2_input", 48_000 + charge * 300);
            }
            i.relever(true, t);
        }
    }
    Some((i, b))
}

pub fn stabiliser(e: &SansEcran) {
    for _ in 0..2 {
        e.image();
        e.avancer(30);
    }
}

pub fn capturer(fichier: &str, options: &[&str]) -> ExitCode {
    let nom = options.first().copied().unwrap_or("bureau");
    let Some((l, h)) = smoky_socle::capture::lire_taille(options.get(1).copied().unwrap_or("1180x760")) else {
        eprintln!("taille attendue : 1180x760");
        return ExitCode::from(2);
    };
    polices_du_depot();
    let e = sans_ecran(1.25);
    let Some((i, _banc)) = installer(nom) else {
        eprintln!("écrans : {}", ECRANS.join(" "));
        return ExitCode::from(2);
    };
    slint::ComponentHandle::show(&i.fenetre).expect("fenêtre");
    e.taille(l, h);
    stabiliser(&e);
    match e.png(Path::new(fichier)) {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("{fichier} : {err}");
            ExitCode::FAILURE
        }
    }
}
