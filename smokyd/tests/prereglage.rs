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
