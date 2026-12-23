//! Éco → Standard sans redémarrer (gpu_chaud.rs) : faux Z13, un échec simulé à chaque étape, puis les vrais binaires.
//! Règles vérifiées : rien n'est écrit si une seule condition manque ; jamais de retrait de carte ni d'écriture sur le
//! XG Mobile ou le MUX ; une seule tentative par démarrage ; un blocage du noyau rend la main ; le journal est complet.
use smokyd::asus::GpuMode;
use smokyd::gpu_chaud::{self, basculer, diagnostic, refus, refus_du_mode, Machine, Reelle};
use std::cell::RefCell;
use std::fs;
use std::io::{self, BufRead, BufReader, Write};
use std::os::unix::fs::{symlink, PermissionsExt};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::thread::sleep;
use std::time::{Duration, Instant};

const ASUS: &str = "sys/class/firmware-attributes/asus-armoury/attributes";
const SLOT: &str = "0000:01:00.0";

struct Pc(PathBuf);

impl Pc {
    /// Z13 en Éco, sur batterie à 80 %, XG Mobile débranché, dalle seule : tout permet la bascule.
    fn new(nom: &str) -> Pc {
        let p = Pc(std::env::temp_dir().join(format!("smoky-chaud-{}-{}", nom, std::process::id())));
        let _ = fs::remove_dir_all(&p.0);
        p.attr("dgpu_disable", "1");
        p.attr("egpu_enable", "0");
        p.attr("egpu_connected", "0");
        p.attr("gpu_mux_mode", "1");
        p.put("sys/bus/pci/rescan", "");
        p.put("sys/bus/pci/devices/0000:00:02.0/vendor", "0x8086");
        p.put("sys/class/drm/card0-eDP-1/status", "connected");
        p.put("sys/class/drm/card0-DP-1/status", "disconnected");
        p.put("sys/class/power_supply/AC0/type", "Mains");
        p.put("sys/class/power_supply/AC0/online", "0");
        p.put("sys/class/power_supply/BAT0/type", "Battery");
        p.put("sys/class/power_supply/BAT0/status", "Discharging");
        p.put("sys/class/power_supply/BAT0/capacity", "80");
        p.put("proc/1234/comm", "kwin_wayland");
        fs::create_dir_all(p.racine().join("proc/1234/fd")).unwrap();
        symlink("/dev/dri/card0", p.racine().join("proc/1234/fd/20")).unwrap();
        fs::create_dir_all(p.run()).unwrap();
        p
    }
    fn racine(&self) -> PathBuf {
        self.0.join("root")
    }
    fn run(&self) -> PathBuf {
        self.0.join("run")
    }
    fn durable(&self) -> PathBuf {
        self.0.join("var/gpu-chaud.log")
    }
    fn put(&self, rel: &str, v: &str) {
        let p = self.racine().join(rel);
        fs::create_dir_all(p.parent().unwrap()).unwrap();
        fs::write(p, format!("{}\n", v)).unwrap();
    }
    fn attr(&self, n: &str, v: &str) {
        self.put(&format!("{}/{}/current_value", ASUS, n), v);
    }
    fn lire_attr(&self, n: &str) -> String {
        fs::read_to_string(self.racine().join(format!("{}/{}/current_value", ASUS, n))).unwrap().trim().into()
    }
    /// La carte apparaît, comme après une détection PCI : `pilote` lié, puis `fini` quand il a démarré.
    fn carte(&self, pilote: bool, fini: bool, control: &str) {
        carte(&self.racine(), pilote, fini, control);
    }
    fn lancer(&self, m: &dyn Machine) -> Result<String, String> {
        basculer(&self.racine(), &self.run(), &self.durable(), m)
    }
    fn journal(&self) -> String {
        fs::read_to_string(self.durable()).unwrap_or_default()
    }
}

