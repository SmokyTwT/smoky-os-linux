//! Autonomie (SILENT au repos), avec le vrai smokyd et le vrai smokyctl contre un faux /sys :
//! - au repos, smokyd n'écrit presque plus rien, mais le chargeur, le XG Mobile, une montée en température, une courbe
//!   de ventilateurs coupée ou une commande de Helper sont vus aussi vite qu'avant ;
//! - « smokyctl suivre » dort tant que rien n'a changé, et s'arrête quand plus personne ne le lit.
use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::os::unix::fs::MetadataExt;
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::thread::sleep;
use std::time::{Duration, Instant};

const PRISE: &str = "sys/class/power_supply/AC0/online";
const TEMP: &str = "sys/class/thermal/thermal_zone0/temp";
const XG: &str = "sys/devices/platform/asus-nb-wmi/egpu_connected";
const VENTILO: &str = "sys/class/hwmon/hwmon3/pwm1_enable";

fn put(root: &Path, rel: &str, v: &str) {
    let p = root.join(rel);
    fs::create_dir_all(p.parent().unwrap()).unwrap();
    // remplacement d'un coup : jamais de fichier vide sous les yeux du démon
    let t = p.with_extension("ecrit");
    fs::write(&t, v).unwrap();
    fs::rename(t, p).unwrap();
}

fn attendre(limite: Duration, mut ok: impl FnMut() -> bool) -> Option<Duration> {
    let t = Instant::now();
    while t.elapsed() < limite {
        if ok() {
            return Some(t.elapsed());
        }
        sleep(Duration::from_millis(10));
    }
    None
}

