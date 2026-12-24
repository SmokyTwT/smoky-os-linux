//! Relevés sur un faux Z13 : mêmes valeurs attendues que l'ancien Moniteur, RTX jamais réveillée ni gardée éveillée.

use smoky_moniteur::demo::Banc;
use smoky_moniteur::releves::{Carte, Moniteur, Releve, texte};
use std::path::PathBuf;
use std::time::{Duration, Instant};

fn un(b: &Banc) -> Releve {
    b.moniteur().releve(true, Instant::now())
}

const COMPLET: &str = r#"{"version":1,"time":1766400000,"mode":"SILENT","forced":false,"on_ac":false,
 "battery":{"percent":58,"status":"Discharging","watts":6.4,"minutes_left":287},"cpu_temp_c":61,"cpu_watts":12.4,"cpu_pl1_w":35,
 "hint":"beast_released","hint_message":"Pour le reprendre : « smokyctl profil beast »"}"#;

fn etat(b: &Banc, changes: &[(&str, &str)]) -> Releve {
    let t = changes.iter().fold(COMPLET.to_string(), |t, (a, n)| {
        assert!(t.contains(a), "{a}");
        t.replace(a, n)
    });
    b.ecrire("run/smoky/state.json", t);
    un(b)
}

#[test]
fn processeur_memoire_programmes() {
    let b = Banc::z13();
    let t = Instant::now();
    let mut m = Moniteur::nouveau(b.0.clone(), None, t);
    b.cpu(1060, 540);
    b.programme(202, "firefox", 440);
    let r = m.releve(true, t + Duration::from_secs(1));
    assert_eq!((r.cpu, r.coeurs.len(), r.mhz, r.memoire.pourcent), (60, 4, Some(2400), 50));
    assert_eq!(r.memoire.swap, 1_000_000 * 1024);
    let p = &r.programmes[0];
    assert_eq!((p.nom.as_str(), p.cpu, p.memoire), ("firefox", 10.0, 25_000 * 4096)); // 40 ticks sur 100, 4 cœurs
    // liste gardée tant qu'on ne la redemande pas, puis écart sur tout l'intervalle
    b.programme(202, "firefox", 640);
    assert_eq!(m.releve(false, t + Duration::from_secs(2)).programmes, r.programmes);
    assert_eq!(m.releve(true, t + Duration::from_secs(3)).programmes[0].cpu, 25.0);
    // numéro repris par un autre programme : pas d'écart entre deux programmes différents
    b.programme(202, "nouveau (essai) x", 9000);
    assert!(!m.releve(true, t + Duration::from_secs(4)).programmes.iter().any(|p| p.pid == 202));
    b.programme(202, "nouveau (essai) x", 9100);
    assert_eq!(m.releve(true, t + Duration::from_secs(5)).programmes[0].nom, "nouveau (essai) x");
}

#[test]
fn energie() {
    let b = Banc::z13();
    let r = un(&b);
    let bat = r.batterie.unwrap();
    assert!(!r.secteur);
    assert_eq!((bat.pourcent, bat.limite, bat.sante, bat.watts), (Some(58), Some(60), Some(93), Some(6.0)));
    assert_eq!(bat.reste.as_deref(), Some("5 h 10")); // 31 Wh à 6 W
    b.alimentation(false);
    let r = un(&b);
    assert!(r.secteur);
    assert_eq!(r.batterie.unwrap().reste.as_deref(), Some("2 min")); // 60 % de 52 Wh : il manque 0,2 Wh
    // sans power_now : courant × tension
    std::fs::remove_file(b.0.join("sys/class/power_supply/BAT0/power_now")).unwrap();
    b.ecrire("sys/class/power_supply/BAT0/current_now", -2_000_000);
    b.ecrire("sys/class/power_supply/BAT0/voltage_now", 16_000_000);
    assert_eq!(un(&b).batterie.unwrap().watts, Some(32.0));
    b.ecrire("sys/class/power_supply/BAT0/present", 0);
    assert_eq!(un(&b).batterie, None);
}

