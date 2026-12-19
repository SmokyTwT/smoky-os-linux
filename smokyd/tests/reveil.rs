//! Démon réel contre un faux /sys : entre deux relevés il dort vraiment (aucun réveil du processeur),
//! et une commande de SMOKY Helper est quand même prise en compte tout de suite.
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

fn attendre(limite: Duration, mut ok: impl FnMut() -> bool) -> bool {
    let t = Instant::now();
    while t.elapsed() < limite {
        if ok() {
            return true;
        }
        sleep(Duration::from_millis(20));
    }
    false
}

/// Changements de contexte volontaires de tous les fils du processus (un par réveil après une attente).
fn reveils(pid: u32) -> u64 {
    let mut total = 0;
    for t in fs::read_dir(format!("/proc/{}/task", pid)).unwrap().flatten() {
        let s = fs::read_to_string(t.path().join("status")).unwrap_or_default();
        total += s
            .lines()
            .find_map(|l| l.strip_prefix("voluntary_ctxt_switches:"))
            .and_then(|v| v.trim().parse::<u64>().ok())
            .unwrap_or(0);
    }
    total
}

struct Demon(Child);
impl Drop for Demon {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

#[test]
fn dort_entre_deux_releves_et_repond_tout_de_suite() {
    let base: PathBuf = std::env::temp_dir().join(format!("smokyd-reveil-{}", std::process::id()));
    let _ = fs::remove_dir_all(&base);
    let (root, run) = (base.join("root"), base.join("run"));
    put(&root, "sys/class/power_supply/AC0/type", "Mains");
    put(&root, "sys/class/power_supply/AC0/online", "0");
    put(&root, "sys/class/power_supply/BAT0/type", "Battery");
    put(&root, "sys/class/power_supply/BAT0/capacity", "80");
    put(&root, "sys/class/power_supply/BAT0/status", "Discharging");
    // période longue : si la commande est vue vite, c'est grâce au réveil, pas au relevé suivant
    put(&base, "smokyd.conf", "poll_secs=60\napply_profiles=non\n");

    let d = Demon(
        Command::new(env!("CARGO_BIN_EXE_smokyd"))
            .env("SMOKY_SYSFS_ROOT", &root)
            .env("SMOKY_RUN_DIR", &run)
            .env("SMOKY_CONF", base.join("smokyd.conf"))
            .env("SMOKY_SETTINGS", base.join("settings.json"))
            .env("PATH", "/nonexistent")
            .spawn()
            .expect("smokyd"),
    );
    let etat = || fs::read_to_string(run.join("state.json")).unwrap_or_default();
    assert!(attendre(Duration::from_secs(10), || etat().contains("\"mode\":\"SILENT\"")), "premier relevé absent");
    assert!(attendre(Duration::from_secs(10), || run.join("control.sock").exists()), "socket absent");
    sleep(Duration::from_millis(300)); // laisser le premier relevé finir

    // Au repos, sur batterie : avant v0.95 la boucle se réveillait toutes les 200 ms (≈ 10 en 2 s).
    let avant = reveils(d.0.id());
    sleep(Duration::from_secs(2));
    let n = reveils(d.0.id()) - avant;
    assert!(n <= 2, "smokyd s'est réveillé {} fois en 2 s sans rien à faire", n);

    // Une commande de SMOKY Helper réveille la boucle tout de suite (et non 60 s plus tard).
    let mut s = UnixStream::connect(run.join("control.sock")).expect("connexion au socket");
    s.write_all(b"profil beast\n").unwrap();
    let mut rep = String::new();
    BufReader::new(&s).read_line(&mut rep).unwrap();
    assert!(rep.starts_with("ok profil beast"), "{}", rep);
    let t = Instant::now();
    assert!(
        attendre(Duration::from_secs(3), || etat().contains("\"mode\":\"BEAST\"")),
        "le profil choisi n'a pas été appliqué dans les 3 s"
    );
    assert!(t.elapsed() < Duration::from_secs(3));
    let _ = fs::remove_dir_all(&base);
}
