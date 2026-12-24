//! Réglage « jeu » automatique (v1.18), avec le vrai smokyd et le vrai smokyctl contre un faux /sys, un faux /proc et un
//! faux powerprofilesctl qui note ce qu'on lui demande.
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::os::unix::fs::PermissionsExt;
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::thread::sleep;
use std::time::{Duration, Instant};

const PL1: &str = "sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw";
const COURBE: &str = "sys/class/hwmon/hwmon3/pwm1_auto_point1_temp"; // 40 °C en SILENT et SECTEUR, 35 °C en BEAST
const UNITE: &str = "sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/app-steam@1.service/cgroup.procs";

fn put(root: &Path, rel: &str, v: &str) {
    let p = root.join(rel);
    fs::create_dir_all(p.parent().unwrap()).unwrap();
    let t = p.with_extension("ecrit");
    fs::write(&t, v).unwrap();
    fs::rename(t, p).unwrap();
}

struct Banc {
    base: PathBuf,
    root: PathBuf,
    run: PathBuf,
    d: Child,
}

impl Banc {
    fn nouveau(nom: &str, secteur: bool, conf: &str) -> Banc {
        let base = std::env::temp_dir().join(format!("smokyd-partie-{}-{}", nom, std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let (root, run, bin) = (base.join("root"), base.join("run"), base.join("bin"));
        put(&root, "sys/class/power_supply/AC0/type", "Mains");
        put(&root, "sys/class/power_supply/AC0/online", if secteur { "1" } else { "0" });
        put(&root, "sys/class/power_supply/BAT0/type", "Battery");
        put(&root, "sys/class/power_supply/BAT0/capacity", "60");
        put(&root, "sys/class/power_supply/BAT0/status", if secteur { "Not charging" } else { "Discharging" });
        put(&root, "sys/class/thermal/thermal_zone0/type", "x86_pkg_temp");
        put(&root, "sys/class/thermal/thermal_zone0/temp", "46000");
        put(&root, "sys/class/hwmon/hwmon3/name", "asus_custom_fan_curve");
        put(&root, "sys/class/hwmon/hwmon3/pwm1_enable", "2");
        put(&root, PL1, "60000000");
        put(&root, "proc/100/cmdline", "/x/ubuntu12_32/steam\0-srt-logger-opened\0");
        put(&root, "proc/101/cmdline", "/x/ubuntu12_64/fossilize_replay\0/x/steamapps/shadercache/7/a\0");
        put(&root, UNITE, "100\n101\n");
        put(&root, "proc/200/cmdline", "/x/reaper\0SteamLaunch\0AppId=7\0--\0/x/steamapps/common/Hades II/h.exe\0");
        put(&base, "smokyd.conf", &format!("poll_secs=1\npl1_secteur=30\npl1_jeu=40\n{}", conf));
        put(&bin, "powerprofilesctl", &format!("#!/bin/sh\n[ \"$1\" = set ] || {{ tail -n1 '{0}'; exit; }}\necho \"$2\" >> '{0}'\n", base.join("profils").display()));
        fs::set_permissions(bin.join("powerprofilesctl"), fs::Permissions::from_mode(0o755)).unwrap();
        let d = Banc::lancer(&base);
        let b = Banc { base, root, run, d };
        assert!(b.dans(10, || b.etat().contains("\"game\"")).is_some(), "smokyd muet");
        b
    }
    fn lancer(base: &Path) -> Child {
        Command::new(env!("CARGO_BIN_EXE_smokyd"))
            .env("SMOKY_SYSFS_ROOT", base.join("root"))
            .env("SMOKY_RUN_DIR", base.join("run"))
            .env("SMOKY_CONF", base.join("smokyd.conf"))
            .env("SMOKY_SETTINGS", base.join("settings.txt"))
            .env("PATH", format!("{}:/usr/bin:/bin", base.join("bin").display()))
            .stderr(fs::File::create(base.join("journal")).unwrap())
            .spawn()
            .expect("smokyd")
    }
    /// Smoky change le profil d'énergie lui-même (icône batterie de Plasma, Fn+F5)
    fn profil_a_la_main(&self, p: &str) {
        let f = self.base.join("profils");
        let t = fs::read_to_string(&f).unwrap();
        fs::write(&f, format!("{}{}\n", t, p)).unwrap();
    }
    fn journal(&self) -> String {
        fs::read_to_string(self.base.join("journal")).unwrap_or_default()
    }
    fn dans(&self, s: u64, ok: impl Fn() -> bool) -> Option<Duration> {
        let t = Instant::now();
        while t.elapsed() < Duration::from_secs(s) {
            if ok() {
                return Some(t.elapsed());
            }
            sleep(Duration::from_millis(20));
        }
        None
    }
    fn etat(&self) -> String {
        fs::read_to_string(self.run.join("state.json")).unwrap_or_default()
    }
    fn env(&self, l: &str) -> bool {
        fs::read_to_string(self.run.join("state.env")).unwrap_or_default().lines().any(|x| x == l)
    }
    fn profils(&self) -> String {
        fs::read_to_string(self.base.join("profils")).unwrap_or_default().replace('\n', " ")
    }
    /// (PL1 en W, premier point de la courbe)
    fn materiel(&self) -> (u32, String) {
        let l = |f: &str| fs::read_to_string(self.root.join(f)).unwrap_or_default().trim().to_string();
        (l(PL1).parse::<u32>().unwrap_or(0) / 1_000_000, l(COURBE))
    }
    fn jouer(&self, oui: bool) {
        put(&self.root, UNITE, if oui { "100\n101\n200\n" } else { "100\n101\n" });
        if !oui {
            fs::remove_dir_all(self.root.join("proc/200")).unwrap();
        }
    }
    fn commande(&self, c: &str) -> String {
        let mut s = UnixStream::connect(self.run.join("control.sock")).unwrap();
        s.write_all(format!("{}\n", c).as_bytes()).unwrap();
        let mut r = String::new();
        BufReader::new(s).read_line(&mut r).unwrap();
        r
    }
    fn smokyctl(&self) -> String {
        let o = Command::new(env!("CARGO_BIN_EXE_smokyctl")).env("SMOKY_RUN_DIR", &self.run).output().unwrap();
        String::from_utf8_lossy(&o.stdout).into_owned()
    }
}

impl Drop for Banc {
    fn drop(&mut self) {
        let _ = self.d.kill();
        let _ = self.d.wait();
        let _ = fs::remove_dir_all(&self.base);
    }
}

const EN_JEU: &str = "\"game\":{\"active\":true,\"name\":\"Hades II\"}";
const SANS_JEU: &str = "\"game\":{\"active\":false,\"name\":null}";

#[test]
fn sur_secteur_le_materiel_suit_le_jeu_puis_revient_seul() {
    let b = Banc::nouveau("secteur", true, "");
    sleep(Duration::from_millis(4500)); // Steam ouvert, shaders en préparation : ce n'est pas un jeu
    assert!(b.etat().contains(SANS_JEU) && b.env("GAME=0"), "{}", b.etat());
    assert_eq!((b.profils().as_str(), b.materiel()), ("balanced ", (30, "40".into())));

    b.jouer(true);
    let d = b.dans(10, || b.etat().contains(EN_JEU)).expect("jeu jamais vu");
    assert!(d > Duration::from_secs(2) && d < Duration::from_secs(6), "{:?}", d);
    assert!(b.dans(3, || b.materiel() == (40, "35".into())).is_some(), "{:?}", b.materiel());
    assert_eq!(b.profils(), "balanced performance ");
    // le mode publié ne change pas : ni fond BEAST ni notification en plein lancement
    // (state.env est écrit juste après state.json : on l'attend)
    assert!(b.dans(3, || b.env("GAME=1") && b.env("GAME_BOOST=1")).is_some());
    assert!(b.etat().contains("\"mode\":\"SECTEUR\""), "{}", b.etat());
    assert!(b.smokyctl().contains("Jeu          : Hades II (profil performance"), "{}", b.smokyctl());

    b.jouer(false);
    sleep(Duration::from_secs(12)); // un jeu qui se relance ne fait pas osciller
    assert!(b.etat().contains(EN_JEU) && b.materiel() == (40, "35".into()));
    assert!(b.dans(15, || b.etat().contains(SANS_JEU)).is_some(), "{}", b.etat());
    assert!(b.dans(3, || b.materiel() == (30, "40".into())).is_some(), "{:?}", b.materiel());
    assert_eq!(b.profils(), "balanced performance balanced ");
    assert!(b.dans(3, || b.env("GAME=0") && b.env("GAME_BOOST=0")).is_some() && !b.smokyctl().contains("Jeu "));
}

#[test]
fn sur_batterie_annonce_vite_mais_rien_n_augmente() {
    let b = Banc::nouveau("batterie", false, "pl1_silent=usine\n");
    sleep(Duration::from_millis(3500)); // SILENT au repos : relevés espacés
    b.jouer(true);
    let d = b.dans(12, || b.etat().contains(EN_JEU)).expect("jeu jamais vu");
    assert!(d < Duration::from_secs(6), "{:?}", d);
    sleep(Duration::from_millis(1500));
    assert!(b.env("GAME=1") && b.env("GAME_BOOST=0") && b.etat().contains("\"mode\":\"SILENT\""), "{}", b.etat());
    assert_eq!((b.profils().as_str(), b.materiel()), ("power-saver ", (60, "40".into())));
    assert!(b.smokyctl().contains("sur batterie"), "{}", b.smokyctl());
}

#[test]
fn mode_choisi_dans_helper_et_debranchement_passent_avant() {
    let b = Banc::nouveau("choisi", true, "");
    b.jouer(true);
    assert!(b.dans(10, || b.env("GAME_BOOST=1")).is_some());
    assert!(b.commande("profil secteur").starts_with("ok"));
    assert!(b.dans(4, || b.env("GAME_BOOST=0") && b.materiel() == (30, "40".into())).is_some(), "{:?}", b.materiel());
    assert!(b.etat().contains(EN_JEU)); // toujours annoncé à la session
    assert!(b.commande("profil auto").starts_with("ok"));
    assert!(b.dans(4, || b.env("GAME_BOOST=1") && b.materiel() == (40, "35".into())).is_some());
    // débranché en pleine partie : SILENT tout de suite, sans le délai de sortie
    put(&b.root, "sys/class/power_supply/BAT0/status", "Discharging");
    put(&b.root, "sys/class/power_supply/AC0/online", "0");
    assert!(b.dans(4, || b.env("GAME_BOOST=0") && b.env("MODE=SILENT") && b.materiel() == (60, "40".into())).is_some());
    assert_eq!(b.profils(), "balanced performance balanced performance power-saver ");
}

#[test]
fn interrupteur_coupe() {
    let b = Banc::nouveau("coupe", true, "jeu_auto=0\n");
    b.jouer(true);
    sleep(Duration::from_secs(6));
    assert!(b.etat().contains(SANS_JEU) && b.env("GAME=0"), "{}", b.etat());
    assert_eq!((b.profils().as_str(), b.materiel()), ("balanced ", (30, "40".into())));
}

#[test]
fn smokyd_relance_en_pleine_partie_rien_ne_clignote() {
    let mut b = Banc::nouveau("relance", true, "");
    b.jouer(true);
    assert!(b.dans(10, || b.env("GAME_BOOST=1")).is_some());
    let _ = b.d.kill();
    let _ = b.d.wait();
    let avant = fs::metadata(b.run.join("state.env")).unwrap().modified().unwrap();
    let date = |b: &Banc| fs::metadata(b.run.join("state.env")).and_then(|m| m.modified()).ok();
    b.d = Banc::lancer(&b.base);
    assert!(b.dans(10, || date(&b).is_some_and(|d| d != avant)).is_some());
    assert!(b.env("GAME=1") && b.env("GAME_BOOST=1"), "{}", b.etat()); // dès le premier état publié
    assert_eq!(b.materiel(), (40, "35".into()));
    assert_eq!(b.profils(), "balanced performance performance ");
}

#[test]
fn profil_choisi_a_la_main_garde_pendant_et_apres_le_jeu() {
    // avant la partie : tout le réglage « jeu » s'efface devant le choix de Smoky, et rien n'est « rendu » à la fin
    let b = Banc::nouveau("main", true, "");
    b.profil_a_la_main("power-saver");
    b.jouer(true);
    assert!(b.dans(10, || b.env("GAME=1")).is_some());
    sleep(Duration::from_millis(1500));
    assert!(b.env("GAME_BOOST=0"), "{}", b.journal());
    assert_eq!((b.profils().as_str(), b.materiel()), ("balanced power-saver ", (30, "40".into())));
    assert_eq!(b.journal().matches("choisi à la main").count(), 1, "{}", b.journal()); // dit une fois
    // un choix dans SMOKY Helper est plus récent : il s'applique, et « auto » redonne la main à SMOKY
    assert!(b.commande("profil beast").starts_with("ok"));
    assert!(b.dans(4, || b.profils().ends_with("performance ")).is_some());
    assert!(b.commande("profil auto").starts_with("ok"));
    assert!(b.dans(4, || b.env("GAME_BOOST=1")).is_some());
    // pendant la partie : gardé à la fin
    b.profil_a_la_main("balanced");
    b.profil_a_la_main("power-saver");
    let n = b.profils();
    b.jouer(false);
    assert!(b.dans(30, || b.env("GAME=0") && b.materiel() == (30, "40".into())).is_some());
    assert_eq!(b.profils(), n);
}

#[test]
fn commande_hostile_ne_salit_pas_le_journal() {
    let b = Banc::nouveau("hostile", true, "");
    assert!(b.commande("charge 80 \x1b[2J\rjeu : faux").starts_with("err")); // pas de limite de charge ici
    assert!(b.commande("profil silent \x1b[2J\rlimite de charge remise").starts_with("ok"));
    assert!(b.dans(3, || b.journal().contains("commande : profil silent")).is_some());
    assert!(!b.journal().contains(['\x1b', '\r']), "{:?}", b.journal());
}

#[test]
fn veille_en_beast_avec_les_reglages_de_secteur() {
    let b = Banc::nouveau("veille", true, "");
    assert!(b.commande("profil beast").starts_with("ok"));
    assert!(b.dans(5, || b.materiel() == (60, "35".into())).is_some(), "{:?}", b.materiel());
    // la réponse n'arrive qu'une fois tout réglé : la veille attend cette réponse
    let t = Instant::now();
    assert_eq!(b.commande("veille avant"), "ok veille avant\n");
    assert!(t.elapsed() < Duration::from_secs(4), "{:?}", t.elapsed());
    assert_eq!((b.profils().as_str(), b.materiel()), ("balanced performance balanced ", (30, "40".into())));
    assert!(b.dans(3, || b.etat().contains("\"mode\":\"BEAST\",\"forced\":true")).is_some(), "le mode choisi reste : {}", b.etat());
    assert!(b.commande("veille apres").starts_with("ok"));
    assert!(b.dans(5, || b.materiel() == (60, "35".into())).is_some(), "{:?}", b.materiel());
    assert_eq!(b.profils(), "balanced performance balanced performance ");
    assert!(b.commande("veille nimporte").starts_with("err"));
}

#[test]
fn veille_sans_rien_a_changer() {
    let b = Banc::nouveau("veille-secteur", true, "");
    assert_eq!(b.commande("veille avant"), "ok veille avant\n");
    assert!(b.commande("veille apres").starts_with("ok"));
    sleep(Duration::from_millis(1500));
    assert_eq!((b.profils().as_str(), b.materiel()), ("balanced ", (30, "40".into())));
    let c = Banc::nouveau("veille-coupee", true, "veille_calme=0\n");
    c.commande("profil beast");
    assert!(c.dans(5, || c.materiel() == (60, "35".into())).is_some());
    assert_eq!(c.commande("veille avant"), "ok veille avant\n"); // coupé dans smokyd.conf : ni changement ni attente
    assert_eq!(c.materiel(), (60, "35".into()));
}
