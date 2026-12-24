//! Le vrai smoky-jeu : choix, variables données au jeu, Steam préparé fermé seulement, jeu toujours lancé.
use std::fs;
use std::path::PathBuf;
use std::process::{Command, Output};

struct Banc(PathBuf);
impl Banc {
    fn nouveau(nom: &str) -> Banc {
        let d = std::env::temp_dir().join(format!("smoky-jeu-{}-{}", nom, std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        Banc(d)
    }
    fn cmd(&self) -> Command {
        let mut c = Command::new(env!("CARGO_BIN_EXE_smoky-jeu"));
        c.env_clear().env("PATH", "/usr/bin:/bin").env("HOME", &self.0).env("SMOKY_RUN_DIR", self.0.join("run"))
            .env("SMOKY_STEAM", "/bin/echo");
        c
    }
    fn lance(&self, a: &[&str]) -> Output {
        self.cmd().args(a).output().unwrap()
    }
}
impl Drop for Banc {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}
fn texte(o: &Output) -> String {
    String::from_utf8_lossy(&o.stdout).into_owned()
}

#[test]
fn choix_puis_variables_du_jeu() {
    let b = Banc::nouveau("choix");
    assert!(texte(&b.lance(&[])).starts_with("jeu\t"));
    assert!(!texte(&b.lance(&["env"])).contains("DXVK"));
    assert_eq!(b.lance(&["regler", "ultra"]).status.code(), Some(2));
    assert!(b.lance(&["regler", "equilibre"]).status.success());
    let e = texte(&b.lance(&["env"]));
    assert!(e.contains("VKD3D_FRAME_RATE=120") && e.contains("dxgi.maxFrameRate = 120"), "{e}");
    // une variable choisie à la main passe avant
    let e = texte(&b.cmd().env("VKD3D_FRAME_RATE", "90").arg("env").output().unwrap());
    assert!(e.contains("VKD3D_FRAME_RATE=90") && !e.contains("VKD3D_FRAME_RATE=120"));
    // code de sortie et arguments du jeu gardés
    assert_eq!(b.lance(&["sh", "-c", "exit 7"]).status.code(), Some(7));
}

#[test]
fn reglage_illisible_n_empeche_pas_le_jeu() {
    let b = Banc::nouveau("abime");
    fs::create_dir_all(b.0.join(".config/smoky/jeu.conf")).unwrap(); // un dossier à la place du fichier
    assert_eq!(texte(&b.lance(&["echo", "jeu lancé"])).trim(), "jeu lancé");
}

#[test]
fn steam_prepare_seulement_ferme() {
    let b = Banc::nouveau("steam");
    let s = b.0.join(".local/share/Steam");
    fs::create_dir_all(s.join("steamapps")).unwrap();
    fs::create_dir_all(s.join("userdata/1/config")).unwrap();
    fs::write(s.join("steamapps/appmanifest_10.acf"), "\"AppState\"\n{\n\t\"name\"\t\"Hades II\"\n}\n").unwrap();
    let vdf = "\"UserLocalConfigStore\"\n{\n\"Software\"\n{\n\"Valve\"\n{\n\"Steam\"\n{\n\"apps\"\n{\n}\n}\n}\n}\n}\n";
    let f = s.join("userdata/1/config/localconfig.vdf");
    fs::write(&f, vdf).unwrap();
    assert_eq!(texte(&b.lance(&["steam", "steam://store"])).trim(), "steam://store");
    assert_eq!(fs::read_to_string(&f).unwrap(), vdf, "aucun préréglage choisi : rien à préparer");
    b.lance(&["regler", "perf"]);
    b.lance(&["steam"]);
    assert!(fs::read_to_string(&f).unwrap().contains("command -v smoky-jeu"));
}

#[test]
fn epic_variables_et_jeu_unreal() {
    let b = Banc::nouveau("epic");
    let d = b.0.join("Games/Epic/pfx/drive_c/users/moi/AppData/Local/FortniteGame/Saved/Config/WindowsClient");
    fs::create_dir_all(&d).unwrap();
    let f = d.join("GameUserSettings.ini");
    let ini = "[ScalabilityGroups]\nsg.TextureQuality=3\n";
    fs::write(&f, ini).unwrap();
    b.lance(&["regler", "perf"]);
    // jeu ouvert : fichier laissé tel quel
    fs::create_dir_all(b.0.join("run")).unwrap();
    fs::write(b.0.join("run/state.env"), "GAME=1\n").unwrap();
    b.lance(&["epic"]);
    assert_eq!(fs::read_to_string(&f).unwrap(), ini);
    fs::write(b.0.join("run/state.env"), "GAME=0\n").unwrap();
    let e = texte(&b.lance(&["epic"]));
    assert!(e.lines().all(|l| l.contains('=')) && e.contains("DXVK_CONFIG="), "{e}");
    assert!(fs::read_to_string(&f).unwrap().contains("sg.TextureQuality=0"));
    b.lance(&["regler", "jeu"]);
    assert_eq!(texte(&b.lance(&["epic"])), "");
    assert_eq!(fs::read_to_string(&f).unwrap(), ini);
}

/// Le vrai smoky-epic avec ce faux smoky-jeu : le lanceur doit s'ouvrir.
fn epic_s_ouvre(b: &Banc, faux: &str) -> String {
    use std::os::unix::fs::PermissionsExt;
    let script = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../system/usr/bin/smoky-epic");
    let pose = |n: &str, t: &str| {
        let f = b.0.join(n);
        fs::write(&f, t).unwrap();
        fs::set_permissions(&f, fs::Permissions::from_mode(0o755)).unwrap();
        f
    };
    pose("EpicGamesLauncher-x86_64.AppImage", "#!/bin/bash\necho \"ouvert $VKD3D_FRAME_RATE\"\n");
    let jeu = pose("faux-jeu", faux);
    let o = Command::new("/bin/bash").arg(script).env_clear().env("PATH", "/usr/bin:/bin").env("HOME", &b.0)
        .env("SMOKY_EPIC_DIR", &b.0).env("SMOKY_JEU", jeu).output().unwrap();
    texte(&o)
}

#[test]
fn epic_s_ouvre_quoi_qu_il_arrive() {
    if !std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../system/usr/bin/smoky-epic").exists() {
        return; // construction de l'image : seul smokyd/ est copié
    }
    let b = Banc::nouveau("epic-ouvre");
    assert_eq!(epic_s_ouvre(&b, "#!/bin/bash\necho VKD3D_FRAME_RATE=60\n").trim(), "ouvert 60");
    assert_eq!(epic_s_ouvre(&b, "#!/bin/bash\necho 'pas une variable=1'; exit 3\n").trim(), "ouvert");
    // dossier réseau qui ne répond plus : on n'attend pas sans fin
    let t = std::time::Instant::now();
    assert_eq!(epic_s_ouvre(&b, "#!/bin/bash\nexec sleep 40\n").trim(), "ouvert");
    assert!(t.elapsed().as_secs() < 20, "Epic attend smoky-jeu : {:?}", t.elapsed());
}

#[test]
fn steam_lien_garde_et_comptes_independants() {
    let b = Banc::nouveau("steam-lien");
    let s = b.0.join(".local/share/Steam");
    fs::create_dir_all(s.join("steamapps")).unwrap();
    fs::write(s.join("steamapps/appmanifest_10.acf"), "\"AppState\"\n{\n\t\"name\"\t\"Hades II\"\n}\n").unwrap();
    let vdf = "\"UserLocalConfigStore\"\n{\n\"Software\"\n{\n\"Valve\"\n{\n\"Steam\"\n{\n\"apps\"\n{\n}\n}\n}\n}\n}\n";
    for c in ["1", "2", "3"] {
        fs::create_dir_all(s.join(format!("userdata/{c}/config"))).unwrap();
    }
    // compte 1 : fichier rangé ailleurs, derrière un lien ; 2 : copie impossible (un dossier à sa place)
    let vrai = b.0.join("sauvegarde.vdf");
    fs::write(&vrai, vdf).unwrap();
    std::os::unix::fs::symlink(&vrai, s.join("userdata/1/config/localconfig.vdf")).unwrap();
    for c in ["2", "3"] {
        fs::write(s.join(format!("userdata/{c}/config/localconfig.vdf")), vdf).unwrap();
    }
    for c in ["1", "2", "3"].iter().filter(|c| **c == "2") {
        fs::create_dir_all(s.join(format!("userdata/{c}/config/localconfig.vdf.avant-smoky"))).unwrap();
    }
    b.lance(&["regler", "perf"]);
    assert_eq!(texte(&b.lance(&["steam", "ok"])).trim(), "ok");
    let lu = |c: &str| fs::read_to_string(s.join(format!("userdata/{c}/config/localconfig.vdf"))).unwrap();
    assert!(fs::symlink_metadata(s.join("userdata/1/config/localconfig.vdf")).unwrap().is_symlink(), "lien remplacé par un fichier");
    assert!(fs::read_to_string(&vrai).unwrap().contains("smoky-jeu"));
    assert_eq!(lu("2"), vdf, "jamais changé sans copie");
    assert!(lu("3").contains("smoky-jeu"), "l'échec d'un compte bloque les autres");
}

#[test]
fn preregle_propre_a_un_jeu() {
    let b = Banc::nouveau("par-jeu");
    let s = b.0.join(".local/share/Steam");
    fs::create_dir_all(s.join("steamapps")).unwrap();
    fs::create_dir_all(s.join("userdata/1/config")).unwrap();
    for id in ["10", "20"] {
        fs::write(s.join(format!("steamapps/appmanifest_{id}.acf")), format!("\"AppState\"\n{{\n\t\"name\"\t\"Jeu {id}\"\n}}\n")).unwrap();
    }
    let vdf = "\"UserLocalConfigStore\"\n{\n\"Software\"\n{\n\"Valve\"\n{\n\"Steam\"\n{\n\"apps\"\n{\n}\n}\n}\n}\n}\n";
    let f = s.join("userdata/1/config/localconfig.vdf");
    fs::write(&f, vdf).unwrap();
    assert_eq!(b.lance(&["regler-jeu", "../20", "perf"]).status.code(), Some(2));
    assert_eq!(b.lance(&["regler-jeu", "20", "ultra"]).status.code(), Some(2));
    assert!(b.lance(&["regler-jeu", "20", "equilibre"]).status.success());
    // le choix commun ne règle rien : Steam n'est préparé que pour ce jeu
    b.lance(&["steam"]);
    let t = fs::read_to_string(&f).unwrap();
    assert!(t.contains("\"20\"") && !t.contains("\"10\""), "{t}");
    // la commande de Steam porte le numéro du jeu ; à défaut, son environnement
    assert!(!texte(&b.lance(&["env"])).contains("VKD3D_FRAME_RATE"));
    let steam = |id: &str| texte(&b.lance(&["sh", "-c", "env", "SteamLaunch", &format!("AppId={id}")]));
    assert!(steam("20").contains("VKD3D_FRAME_RATE=120") && !steam("10").contains("VKD3D_FRAME_RATE"));
    assert!(texte(&b.cmd().env("SteamAppId", "20").arg("env").output().unwrap()).contains("VKD3D_FRAME_RATE=120"));
    // « le jeu décide » pour un seul jeu, alors que les autres sont réglés
    b.lance(&["regler", "qualite"]);
    b.lance(&["regler-jeu", "20", "jeu"]);
    assert!(steam("10").contains("VKD3D_FRAME_RATE=60") && !steam("20").contains("VKD3D_FRAME_RATE"));
    b.lance(&["regler-jeu", "20", "commun"]);
    assert!(steam("20").contains("VKD3D_FRAME_RATE=60"));
}
