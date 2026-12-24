//! Une seule fenêtre par appli : la seconde demande montre la première, avec l'élément à ouvrir, et s'arrête.

use rustix::fs::{FlockOperation, flock};
use std::fs::File;
use std::io::{Read, Write};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::{Path, PathBuf};
use std::time::Duration;

pub enum Place {
    /// À garder : le verrou tombe avec lui
    Premiere(#[allow(dead_code)] File, Option<UnixListener>),
    Deuxieme,
}

/// Dossier de la session, privé à l'utilisateur. Sans lui, ou avec `SMOKY_MULTI_INSTANCE` (tests), on ouvre toujours.
pub fn dossier() -> Option<PathBuf> {
    let d = std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from).filter(|d| d.is_dir())?;
    std::env::var_os("SMOKY_MULTI_INSTANCE").is_none().then_some(d)
}

pub fn prendre(dossier: &Path, appli: &str, element: &str) -> Place {
    let Ok(f) = File::options().create(true).truncate(false).write(true).open(dossier.join(format!("{appli}.lock"))) else {
        return Place::Deuxieme;
    };
    let prise = dossier.join(format!("{appli}.sock"));
    if flock(&f, FlockOperation::NonBlockingLockExclusive).is_err() {
        if let Ok(mut s) = UnixStream::connect(prise) {
            let _ = s.write_all(format!("montrer\n{element}").as_bytes());
        }
        return Place::Deuxieme;
    }
    let _ = std::fs::remove_file(&prise); // reste d'une fermeture brutale : le verrou prouve que personne ne l'écoute
    Place::Premiere(f, UnixListener::bind(prise).ok())
}

/// Dort jusqu'à la prochaine demande ; `montrer` reçoit l'élément à ouvrir, ou un texte vide.
pub fn ecouter(l: UnixListener, montrer: impl Fn(String) + Send + 'static) {
    ecouter_texte(l, move |t| montrer(if crate::ouvrir::lire(&t).is_some() { t } else { String::new() }));
}

/// Pareil, mais le texte arrive tel quel (le dossier à ouvrir dans Fichiers, un fichier) : à l'appli de le vérifier.
pub fn ecouter_texte(l: UnixListener, montrer: impl Fn(String) + Send + 'static) {
    std::thread::spawn(move || {
        for s in l.incoming() {
            let Ok(s) = s else { return };
            let _ = s.set_read_timeout(Some(Duration::from_secs(1)));
            let mut t = String::new();
            let _ = s.take(16_384).read_to_string(&mut t);
            if let Some(element) = t.strip_prefix("montrer\n") {
                montrer(element.into());
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn la_seconde_montre_la_premiere() {
        let d = std::env::temp_dir().join(format!("smoky-unique-{}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(d.join("essai.sock"), "reste").unwrap();
        let Place::Premiere(verrou, Some(l)) = prendre(&d, "essai", "") else { panic!() };
        let (tx, rx) = std::sync::mpsc::channel();
        ecouter(l, move |e| tx.send(e).unwrap());
        for (demande, recu) in [("epargne", "epargne"), ("", ""), ("../mauvais", "")] {
            assert!(matches!(prendre(&d, "essai", demande), Place::Deuxieme));
            assert_eq!(rx.recv_timeout(Duration::from_secs(5)).unwrap(), recu);
        }
        assert!(matches!(prendre(&d, "autre", ""), Place::Premiere(..)));
        drop(verrou);
        assert!(matches!(prendre(&d, "essai", ""), Place::Premiere(..)));
        std::fs::remove_dir_all(&d).unwrap();
    }
}
