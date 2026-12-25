//! Outils des essais : un dossier provisoire, et rien ailleurs.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU32, Ordering};

pub struct Bac(pub PathBuf);

impl Bac {
    pub fn nouveau() -> Bac {
        Bac::dans(&std::env::temp_dir())
    }
    pub fn dans(d: &Path) -> Bac {
        static N: AtomicU32 = AtomicU32::new(0);
        let d = d.join(format!("smoky-fichiers-{}-{}", std::process::id(), N.fetch_add(1, Ordering::Relaxed)));
        std::fs::create_dir_all(&d).unwrap();
        Bac(d.canonicalize().unwrap())
    }
    pub fn chemin(&self, n: &str) -> PathBuf {
        self.0.join(n)
    }
    pub fn ecrire(&self, n: &str, t: &str) -> PathBuf {
        let p = self.chemin(n);
        std::fs::create_dir_all(p.parent().unwrap()).unwrap();
        std::fs::write(&p, t).unwrap();
        p
    }
}

impl Drop for Bac {
    fn drop(&mut self) {
        let _ = crate::copie::supprimer(&self.0);
    }
}

/// Tous les fichiers sous `d` : chemin relatif et contenu ; « -> cible » pour un lien, « / » pour un dossier vide
pub fn arbre(d: &Path) -> BTreeMap<String, String> {
    fn voir(d: &Path, racine: &Path, m: &mut BTreeMap<String, String>) {
        let v: Vec<_> = std::fs::read_dir(d).into_iter().flatten().flatten().collect();
        if v.is_empty() && d != racine {
            m.insert(d.strip_prefix(racine).unwrap().to_string_lossy().into(), "/".into());
        }
        for e in v {
            let p = e.path();
            let t = e.file_type().unwrap();
            let contenu = if t.is_dir() {
                voir(&p, racine, m);
                continue;
            } else if t.is_symlink() {
                format!("-> {}", std::fs::read_link(&p).unwrap().display())
            } else if t.is_file() {
                String::from_utf8_lossy(&std::fs::read(&p).unwrap()).into()
            } else {
                "spécial".into()
            };
            m.insert(p.strip_prefix(racine).unwrap().to_string_lossy().into(), contenu);
        }
    }
    let mut m = BTreeMap::new();
    voir(d, d, &mut m);
    m
}
