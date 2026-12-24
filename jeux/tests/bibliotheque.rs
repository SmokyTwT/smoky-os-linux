//! Ce que SMOKY Jeux trouve sur le PC, y compris dans des fichiers coupés, abîmés ou hostiles.

mod commun;
use commun::*;
use smoky_jeux::modele::{Genre, Jeu, Source};
use smoky_jeux::{epic, menu, steam};
use std::fs;

fn noms(v: &[Jeu]) -> Vec<&str> {
    let mut n: Vec<&str> = v.iter().map(|j| j.nom.as_str()).collect();
    n.sort();
    n
}

#[test]
fn steam_sur_plusieurs_disques() {
    let c = compte("disques");
    let autre = c.0.join("disque2/Jeux");
    c.jeu(STEAM, 10, "Hadès II", "Hades II", 4);
    c.jeu("disque2/Jeux", 20, "Orbite 9", "Orbite", 6);
    c.jeu(STEAM, 1493710, "Proton Experimental", "Proton - Experimental", 4);
    c.jeu(STEAM, 1628350, "Steam Linux Runtime 3.0 (sniper)", "SteamLinuxRuntime_sniper", 4);
    c.disques(STEAM, &[&autre, &c.0.join("disque-debranche")]);
    let grille = c.ecrire(&format!("{STEAM}/userdata/7/config/grid/10p.png"), "x");
    let cache = c.ecrire(&format!("{STEAM}/appcache/librarycache/20/abcd/library_600x900.jpg"), "x");
    c.ecrire(
        &format!("{STEAM}/userdata/7/config/localconfig.vdf"),
        r#""UserLocalConfigStore" { "Software" { "Valve" { "Steam" { "apps" { "10" { "LastPlayed" "1700000000" "Playtime" "125" "LaunchOptions" "MANGOHUD=1 %command%" } } } } } }"#,
    );
    let v = steam::jeux(&c.lieux());
    assert_eq!(noms(&v), ["Hadès II", "Orbite 9"], "outils de Steam masqués, disque débranché ignoré");
    let j = |id: &str| v.iter().find(|j| j.cle == format!("steam:{id}")).unwrap();
    assert_eq!((j("10").temps, j("10").joue, j("10").taille), (Some(125), 1_700_000_000, 2_000_000_000));
    assert_eq!(j("10").affiches.jaquette.as_deref(), Some(grille.as_path()), "l'image choisie par l'utilisateur d'abord");
    assert_eq!(j("20").affiches.jaquette.as_deref(), Some(cache.as_path()));
    assert!(j("20").maj && !j("10").maj);
    assert!(matches!(&j("10").genre, Genre::Steam { option: Some(o), flatpak: false, .. } if o.starts_with("MANGOHUD")));
}

#[test]
fn steam_flatpak() {
    let c = compte("flatpak");
    c.jeu(FLATPAK, 10, "Karst", "Karst", 4);
    c.disques(FLATPAK, &[]);
    let v = steam::jeux(&c.lieux());
    assert_eq!(noms(&v), ["Karst"]);
    assert!(matches!(v[0].genre, Genre::Steam { flatpak: true, .. }));
}

#[test]
fn steam_abime_ou_hostile() {
    let c = compte("hostile");
    c.jeu(STEAM, 10, "Bon jeu", "Bon", 4);
    c.disques(STEAM, &[]);
    let d = format!("{STEAM}/steamapps");
    // coupé à chaque octet : jamais de panique
    let entier = manifeste(11, "Coupé", "Coupe", 4);
    for n in 0..entier.len() {
        if entier.is_char_boundary(n) {
            c.ecrire(&format!("{d}/appmanifest_11.acf"), &entier[..n]);
            assert!(steam::jeux(&c.lieux()).iter().any(|j| j.nom == "Bon jeu"));
        }
    }
    c.ecrire(&format!("{d}/appmanifest_12.acf"), "\"AppState\" {".repeat(200_000));
    c.ecrire(&format!("{d}/appmanifest_13.acf"), [0xff, 0xfe, 0, 1, 2]);
    c.ecrire(&format!("{d}/appmanifest_14.acf"), vec![b'"'; 40_000_000]);
    // un manifeste ne sort pas du dossier des jeux, un nom ne porte pas de caractère de contrôle
    c.ecrire(&format!("{d}/appmanifest_15.acf"), manifeste(15, "Évasion", "../../../..", 4));
    fs::create_dir_all(c.0.join(&d).join("common/Nom")).unwrap();
    c.ecrire(&format!("{d}/appmanifest_16.acf"), manifeste(16, "Ab\u{202e}c\u{7}\nd", "Nom", 4));
    // un tube nommé bloquerait la lecture
    let tube = c.0.join(&d).join("appmanifest_17.acf");
    assert!(std::process::Command::new("mkfifo").arg(&tube).status().unwrap().success());
    c.ecrire(&format!("{STEAM}/userdata/7/config/localconfig.vdf"), "{{{{\"\"}}}}");
    c.ecrire(&format!("{STEAM}/userdata/7/config/shortcuts.vdf"), [0u8, 1, 2, 3, 8, 8, 0xff]);
    let v = steam::jeux(&c.lieux());
    assert!(v.iter().any(|j| j.nom == "Bon jeu"));
    let evade = v.iter().find(|j| j.nom == "Évasion").unwrap();
    assert!(!format!("{evade:?}").contains(".."), "le dossier annoncé est ignoré : {evade:?}");
    assert!(v.iter().all(|j| !j.nom.chars().any(char::is_control) && !j.nom.contains('\u{202e}')), "{:?}", noms(&v));
}

