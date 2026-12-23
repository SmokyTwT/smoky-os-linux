//! v1.15 : rétroéclairage du clavier ASUS dans SMOKY Helper. Démon réel contre un faux /sys : réglage par le socket
//! (liste blanche, niveaux validés), réglage enregistré, rendu au démarrage et quand le clavier détachable est
//! rebranché, jamais imposé en continu (les touches Fn et KDE gardent la main), caché quand le clavier est absent.
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::thread::sleep;
use std::time::{Duration, Instant};

const LED: &str = "sys/class/leds/asus::kbd_backlight";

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
    fn new(nom: &str, reglages: &str, clavier: Option<&str>) -> Banc {
        let base = std::env::temp_dir().join(format!("smokyd-clavier-{}-{}", nom, std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let (root, run, bin) = (base.join("root"), base.join("run"), base.join("bin"));
        put(&root, "sys/class/power_supply/AC0/type", "Mains");
        put(&root, "sys/class/power_supply/AC0/online", "1");
        put(&root, "sys/class/power_supply/BAT0/type", "Battery");
        put(&root, "sys/class/power_supply/BAT0/capacity", "60");
        put(&root, "sys/class/power_supply/BAT0/status", "Not charging");
        // autres LED : jamais touchées
        put(&root, "sys/class/leds/input3::capslock/brightness", "0");
        put(&root, "sys/class/leds/input3::capslock/max_brightness", "1");
        if let Some(n) = clavier {
            put(&root, &format!("{}/brightness", LED), n);
            put(&root, &format!("{}/max_brightness", LED), "3");
        }
        fs::create_dir_all(&bin).unwrap(); // PATH vide : aucun outil du système n'est lancé
        put(&base, "smokyd.conf", "poll_secs=1\n");
        put(&base, "settings.txt", reglages);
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

    fn env(&self) -> String {
        fs::read_to_string(self.run.join("state.env")).unwrap_or_default()
    }

    fn reglages(&self) -> String {
        fs::read_to_string(self.base.join("settings.txt")).unwrap_or_default()
    }

    fn niveau(&self) -> String {
        fs::read_to_string(self.root.join(LED).join("brightness")).unwrap_or_default().trim().to_string()
    }

    fn commande(&self, c: &str) -> String {
        let mut s = UnixStream::connect(self.run.join("control.sock")).expect("socket de smokyd");
        s.write_all(format!("{}\n", c).as_bytes()).unwrap();
        let mut r = String::new();
        BufReader::new(s).read_line(&mut r).unwrap();
        r.trim().to_string()
    }
}

impl Drop for Banc {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.base);
    }
}

#[test]
fn reglage_rendu_au_demarrage_et_au_rebranchement_jamais_impose() {
    let b = Banc::new("cycle", "profile=auto\ncharge=60\nclavier=2\n", Some("0"));
    // 1. Démarrage : le niveau choisi dans Helper est rendu, et publié pour Helper et smokyctl
    assert!(attendre(|| b.niveau() == "2"), "niveau {}", b.niveau());
    assert!(attendre(|| b.etat().contains("\"kbd_backlight\":{\"level\":2,\"max\":3}")), "{}", b.etat());
    // state.env est écrit juste après state.json : on l'attend aussi
    assert!(attendre(|| b.env().contains("KBD_BACKLIGHT=2\nKBD_BACKLIGHT_MAX=3\n")), "{}", b.env());

    // 2. Choix dans Helper : appliqué, enregistré sans perdre les autres réglages
    assert_eq!(b.commande("clavier 1"), "ok clavier 1");
    assert_eq!(b.niveau(), "1");
    assert!(attendre(|| b.reglages().contains("clavier=1\n")), "{}", b.reglages());
    assert!(b.reglages().contains("charge=60\n"), "{}", b.reglages());
    assert!(attendre(|| b.etat().contains("\"kbd_backlight\":{\"level\":1,\"max\":3}")), "{}", b.etat());

    // 3. Touches Fn (ou KDE) pendant que le clavier est là : smokyd ne force rien
    put(&b.root, &format!("{}/brightness", LED), "3");
    sleep(Duration::from_millis(2500));
    assert_eq!(b.niveau(), "3");
    assert!(b.etat().contains("\"kbd_backlight\":{\"level\":3,\"max\":3}"), "{}", b.etat());

    // 4. Clavier détaché : réglage caché (null), rien n'est écrit
    fs::remove_dir_all(b.root.join(LED)).unwrap();
    assert!(attendre(|| b.etat().contains("\"kbd_backlight\":null")), "{}", b.etat());
    assert!(b.commande("clavier 2").starts_with("err "), "absent : refus");
    assert!(!b.root.join(LED).exists());
    assert!(attendre(|| b.env().contains("KBD_BACKLIGHT=\n")), "{}", b.env());

    // 5. Clavier rebranché (le firmware le rallume à 0) : le choix de Helper revient
    put(&b.root, &format!("{}/max_brightness", LED), "3");
    put(&b.root, &format!("{}/brightness", LED), "0");
    assert!(attendre(|| b.niveau() == "1"), "niveau {}", b.niveau());
    assert_eq!(fs::read_to_string(b.root.join("sys/class/leds/input3::capslock/brightness")).unwrap(), "0");
}

#[test]
fn socket_n_accepte_que_des_niveaux_valides() {
    let b = Banc::new("valide", "profile=auto\n", Some("1"));
    assert!(attendre(|| b.etat().contains("\"kbd_backlight\":{\"level\":1,\"max\":3}")), "{}", b.etat());
    for c in ["clavier 4", "clavier -1", "clavier 255", "clavier", "clavier deux", "clavier ../../brightness",
              "clavier /sys/class/leds/input3::capslock 1", "clavier 1.5"] {
        let r = b.commande(c);
        assert!(r.starts_with("err "), "{} → {}", c, r);
    }
    assert_eq!(b.niveau(), "1");
    assert!(!b.reglages().contains("clavier="), "{}", b.reglages()); // rien d'enregistré
    // jamais choisi : le niveau trouvé n'est pas touché
    sleep(Duration::from_millis(1500));
    assert_eq!(b.niveau(), "1");
}

#[test]
fn sans_clavier_rien_n_est_publie_ni_ecrit() {
    let b = Banc::new("absent", "clavier=3\n", None);
    assert!(attendre(|| b.etat().contains("\"kbd_backlight\":null")), "{}", b.etat());
    assert!(b.commande("clavier 1").starts_with("err "));
    assert!(!b.root.join("sys/class/leds/asus::kbd_backlight").exists());
    assert!(b.reglages().contains("clavier=3"), "choix gardé pour le prochain branchement : {}", b.reglages());
}