#[test]
fn watts_moyennes_et_courbes_bornees() {
    let b = Banc::z13();
    let mut m = b.moniteur();
    for w in 1..=130 {
        b.ecrire("sys/class/power_supply/BAT0/power_now", w * 1_000_000);
        m.releve(false, Instant::now());
    }
    assert!(m.histo.iter().all(|h| h.len() == 120));
    assert_eq!(m.histo[2].back(), Some(&125.5)); // moyenne de 121 à 130
    m.repartir(Instant::now());
    let r = m.releve(true, Instant::now());
    assert_eq!((m.histo[0].len(), r.batterie.unwrap().watts), (1, Some(130.0)));
}

#[test]
fn capteurs() {
    let b = Banc::z13();
    b.ecrire("sys/class/hwmon/hwmon2/fan2_input", 0);
    b.ecrire("sys/class/hwmon/hwmon1/temp2_input", 200_000); // capteur débranché
    let r = un(&b);
    assert_eq!(r.temperatures, [("Processeur".to_string(), 61), ("SSD".to_string(), 38)]);
    assert_eq!(r.ventilateurs, [("Ventilateur processeur".to_string(), 2600), ("Ventilateur 2".to_string(), 0)]);
    let intel = r.cartes.iter().find(|c| c.nom.contains("Intel")).unwrap();
    assert_eq!(intel.mhz, Some(300));
}

#[test]
fn smokyd() {
    let b = Banc::z13();
    let r = etat(&b, &[]);
    let s = &r.smokyd;
    assert!(s.present && !s.avis_alerte && s.avis_message.contains("smokyctl profil beast"));
    assert_eq!((s.mode.as_str(), s.choisi, s.cpu_watts, s.cpu_pl1_w, s.minutes), ("SILENT", Some(false), Some(12.4), Some(35), Some(287)));
    assert_eq!(s.avis_titre, "BEAST arrêté sur batterie");
    assert_eq!(r.batterie.as_ref().unwrap().reste.as_deref(), Some("4 h 47")); // le même que la barre
    let t = texte(&r);
    assert!(t.contains("smokyd : SILENT · automatique · processeur 12,4 W · PL1 35 W"), "{t}");
    assert!(t.contains("Avis : BEAST arrêté sur batterie (Pour"), "{t}");

    let r = etat(&b, &[("SILENT", "BEAST"), ("\"forced\":false", "\"forced\":true"), ("beast_released", "xg_enabled_but_absent")]);
    assert_eq!((r.smokyd.choisi, r.smokyd.avis_titre.as_str(), r.smokyd.avis_alerte), (Some(true), "XG Mobile absent", true));
    assert_eq!(etat(&b, &[("beast_released", "nouveau")]).smokyd.avis_titre, "Avis de smokyd");
    let sans = etat(&b, &[("beast_released", "none"), ("Pour le reprendre : « smokyctl profil beast »", "")]);
    assert_eq!(sans.smokyd.avis_titre, "");

    // valeurs nulles, mal formées, format ancien : « — », et notre propre temps restant
    let nuls = [("12.4", "null"), ("\"cpu_pl1_w\":35", "\"cpu_pl1_w\":null"), (":false,\"on_ac\"", ":null,\"on_ac\""), ("287", "null")];
    let faux = [("12.4", "\"beaucoup\""), ("\"cpu_pl1_w\":35", "\"cpu_pl1_w\":-1"), (":false,\"on_ac\"", ":\"oui\",\"on_ac\""), ("287", "\"?\"")];
    for r in [etat(&b, &nuls), etat(&b, &faux)] {
        let s = &r.smokyd;
        assert_eq!((s.cpu_watts, s.cpu_pl1_w, s.choisi, s.minutes), (None, None, None, None));
        assert_eq!(r.batterie.unwrap().reste.as_deref(), Some("5 h 10"));
    }
    for abime in ["{tronqué", "[1, 2]", ""] {
        b.ecrire("run/smoky/state.json", abime);
        let r = un(&b);
        assert!(!r.smokyd.present && texte(&r).contains("smokyd : ne répond pas"));
    }
}

