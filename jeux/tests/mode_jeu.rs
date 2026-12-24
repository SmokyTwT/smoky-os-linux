//! Un jeu lancé par SMOKY Jeux met-il le PC en mode jeu ? Le nom du groupe vient de la vraie commande `systemd-run`, la
//! reconnaissance du vrai détecteur de smokyd ; seuls les processus et les groupes du noyau sont faux.

mod commun;
use commun::*;
use smoky_jeux::lancer::{Essai, Ordre, executer, jouer, ouvrir_epic};
use smoky_jeux::modele::{Affiches, Genre, Jeu};
use smokyd::jeu::Detecteur;
use std::fs;
use std::os::unix::fs::PermissionsExt;

const APPLIS: &str = "sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice";

fn jeu(genre: Genre) -> Jeu {
    Jeu { cle: "x".into(), nom: "x".into(), genre, taille: 0, temps: None, joue: 0, maj: false, incomplet: false, affiches: Affiches::default() }
}

/// Groupe demandé à systemd pour cet ordre.
fn groupe(c: &Compte, o: &Ordre) -> String {
    let f = c.ecrire("bin/systemd-run", format!("#!/bin/sh\necho \"$*\" > '{}'\n", c.0.join("ordre").display()));
    fs::set_permissions(f, fs::Permissions::from_mode(0o755)).unwrap();
    let path = std::env::join_paths([c.0.join("bin"), "/usr/bin".into(), "/bin".into()]).unwrap();
    executer(o, &Essai { path: Some(path), systemd: Some(true) }).unwrap().wait().unwrap();
    let t = fs::read_to_string(c.0.join("ordre")).unwrap();
    t.split(' ').find_map(|a| a.strip_prefix("--unit=")).unwrap().to_string()
}

/// Le lanceur s'ouvre dans ce groupe (vu deux fois : aucun jeu), puis le jeu y apparaît. Rend le nom du jeu reconnu.
fn partie(c: &Compte, unite: &str, demarrage: &[&str], lanceur: &[&str], jeu: &[&str]) -> Option<String> {
    let _ = fs::remove_dir_all(c.0.join("sys"));
    let _ = fs::remove_dir_all(c.0.join("proc"));
    let procs = format!("{APPLIS}/{unite}/cgroup.procs");
    let mut d = Detecteur::nouveau(&c.0);
    c.processus(100, demarrage);
    c.ecrire(&procs, "100\n");
    assert_eq!(d.voir(), None, "{unite}");
    for _ in 0..5 {
        c.processus(100, lanceur); // même processus : le lanceur remplace le programme de démarrage (exec)
        assert_eq!(d.voir(), None, "{unite} : le lanceur seul n'est pas un jeu");
    }
    c.processus(200, jeu);
    c.ecrire(&procs, "100\n200\n");
    d.voir()
}

#[test]
fn les_jeux_lances_par_smoky_jeux_sont_reconnus() {
    let c = compte("mode-jeu");
    let steam = ["/home/x/.local/share/Steam/ubuntu12_32/steam", "-srt-logger-opened"];
    let hades = ["/x/ubuntu12_32/reaper", "SteamLaunch", "AppId=1145350", "--", "/x/steamapps/common/Hades II/Hades2.exe"];
    let o = jouer(&jeu(Genre::Steam { id: Some(1145350), lancement: 1145350, flatpak: false, proton: true, option: None }), false);
    assert_eq!(partie(&c, &groupe(&c, &o), &["smoky-jeu", "steam", "-silent", "steam://rungameid/1145350"], &steam, &hades).as_deref(), Some("Hades II"));

    // smoky-epic est un programme (plus un script : pas de « bash » devant), qui laisse sa place à l'AppImage d'Epic
    let lien = "com.epicgames.launcher://apps/fn%3Ait%3AFortnite?action=launch&silent=true";
    let epic = ["/home/x/.local/share/smoky/epic/EpicGamesLauncher-x86_64.AppImage", lien];
    let fortnite = ["Z:\\home\\x\\Games\\Fortnite\\FortniteGame\\Binaries\\Win64\\FortniteClient-Win64-Shipping.exe", "-epicapp=Fortnite"];
    let o = jouer(&jeu(Genre::Epic { lien: lien.into(), dossier: "/home/x/Games/Fortnite".into() }), false);
    for (unite, debut) in [
        (groupe(&c, &o), vec!["smoky-epic", lien]),
        (groupe(&c, &ouvrir_epic()), vec!["smoky-epic"]),
        // Epic déjà ouvert depuis le menu de KDE : c'est lui qui reçoit le lien et ouvre le jeu
        ("app-smoky\\x2depic@0123456789abcdef.service".into(), vec!["/usr/bin/smoky-epic"]),
        // raccourci au nom du jeu : seul le programme de démarrage dit que c'est Epic
        ("app-Fortnite@0123456789abcdef.service".into(), vec!["smoky-epic", lien]),
        ("app-Fortnite@0123456789abcdef.service".into(), vec!["/usr/bin/smoky-epic", lien]),
    ] {
        assert_eq!(partie(&c, &unite, &debut, &epic, &fortnite).as_deref(), Some("Fortnite"), "{unite}");
    }

    // Horizon, par sa fiche du menu
    let o = jouer(&jeu(Genre::Menu { bureau: "horizon-launcher".into(), commande: vec!["smoky-horizon".into()], icone: String::new() }), false);
    let java = ["/x/java", "-Dminecraft.launcher.brand=horizon", "net.minecraft.client.main.Main"];
    for unite in [groupe(&c, &o), "app-Mon\\x20monde-smokyjeux.scope".into()] {
        assert_eq!(partie(&c, &unite, &["smoky-horizon"], &["/x/horizon-launcher"], &java).as_deref(), Some("Minecraft"), "{unite}");
    }
}
