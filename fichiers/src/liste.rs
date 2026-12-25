//! Contenu d'un dossier, et recherche par nom.

use crate::noms;
use rustix::io::Errno;
use std::collections::{HashSet, VecDeque};
use std::ffi::{OsStr, OsString};
use std::fs::{DirEntry, Metadata};
use std::io;
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

#[derive(Clone, Debug, PartialEq)]
pub struct Entree {
    pub chemin: PathBuf,
    pub dossier: bool,
    pub taille: u64,
    /// Secondes et nanosecondes ; (0, 0) : lien cassé
    pub modifie: (i64, i64),
    pub cache: bool,
    pub lien: bool,
}

impl Entree {
    pub fn nom(&self) -> &OsStr {
        self.chemin.file_name().unwrap_or_default()
    }

    fn de(e: &DirEntry) -> Entree {
        let lien = e.file_type().is_ok_and(|t| t.is_symlink());
        // la cible du lien, sauf s'il est cassé
        let m: Option<Metadata> = std::fs::metadata(e.path()).ok();
        let dossier = m.as_ref().is_some_and(|m| m.is_dir());
        Entree {
            chemin: e.path(),
            dossier,
            taille: m.as_ref().filter(|_| !dossier).map_or(0, |m| m.len()),
            modifie: m.map_or((0, 0), |m| (m.mtime(), m.mtime_nsec())),
            cache: e.file_name().as_bytes().starts_with(b"."),
            lien,
        }
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Tri {
    #[default]
    Nom,
    Date,
    Taille,
}

impl Tri {
    pub fn nom(self) -> &'static str {
        match self {
            Tri::Nom => "nom",
            Tri::Date => "date",
            Tri::Taille => "taille",
        }
    }
    pub fn lire(t: &str) -> Option<Tri> {
        [Tri::Nom, Tri::Date, Tri::Taille].into_iter().find(|x| x.nom() == t)
    }
}

/// Dossiers d'abord, puis par nom sans majuscules, du plus récent ou du plus gros.
pub fn lister(p: &Path, caches: bool, tri: Tri) -> Result<Vec<Entree>, String> {
    let lire = std::fs::read_dir(p).map_err(|e| match e.kind() {
        io::ErrorKind::PermissionDenied => "Accès refusé à ce dossier".into(),
        io::ErrorKind::NotFound => "Ce dossier n'existe plus".to_string(),
        _ => format!("Dossier illisible : {}", crate::copie::raison(&e)),
    })?;
    let mut v: Vec<(Vec<u8>, Entree)> = lire
        .flatten()
        .filter(|e| caches || !e.file_name().as_bytes().starts_with(b"."))
        .map(|e| (noms::cle(&e.file_name()), Entree::de(&e)))
        .collect();
    v.sort_unstable_by(|(ka, a), (kb, b)| {
        let ordre = match tri {
            Tri::Nom => std::cmp::Ordering::Equal,
            Tri::Date => b.modifie.cmp(&a.modifie),
            Tri::Taille => b.taille.cmp(&a.taille),
        };
        // à égalité, toujours le même ordre : rien ne bouge quand le dossier est relu
        b.dossier.cmp(&a.dossier).then(ordre).then_with(|| ka.cmp(kb)).then_with(|| a.chemin.cmp(&b.chemin))
    });
    Ok(v.into_iter().map(|(_, e)| e).collect())
}

/// Au-delà : « précise ta recherche »
pub const RECHERCHE_MAX: usize = 500;
/// Fichiers virtuels, sans fin
pub const FAUX_DISQUES: [&str; 3] = ["/proc", "/sys", "/dev"];

/// Points de montage. Les sous-volumes btrfs n'y sont pas : la recherche et les comptes y entrent, pas dans une clé ou le NAS.
pub fn montages() -> HashSet<PathBuf> {
    lire_montages(&std::fs::read("/proc/self/mountinfo").unwrap_or_default())
}

pub fn lire_montages(mountinfo: &[u8]) -> HashSet<PathBuf> {
    let chemins = mountinfo.split(|o| *o == b'\n').filter_map(|l| l.split(|o| *o == b' ').nth(4));
    chemins.map(|c| PathBuf::from(desechapper(c))).collect()
}

/// « \040 » : une espace
fn desechapper(c: &[u8]) -> OsString {
    let mut v = Vec::with_capacity(c.len());
    let mut i = 0;
    while i < c.len() {
        let octal = c.get(i + 1..i + 4).filter(|o| c[i] == b'\\' && o.iter().all(|o| (b'0'..=b'7').contains(o)));
        if let Some(o) = octal {
            v.push(o.iter().fold(0u8, |a, o| a.wrapping_mul(8).wrapping_add(o - b'0')));
            i += 4;
        } else {
            v.push(c[i]);
            i += 1;
        }
    }
    OsString::from_vec(v)
}

/// Cherche `texte` dans les noms, les dossiers les plus proches d'abord. `trouve` rend `false` pour arrêter ; `arret` est
/// consulté à chaque nom. Ne suit pas les liens, ne sort pas du disque où il commence.
pub fn chercher(
    racine: &Path,
    texte: &str,
    caches: bool,
    montages: &HashSet<PathBuf>,
    arret: impl Fn() -> bool,
    mut trouve: impl FnMut(Entree) -> bool,
) {
    let cle = noms::cle(OsStr::new(texte));
    let cle = cle.trim_ascii();
    if cle.is_empty() {
        return;
    }
    let mut file = VecDeque::from([racine.canonicalize().unwrap_or_else(|_| racine.into())]);
    while let Some(ici) = file.pop_front() {
        if arret() {
            return;
        }
        // accès refusé, dossier disparu : on passe
        for e in std::fs::read_dir(&ici).into_iter().flatten().flatten() {
            if arret() {
                return;
            }
            let nom = e.file_name();
            if nom.as_bytes().starts_with(b".") && !caches {
                continue;
            }
            if noms::cle(&nom).windows(cle.len()).any(|w| w == cle) && !trouve(Entree::de(&e)) {
                return;
            }
            if e.file_type().is_ok_and(|t| t.is_dir()) {
                let p = e.path();
                if !FAUX_DISQUES.iter().any(|f| p == Path::new(f)) && !montages.contains(&p) {
                    file.push_back(p);
                }
            }
        }
    }
}

/// Un dossier dont on peut voir le contenu.
pub fn accessible(p: &Path) -> Result<(), &'static str> {
    if !p.is_dir() {
        return Err("Ce dossier n'existe pas");
    }
    use rustix::fs::{Access, access};
    match access(p, Access::READ_OK | Access::EXEC_OK) {
        Err(Errno::ACCESS | Errno::PERM) => Err("Accès refusé à ce dossier"),
        _ => Ok(()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::essais::Bac;

    #[test]
    fn dossiers_d_abord_caches_et_tris() {
        let b = Bac::nouveau();
        for (n, t) in [("b.txt", 5), ("A.txt", 9), (".secret", 1), ("été.txt", 7)] {
            b.ecrire(n, &"x".repeat(t));
        }
        std::fs::create_dir(b.chemin("Zoo")).unwrap();
        std::os::unix::fs::symlink("disparu", b.chemin("casse")).unwrap();
        std::os::unix::fs::symlink("Zoo", b.chemin("vers-zoo")).unwrap();
        let noms = |c, t| lister(&b.0, c, t).unwrap().iter().map(|e| e.nom().to_str().unwrap().to_string()).collect::<Vec<_>>();
        assert_eq!(noms(false, Tri::Nom), ["vers-zoo", "Zoo", "A.txt", "b.txt", "casse", "été.txt"]);
        assert_eq!(noms(true, Tri::Taille), ["vers-zoo", "Zoo", "A.txt", "été.txt", "b.txt", ".secret", "casse"]);
        assert_eq!(lister(&b.chemin("rien"), false, Tri::Nom).unwrap_err(), "Ce dossier n'existe plus");
        assert!(lister(&b.chemin("b.txt"), false, Tri::Nom).unwrap_err().starts_with("Dossier illisible"));
    }

    #[test]
    fn recherche_bornee() {
        let b = Bac::nouveau();
        for n in ["Cours/TD/graphes.pdf", "Graphes.txt", "cle/graphes-usb.txt", ".cache/graphes", "Cours/.x/graphes"] {
            b.ecrire(n, "x");
        }
        std::os::unix::fs::symlink("..", b.chemin("Cours/boucle-graphes")).unwrap();
        let montages = HashSet::from([b.0.canonicalize().unwrap().join("cle")]);
        let quoi = |t: &str, caches, max| {
            let mut v = vec![];
            chercher(&b.0, t, caches, &montages, || false, |e| {
                v.push(e.nom().to_str().unwrap().to_string());
                v.len() < max
            });
            v
        };
        // les plus proches d'abord ; ni la clé, ni les cachés, ni les liens
        assert_eq!(quoi(" GRAPHES ", false, 9), ["Graphes.txt", "boucle-graphes", "graphes.pdf"]);
        assert_eq!(quoi("graphes", true, 9).len(), 5);
        assert_eq!(quoi("graphes", false, 1), ["Graphes.txt"]);
        assert!(quoi("  ", false, 9).is_empty());
        let n = std::cell::Cell::new(0);
        chercher(&b.0, "g", true, &montages, || n.replace(n.get() + 1) > 1, |_| true);
        assert_eq!(n.get(), 3, "arrêt immédiat");
    }

    #[test]
    fn points_de_montage() {
        let m = lire_montages(b"36 35 98:0 /a /mnt/cl\\303\\251\\040USB rw - vfat /dev/sdb1 rw\n1 2 3 / / rw\ncourt\n");
        assert_eq!(m, HashSet::from(["/mnt/clé USB".into(), "/".into()]));
        assert!(montages().contains(Path::new("/proc")));
    }
}