impl Drop for Pc {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn carte(racine: &Path, pilote: bool, fini: bool, control: &str) {
    let d = racine.join("sys/bus/pci/devices").join(SLOT);
    fs::create_dir_all(d.join("power")).unwrap();
    for (f, v) in [("device", "0x25a0"), ("power/control", control), ("power/runtime_status", "active"), ("vendor", "0x10de")] {
        fs::write(d.join(f), v).unwrap();
    }
    if pilote {
        let p = racine.join("sys/bus/pci/drivers/nvidia");
        fs::create_dir_all(&p).unwrap();
        symlink(&p, d.join("driver")).unwrap();
    }
    if fini {
        fs::create_dir_all(d.join("drm/card1")).unwrap();
        fs::create_dir_all(d.join("drm/renderD129")).unwrap();
        fs::create_dir_all(racine.join("proc/driver/nvidia/gpus").join(SLOT)).unwrap();
    }
}

/// Fausse machine : note les écritures, échoue où on veut, fait apparaître la carte à la détection.
struct Fausse<'a> {
    pc: &'a Pc,
    ecrites: RefCell<Vec<String>>,
    /// (fin du nom du fichier, erreur rendue)
    panne: Option<(&'static str, io::ErrorKind)>,
    sync_rate: bool,
    /// le micrologiciel accepte l'écriture sans rien faire
    sourd: bool,
    /// (pilote lié, pilote démarré, power/control) ; None : la carte n'apparaît pas
    carte: Option<(bool, bool, &'static str)>,
}

impl<'a> Fausse<'a> {
    fn new(pc: &'a Pc) -> Fausse<'a> {
        Fausse { pc, ecrites: RefCell::default(), panne: None, sync_rate: false, sourd: false, carte: Some((true, true, "auto")) }
    }
    fn ecrites(&self) -> Vec<String> {
        self.ecrites.borrow().clone()
    }
}

impl Machine for Fausse<'_> {
    fn ecrire(&self, p: &Path, v: &str) -> io::Result<()> {
        let nom = p.strip_prefix(self.pc.racine()).unwrap().to_string_lossy().replace("/current_value", "");
        let nom = nom.rsplit('/').next().unwrap().to_string();
        self.ecrites.borrow_mut().push(format!("{}={}", nom, v));
        if let Some((f, e)) = self.panne {
            if nom == f {
                return Err(e.into());
            }
        }
        if nom == "dgpu_disable" && !self.sourd {
            self.pc.attr("dgpu_disable", v);
        }
        if nom == "rescan" {
            if let Some((p, f, c)) = self.carte {
                self.pc.carte(p, f, c);
            }
        }
        Ok(())
    }
    fn synchroniser(&self) -> io::Result<()> {
        self.ecrites.borrow_mut().push("sync".into());
        if self.sync_rate { Err(io::ErrorKind::TimedOut.into()) } else { Ok(()) }
    }
    fn patienter(&self, _: Duration) {}
}

// ---------------------------------------------------------------- Le bon déroulement

#[test]
fn eco_vers_standard() {
    let pc = Pc::new("ok");
    let m = Fausse::new(&pc);
    let r = pc.lancer(&m).unwrap();
    assert!(r.contains("disponible"), "{}", r);
    // fichiers sur le disque d'abord, puis seulement ces deux écritures : ni remove, ni egpu_enable, ni gpu_mux_mode
    assert_eq!(m.ecrites(), ["sync", "dgpu_disable=0", "rescan=1"]);
    let j = pc.journal();
    assert!(j.trim_end().lines().last().unwrap().contains("FIN ok : "), "{}", j);
    assert!(fs::read_to_string(pc.run().join(gpu_chaud::SUIVI)).unwrap().ends_with(&j));
    // pas de seconde fois avant un redémarrage, même revenu en Éco
    let _ = fs::remove_dir_all(pc.racine().join("sys/bus/pci/devices").join(SLOT));
    pc.attr("dgpu_disable", "1");
    assert_eq!(refus(&pc.racine(), &pc.run()).len(), 1);
    assert!(pc.lancer(&Fausse::new(&pc)).unwrap_err().contains("redémarre d'abord"));
}

#[test]
fn carte_qui_ne_dormira_pas_signalee() {
    let pc = Pc::new("veille");
    let m = Fausse { carte: Some((true, true, "on")), ..Fausse::new(&pc) };
    assert!(pc.lancer(&m).unwrap().contains("redémarre avant de passer sur batterie"));
}

// ---------------------------------------------------------------- Conditions : une seule manque, rien n'est écrit

#[test]
fn chaque_condition_bloque_seule_et_rien_n_est_ecrit() {
    let cas: Vec<(&str, &str, Box<dyn Fn(&Pc)>)> = vec![
        ("actif", "déjà active", Box::new(|p| p.attr("dgpu_disable", "0"))),
        ("illisible", "3050 Ti illisible", Box::new(|p| p.attr("dgpu_disable", ""))),
        ("ultimate", "puce Intel", Box::new(|p| p.attr("gpu_mux_mode", "0"))),
        ("mux-vide", "puce Intel", Box::new(|p| p.attr("gpu_mux_mode", ""))),
        ("mux-attente", "attend le prochain", Box::new(|p| fs::write(p.run().join("mux-ultimate-en-attente"), "0").unwrap())),
        ("xg-actif", "carte active", Box::new(|p| p.attr("egpu_enable", "1"))),
        ("xg-branche", "XG Mobile est branché", Box::new(|p| p.attr("egpu_connected", "1"))),
        ("xg-vide", "câble du XG Mobile illisible", Box::new(|p| p.attr("egpu_connected", ""))),
        ("deja-bus", "déjà sur le bus", Box::new(|p| p.carte(false, false, "auto"))),
        ("tenu", "steam (77)", Box::new(|p| {
            p.put("proc/77/comm", "steam");
            fs::create_dir_all(p.racine().join("proc/77/fd")).unwrap();
            symlink("/dev/nvidiactl", p.racine().join("proc/77/fd/5")).unwrap();
        })),
        ("ecran", "card0-DP-1", Box::new(|p| p.put("sys/class/drm/card0-DP-1/status", "connected"))),
        ("jeu", "un jeu est ouvert", Box::new(|p| fs::write(p.run().join("state.env"), "MODE=SILENT\nGAME=1\n").unwrap())),
        ("maj", "mise à jour", Box::new(|p| fs::write(p.run().join("update.json"), "{\"state\": \"checking\"}").unwrap())),
        ("batterie", "batterie à 29 %", Box::new(|p| p.put("sys/class/power_supply/BAT0/capacity", "29"))),
        ("sans-alim", "alimentation illisible", Box::new(|p| {
            fs::remove_dir_all(p.racine().join("sys/class/power_supply")).unwrap();
        })),
        ("sans-rescan", "redétecter", Box::new(|p| fs::remove_file(p.racine().join("sys/bus/pci/rescan")).unwrap())),
    ];
    for (nom, attendu, casser) in cas {
        let pc = Pc::new(nom);
        assert_eq!(refus(&pc.racine(), &pc.run()), Vec::<String>::new());
        casser(&pc);
        let r = refus(&pc.racine(), &pc.run());
        assert!(r.len() == 1 && r[0].contains(attendu), "{} : {:?}", nom, r);
        let m = Fausse::new(&pc);
        let e = pc.lancer(&m).unwrap_err();
        assert!(e.starts_with("rien n'a changé") && e.contains(attendu), "{} : {}", nom, e);
        assert_eq!(m.ecrites(), Vec::<String>::new(), "{}", nom);
        assert!(!pc.run().join(gpu_chaud::TENTATIVE).exists(), "{} : la correction doit permettre un essai", nom);
    }
}

#[test]
fn sur_secteur_la_batterie_basse_ne_bloque_pas_et_sans_mux_non_plus() {
    let pc = Pc::new("secteur");
    pc.put("sys/class/power_supply/BAT0/capacity", "5");
    pc.put("sys/class/power_supply/AC0/online", "1");
    for a in ["gpu_mux_mode", "egpu_enable", "egpu_connected"] {
        fs::remove_dir_all(pc.racine().join(ASUS).join(a)).unwrap();
    }
    fs::write(pc.run().join("state.env"), "MODE=SECTEUR\nGAME=0\n").unwrap();
    fs::write(pc.run().join("update.json"), "{\"state\": \"ready\"}").unwrap();
    assert_eq!(refus(&pc.racine(), &pc.run()), Vec::<String>::new());
}

#[test]
fn les_autres_modes_jamais_a_chaud() {
    assert!(refus_du_mode(GpuMode::Standard).is_none());
    for g in [GpuMode::Eco, GpuMode::Ultimate, GpuMode::Xg] {
        assert!(refus_du_mode(g).is_some(), "{:?}", g);
    }
}

// ---------------------------------------------------------------- Une panne à chaque étape

/// Avant toute écriture réussie : rien n'a changé, un nouvel essai reste permis.
#[test]
fn pannes_avant_l_allumage() {
    let pc = Pc::new("avant");
    let m = Fausse { sync_rate: true, ..Fausse::new(&pc) };
    assert!(pc.lancer(&m).unwrap_err().starts_with("rien n'a changé"));
    assert_eq!(m.ecrites(), ["sync"]);
    let m = Fausse { panne: Some(("dgpu_disable", io::ErrorKind::ResourceBusy)), ..Fausse::new(&pc) };
    let e = pc.lancer(&m).unwrap_err();
    assert!(e.starts_with("rien n'a changé") && e.contains("refusé"), "{}", e);
    assert_eq!(m.ecrites(), ["sync", "dgpu_disable=0"]);
    assert_eq!(pc.lire_attr("dgpu_disable"), "1");
    assert!(refus(&pc.racine(), &pc.run()).is_empty());
    assert!(pc.lancer(&Fausse::new(&pc)).is_ok());
}

/// Après : on n'écrit plus rien (ni retour à Éco, ni retrait), on demande un redémarrage, pas de second essai.
#[test]
fn pannes_apres_l_allumage() {
    type Reglage = fn(&mut Fausse);
    let cas: [(&str, &str, usize, Reglage); 6] = [
        ("fige", "ne répond pas", 2, |m| m.panne = Some(("dgpu_disable", io::ErrorKind::TimedOut))),
        ("sourd", "n'a pas suivi", 2, |m| m.sourd = true),
        ("rescan-refuse", "détection de la carte impossible", 3, |m| m.panne = Some(("rescan", io::ErrorKind::PermissionDenied))),
        ("rescan-fige", "détection de la carte impossible", 3, |m| m.panne = Some(("rescan", io::ErrorKind::TimedOut))),
        ("absente", "n'est pas apparue", 3, |m| m.carte = None),
        // le noyau pose le lien « driver » avant de lancer le pilote : il ne prouve pas que le pilote a démarré
        ("pilote-bloque", "n'a pas fini de démarrer", 3, |m| m.carte = Some((true, false, "auto"))),
    ];
    for (nom, attendu, ecritures, regler) in cas {
        let pc = Pc::new(nom);
        let mut m = Fausse::new(&pc);
        regler(&mut m);
        let e = pc.lancer(&m).unwrap_err();
        assert!(e.contains(attendu) && e.contains("redémarre") && !e.contains("rien n'a changé"), "{} : {}", nom, e);
        assert_eq!(m.ecrites().len(), ecritures, "{} : {:?}", nom, m.ecrites());
        let derniere = pc.journal().trim_end().lines().last().unwrap().to_string();
        assert!(derniere.contains("FIN échec : ") && derniere.contains(attendu), "{} : {}", nom, derniere);
        let m = Fausse::new(&pc);
        assert!(pc.lancer(&m).unwrap_err().contains("déjà été tentée"), "{}", nom);
        assert_eq!(m.ecrites(), Vec::<String>::new(), "{}", nom);
        assert!(pc.journal().contains(attendu), "{} : une demande refusée a effacé la trace de l'échec", nom);
    }
}

#[test]
fn sans_journal_pas_d_essai() {
    let pc = Pc::new("journal");
    fs::write(pc.0.join("var"), "un fichier à la place du dossier").unwrap();
    let m = Fausse::new(&pc);
    assert!(pc.lancer(&m).unwrap_err().contains("journal impossible"));
    assert_eq!(m.ecrites(), Vec::<String>::new());
    assert!(refus(&pc.racine(), &pc.run()).is_empty());
}

/// Un tube sans lecteur bloque l'écriture dans le noyau, comme un pilote figé : on doit reprendre la main.
#[test]
fn ecriture_bloquee_dans_le_noyau_rend_la_main() {
    let pc = Pc::new("tube");
    let tube = pc.0.join("tube");
    assert!(Command::new("mkfifo").arg(&tube).status().unwrap().success());
    let t = Instant::now();
    let e = Reelle { delai: Duration::from_millis(300) }.ecrire(&tube, "1").unwrap_err();
    assert_eq!(e.kind(), io::ErrorKind::TimedOut);
    assert!(t.elapsed() < Duration::from_secs(5), "{:?}", t.elapsed());
}

#[test]
fn diagnostic_en_lecture_seule() {
    let pc = Pc::new("diag");
    pc.put("sys/kernel/security/lockdown", "none [integrity] confidentiality");
    let t = diagnostic(&pc.racine(), &pc.run());
    assert!(t.contains("[integrity]") && t.contains("maintenant : possible"), "{}", t);
    pc.carte(true, true, "auto");
    pc.attr("dgpu_disable", "0");
    symlink("/dev/dri/card1", pc.racine().join("proc/1234/fd/21")).unwrap();
    let t = diagnostic(&pc.racine(), &pc.run());
    assert!(t.contains("tiennent la carte NVIDIA : kwin_wayland (1234)") && t.contains("maintenant : non"), "{}", t);
    assert_eq!(fs::read_dir(pc.run()).unwrap().count(), 0, "un diagnostic n'écrit rien");
}

// ---------------------------------------------------------------- Vrais binaires

struct Demon(Child);
impl Drop for Demon {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn commande(pc: &Pc, binaire: &str) -> Command {
    let bin = pc.0.join("bin");
    fs::create_dir_all(&bin).unwrap();
    // « sync » de la machine de test : inutile et lent
    fs::write(bin.join("sync"), "#!/bin/sh\nexit 0\n").unwrap();
    fs::set_permissions(bin.join("sync"), fs::Permissions::from_mode(0o755)).unwrap();
    let mut c = Command::new(binaire);
    c.env("SMOKY_SYSFS_ROOT", pc.racine())
        .env("SMOKY_RUN_DIR", pc.run())
        .env("SMOKY_CONF", pc.0.join("absent.conf"))
        .env("SMOKY_SETTINGS", pc.0.join("helper.conf"))
        .env("SMOKY_GPU_CHAUD_JOURNAL", pc.durable())
        .env("SMOKY_NO_REBOOT", "1")
        .env("PATH", bin)
        .stdin(Stdio::null());
    c
}

#[test]
fn unite_du_debut_a_la_fin() {
    let pc = Pc::new("binaire");
    for args in [&["gpu-chaud"][..], &["gpu-chaud", "eco"], &["gpu-chaud", "xg"]] {
        assert_eq!(commande(&pc, env!("CARGO_BIN_EXE_smokyd")).args(args).status().unwrap().code(), Some(2));
    }
    assert_eq!(pc.lire_attr("dgpu_disable"), "1");
    let mut c = commande(&pc, env!("CARGO_BIN_EXE_smokyd")).args(["gpu-chaud", "standard"]).spawn().unwrap();
    let t = Instant::now();
    while fs::read_to_string(pc.racine().join("sys/bus/pci/rescan")).unwrap().trim() != "1" {
        assert!(t.elapsed() < Duration::from_secs(20), "{}", pc.journal());
        sleep(Duration::from_millis(50));
    }
    pc.carte(true, true, "auto");
    assert!(c.wait().unwrap().success(), "{}", pc.journal());
    assert_eq!(pc.lire_attr("dgpu_disable"), "0");
    // relancée : refusée, code 1
    let c = commande(&pc, env!("CARGO_BIN_EXE_smokyd")).args(["gpu-chaud", "standard"]).status().unwrap();
    assert_eq!(c.code(), Some(1));
}

#[test]
fn demande_par_le_socket_et_par_smokyctl() {
    let pc = Pc::new("socket");
    fs::write(pc.0.join("helper.conf"), "profile=auto\ngpu=eco\ncharge=60\nfans=usine\n").unwrap();
    let _d = Demon(commande(&pc, env!("CARGO_BIN_EXE_smokyd")).stderr(Stdio::null()).spawn().unwrap());
    let sock = pc.run().join("control.sock");
    let t = Instant::now();
    while !sock.exists() || !pc.run().join("state.env").exists() {
        assert!(t.elapsed() < Duration::from_secs(10));
        sleep(Duration::from_millis(50));
    }
    let dire = |c: &str| {
        let mut s = UnixStream::connect(&sock).unwrap();
        writeln!(s, "{}", c).unwrap();
        let mut r = String::new();
        BufReader::new(s).read_line(&mut r).unwrap();
        r.trim().to_string()
    };
    let choix = || fs::read_to_string(pc.0.join("helper.conf")).unwrap();
    let ctl = |args: &[&str]| commande(&pc, env!("CARGO_BIN_EXE_smokyctl")).args(args).output().unwrap();

    // refusés : le choix enregistré ne bouge pas
    for c in ["gpu-chaud", "gpu-chaud xg", "gpu-chaud eco", "gpu-chaud ultimate"] {
        assert!(dire(c).starts_with("err "), "{}", c);
    }
    pc.put("sys/class/drm/card0-DP-1/status", "connected");
    assert!(dire("gpu-chaud standard").contains("écran externe"));
    pc.put("sys/class/drm/card0-DP-1/status", "disconnected");
    assert!(choix().contains("gpu=eco"));

    // sans terminal, une confirmation explicite est exigée
    assert_eq!(ctl(&["gpu", "standard", "--maintenant"]).status.code(), Some(2));
    assert!(choix().contains("gpu=eco"));

    // un ancien résultat ne doit pas passer pour le nouveau
    fs::write(pc.run().join(gpu_chaud::SUIVI), "[ 0.0 s] FIN ok : ancien essai\n").unwrap();
    let c = commande(&pc, env!("CARGO_BIN_EXE_smokyctl"))
        .args(["gpu", "standard", "--maintenant", "--oui"])
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let t = Instant::now();
    while pc.run().join(gpu_chaud::SUIVI).exists() {
        assert!(t.elapsed() < Duration::from_secs(5));
        sleep(Duration::from_millis(20));
    }
    assert!(choix().contains("gpu=standard"), "le prochain démarrage doit donner Standard : {}", choix());
    fs::write(pc.run().join(gpu_chaud::SUIVI), "[ 0.0 s] vérifications\n[ 9.0 s] FIN échec : essai\n").unwrap();
    let o = c.wait_with_output().unwrap();
    assert_eq!(o.status.code(), Some(1));
    assert_eq!(String::from_utf8_lossy(&o.stdout), "[ 0.0 s] vérifications\n[ 9.0 s] FIN échec : essai\n");

    // le chemin normal n'a pas changé
    assert_eq!(dire("gpu eco"), "ok gpu eco (déjà actif)");
    assert_eq!(dire("gpu standard"), "ok gpu standard au prochain redémarrage");
    assert!(String::from_utf8_lossy(&ctl(&["gpu", "diagnostic"]).stdout).contains("mode graphique : Éco"));
}
