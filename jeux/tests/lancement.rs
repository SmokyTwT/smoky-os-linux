//! Lancer, du bouton à la commande, avec de faux lanceurs. Une plateforme Slint par processus : un seul test.

mod commun;
use commun::*;
use slint::ComponentHandle;
use smoky_jeux::interface::{Interface, Page, Phase, fermer};
use smoky_jeux::lancer::{Essai, executer, ouvrir_epic};
use smoky_jeux::prefs::Prefs;
use smoky_socle::capture::sans_ecran;
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::time::{Duration, Instant};

#[test]
fn lancer() {
    let c = compte("lancer");
    c.jeu(STEAM, 10, "Hadès II", "Hades II", 4);
    c.jeu(STEAM, 20, "Orbite 9", "Orbite", 4);
    c.disques(STEAM, &[]);
    let fortnite = c.0.join("Games/Fortnite");
    fs::create_dir_all(&fortnite).unwrap();
    c.ecrire(
        ".local/share/com.epicgames.eglv2/installations.jsonl",
        format!(
            "{{\"installationId\":\"1\",\"complete\":true,\"dir\":\"{}\",\"platform\":\"Windows\",\"namespace\":\"fn\",\"itemId\":\"it\",\"artifactId\":\"Fortnite\"}}\n",
            fortnite.display()
        ),
    );
    c.ecrire("usr/share/applications/horizon.desktop", "[Desktop Entry]\nType=Application\nName=Horizon\nExec=horizon --jouer\nCategories=Game;\n");
    // faux programmes : ils notent leurs arguments, un par ligne, et finissent avec le code voulu
    let journal = c.0.join("journal");
    let code = c.0.join("code");
    for p in ["smoky-jeu", "smoky-epic", "horizon"] {
        let f = c.ecrire(
            &format!("bin/{p}"),
            format!("#!/bin/sh\necho \"{p}|$(IFS='|'; echo \"$*\")\" >> '{}'\nexit $(cat '{}' 2>/dev/null || echo 0)\n", journal.display(), code.display()),
        );
        fs::set_permissions(f, fs::Permissions::from_mode(0o755)).unwrap();
    }
    let e = sans_ecran(1.25);
    let l = c.lieux();
    let i = Interface::nouvelle(l.clone(), Prefs::lire(&l.config), false, false).unwrap();
    let path = std::env::join_paths([c.0.join("bin"), "/usr/bin".into(), "/bin".into()]).unwrap();
    i.essayer(path, false);
    i.relire();
    i.fenetre.show().unwrap();
    e.taille(1180, 760);
    e.image();

    let p = i.pont();
    let lignes = || fs::read_to_string(&journal).unwrap_or_default().lines().map(String::from).collect::<Vec<_>>();
    // le temps de l'appli est simulé, celui des processus est réel
    let attendre = |quoi: &str, f: &dyn Fn() -> bool| {
        let t = Instant::now();
        while !f() {
            assert!(t.elapsed() < Duration::from_secs(20), "{quoi} : {:?} « {} », {:?}", p.get_phase(), p.get_lance_texte(), lignes());
            std::thread::sleep(Duration::from_millis(30));
            e.avancer(1500);
        }
    };
    let oublier = || i.oublier_lancements();

    // Steam fermé : il démarre réduit ; deux clics, une seule commande
    i.ouvrir_fiche("steam:10");
    assert_eq!(p.get_page(), Page::Fiche);
    p.invoke_jouer("steam:10".into());
    p.invoke_jouer("steam:10".into());
    assert_eq!(p.get_phase(), Phase::Preparation);
    p.invoke_jouer("epic:fn:it".into());
    assert_eq!(p.get_lance(), "steam:10", "un seul lancement à la fois");
    attendre("commande", &|| lignes().len() == 1);
    assert_eq!(lignes(), ["smoky-jeu|steam|-silent|steam://rungameid/10"]);
    // « Ne plus attendre » puis Jouer : la demande est déjà partie
    p.invoke_annuler();
    p.invoke_jouer("steam:10".into());
    assert_eq!((p.get_phase(), lignes().len()), (Phase::Rien, 1));
    assert!(p.get_message().contains("Déjà demandé"));

    // le jeu apparaît : en cours, puis un nouveau clic ne le relance pas
    oublier();
    p.invoke_jouer("steam:10".into());
    attendre("deuxième commande", &|| lignes().len() == 2);
    let exe = format!("{}/steamapps/common/Hades II/Hades2.exe", c.0.join(STEAM).display());
    c.processus(4242, &["/x/ubuntu12_32/reaper", "SteamLaunch", "AppId=10", "--", &exe]);
    attendre("jeu vu", &|| p.get_phase() == Phase::EnCours);
    oublier();
    p.invoke_jouer("steam:10".into());
    p.invoke_annuler();
    p.invoke_jouer("steam:10".into());
    assert_eq!((p.get_phase(), lignes().len()), (Phase::EnCours, 2), "jamais deux fois le même jeu");

    // un autre jeu est ouvert : on demande, puis on obéit
    p.invoke_jouer("epic:fn:it".into());
    assert_eq!((p.get_phase(), lignes().len()), (Phase::Confirmer, 2));
    p.invoke_jouer("epic:fn:it".into());
    attendre("Epic", &|| lignes().len() == 3);
    assert_eq!(lignes()[2], "smoky-epic|com.epicgames.launcher://apps/fn%3Ait%3AFortnite?action=launch&silent=true");
    let wine = format!("Z:{}\\Binaries\\Win64\\FortniteClient-Win64-Shipping.exe", fortnite.display().to_string().replace('/', "\\"));
    c.processus(4343, &[&wine, "-epicapp=Fortnite"]);
    attendre("Fortnite vu", &|| p.get_phase() == Phase::EnCours);
    fs::remove_dir_all(c.0.join("proc/4242")).unwrap();
    fs::remove_dir_all(c.0.join("proc/4343")).unwrap();

    // le lanceur échoue : une erreur lisible, et on peut réessayer tout de suite
    fs::write(&code, "1").unwrap();
    p.invoke_jouer("steam:20".into());
    attendre("erreur", &|| p.get_phase() == Phase::Erreur);
    assert!(p.get_lance_texte().contains("Steam"));
    fs::write(&code, "0").unwrap();
    let n = lignes().len();
    p.invoke_jouer("steam:20".into());
    attendre("nouvel essai", &|| lignes().len() == n + 1);
    p.invoke_annuler();

    // appli du menu : sa propre commande, sans shell
    p.invoke_jouer("menu:horizon".into());
    attendre("Horizon", &|| p.get_phase() == Phase::EnCours);
    assert_eq!(lignes().last().unwrap(), "horizon|--jouer");
    p.invoke_annuler();
    // « Ne plus attendre » pendant que la commande tourne encore : à sa fin, aucun processus fantôme ne reste
    let lent = c.0.join("bin/horizon");
    let rapide = fs::read(&lent).unwrap();
    fs::write(&lent, "#!/bin/sh\nexec sleep 0.5\n").unwrap();
    oublier();
    p.invoke_jouer("menu:horizon".into());
    p.invoke_annuler();
    std::thread::sleep(Duration::from_secs(2));
    let moi = std::process::id().to_string();
    let fantomes = fs::read_dir("/proc").unwrap().flatten().filter(|d| {
        let stat = fs::read_to_string(d.path().join("stat")).unwrap_or_default();
        stat.rsplit_once(") ").is_some_and(|(_, r)| r.starts_with(&format!("Z {moi} ")))
    });
    assert_eq!(fantomes.count(), 0);
    fs::write(&lent, rapide).unwrap();

    // gérer : la bonne page de Steam
    i.ouvrir_fiche("steam:20");
    for (k, page) in ["open/games", "store", "nav/games/details/20", "store/20", "validate/20", "uninstall/20"].iter().enumerate() {
        let n = lignes().len();
        p.invoke_steam(k as i32);
        attendre("page", &|| lignes().len() == n + 1);
        assert_eq!(lignes()[n], format!("smoky-jeu|steam|steam://{page}"));
    }

    // préréglage d'un jeu : dans son fichier à part, et relu
    p.invoke_regler(2);
    assert_eq!(p.get_reglage(), 2);
    assert_eq!(fs::read_to_string(l.config.join("smoky/jeu-par-jeu.conf")).unwrap().lines().filter(|x| x.starts_with("steam:")).collect::<Vec<_>>(), ["steam:20=qualite"]);
    p.invoke_regler(0);
    assert_eq!(p.get_reglage(), 0);

    // favori, masqué : gardés d'une ouverture à l'autre
    p.invoke_favori("steam:20".into());
    p.invoke_masquer("steam:10".into());
    let relu = Prefs::lire(&l.config);
    assert!(relu.favoris.contains("steam:20") && relu.masques.contains("steam:10"));
    assert_eq!(p.get_total(), 3);

    // plus rien d'installé : dit, sans planter
    i.essayer("/nulle-part".into(), false);
    oublier();
    p.invoke_jouer("steam:20".into());
    assert_eq!(p.get_phase(), Phase::Erreur);
    assert!(p.get_lance_texte().contains("pas installé"));
    fermer();

    // sous systemd : un groupe au nom du lanceur, que smokyd reconnaît
    let f = c.ecrire("bin/systemd-run", format!("#!/bin/sh\necho \"$*\" >> '{}'\n", journal.display()));
    fs::set_permissions(f, fs::Permissions::from_mode(0o755)).unwrap();
    let path = std::env::join_paths([c.0.join("bin"), "/usr/bin".into(), "/bin".into()]).unwrap();
    let mut enfant = executer(&ouvrir_epic(), &Essai { path: Some(path), systemd: Some(true) }).unwrap();
    enfant.wait().unwrap();
    let derniere = lignes().pop().unwrap();
    assert!(derniere.starts_with("--user --scope --quiet --collect --slice=app.slice --unit=app-epic-smokyjeux-") && derniere.ends_with(".scope -- smoky-epic"), "{derniere}");
}
