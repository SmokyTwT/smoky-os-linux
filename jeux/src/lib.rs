//! SMOKY Jeux : une seule bibliothèque pour les jeux de Steam, d'Epic et des autres lanceurs installés.
//!
//! Tout est lu dans les fichiers que ces lanceurs écrivent sur ce PC. Aucun mot de passe ni jeton n'est demandé, lu ou
//! gardé ; aucun protocole privé n'est refait. Lancer, installer ou retirer un jeu passe toujours par le lanceur officiel.

pub mod demo;
pub mod epic;
pub mod etat;
pub mod images;
pub mod interface;
pub mod lancer;
pub mod manette;
pub mod menu;
pub mod modele;
pub mod prefs;
pub mod steam;
pub mod unique;
pub mod vdf;

use std::io::Read;
use std::path::{Path, PathBuf};

/// Fichier texte d'un autre programme : ordinaire et pas plus gros que `max`, sinon ignoré.
pub(crate) fn lire(p: &Path, max: u64) -> Option<Vec<u8>> {
    if !std::fs::metadata(p).ok()?.is_file() {
        return None; // jamais un tube ou un périphérique : la lecture n'en finirait pas
    }
    let mut v = Vec::new();
    std::fs::File::open(p).ok()?.take(max + 1).read_to_end(&mut v).ok()?;
    (v.len() as u64 <= max).then_some(v)
}

pub(crate) fn lire_texte(p: &Path, max: u64) -> Option<String> {
    lire(p, max).map(|v| String::from_utf8_lossy(&v).into_owned())
}

/// Dossiers du compte. Un chemin relatif n'est pas valable (spécification XDG).
#[derive(Clone, Debug)]
pub struct Lieux {
    pub maison: PathBuf,
    pub config: PathBuf,
    pub donnees: PathBuf,
    pub cache: PathBuf,
    /// Dossiers `applications` du système
    pub applications: Vec<PathBuf>,
    pub proc: PathBuf,
    pub smokyd: PathBuf,
}

impl Lieux {
    pub fn du_compte() -> Lieux {
        let var = |n: &str| std::env::var_os(n).map(PathBuf::from).filter(|p| p.is_absolute());
        let maison = var("HOME").unwrap_or_else(|| "/".into());
        let mut applications: Vec<PathBuf> = std::env::var_os("XDG_DATA_DIRS")
            .map(|v| std::env::split_paths(&v).filter(|p| p.is_absolute()).map(|p| p.join("applications")).collect())
            .unwrap_or_default();
        if applications.is_empty() {
            applications = vec!["/usr/local/share/applications".into(), "/usr/share/applications".into()];
        }
        Lieux {
            config: var("XDG_CONFIG_HOME").unwrap_or_else(|| maison.join(".config")),
            donnees: var("XDG_DATA_HOME").unwrap_or_else(|| maison.join(".local/share")),
            cache: var("XDG_CACHE_HOME").unwrap_or_else(|| maison.join(".cache")),
            applications,
            proc: "/proc".into(),
            smokyd: var("SMOKY_RUN_DIR").unwrap_or_else(|| smokyd::RUN_DIR.into()),
            maison,
        }
    }

    /// Tout sous un même dossier : tests.
    pub fn sous(racine: &Path) -> Lieux {
        Lieux {
            maison: racine.into(),
            config: racine.join(".config"),
            donnees: racine.join(".local/share"),
            cache: racine.join(".cache"),
            applications: vec![racine.join("usr/share/applications")],
            proc: racine.join("proc"),
            smokyd: racine.join("run"),
        }
    }
}
