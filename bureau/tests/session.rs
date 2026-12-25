//! La vraie commande `--session`, avec de faux systemctl et startplasma-wayland : un échec ramène à la connexion, deux de suite ouvrent Plasma.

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
fn un_echec_ramene_a_la_connexion() {
    let (ok, o, reste) = lancer("echec", "exit 1", None);
    assert!(!ok && reste);
    assert_eq!((compter(&o, "--wait start smoky-leger.target"), compter(&o, "startplasma-wayland")), (1, 0));
    assert!(o.last().unwrap().contains("unset-environment") && o.last().unwrap().contains(" SMOKY_LEGER "), "{:?}", o.last());
}

#[test]
fn apres_deux_echecs_plasma() {
    let (ok, o, reste) = lancer("echecs", "exit 1", Some("2"));
    assert!(ok && !reste, "la fois suivante, la session légère est retentée");
    assert_eq!((compter(&o, "start smoky-leger.target"), compter(&o, "notify-send")), (0, 1));
    assert!(o.last().unwrap().ends_with("startplasma-wayland  leger="), "Plasma ne voit rien de la session légère : {:?}", o.last());
}

#[test]
fn deconnexion_voulue() {
    let (ok, o, _) = lancer("voulue", "rm -f \"$C\"", None);
    assert!(ok);
    assert_eq!((compter(&o, "start smoky-leger.target"), compter(&o, "startplasma-wayland")), (1, 0));
}