#[test]
fn resume_en_texte() {
    let t = texte(&un(&Banc::z13()));
    for l in ["Mode : SILENT · batterie", "Processeur : 0 % · 2400 MHz", "Mémoire : 7,6 Go / 15,3 Go (50 %)", "Température SSD : 38 °C",
        "Batterie : 58 % · Discharging · 6,0 W · 5 h 10", "RTX (NVIDIA) : endormie", "Intel Iris Xe : réveillée", "Ventilateur processeur : 2600 tr/min"]
    {
        assert!(t.lines().any(|x| x == l), "{l}\n{t}");
    }
    assert!(!texte(&un(&Banc::vide())).is_empty());
}

// -------------------------------------------------------------------- carte NVIDIA

struct Rtx {
    b: Banc,
    m: Moniteur,
    t: Instant,
}

impl Rtx {
    /// Faux nvidia-smi : note ses appels, répond en XML (une carte) ou en CSV (plusieurs).
    fn nouvelle() -> Self {
        let b = Banc::z13();
        b.rtx("active");
        let d = b.0.display();
        b.ecrire("nvidia-smi", format!("#!/bin/sh\necho \"$*\" >> {d}/appels\ncase \"$*\" in *csv*) cat {d}/csv;; *) cat {d}/xml;; esac"));
        std::fs::set_permissions(b.0.join("nvidia-smi"), std::os::unix::fs::PermissionsExt::from_mode(0o755)).unwrap();
        let mut m = Moniteur::nouveau(b.0.clone(), Some(b.0.join("nvidia-smi")), Instant::now());
        m.attendre = true;
        let r = Rtx { b, m, t: Instant::now() };
        r.charge(0);
        r
    }
    fn charge(&self, u: u32) {
        self.b.ecrire("csv", format!("{u}, 52, 9.50"));
        self.b.ecrire("xml", format!("<nvidia_smi_log><gpu><product_name>RTX</product_name><utilization><gpu_util>{u} %</gpu_util></utilization><temperature><gpu_temp>52 C</gpu_temp></temperature><gpu_power_readings><power_draw>9.50 W</power_draw></gpu_power_readings></gpu></nvidia_smi_log>"));
    }
    fn lire(&mut self, avance: f64) -> Carte {
        self.t += Duration::from_secs_f64(avance);
        self.m.releve(false, self.t).cartes.into_iter().find(|c| c.rtx).unwrap()
    }
    fn appels(&self) -> Vec<String> {
        std::fs::read_to_string(self.b.0.join("appels")).unwrap_or_default().lines().map(String::from).collect()
    }
}

