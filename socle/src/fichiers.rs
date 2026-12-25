use std::io::{self, Write};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};

/// `~/.config/smoky`
pub fn config() -> PathBuf {
    let base = std::env::var_os("XDG_CONFIG_HOME").map(PathBuf::from).filter(|p| p.is_absolute());
    base.unwrap_or_else(|| PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join(".config")).join("smoky")
}

/// Écriture atomique : le fichier est l'ancien ou le nouveau, jamais un morceau, même si le PC s'éteint.
pub fn ecrire(p: &Path, contenu: &[u8]) -> io::Result<()> {
    poser(p, contenu, 0o666)
}

/// Comme `ecrire`, lisible par l'utilisateur seul.
pub fn ecrire_prive(p: &Path, contenu: &[u8]) -> io::Result<()> {
    poser(p, contenu, 0o600)
}

fn poser(p: &Path, contenu: &[u8], droits: u32) -> io::Result<()> {
    if let Some(d) = p.parent() {
        std::fs::create_dir_all(d)?;
    }
    let provisoire = p.with_extension(format!("{}.tmp", std::process::id()));
    let r = std::fs::OpenOptions::new().write(true).create(true).truncate(true).mode(droits).open(&provisoire).and_then(|mut f| {
        f.write_all(contenu)?;
        f.sync_all()?;
        std::fs::rename(&provisoire, p)
    });
    if r.is_err() {
        let _ = std::fs::remove_file(&provisoire);
    }
    r
}
