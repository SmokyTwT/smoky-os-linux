//! Une seule fenêtre : la seconde demande montre la première et s'arrête.

use rustix::fs::{FlockOperation, flock};
use std::fs::File;
use std::io::{Read, Write};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::Path;
use std::time::Duration;

pub enum Place {
    /// À garder : le verrou tombe avec lui
    Premiere(#[allow(dead_code)] File, Option<UnixListener>),
    Deuxieme,
}

pub fn prendre(dossier: &Path) -> Place {
    let Ok(f) = File::options().create(true).truncate(false).write(true).open(dossier.join("smoky-jeux.lock")) else {
        return Place::Deuxieme;
    };
    let prise = dossier.join("smoky-jeux.sock");
    if flock(&f, FlockOperation::NonBlockingLockExclusive).is_err() {
        if let Ok(mut s) = UnixStream::connect(prise) {
            let _ = s.write_all(b"montrer\n");
        }
        return Place::Deuxieme;
    }
    let _ = std::fs::remove_file(&prise); // reste d'une fermeture brutale : le verrou prouve que personne ne l'écoute
    Place::Premiere(f, UnixListener::bind(prise).ok())
}

/// Dort jusqu'à la prochaine demande.
pub fn ecouter(l: UnixListener, montrer: impl Fn() + Send + 'static) {
    std::thread::spawn(move || {
        for s in l.incoming() {
            let Ok(s) = s else { return };
            let _ = s.set_read_timeout(Some(Duration::from_secs(1)));
            let mut t = Vec::new();
            let _ = s.take(64).read_to_end(&mut t);
            if t == b"montrer\n" {
                montrer();
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn la_seconde_montre_la_premiere() {
        let d = std::env::temp_dir().join(format!("smoky-jeux-unique-{}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(d.join("smoky-jeux.sock"), "reste").unwrap();
        let Place::Premiere(verrou, Some(l)) = prendre(&d) else { panic!() };
        let (tx, rx) = std::sync::mpsc::channel();
        ecouter(l, move || tx.send(()).unwrap());
        assert!(matches!(prendre(&d), Place::Deuxieme));
        rx.recv_timeout(Duration::from_secs(5)).unwrap();
        drop(verrou);
        assert!(matches!(prendre(&d), Place::Premiere(..)));
        std::fs::remove_dir_all(&d).unwrap();
    }
}