/// L'environnement est commun au processus : tous les essais de la carte dans le même test.
#[test]
fn carte_nvidia() {
    // SAFETY : les autres tests de ce fichier ne lisent pas ces variables
    let env = |k: &str, v: Option<PathBuf>| unsafe { v.map_or_else(|| std::env::remove_var(k), |v| std::env::set_var(k, v)) };
    env("XDG_RUNTIME_DIR", None);

    // endormie : aucune question, aucune valeur
    let mut r = Rtx::nouvelle();
    env("SMOKY_NVIDIA_SMI", Some(r.b.0.join("nvidia-smi")));
    for etat in ["suspended", "suspending", "resuming", "error"] {
        r.b.rtx(etat);
        for _ in 0..3 {
            let c = r.lire(1.0);
            assert!(!c.eveillee && c.charge.is_none());
        }
    }
    assert!(r.appels().is_empty(), "nvidia-smi lancé alors que la carte dormait");

    // au repos : une question toutes les 30 s, dernières valeurs gardées
    r.b.rtx("active");
    let c = r.lire(1.0);
    assert_eq!((c.charge, c.degres, c.watts, c.repos()), (Some(0), Some(52), Some(9.5), true));
    assert!(r.appels()[0].contains("00000000:01:00.0"), "cette carte seule");
    for _ in 0..29 {
        assert_eq!(r.lire(1.0).degres, Some(52));
    }
    assert_eq!(r.appels().len(), 1);
    r.lire(1.0);
    assert_eq!(r.appels().len(), 2);

    // rendormie puis réveillée par un jeu : rien de périmé, question tout de suite, puis toutes les 2,5 s
    r.b.rtx("suspended");
    assert_eq!(r.lire(1.0).degres, None);
    r.b.rtx("active");
    r.charge(87);
    let c = r.lire(1.0);
    assert_eq!((c.charge, c.repos(), r.appels().len()), (Some(87), false, 3));
    r.lire(1.0);
    r.lire(1.0);
    assert_eq!(r.appels().len(), 3);
    r.lire(0.5);
    assert_eq!(r.appels().len(), 4);

    // échec : pas de rafale
    let mut r = Rtx::nouvelle();
    env("SMOKY_NVIDIA_SMI", Some(r.b.0.join("nvidia-smi")));
    r.b.ecrire("xml", "NVIDIA-SMI has failed");
    (0..10).for_each(|_| assert_eq!(r.lire(1.0).charge, None));
    assert_eq!(r.appels().len(), 1);

    // XG Mobile branché : deux cartes éveillées, une question chacune
    r.b.ecrire("sys/bus/pci/devices/0000:64:00.0/class", "0x030000");
    r.b.ecrire("sys/bus/pci/devices/0000:64:00.0/vendor", "0x10de");
    r.b.ecrire("sys/bus/pci/devices/0000:64:00.0/power/runtime_status", "active");
    r.charge(12);
    let cartes: Vec<Carte> = r.m.releve(false, r.t + Duration::from_secs(60)).cartes.into_iter().filter(|c| c.rtx).collect();
    assert!(cartes.len() == 2 && cartes.iter().all(|c| c.charge == Some(12) && c.watts == Some(9.5)), "{cartes:?}");
    assert!(r.appels()[1..].iter().zip(["00000000:01:00.0", "00000000:64:00.0"]).all(|(a, n)| a.contains(n) && a.contains("csv")));

    // la barre vient de demander : on reprend sa réponse, et la prochaine question tient compte de son âge
    let mut r = Rtx::nouvelle();
    env("SMOKY_NVIDIA_SMI", Some(r.b.0.join("nvidia-smi")));
    env("XDG_RUNTIME_DIR", Some(r.b.0.clone()));
    let garde = r.b.0.join("smoky-carte.json");
    std::fs::write(&garde, r#"{"name":"RTX 3050 Ti","temp":44,"power":4.4,"util":0,"procs":[]}"#).unwrap();
    let f = std::fs::File::options().write(true).open(&garde).unwrap();
    f.set_modified(std::time::SystemTime::now() - Duration::from_secs(20)).unwrap();
    assert_eq!(r.lire(0.0).degres, Some(44));
    assert!(r.appels().is_empty());
    f.set_modified(std::time::SystemTime::now() - Duration::from_secs(31)).unwrap();
    r.lire(8.0);
    assert!(r.appels().is_empty());
    assert_eq!(r.lire(3.0).degres, Some(52));
    assert_eq!(r.appels().len(), 1);

    // dans un autre fil : la fenêtre n'attend pas ; une carte rendormie entre-temps perd sa réponse
    env("XDG_RUNTIME_DIR", None);
    let mut r = Rtx::nouvelle();
    let d = r.b.0.display().to_string();
    r.b.ecrire("nvidia-smi", format!("#!/bin/sh\necho x >> {d}/appels\nsleep 0.4\ncat {d}/xml"));
    env("SMOKY_NVIDIA_SMI", Some(r.b.0.join("nvidia-smi")));
    r.m.attendre = false;
    let debut = Instant::now();
    assert_eq!(r.lire(0.0).degres, None);
    assert!(debut.elapsed() < Duration::from_millis(300));
    r.b.rtx("suspended");
    assert!(!r.lire(0.1).eveillee);
    std::thread::sleep(Duration::from_millis(700));
    assert_eq!(r.lire(0.1).degres, None);
    r.b.rtx("active");
    r.lire(0.1);
    std::thread::sleep(Duration::from_millis(900));
    assert_eq!(r.lire(0.1).degres, Some(52));

    // fausse racine sans faux nvidia-smi : le vrai n'est jamais lancé
    let c = r.b.moniteur().releve(false, r.t).cartes;
    assert!(c.iter().any(|c| c.rtx && c.eveillee && c.charge.is_none()));
}
