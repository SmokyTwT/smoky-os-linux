//! v1.12 : un BEAST choisi ne suit pas sur batterie. Mesuré sur le Z13 le 21 déc. : BEAST choisi sur secteur, resté
//! actif sur batterie (24 %, 28 W, ≈ 31 min restantes, PL1 60 W). Démon réel contre un faux /sys.
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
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

struct Banc {
    base: PathBuf,
    root: PathBuf,
    run: PathBuf,
    _d: Demon,
}

impl Banc {
    fn new(nom: &str, secteur: bool) -> Banc {
        let base = std::env::temp_dir().join(format!("smokyd-beast-{}-{}", nom, std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let (root, run, bin) = (base.join("root"), base.join("run"), base.join("bin"));
        put(&root, "sys/class/power_supply/AC0/type", "Mains");
        put(&root, "sys/class/power_supply/AC0/online", if secteur { "1" } else { "0" });
        put(&root, "sys/class/power_supply/BAT0/type", "Battery");
        put(&root, "sys/class/power_supply/BAT0/capacity", "24");
        put(&root, "sys/class/power_supply/BAT0/status", if secteur { "Charging" } else { "Discharging" });
        fs::create_dir_all(&bin).unwrap(); // PATH vide : aucun outil du système n'est lancé
        put(&base, "smokyd.conf", "poll_secs=1\n");
        put(&base, "settings.txt", "profile=beast\n");
        let d = Demon(
            Command::new(env!("CARGO_BIN_EXE_smokyd"))
                .env("SMOKY_SYSFS_ROOT", &root)
                .env("SMOKY_RUN_DIR", &run)
                .env("SMOKY_CONF", base.join("smokyd.conf"))
                .env("SMOKY_SETTINGS", base.join("settings.txt"))
                .env("PATH", &bin)
                .spawn()
                .expect("smokyd"),
        );
        Banc { base, root, run, _d: d }
    }

    fn etat(&self) -> String {
        fs::read_to_string(self.run.join("state.json")).unwrap_or_default()
    }

    fn reglages(&self) -> String {
        fs::read_to_string(self.base.join("settings.txt")).unwrap_or_default()
    }

    fn secteur(&self, oui: bool) {
        put(&self.root, "sys/class/power_supply/BAT0/status", if oui { "Charging" } else { "Discharging" });
        put(&self.root, "sys/class/power_supply/AC0/online", if oui { "1" } else { "0" });
    }

    fn commande(&self, c: &str) -> String {
        let mut s = UnixStream::connect(self.run.join("control.sock")).expect("socket de smokyd");
        s.write_all(format!("{}\n", c).as_bytes()).unwrap();
        let mut r = String::new();
        BufReader::new(s).read_line(&mut r).unwrap();
        r
    }
}

impl Drop for Banc {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.base);
    }
}

#[test]
fn chargeur_debranche_beast_relache_puis_choix_sur_batterie_respecte() {
    let b = Banc::new("debranche", true);
    // 1. Sur secteur, BEAST choisi : gardé
    assert!(attendre(|| b.etat().contains("\"mode\":\"BEAST\"")), "{}", b.etat());
    sleep(Duration::from_millis(1500));
    assert!(b.etat().contains("\"mode\":\"BEAST\"") && b.reglages().contains("profile=beast"));

    // 2. Chargeur débranché : retour à l'automatique (SILENT), avis, réglage enregistré
    b.secteur(false);
    assert!(attendre(|| b.etat().contains("\"mode\":\"SILENT\"")), "BEAST pas relâché : {}", b.etat());
    assert!(b.etat().contains("\"hint\":\"beast_released\""), "{}", b.etat());
    assert!(attendre(|| !b.reglages().contains("profile=beast")), "{}", b.reglages());

    // 3. BEAST choisi de nouveau, sur batterie : respecté, plus d'avis
    assert!(b.commande("profil beast").starts_with("ok"));
    assert!(attendre(|| b.etat().contains("\"mode\":\"BEAST\"")), "{}", b.etat());
    sleep(Duration::from_millis(2500));
    assert!(b.etat().contains("\"mode\":\"BEAST\"") && b.etat().contains("\"hint\":\"none\""), "{}", b.etat());

    // 4. Rebranché puis débranché : relâché encore une fois
    b.secteur(true);
    assert!(attendre(|| b.etat().contains("\"on_ac\":true")));
    sleep(Duration::from_millis(1500));
    b.secteur(false);
    assert!(attendre(|| b.etat().contains("\"mode\":\"SILENT\"")), "{}", b.etat());
}

#[test]
fn demarrage_sur_batterie_beast_relache() {
    let b = Banc::new("demarrage", false);
    assert!(attendre(|| b.etat().contains("\"hint\":\"beast_released\"")), "{}", b.etat());
    assert!(b.etat().contains("\"mode\":\"SILENT\""), "{}", b.etat());
    assert!(attendre(|| !b.reglages().contains("profile=beast")), "{}", b.reglages());
    // Rebranché : l'avis disparaît, le mode suit le secteur
    b.secteur(true);
    assert!(attendre(|| b.etat().contains("\"mode\":\"SECTEUR\"") && b.etat().contains("\"hint\":\"none\"")),
            "{}", b.etat());
}
