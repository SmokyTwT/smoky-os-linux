//! La vraie commande `--session`, avec de faux systemctl et startplasma-wayland : deux échecs mènent à Plasma, une déconnexion voulue non.

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;

fn lancer(nom: &str, pendant: &str, avant: Option<&str>) -> (bool, Vec<String>, bool) {
    let d = PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join(nom);
    let _ = fs::remove_dir_all(&d);
    fs::create_dir_all(d.join("bin")).unwrap();
    let compteur = d.join("etat/smoky/leger-echecs");
    if let Some(n) = avant {
        fs::create_dir_all(compteur.parent().unwrap()).unwrap();
        fs::write(&compteur, n).unwrap();
    }
    for p in ["systemctl", "systemd-run", "dbus-update-activation-environment", "startplasma-wayland"] {
        let f = d.join("bin").join(p);
        let suite = if p == "systemctl" { format!("case \"$*\" in *'start smoky-leger.target'*) {pendant};; esac") } else { String::new() };
        fs::write(&f, format!("#!/bin/sh\necho \"{p} $* leger=${{SMOKY_LEGER-}}\" >> '{}'\n{suite}\n", d.join("ordres").display())).unwrap();
        fs::set_permissions(&f, fs::Permissions::from_mode(0o755)).unwrap();
    }
    let ok = Command::new(env!("CARGO_BIN_EXE_smoky-bureau")).arg("--session").env("HOME", &d).env("XDG_STATE_HOME", d.join("etat"))
        .env("C", &compteur).env("PATH", format!("{}:/usr/bin:/bin", d.join("bin").display())).status().unwrap().success();
    (ok, fs::read_to_string(d.join("ordres")).unwrap().lines().map(String::from).collect(), Path::new(&compteur).exists())
}

fn compter(o: &[String], quoi: &str) -> usize {
    o.iter().filter(|l| l.contains(quoi)).count()
}

#[test]
fn deux_echecs_puis_plasma() {
    let (ok, o, reste) = lancer("echecs", "exit 1", None);
    assert!(ok && !reste);
    assert_eq!((compter(&o, "--wait start smoky-leger.target"), compter(&o, "startplasma-wayland")), (2, 1));
    assert!(o.last().unwrap().ends_with("startplasma-wayland  leger="), "Plasma ne doit rien voir de la session légère : {:?}", o.last());
    assert_eq!(compter(&o, "unset-environment SMOKY_LEGER"), 2);
    assert_eq!(compter(&o, "notify-send"), 1);
}

#[test]
fn machine_figee_pendant_l_essai_precedent() {
    let (_, o, _) = lancer("figee", "exit 1", Some("1"));
    assert_eq!((compter(&o, "start smoky-leger.target"), compter(&o, "startplasma-wayland")), (1, 1));
}

#[test]
fn deconnexion_voulue() {
    let (ok, o, _) = lancer("voulue", "rm -f \"$C\"", None);
    assert!(ok);
    assert_eq!((compter(&o, "start smoky-leger.target"), compter(&o, "startplasma-wayland")), (1, 0));
}
