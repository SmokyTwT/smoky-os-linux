//! Programmes lancés : toujours une liste d'arguments, jamais de shell, toujours une durée maximale. Attendre ne consomme rien :
//! le noyau réveille à la fin du programme (pidfd), pas de relecture en boucle.

use crate::ecrit;
use crate::temps::monotone;
use std::io::Read;
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd, RawFd};
use std::process::{Child, Command, Stdio};

pub struct Sortie {
    pub ok: bool,
    pub texte: String,
    pub erreur: String,
}

#[derive(Debug, PartialEq)]
pub enum Echec {
    /// absent, ou impossible à lancer
    Absent,
    /// pas fini à temps : arrêté
    Delai,
}

/// Attend qu'un des descripteurs soit prêt (un négatif est ignoré). false : délai passé.
pub fn attendre(fds: &[RawFd], secondes: f64) -> bool {
    let mut p: Vec<libc::pollfd> = fds.iter().map(|&fd| libc::pollfd { fd, events: libc::POLLIN, revents: 0 }).collect();
    let ms = (secondes.clamp(0.0, 1e6) * 1000.0).ceil() as i32;
    // SAFETY : p est un tableau valide de cette longueur pendant l'appel.
    unsafe { libc::poll(p.as_mut_ptr(), p.len() as libc::nfds_t, ms) > 0 }
}

fn pidfd(c: &Child) -> Option<OwnedFd> {
    // SAFETY : l'appel rend un nouveau descripteur, à nous, ou -1.
    let fd = unsafe { libc::syscall(libc::SYS_pidfd_open, c.id() as libc::pid_t, 0) } as RawFd;
    (fd >= 0).then(|| unsafe { OwnedFd::from_raw_fd(fd) })
}

pub fn commande(argv: &[&str]) -> Command {
    let mut c = Command::new(argv[0]);
    c.args(&argv[1..]).stdin(Stdio::null());
    c
}

/// Lance, lit les deux sorties, attend la fin ; `duree` secondes au plus.
pub fn lancer(mut c: Command, duree: f64) -> Result<Sortie, Echec> {
    let fin = monotone() + duree.min(ecrit::nombre("SMOKY_SESSION_DELAI", duree));
    let mut enfant = c.stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().map_err(|_| Echec::Absent)?;
    let mut tubes: [Option<Box<dyn Tube>>; 2] = [enfant.stdout.take().map(|t| Box::new(t) as _), enfant.stderr.take().map(|t| Box::new(t) as _)];
    let mut lus = [Vec::new(), Vec::new()];
    let pid = pidfd(&enfant);
    let mut morceau = [0u8; 4096];
    let statut = loop {
        let reste = fin - monotone();
        let ouverts: Vec<RawFd> = tubes.iter().flatten().map(|t| t.as_raw_fd()).collect();
        if ouverts.is_empty() {
            if let Ok(Some(s)) = enfant.try_wait() {
                break s;
            }
        }
        if reste <= 0.0 {
            let _ = enfant.kill();
            let _ = enfant.wait();
            return Err(Echec::Delai);
        }
        if ouverts.is_empty() {
            match &pid {
                Some(p) => attendre(&[p.as_raw_fd()], reste),
                None => attendre(&[], reste.min(0.05)),
            };
            continue;
        }
        attendre(&ouverts, reste);
        for (tube, lu) in tubes.iter_mut().zip(&mut lus) {
            let pret = tube.as_ref().is_some_and(|t| attendre(&[t.as_raw_fd()], 0.0));
            if pret && let Some(t) = tube {
                match t.read(&mut morceau) {
                    Ok(n) if n > 0 => lu.extend_from_slice(&morceau[..n]),
                    _ => *tube = None,
                }
            }
        }
    };
    let [texte, erreur] = lus.map(|l| String::from_utf8_lossy(&l).into_owned());
    Ok(Sortie { ok: statut.success(), texte, erreur })
}

trait Tube: Read + AsRawFd {}
impl<T: Read + AsRawFd> Tube for T {}

/// Sortie d'une commande qui a réussi, None sinon.
pub fn sortie(argv: &[&str], duree: f64) -> Option<String> {
    lancer(commande(argv), duree).ok().filter(|s| s.ok).map(|s| s.texte)
}

/// Travail qui peut attendre une réponse de Smoky : à part, la surveillance continue.
pub fn a_part(f: impl FnOnce() + Send + 'static) {
    let _ = std::thread::Builder::new().stack_size(256 << 10).spawn(f);
}

/// Ouvre une appli depuis un fil à part et attend sa fermeture (pas de processus mort laissé derrière).
pub fn ouvrir(argv: &[&str]) {
    let _ = commande(argv).stdout(Stdio::null()).status();
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sorties_code_et_delai() {
        let s = lancer(commande(&["sh", "-c", "echo oui; echo non >&2; head -c 200000 /dev/zero; exit 3"]), 10.0).unwrap();
        assert_eq!((s.ok, s.texte.len(), s.erreur.as_str()), (false, 200_004, "non\n"));
        let t = monotone();
        assert_eq!(lancer(commande(&["sleep", "20"]), 0.3).err(), Some(Echec::Delai));
        assert!(monotone() - t < 5.0);
        assert_eq!(lancer(commande(&["/nulle/part"]), 1.0).err(), Some(Echec::Absent));
        assert_eq!(lancer(commande(&["echo", "a\0b"]), 1.0).err(), Some(Echec::Absent));       // caractère nul dans un titre
    }
}