struct Tue(Child);
impl Drop for Tue {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

struct Banc {
    base: PathBuf,
    root: PathBuf,
    run: PathBuf,
    _d: Option<Tue>,
}

impl Banc {
    fn vide(nom: &str) -> Banc {
        let base = std::env::temp_dir().join(format!("smokyd-autonomie-{}-{}", nom, std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let (root, run) = (base.join("root"), base.join("run"));
        fs::create_dir_all(&run).unwrap();
        put(&root, "sys/class/drm/card1-eDP-1/dpms", "On\n");
        Banc { base, root, run, _d: None }
    }

    /// Z13 au repos sur batterie, relevé toutes les secondes (3 en vrai) pour des essais courts. « Au relevé suivant » : moins
    /// de 2,5 s, machine chargée comprise, contre 15 s si l'écart n'était vu qu'au relevé complet.
    fn nouveau(nom: &str) -> Banc {
        let mut b = Banc::vide(nom);
        let r = &b.root;
        put(r, "sys/class/power_supply/AC0/type", "Mains");
        put(r, PRISE, "0\n");
        put(r, "sys/class/power_supply/BAT0/type", "Battery");
        put(r, "sys/class/power_supply/BAT0/capacity", "78");
        put(r, "sys/class/power_supply/BAT0/status", "Discharging");
        put(r, "sys/class/power_supply/BAT0/power_now", "8000000");
        put(r, "sys/class/power_supply/BAT0/energy_now", "40000000");
        put(r, "sys/class/thermal/thermal_zone0/type", "x86_pkg_temp");
        put(r, TEMP, "46000\n");
        put(r, XG, "0\n");
        put(r, "sys/devices/platform/asus-nb-wmi/egpu_enable", "0\n");
        put(r, "sys/devices/platform/asus-nb-wmi/dgpu_disable", "1\n");
        put(r, "sys/class/hwmon/hwmon3/name", "asus_custom_fan_curve");
        put(r, VENTILO, "2\n");
        put(&b.base, "smokyd.conf", "poll_secs=1\napply_profiles=non\n");
        let d = Command::new(env!("CARGO_BIN_EXE_smokyd"))
            .env("SMOKY_SYSFS_ROOT", &b.root)
            .env("SMOKY_RUN_DIR", &b.run)
            .env("SMOKY_CONF", b.base.join("smokyd.conf"))
            .env("SMOKY_SETTINGS", b.base.join("settings.json"))
            .env("PATH", "/nonexistent")
            .stderr(Stdio::null())
            .spawn()
            .expect("smokyd");
        b._d = Some(Tue(d));
        assert!(attendre(Duration::from_secs(10), || b.run.join("state.env").exists()).is_some(), "smokyd muet");
        sleep(Duration::from_millis(300));
        b
    }
    fn etat(&self) -> String {
        fs::read_to_string(self.run.join("state.json")).unwrap_or_default()
    }
    fn vu(&self, texte: &str) -> Option<Duration> {
        attendre(Duration::from_secs(8), || self.etat().contains(texte))
    }
    fn commande(&self, c: &str) -> String {
        let mut s = UnixStream::connect(self.run.join("control.sock")).unwrap();
        s.write_all(format!("{}\n", c).as_bytes()).unwrap();
        let mut rep = String::new();
        BufReader::new(&s).read_line(&mut rep).unwrap();
        rep
    }
    fn suivre(&self, args: &[&str]) -> Tue {
        Tue(Command::new(env!("CARGO_BIN_EXE_smokyctl"))
            .arg("suivre")
            .args(args)
            .env("SMOKY_RUN_DIR", &self.run)
            .env("SMOKY_SYSFS_ROOT", &self.root)
            .env("XDG_DATA_HOME", self.base.join("donnees"))
            .env("XDG_RUNTIME_DIR", &self.base)
            .stdout(Stdio::piped())
            .spawn()
            .unwrap())
    }
    fn ecrire_etat(&self, mode: &str, ac: u8, temp: u32) {
        put(&self.run, "state.json", &format!("{{\"mode\":\"{}\",\"cpu_temp_c\":{}}}\n", mode, temp));
        put(&self.run, "state.env", &format!("MODE={}\nON_AC={}\nCPU_TEMP_C={}\n", mode, ac, temp));
    }
}
impl Drop for Banc {
    fn drop(&mut self) {
        self._d = None;
        let _ = fs::remove_dir_all(&self.base);
    }
}

/// (sortie, durée) d'un « suivre » qui doit se terminer avant `limite`.
fn sortie(mut s: Tue, limite: Duration) -> Option<(String, Duration)> {
    let d = attendre(limite, || s.0.try_wait().unwrap().is_some())?;
    let mut t = String::new();
    s.0.stdout.take().unwrap().read_to_string(&mut t).unwrap();
    Some((t, d))
}

fn reveils(pid: u32) -> u64 {
    let s = fs::read_to_string(format!("/proc/{}/status", pid)).unwrap_or_default();
    s.lines().find_map(|l| l.strip_prefix("voluntary_ctxt_switches:")).and_then(|v| v.trim().parse().ok()).unwrap_or(0)
}

#[test]
fn au_repos_presque_aucune_ecriture() {
    let b = Banc::nouveau("repos");
    let inode = || fs::metadata(b.run.join("state.json")).unwrap().ino();
    let (mut avant, mut n) = (inode(), 0);
    let t = Instant::now();
    let mut pas = 0;
    while t.elapsed() < Duration::from_secs(20) {
        // la mesure tremble d'un degré, comme sur le vrai PC
        pas += 1;
        put(&b.root, TEMP, if pas % 2 == 0 { "46000\n" } else { "47000\n" });
        sleep(Duration::from_millis(500));
        let i = inode();
        n += (i != avant) as u32;
        avant = i;
    }
    assert!(n <= 1, "{} écritures en 20 s de repos (avant : une par relevé, soit 20 ici)", n);
}

#[test]
fn chargeur_vu_au_releve_suivant() {
    let b = Banc::nouveau("prise");
    put(&b.root, PRISE, "1\n");
    let d = b.vu("\"mode\":\"SECTEUR\"").expect("branchement jamais vu");
    assert!(d < Duration::from_millis(2500), "{:?}", d);
    put(&b.root, PRISE, "0\n");
    let d = b.vu("\"mode\":\"SILENT\"").expect("débranchement jamais vu");
    assert!(d < Duration::from_millis(2500), "{:?}", d);
}

#[test]
fn xg_mobile_temperature_et_ventilateurs_vus_au_releve_suivant() {
    let b = Banc::nouveau("xg");
    let limite = Duration::from_millis(2500);
    put(&b.root, XG, "1\n");
    assert!(b.vu("\"hint\":\"xg_detected\"").expect("XG Mobile jamais vu") < limite);
    put(&b.root, XG, "0\n");
    assert!(b.vu("\"hint\":\"none\"").expect("retrait jamais vu") < limite);
    sleep(Duration::from_millis(1200)); // de nouveau au repos
    put(&b.root, TEMP, "72000\n");
    assert!(b.vu("\"cpu_temp_c\":72").expect("montée jamais vue") < limite);
    put(&b.root, TEMP, "46000\n");
    assert!(b.vu("\"cpu_temp_c\":46").is_some());
    sleep(Duration::from_millis(1200));
    // courbe coupée par le noyau : remise au relevé suivant, comme avant
    assert_eq!(fs::read_to_string(b.root.join(VENTILO)).unwrap().trim(), "1");
    put(&b.root, VENTILO, "2\n");
    let remise = attendre(Duration::from_secs(8), || fs::read_to_string(b.root.join(VENTILO)).unwrap().trim() == "1");
    assert!(remise.expect("courbe jamais remise") < limite);
}

#[test]
fn toute_commande_de_helper_est_publiee_tout_de_suite() {
    let b = Banc::nouveau("commandes");
    for (c, attendu) in [("ventilos silencieux", "\"fans\":\"silencieux\""), ("gpu standard", "\"gpu_target\":\"standard\""),
                         ("profil beast", "\"mode\":\"BEAST\""), ("profil auto", "\"mode\":\"SILENT\"")] {
        assert!(b.commande(c).starts_with("ok "), "{}", c);
        let d = b.vu(attendu).unwrap_or_else(|| panic!("{} : jamais publié\n{}", c, b.etat()));
        assert!(d < Duration::from_millis(2500), "{} : {:?}", c, d);
    }
}

#[test]
fn suivre_dort_puis_montre_le_changement_de_mode() {
    let b = Banc::nouveau("suivre");
    let (t, _) = sortie(b.suivre(&["-", "1"]), Duration::from_secs(2)).expect("premier état");
    let (jeton, corps) = t.split_once('\n').unwrap();
    assert!(corps.starts_with("{\"etat\":{\"version\":1,") && corps.contains("\"mode\":\"SILENT\""), "{}", corps);
    let mut s = b.suivre(&[jeton, "2"]);
    sleep(Duration::from_millis(300));
    let r = reveils(s.0.id());
    sleep(Duration::from_secs(3));
    assert!(s.0.try_wait().unwrap().is_none(), "rien n'a changé");
    assert!(reveils(s.0.id()) - r <= 1, "la commande doit dormir");
    put(&b.root, PRISE, "1\n");
    let (t, d) = sortie(s, Duration::from_secs(5)).expect("changement jamais montré");
    assert!(t.contains("\"mode\":\"SECTEUR\"") && !t.starts_with(jeton), "{}", t);
    assert!(d < Duration::from_millis(2500), "{:?}", d);
}

#[test]
fn mesures_espacees_jamais_ecran_eteint_ni_verrouille() {
    let b = Banc::vide("mesures");
    b.ecrire_etat("SECTEUR", 1, 50);
    let jeton = sortie(b.suivre(&["-"]), Duration::from_secs(2)).unwrap().0.lines().next().unwrap().to_string();
    let (allume, pause) = (b.suivre(&[&jeton]), b.suivre(&[&jeton, "2", "--pause"]));
    sleep(Duration::from_millis(500));
    b.ecrire_etat("SECTEUR", 1, 55);
    let (t, d) = sortie(allume, Duration::from_secs(8)).expect("mesure jamais montrée");
    assert!(t.contains("\"cpu_temp_c\":55") && t.starts_with(&jeton), "{}", t);
    assert!(d > Duration::from_secs(4) && d < Duration::from_secs(6), "sur secteur, 5 s : {:?}", d);
    put(&b.root, "sys/class/drm/card1-eDP-1/dpms", "Off\n");
    let mut eteint = b.suivre(&[&jeton]);
    let mut pause = pause;
    sleep(Duration::from_secs(6));
    b.ecrire_etat("SECTEUR", 1, 60);
    sleep(Duration::from_millis(500));
    assert!(eteint.0.try_wait().unwrap().is_none(), "écran éteint : aucune mesure");
    assert!(pause.0.try_wait().unwrap().is_none(), "session verrouillée : aucune mesure");
    b.ecrire_etat("SILENT", 0, 60); // débranché, écran éteint : dit quand même
    for s in [eteint, pause] {
        assert!(sortie(s, Duration::from_secs(1)).expect("changement de mode").0.contains("SILENT"));
    }
}

#[test]
fn s_arrete_quand_plus_personne_ne_lit() {
    let b = Banc::vide("orphelin");
    b.ecrire_etat("SILENT", 0, 50);
    let jeton = sortie(b.suivre(&["-"]), Duration::from_secs(2)).unwrap().0.lines().next().unwrap().to_string();
    let mut s = b.suivre(&[&jeton]);
    sleep(Duration::from_millis(300));
    assert!(s.0.try_wait().unwrap().is_none());
    drop(s.0.stdout.take()); // plasmashell fermé
    assert!(attendre(Duration::from_secs(2), || s.0.try_wait().unwrap().is_some()).is_some(), "processus orphelin");
}

#[test]
fn smokyd_absent_puis_revenu() {
    let b = Banc::vide("absent");
    let (t, _) = sortie(b.suivre(&["-"]), Duration::from_secs(2)).unwrap();
    assert_eq!(t, "absent\n{\"etat\":{}}\n");
    let s = b.suivre(&["absent"]);
    sleep(Duration::from_millis(300));
    b.ecrire_etat("SILENT", 0, 50);
    assert!(sortie(s, Duration::from_secs(7)).expect("retour jamais vu").0.contains("SILENT"));
}

#[test]
fn emploi_du_temps_relu_seulement_quand_il_change() {
    let b = Banc::vide("planner");
    let f = b.base.join("donnees/smoky-planner");
    let (t, _) = sortie(b.suivre(&["planner", "-"]), Duration::from_secs(2)).unwrap();
    assert_eq!(t, "absent\n{}\n");
    put(&f, "planner.json", "{\"sessions\":[1]}");
    let (t, _) = sortie(b.suivre(&["planner", "absent", "2"]), Duration::from_secs(2)).unwrap();
    let (jeton, corps) = t.split_once('\n').unwrap();
    assert_eq!(corps, "{\"sessions\":[1]}");
    let mut s = b.suivre(&["planner", jeton]);
    sleep(Duration::from_millis(300));
    put(&f, "autre.json", "{}"); // un autre fichier du même dossier : rien à montrer
    sleep(Duration::from_millis(300));
    assert!(s.0.try_wait().unwrap().is_none());
    put(&f, "planner.json", "{\"sessions\":[1,2]}");
    let (t, d) = sortie(s, Duration::from_secs(2)).expect("changement jamais montré");
    assert!(t.ends_with("{\"sessions\":[1,2]}") && d < Duration::from_millis(500), "{} {:?}", t, d);
}