fn installation(id: &str, objet: &str, dossier: &str, reste: &str) -> String {
    format!(
        "{{\"installationId\":\"{id}\",\"complete\":true,\"dir\":\"{dossier}\",\"platform\":\"Windows\",\"namespace\":\"ns\",\"itemId\":\"{objet}\",\"artifactId\":\"Art{objet}\"{reste}}}\n"
    )
}

#[test]
fn epic_installes() {
    let c = compte("epic");
    let l = c.lieux();
    assert!(epic::jeux(&l).is_empty());
    let d = |n: &str| {
        let p = c.0.join("Games").join(n);
        fs::create_dir_all(&p).unwrap();
        p.display().to_string()
    };
    let mut t = installation("1", "a", &d("Fortnite"), "") + &installation("2", "b", &d("Parti"), "");
    t += "{\"installationId\":\"1\", coupé\n";
    t += &installation("2", "b", &d("Parti"), ",\"deleted\":true");
    t += &installation("3", "c", &d("Fab"), ",\"isFab\":true");
    t += &installation("4", "d", "/dossier/absent", "");
    t += &installation("5", "e", &d("Extension"), ",\"parentInstallationId\":\"1\"");
    t += &installation("6", "f", &d("Sans Fiche"), "");
    let base = ".local/share/com.epicgames.eglv2";
    c.ecrire(&format!("{base}/installations.jsonl"), t);
    c.ecrire(
        &format!("{base}/cache/prod/catalog-cache.json"),
        r#"{"items":{"a":{"item":{"title":"Fortnite","keyImages":[{"type":"DieselGameBoxTall","md5":"ABCD"}],"releaseInfo":[{"appId":"Mac","platform":["Mac"]},{"appId":"Fort nite&x","platform":["Windows"]}]}}}}"#,
    );
    let image = c.ecrire(".cache/com.epicgames.eglv2/images/abcd.jpg", "x");
    let v = epic::jeux(&l);
    assert_eq!(noms(&v), ["Fortnite", "Sans Fiche"]);
    let f = v.iter().find(|j| j.nom == "Fortnite").unwrap();
    assert_eq!(f.affiches.jaquette, Some(image));
    let Genre::Epic { lien, .. } = &f.genre else { panic!() };
    assert_eq!(lien, "com.epicgames.launcher://apps/ns%3Aa%3AFort%20nite%26x?action=launch&silent=true");
    c.ecrire(&format!("{base}/cache/prod/catalog-cache.json"), "[[[[");
    assert_eq!(epic::jeux(&l).len(), 2, "catalogue abîmé : les jeux restent, sous le nom de leur dossier");
}

#[test]
fn lanceurs_du_menu() {
    let c = compte("menu");
    let app = |f: &str, reste: &str| {
        c.ecrire(&format!("usr/share/applications/{f}.desktop"), format!("[Desktop Entry]\nType=Application\n{reste}"));
    };
    app("smoky-horizon", "Name=Horizon\nExec=smoky-horizon %U\nIcon=smoky-horizon\nCategories=Game;\n");
    app("steam", "Name=Steam\nExec=steam %U\nCategories=Game;\n");
    app("smoky-jeux", "Name=SMOKY JEUX\nExec=smoky-jeux\nCategories=Game;\n");
    app("cache", "Name=Caché\nExec=x\nCategories=Game;\nNoDisplay=true\n");
    app("calcul", "Name=Calcul\nExec=calcul\nCategories=Utility;\n");
    let v = menu::applis(&c.lieux());
    let jeux: Vec<&str> = v.iter().filter(|a| a.de_jeu).map(|a| a.jeu.nom.as_str()).collect();
    assert_eq!(jeux, ["Horizon"], "ni Steam, ni Epic, ni SMOKY Jeux lui-même");
    assert!(v.iter().any(|a| a.jeu.nom == "Calcul" && !a.de_jeu));
    assert!(v.iter().all(|a| a.jeu.source() == Source::Menu && a.jeu.nom != "Caché"));
}
