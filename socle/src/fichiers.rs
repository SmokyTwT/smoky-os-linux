use std::io::{self, Write};
use std::path::{Path, PathBuf};

/// `~/.config/smoky`
pub fn config() -> PathBuf {
    let base = std::env::var_os("XDG_CONFIG_HOME").map(PathBuf::from).filter(|p| p.is_absolute());
    base.unwrap_or_else(|| PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join(".config")).join("smoky")
}

/// Écriture atomique : le fichier est l'ancien ou le nouveau, jamais un morceau, même si le PC s'éteint.
pub fn ecrire(p: &Path, contenu: &[u8]) -> io::Result<()> {
    if let Some(d) = p.parent() {
        std::fs::create_dir_all(d)?;
    }
    let provisoire = p.with_extension(format!("{}.tmp", std::process::id()));
    let r = std::fs::File::create(&provisoire).and_then(|mut f| {
        f.write_all(contenu)?;
        f.sync_all()?;
        std::fs::rename(&provisoire, p)
    });
    if r.is_err() {
        let _ = std::fs::remove_file(&provisoire);
    }
    r
}
