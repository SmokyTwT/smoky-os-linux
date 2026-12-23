//! Revue de robustesse : démon réel contre un faux /sys abîmé exprès (fichiers vides, absents, écriture refusée,
//! outils bloqués, journal fermé, mort brutale). Règle vérifiée partout : les ventilateurs gardent toujours une
//! courbe sûre et rien de choisi par l'utilisateur n'est perdu.
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::os::unix::fs::PermissionsExt;
use std::os::unix::net::UnixStream;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::thread::sleep;
use std::time::{Duration, Instant};

const FANS: &str = "sys/class/hwmon/hwmon6";
const PL1: &str = "sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw";
const ASUS: &str = "sys/devices/platform/asus-nb-wmi";
const CARTE: &str = "sys/bus/pci/devices/0000:01:00.0";

fn attendre(secondes: u64, mut ok: impl FnMut() -> bool) -> bool {
    let t = Instant::now();
    while t.elapsed() < Duration::from_secs(secondes) {
        if ok() {
            return true;
        }
        sleep(Duration::from_millis(50));
    }
    false
}

struct Banc {
    base: PathBuf,
    demon: Option<Child>,
}

impl Banc {
    /// Faux Z13 sur secteur : ventilateurs à la courbe d'usine, PL1 60 W, XG Mobile débranché, aucun outil.
    fn new(nom: &str) -> Banc {
        let base = std::env::temp_dir().join(format!("smokyd-robuste-{}-{}", nom, std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let b = Banc { base, demon: None };
        fs::create_dir_all(b.base.join("bin")).unwrap();
        b.put("sys/class/power_supply/AC0/type", "Mains\n");
        b.put("sys/class/power_supply/BAT0/type", "Battery\n");
        b.put("sys/class/power_supply/BAT0/capacity", "59\n");
        b.secteur(true);
        b.put(PL1, "60000000\n");
        b.put(&format!("{}/egpu_connected", ASUS), "0\n");
        b.put(&format!("{}/egpu_enable", ASUS), "0\n");
        b.put(&format!("{}/dgpu_disable", ASUS), "1\n");
        b.ventilateurs();
        fs::write(b.base.join("smokyd.conf"), "poll_secs=1\n").unwrap();
        b
    }

    fn put(&self, rel: &str, v: &str) {
        let p = self.base.join("root").join(rel);
        fs::create_dir_all(p.parent().unwrap()).unwrap();
        fs::write(p, v).unwrap();
    }

    fn get(&self, rel: &str) -> String {
        fs::read_to_string(self.base.join("root").join(rel)).unwrap_or_default().trim().to_string()
    }

    fn ventilateurs(&self) {
        self.put(&format!("{}/pwm1_enable", FANS), "2\n");
        self.put(&format!("{}/pwm2_enable", FANS), "2\n");
        self.put(&format!("{}/name", FANS), "asus_custom_fan_curve\n");
    }

    /// À la limite de charge de 60 % la batterie se dit « Discharging » même sur secteur (mesuré sur le Z13).
    fn secteur(&self, oui: bool) {
        self.put("sys/class/power_supply/BAT0/status", "Discharging\n");
        self.put("sys/class/power_supply/AC0/online", if oui { "1\n" } else { "0\n" });
    }

    fn outil(&self, nom: &str, script: &str) {
        let p = self.base.join("bin").join(nom);
        fs::write(&p, format!("#!/bin/sh\n{}\n", script)).unwrap();
        fs::set_permissions(&p, fs::Permissions::from_mode(0o755)).unwrap();
    }

    fn reglages(&self) -> PathBuf {
        self.base.join("etc/helper.conf")
    }

    fn choisir(&self, texte: &str) {
        fs::create_dir_all(self.base.join("etc")).unwrap();
        fs::write(self.reglages(), texte).unwrap();
    }

    fn commande_demon(&self) -> Command {
        let mut c = Command::new(env!("CARGO_BIN_EXE_smokyd"));
        c.env("SMOKY_SYSFS_ROOT", self.base.join("root"))
            .env("SMOKY_RUN_DIR", self.base.join("run"))
            .env("SMOKY_CONF", self.base.join("smokyd.conf"))
            .env("SMOKY_SETTINGS", self.reglages())
            .env("SMOKY_NO_REBOOT", "1")
            .env("PATH", self.base.join("bin"));
        c
    }

    fn lancer(&mut self) {
        let j = fs::OpenOptions::new().create(true).append(true).open(self.base.join("journal")).unwrap();
        self.demon = Some(self.commande_demon().stderr(j).spawn().expect("smokyd"));
    }

    /// kill -9 : aucun code de fin ne s'exécute.
    fn tuer(&mut self) {
        if let Some(mut d) = self.demon.take() {
            let _ = d.kill();
            let _ = d.wait();
        }
    }

    fn vivant(&mut self) -> bool {
        self.demon.as_mut().is_some_and(|d| matches!(d.try_wait(), Ok(None)))
    }

    fn etat(&self) -> String {
        fs::read_to_string(self.base.join("run/state.json")).unwrap_or_default()
    }

    fn mode(&self, m: &str) -> bool {
        self.etat().contains(&format!("\"mode\":\"{}\"", m))
    }

    fn journal(&self) -> String {
        fs::read_to_string(self.base.join("journal")).unwrap_or_default()
    }

    fn dire(&self, octets: &[u8]) -> String {
        let mut s = UnixStream::connect(self.base.join("run/control.sock")).expect("socket de smokyd");
        s.set_read_timeout(Some(Duration::from_secs(8))).unwrap();
        s.write_all(octets).unwrap();
        let mut r = String::new();
        let _ = BufReader::new(s).read_line(&mut r);
        r.trim().to_string()
    }

    /// Courbe SMOKY active sur ce ventilateur : bon premier point, 100 % au dernier, « enable » à 1.
    fn courbe(&self, fan: u8, point1_pwm: &str) -> bool {
        self.get(&format!("{}/pwm{}_enable", FANS, fan)) == "1"
            && self.get(&format!("{}/pwm{}_auto_point1_pwm", FANS, fan)) == point1_pwm
            && self.get(&format!("{}/pwm{}_auto_point8_pwm", FANS, fan)) == "255"
    }
}

impl Drop for Banc {
    fn drop(&mut self) {
        self.tuer();
        let _ = fs::remove_dir_all(&self.base);
    }
}

// ---------------------------------------------------------------- Ventilateurs

/// Le noyau (asus-wmi, throttle_thermal_policy_write) coupe nos courbes à CHAQUE changement de profil, même décidé
/// par un autre : Fn+F5, curseur d'énergie de KDE, tuned. Il restait alors la courbe d'usine (0 tr/min à 90 °C en
/// SECTEUR, mesuré sur le Z13) jusqu'au prochain changement de mode.
#[test]
fn courbe_coupee_par_le_noyau_remise() {
    let mut b = Banc::new("coupee");
    b.lancer();
    assert!(attendre(5, || b.courbe(1, "0") && b.courbe(2, "0")), "{}", b.journal());
    b.put(&format!("{}/pwm1_enable", FANS), "2\n");
    b.put(&format!("{}/pwm2_enable", FANS), "2\n");
    assert!(attendre(5, || b.courbe(1, "0") && b.courbe(2, "0")), "courbe d'usine gardée : {}", b.journal());
    // « usine » choisi : plus rien n'est réaffirmé
    assert_eq!(b.dire(b"ventilos usine\n"), "ok ventilos usine");
    sleep(Duration::from_millis(2500));
    assert_eq!(b.get(&format!("{}/pwm1_enable", FANS)), "2");
}

#[test]
fn courbes_apparues_apres_smokyd() {
    let mut b = Banc::new("tard");
    fs::remove_dir_all(b.base.join("root").join(FANS)).unwrap();
    b.lancer();
    assert!(attendre(5, || b.mode("SECTEUR")));
    b.ventilateurs();
    assert!(attendre(5, || b.courbe(1, "0") && b.courbe(2, "0")), "pilote arrivé après smokyd : jamais réglé");
}

#[test]
fn ecriture_refusee_autre_ventilateur_regle_puis_nouvel_essai() {
    let mut b = Banc::new("refus");
    let bloque = b.base.join("root").join(FANS).join("pwm1_auto_point3_temp");
    fs::create_dir_all(&bloque).unwrap(); // un dossier à la place du fichier : écriture refusée, même à root
    b.lancer();
    assert!(attendre(5, || b.courbe(2, "0")), "ventilateur 2 abandonné parce que le 1 a échoué : {}", b.journal());
    sleep(Duration::from_millis(2500));
    let erreurs = b.journal().lines().filter(|l| l.starts_with("ventilateurs :")).count();
    assert_eq!(erreurs, 1, "l'échec doit être dit une fois, pas à chaque relevé : {}", b.journal());
    fs::remove_dir(&bloque).unwrap();
    assert!(attendre(5, || b.courbe(1, "0")), "jamais réessayé : {}", b.journal());
}

// ---------------------------------------------------------------- Lectures illisibles

/// Une seule lecture ratée de la prise (chaîne vide : EC occupé, réveil) passait pour un débranchement : le BEAST
/// choisi était effacé du fichier de réglages.
#[test]
fn prise_illisible_un_instant_ne_perd_pas_beast() {
    let mut b = Banc::new("prise");
    b.choisir("profile=beast\ncharge=60\n");
    b.lancer();
    assert!(attendre(5, || b.mode("BEAST")));
    b.put("sys/class/power_supply/AC0/online", "");
    sleep(Duration::from_millis(1500));
    b.secteur(true);
    sleep(Duration::from_millis(1500));
    assert!(b.mode("BEAST"), "{}", b.journal());
    assert!(fs::read_to_string(b.reglages()).unwrap().contains("profile=beast"), "{}", b.journal());
    // un vrai débranchement relâche toujours BEAST
    b.secteur(false);
    assert!(attendre(5, || b.mode("SILENT")), "{}", b.journal());
}

#[test]
fn prise_illisible_au_demarrage_ne_perd_pas_beast() {
    let mut b = Banc::new("prise0");
    b.choisir("profile=beast\n");
    b.put("sys/class/power_supply/AC0/online", "");
    b.lancer();
    assert!(attendre(5, || !b.etat().is_empty()));
    b.secteur(true);
    sleep(Duration::from_millis(1500));
    assert!(b.mode("BEAST"), "{}", b.journal());
}

#[test]
fn xg_mobile_illisible_un_instant_reste_en_beast() {
    let mut b = Banc::new("xg");
    b.put(&format!("{}/egpu_connected", ASUS), "1\n");
    b.put(&format!("{}/egpu_enable", ASUS), "1\n");
    b.lancer();
    assert!(attendre(5, || b.mode("BEAST")));
    for f in ["egpu_connected", "egpu_enable"] {
        b.put(&format!("{}/{}", ASUS, f), "");
        sleep(Duration::from_millis(1500));
        // une seule lecture par relevé (v1.21) : avant, relu à part pour Helper, il disait « Éco » pendant BEAST
        assert!(b.etat().contains("\"gpu_current\":\"xg\""), "{} vide : {}", f, b.etat());
        b.put(&format!("{}/{}", ASUS, f), "1\n");
        sleep(Duration::from_millis(1200));
    }
    assert_eq!(b.journal().matches("mode ").count(), 1, "le mode a basculé sur une lecture vide : {}", b.journal());
    assert!(!b.journal().contains("XG Mobile absent"), "{}", b.journal());
    // débranché pour de bon : suivi tout de suite
    b.put(&format!("{}/egpu_connected", ASUS), "0\n");
    assert!(attendre(3, || b.mode("SECTEUR")), "{}", b.journal());
}

/// Illisible pour de bon : smokyd ne reste pas figé sur la dernière valeur.
#[test]
fn prise_illisible_longtemps_finit_par_silent() {
    let mut b = Banc::new("prise-long");
    b.lancer();
    assert!(attendre(5, || b.mode("SECTEUR")));
    b.put("sys/class/power_supply/AC0/online", "");
    assert!(attendre(10, || b.mode("SILENT")), "{}", b.journal());
}

/// PL1 lue à 0 (valeur absurde) : elle était gardée comme « valeur d'avant SMOKY » puis rendue, soit un processeur
/// limité à 0 W en SILENT.
#[test]
fn pl1_absurde_jamais_rendue() {
    let mut b = Banc::new("pl1");
    b.put(PL1, "0\n");
    b.lancer();
    assert!(attendre(5, || b.mode("SECTEUR")));
    sleep(Duration::from_millis(1200));
    b.put(PL1, "60000000\n");
    assert!(attendre(5, || b.get(PL1) == "35000000"), "{}", b.journal());
    b.secteur(false);
    assert!(attendre(5, || b.mode("SILENT")));
    assert!(attendre(3, || b.get(PL1) == "60000000"), "PL1 rendue : {} µW ; {}", b.get(PL1), b.journal());
}

// ---------------------------------------------------------------- Outils bloqués, journal fermé

/// nvidia-smi peut rester bloqué (carte perdue, XG débranché) : smokyd l'attendait sans fin, donc plus aucun
/// changement de mode, de ventilateurs ni de PL1.
#[test]
fn nvidia_smi_bloque_n_arrete_pas_smokyd() {
    let mut b = Banc::new("smi");
    b.outil("nvidia-smi", "exec /bin/sleep 300");
    b.put(&format!("{}/vendor", CARTE), "0x10de\n");
    b.put(&format!("{}/device", CARTE), "0x25a0\n");
    b.put(&format!("{}/power/runtime_status", CARTE), "active\n");
    let pilote = b.base.join("root/sys/bus/pci/drivers/nvidia");
    fs::create_dir_all(&pilote).unwrap();
    std::os::unix::fs::symlink(&pilote, b.base.join("root").join(CARTE).join("driver")).unwrap();
    b.choisir("profile=beast\n");
    b.lancer();
    assert!(attendre(5, || b.courbe(1, "51")), "{}", b.journal());
    b.secteur(false);
    assert!(attendre(25, || b.mode("SILENT") && b.courbe(1, "0")), "smokyd bloqué par nvidia-smi : {}", b.journal());
    let pid = b.demon.as_ref().unwrap().id();
    let fils = fs::read_to_string(format!("/proc/{}/task/{}/children", pid, pid)).unwrap_or_default();
    assert_eq!(fils.trim(), "", "nvidia-smi laissé derrière");
}

/// Service de profils d'énergie bloqué : les ventilateurs attendaient sa réponse sans fin.
#[test]
fn profil_d_energie_bloque_ventilateurs_quand_meme() {
    let mut b = Banc::new("ppd");
    b.outil("powerprofilesctl", "exec /bin/sleep 300");
    b.lancer();
    assert!(attendre(25, || b.courbe(1, "0") && b.get(PL1) == "35000000"), "smokyd bloqué : {}", b.journal());
}

/// Journal fermé (systemd-journald arrêté) : `eprintln!` paniquait, donc smokyd mourait parce qu'il voulait écrire.
#[test]
fn journal_ferme_ne_tue_pas_smokyd() {
    let mut b = Banc::new("journal");
    let mut d = b.commande_demon().stderr(Stdio::piped()).spawn().unwrap();
    drop(d.stderr.take());
    b.demon = Some(d);
    assert!(attendre(5, || b.mode("SECTEUR") && b.courbe(1, "0")), "smokyd mort : journal fermé");
    assert_eq!(b.dire(b"profil beast\n"), "ok profil beast");
    assert!(attendre(5, || b.mode("BEAST") && b.courbe(1, "51")));
    assert!(b.vivant());
}

// ---------------------------------------------------------------- Réglages

/// Fichier de réglages vidé ou écrasé par une coupure (btrfs, renommage sans fsync) : la limite de charge et le
/// choix des ventilateurs étaient oubliés sans copie.
#[test]
fn reglages_vides_repris_de_la_copie() {
    let mut b = Banc::new("vide");
    b.put("sys/class/power_supply/BAT0/charge_control_end_threshold", "100\n");
    b.choisir("profile=auto\n");
    b.lancer();
    assert!(attendre(5, || b.base.join("run/control.sock").exists()));
    assert_eq!(b.dire(b"ventilos perf\n"), "ok ventilos perf");
    assert_eq!(b.dire(b"charge 60\n"), "ok charge 60");
    assert_eq!(b.dire(b"clavier 9\n").split(' ').next(), Some("err"));
    assert_eq!(b.dire(b"charge 80\n"), "ok charge 80");
    for abime in [&b""[..], &[0u8; 120][..], &[0xff, 0xfe, 0x00][..]] {
        b.tuer();
        fs::write(b.reglages(), abime).unwrap();
        b.put("sys/class/power_supply/BAT0/charge_control_end_threshold", "100\n");
        b.lancer();
        assert!(attendre(5, || b.etat().contains("\"fans\":\"perf\"") && !b.etat().contains("\"charge_limit\":100")),
                "réglages perdus ({} octets) : {} {}", abime.len(), b.etat(), b.journal());
    }
}

/// Disque plein ou /etc en lecture seule : smokyd répondait « ok gpu eco au prochain redémarrage », ce qui était faux.
#[test]
fn enregistrement_impossible_dit_a_l_utilisateur() {
    let mut b = Banc::new("plein");
    fs::write(b.base.join("etc"), "un fichier à la place du dossier").unwrap();
    b.lancer();
    assert!(attendre(5, || b.base.join("run/control.sock").exists() && b.mode("SECTEUR")));
    let r = b.dire(b"gpu standard\n");
    assert!(r.starts_with("err ") && r.contains("enregistr"), "réponse : {}", r);
}

// ---------------------------------------------------------------- Déjà bon : gardé par ces tests

#[test]
fn mort_brutale_puis_reprise() {
    let mut b = Banc::new("kill9");
    b.lancer();
    assert!(attendre(5, || b.get(PL1) == "35000000" && b.courbe(1, "0")));
    b.tuer();
    // mort : la courbe reste dans le micrologiciel, rien n'est arrêté
    assert!(b.courbe(1, "0") && b.courbe(2, "0"));
    b.secteur(false);
    b.lancer();
    assert!(attendre(5, || b.mode("SILENT") && b.get(PL1) == "60000000"), "PL1 d'avant perdue : {}", b.journal());
    assert!(b.dire(b"etat\n").contains("\"mode\":\"SILENT\"")); // l'ancien socket est remplacé
}

#[test]
fn socket_abuse_sans_effet() {
    let mut b = Banc::new("socket");
    b.put("sys/class/power_supply/BAT0/charge_control_end_threshold", "60\n");
    b.lancer();
    assert!(attendre(5, || b.base.join("run/control.sock").exists() && b.mode("SECTEUR") && b.courbe(1, "0")));
    let droits = fs::metadata(b.base.join("run/control.sock")).unwrap().permissions().mode() & 0o777;
    assert_eq!(droits, 0o660);
    for c in ["charge 19", "charge 101", "charge -1", "charge 256", "charge 6e1", "charge", "charge 60;reboot", "clavier 4",
              "clavier -1", "profil turbo", "profil", "gpu ../../x", "gpu ultimate", "gpu xg", "ventilos stop",
              "ventilos 0", "ventilos arret", "sante rm", "pl1 5", "CHARGE 80", "é", "\u{0}"] {
        let r = b.dire(format!("{}\n", c).as_bytes());
        assert!(r.starts_with("err"), "« {} » acceptée : {}", c, r);
    }
    let muets: Vec<_> = (0..2).map(|_| UnixStream::connect(b.base.join("run/control.sock")).unwrap()).collect();
    let _ = b.dire(&[b'x'; 100]); // muet, coupé, trop long
    assert_eq!(b.dire(&[b'x'; 5000]), "");
    drop(muets);
    assert!(b.dire(b"etat\n").starts_with('{'));
    assert_eq!(b.get("sys/class/power_supply/BAT0/charge_control_end_threshold"), "60");
    assert!(b.courbe(1, "0") && b.vivant());
}

#[test]
fn bascules_rapides_finissent_au_bon_mode() {
    let mut b = Banc::new("rapide");
    b.lancer();
    assert!(attendre(5, || b.mode("SECTEUR") && b.base.join("run/control.sock").exists()));
    for i in 0..60 {
        b.secteur(i % 2 == 0);
        let c = ["profil beast\n", "profil silent\n", "ventilos perf\n", "profil auto\n", "ventilos auto\n"][i % 5];
        assert!(b.dire(c.as_bytes()).starts_with("ok"), "{}", c);
    }
    b.secteur(true);
    assert_eq!(b.dire(b"profil auto\n"), "ok profil auto");
    assert!(attendre(6, || b.mode("SECTEUR") && b.get(PL1) == "35000000" && b.courbe(1, "0") && b.courbe(2, "0")
                     && b.get(&format!("{}/pwm1_auto_point2_temp", FANS)) == "50"), "{}", b.journal());
    let n = b.journal().matches("mode ").count();
    sleep(Duration::from_millis(3000));
    assert_eq!(b.journal().matches("mode ").count(), n, "le mode oscille encore : {}", b.journal());
}
