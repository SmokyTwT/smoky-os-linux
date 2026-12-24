//! Dormir jusqu'à ce qu'il y ait quelque chose à faire. Trois réveils possibles, tous donnés par le noyau : un fichier suivi qui
//! change (inotify), l'heure de la prochaine échéance ou une horloge remise à l'heure (timerfd), et une relecture de sûreté.

use crate::commande::attendre;
use crate::ecrit::nombre;
use crate::temps::unix;
use std::ffi::CString;
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::path::{Path, PathBuf};

/// fichier posé, écrit ou supprimé dans un dossier
const DOSSIER: u32 = libc::IN_MOVED_TO | libc::IN_CLOSE_WRITE | libc::IN_DELETE;
/// une seule fois : lien retiré (remplacé), écrit, supprimé
const FICHIER: u32 = libc::IN_ONESHOT | libc::IN_ATTRIB | libc::IN_CLOSE_WRITE | libc::IN_DELETE_SELF;
/// s : relecture de sûreté si aucune écriture n'est vue ; smokyd écrit au moins toutes les 60 s
const SECOURS: f64 = 90.0;
/// au plus tard, sans autre échéance : le minuteur ne sert alors qu'à voir l'horloge changer
const LOIN: f64 = 86_400.0;

pub struct Guetteur {
    etat: PathBuf,
    dossiers: Vec<PathBuf>,
    fichiers: Vec<PathBuf>,
    ino: Option<OwnedFd>,
    minuteur: Option<OwnedFd>,
    /// state.json est suivi, ou son dossier en attendant qu'il existe
    arme: bool,
    /// suivi provisoire du dossier de state.json, tant que smokyd n'a rien publié
    absent: Option<i32>,
}

fn suivre(ino: &OwnedFd, p: &Path, masque: u32) -> Option<i32> {
    let c = CString::new(p.as_os_str().as_bytes()).ok()?;
    // SAFETY : c est une chaîne terminée, valide pendant l'appel.
    let w = unsafe { libc::inotify_add_watch(ino.as_raw_fd(), c.as_ptr(), masque) };
    (w >= 0).then_some(w)
}

fn a_nous(fd: i32) -> Option<OwnedFd> {
    // SAFETY : fd vient d'être créé par l'appel système et n'appartient à personne d'autre.
    (fd >= 0).then(|| unsafe { OwnedFd::from_raw_fd(fd) })
}

impl Guetteur {
    /// `dossiers` : réglages qui changent rarement ; `fichiers` : réécrits sur place, sans suivre tout leur dossier (~/.config).
    pub fn new(etat: PathBuf, dossiers: Vec<PathBuf>, fichiers: Vec<PathBuf>) -> Guetteur {
        // SAFETY : appels sans pointeur ; un échec rend -1.
        let (ino, minuteur) = unsafe {
            (a_nous(libc::inotify_init1(libc::IN_CLOEXEC | libc::IN_NONBLOCK)),
             a_nous(libc::timerfd_create(libc::CLOCK_REALTIME, libc::TFD_CLOEXEC | libc::TFD_NONBLOCK)))
        };
        Guetteur { etat, dossiers, fichiers, ino, minuteur, arme: false, absent: None }
    }

    /// À appeler AVANT de lire les fichiers : une écriture pendant la lecture n'est alors pas perdue. Déjà suivi : sans effet ;
    /// absent : repris au passage suivant.
    pub fn armer(&mut self) {
        let Some(ino) = &self.ino else { return };
        self.arme = suivre(ino, &self.etat, FICHIER).is_some();
        if self.arme {
            if let Some(w) = self.absent.take() {
                // SAFETY : w est un suivi de ce descripteur.
                unsafe { libc::inotify_rm_watch(ino.as_raw_fd(), w) };
            }
        } else if let Some(d) = self.etat.parent() {
            self.absent = suivre(ino, d, DOSSIER);
            // apparu entre les deux appels : vu tout de suite
            self.arme = self.absent.is_some() && !self.etat.exists();
        }
        for d in &self.dossiers {
            suivre(ino, d, DOSSIER);
        }
        for f in &self.fichiers {
            suivre(ino, f, FICHIER);
        }
        // fuseau changé (voyage) : le lien lui-même, pas le fuseau qu'il désigne
        suivre(ino, Path::new("/etc/localtime"), FICHIER | libc::IN_MOVE_SELF | libc::IN_DONT_FOLLOW);
    }

    /// `echeance` : secondes jusqu'à la prochaine chose à faire (début ou fin d'un cours, rappel), None si rien n'est prévu.
    pub fn attendre(&self, echeance: Option<f64>) {
        let s = echeance.unwrap_or(LOIN).clamp(0.0, LOIN) + 0.02; // juste après, jamais juste avant
        let fin = unix() + s;
        // Une échéance est une heure murale : elle compte la veille, et une horloge remise à l'heure annule le minuteur (ECANCELED).
        let quand = libc::itimerspec {
            it_interval: libc::timespec { tv_sec: 0, tv_nsec: 0 },
            it_value: libc::timespec { tv_sec: fin as i64, tv_nsec: ((fin.fract() * 1e9) as i64).max(1) },
        };
        let minuteur = self.minuteur.as_ref().filter(|m| {
            // SAFETY : quand est une structure valide pendant l'appel.
            unsafe { libc::timerfd_settime(m.as_raw_fd(), libc::TFD_TIMER_ABSTIME | libc::TFD_TIMER_CANCEL_ON_SET, &quand, std::ptr::null_mut()) == 0 }
        });
        let relire = if self.arme { SECOURS } else { nombre("SMOKY_NOTIFY_POLL", 3.0) };
        let relire = if minuteur.is_some() { relire } else { relire.min(s) };
        let fds = [self.ino.as_ref(), minuteur].map(|f| f.map_or(-1, AsRawFd::as_raw_fd));
        if attendre(&fds, relire) {
            let mut tampon = [0u8; 4096];
            for fd in fds.into_iter().filter(|fd| *fd >= 0) {
                // SAFETY : lecture sans blocage dans un tampon de cette taille.
                unsafe { libc::read(fd, tampon.as_mut_ptr().cast(), tampon.len()) };
            }
        }
    }
}
