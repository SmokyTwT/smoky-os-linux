#![allow(dead_code)]
//! Faux compte : Steam, Epic et menu, dans un dossier jetable.

use smoky_jeux::Lieux;
use std::fs;
use std::path::{Path, PathBuf};

pub struct Compte(pub PathBuf);

impl Drop for Compte {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

pub fn compte(nom: &str) -> Compte {
    let d = std::env::temp_dir().join(format!("smoky-jeux-{nom}-{}", std::process::id()));
    let _ = fs::remove_dir_all(&d);
    fs::create_dir_all(d.join("proc")).unwrap();
    fs::create_dir_all(d.join("run")).unwrap();
    Compte(d)
}

impl Compte {
    pub fn lieux(&self) -> Lieux {
        Lieux::sous(&self.0)
    }

    pub fn ecrire(&self, chemin: &str, contenu: impl AsRef<[u8]>) -> PathBuf {
        let p = self.0.join(chemin);
        fs::create_dir_all(p.parent().unwrap()).unwrap();
        fs::write(&p, contenu).unwrap();
        p
    }

    /// `steam` : dossier d'une bibliothèque, relatif au compte
    pub fn jeu(&self, steam: &str, id: u32, nom: &str, dossier: &str, etat: u32) {
        fs::create_dir_all(self.0.join(steam).join("steamapps/common").join(dossier)).unwrap();
        self.ecrire(&format!("{steam}/steamapps/appmanifest_{id}.acf"), manifeste(id, nom, dossier, etat));
    }

    pub fn disques(&self, steam: &str, autres: &[&Path]) {
        let mut t = String::from("\"libraryfolders\"\n{\n");
        for (n, d) in std::iter::once(self.0.join(steam).as_path()).chain(autres.iter().copied()).enumerate() {
            t += &format!("\t\"{n}\"\n\t{{\n\t\t\"path\"\t\t\"{}\"\n\t}}\n", d.display());
        }
        self.ecrire(&format!("{steam}/steamapps/libraryfolders.vdf"), t + "}\n");
    }

    pub fn processus(&self, n: u32, args: &[&str]) {
        self.ecrire(&format!("proc/{n}/cmdline"), args.join("\0") + "\0");
    }
}

pub fn manifeste(id: u32, nom: &str, dossier: &str, etat: u32) -> String {
    format!(
        "\"AppState\"\n{{\n\t\"appid\"\t\t\"{id}\"\n\t\"name\"\t\t\"{nom}\"\n\t\"StateFlags\"\t\t\"{etat}\"\n\t\"installdir\"\t\t\"{dossier}\"\n\t\"SizeOnDisk\"\t\t\"2000000000\"\n}}\n"
    )
}

pub const STEAM: &str = ".local/share/Steam";
pub const FLATPAK: &str = ".var/app/com.valvesoftware.Steam/.local/share/Steam";
