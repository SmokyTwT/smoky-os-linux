//! Tout ce qui écrit sur un disque passe par ici : un appel système, un geste. Les essais y provoquent des pannes (disque
//! plein, clé retirée, coupure de courant) juste avant chacun ; dans l'appli il n'en reste rien.

use rustix::fs::{AtFlags, CWD, Mode, OFlags, RenameFlags, renameat_with};
use rustix::io::Errno;
use std::fs::File;
use std::io;
use std::os::fd::{AsFd, BorrowedFd, OwnedFd};
use std::path::Path;

#[cfg(test)]
pub mod panne {
    use std::cell::RefCell;
    use std::io;
    use std::path::Path;

    /// Le geste, son chemin, et celui d'où vient un élément renommé
    type Panne = Box<dyn FnMut(&str, &Path, &Path) -> io::Result<()>>;
    thread_local!(static PANNE: RefCell<Option<Panne>> = const { RefCell::new(None) });

    /// Jusqu'à la fin de la garde, `f` est appelée avant chaque geste, et peut le refuser.
    pub fn poser(f: impl FnMut(&str, &Path, &Path) -> io::Result<()> + 'static) -> Garde {
        PANNE.set(Some(Box::new(f)));
        Garde
    }
    pub struct Garde;
    impl Drop for Garde {
        fn drop(&mut self) {
            PANNE.set(None);
        }
    }
    pub fn avant(quoi: &str, p: &Path, de: &Path) -> io::Result<()> {
        // sortie le temps de l'appel : elle peut elle-même toucher au disque
        let Some(mut f) = PANNE.take() else { return Ok(()) };
        let r = f(quoi, p, de);
        PANNE.set(Some(f));
        r
    }
}

#[cfg(test)]
use panne::avant;

#[cfg(not(test))]
#[inline(always)]
fn avant(_: &str, _: &Path, _: &Path) -> io::Result<()> {
    Ok(())
}

/// Ouvre un vrai fichier à lire ; ni lien, ni attente devant un tube.
pub fn lire(p: &Path) -> io::Result<File> {
    avant("lire", p, p)?;
    Ok(rustix::fs::open(p, OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::CLOEXEC, Mode::empty())?.into())
}

/// Crée un fichier qui n'existe pas encore ; jamais l'un par-dessus l'autre.
pub fn creer(p: &Path) -> io::Result<File> {
    avant("creer", p, p)?;
    let o = OFlags::WRONLY | OFlags::CREATE | OFlags::EXCL | OFlags::NOFOLLOW | OFlags::CLOEXEC;
    Ok(rustix::fs::open(p, o, Mode::RUSR | Mode::WUSR)?.into())
}

/// Copie au plus `n` octets, par le noyau. `None` : ces deux disques ne savent pas le faire.
pub fn verser(de: &File, vers: &File, n: usize, p: &Path) -> io::Result<Option<usize>> {
    avant("ecrire", p, p)?;
    match rustix::fs::copy_file_range(de, None, vers, None, n) {
        Ok(n) => Ok(Some(n)),
        Err(Errno::XDEV | Errno::INVAL | Errno::NOSYS | Errno::OPNOTSUPP | Errno::PERM | Errno::BADF) => Ok(None),
        Err(e) => Err(e.into()),
    }
}

pub fn ecrire(f: &mut File, octets: &[u8], p: &Path) -> io::Result<()> {
    avant("ecrire", p, p)?;
    io::Write::write_all(f, octets)
}

pub fn dossier(p: &Path, droits: u32) -> io::Result<()> {
    avant("dossier", p, p)?;
    Ok(rustix::fs::mkdir(p, Mode::from_raw_mode(droits))?)
}

pub fn lien(cible: &Path, p: &Path) -> io::Result<()> {
    avant("lien", p, p)?;
    Ok(rustix::fs::symlink(cible, p)?)
}

/// Donne à `a` le nom `b`, refusé (`AlreadyExists`) s'il est pris : le noyau vérifie et renomme d'un seul geste.
pub fn renommer(a: &Path, b: &Path) -> io::Result<()> {
    avant("renommer", b, a)?;
    match renameat_with(CWD, a, CWD, b, RenameFlags::NOREPLACE) {
        // vieux partages réseau et disques FUSE : ils ne connaissent que le renommage simple
        Err(Errno::INVAL | Errno::NOSYS | Errno::OPNOTSUPP) => {
            if existe(b) {
                return Err(Errno::EXIST.into());
            }
            Ok(rustix::fs::rename(a, b)?)
        }
        r => Ok(r?),
    }
}

/// Le même fichier, aux majuscules près, sur une clé qui ne les distingue pas.
pub fn renommer_casse(a: &Path, b: &Path) -> io::Result<()> {
    avant("renommer", b, a)?;
    Ok(rustix::fs::rename(a, b)?)
}

/// Attend que tout soit réellement écrit sur ce disque ; une écriture ratée (clé retirée) est dite ici.
pub fn tout_ecrire(f: &impl AsFd, p: &Path) -> io::Result<()> {
    avant("tout_ecrire", p, p)?;
    Ok(rustix::fs::syncfs(f)?)
}

/// Retire `nom` du dossier ouvert `d` : aucun lien n'est suivi.
pub fn retirer(d: BorrowedFd, nom: &std::ffi::CStr, est_dossier: bool, p: &Path) -> io::Result<()> {
    avant("retirer", p, p)?;
    Ok(rustix::fs::unlinkat(d, nom, if est_dossier { AtFlags::REMOVEDIR } else { AtFlags::empty() })?)
}

/// Efface une fiche de corbeille.
pub fn effacer(p: &Path) -> io::Result<()> {
    avant("effacer", p, p)?;
    std::fs::remove_file(p)
}

/// Un dossier, jamais un lien vers un dossier.
pub fn ouvrir_dossier(d: BorrowedFd, nom: &std::ffi::CStr) -> io::Result<OwnedFd> {
    Ok(rustix::fs::openat(d, nom, OFlags::RDONLY | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC, Mode::empty())?)
}

/// Il y a quelque chose sous ce nom, même un lien cassé.
pub fn existe(p: &Path) -> bool {
    p.symlink_metadata().is_ok()
}
