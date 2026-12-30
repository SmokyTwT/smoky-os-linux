//! Copier, déplacer, renommer, effacer : jamais rien de perdu.
//!
//! - une copie se fait sous un nom provisoire caché, renommé une fois entière : coupure, clé retirée ou disque plein ne
//!   laissent jamais un fichier à moitié copié sous son vrai nom ;
//! - jamais d'écrasement : « nom (2).ext », et c'est le noyau qui vérifie en renommant ;
//! - d'un disque à l'autre, l'original n'est effacé qu'une fois la copie écrite sur le disque, relue octet par octet, et s'il
//!   n'a pas changé entre-temps ;
//! - effacer ne suit aucun lien et n'entre pas dans un autre disque.

use crate::appels as a;
use crate::noms::visible;
use rustix::fs::{AtFlags, FileType, FlockOperation, Mode, OFlags, StatxAttributes, StatxFlags, Timespec, Timestamps};
use rustix::io::Errno;
use std::collections::HashMap;
use std::ffi::{CStr, OsStr, OsString};
use std::fs::File;
use std::io::{self, Read};
use std::os::fd::{AsFd, BorrowedFd, OwnedFd};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::time::Duration;

/// Une erreur expliquée en français, montrée telle quelle
#[derive(Debug, Clone, PartialEq)]
pub struct Refus(pub String);

impl From<io::Error> for Refus {
    fn from(e: io::Error) -> Self {
        Refus(format!("Impossible : {}", raison(&e)))
    }
}

pub fn refuser<T>(t: impl Into<String>) -> Result<T, Refus> {
    Err(Refus(t.into()))
}

fn errno(e: &io::Error) -> Option<Errno> {
    Errno::from_io_error(e)
}

/// Pourquoi le disque a refusé
pub fn raison(e: &io::Error) -> String {
    match errno(e) {
        Some(Errno::NOSPC | Errno::DQUOT) => "plus assez de place",
        Some(Errno::FBIG) => "trop gros pour ce disque (4 Go au plus par fichier en FAT32)",
        Some(Errno::INVAL) => "nom refusé par ce disque (interdits : \\ : * ? \" < > |)",
        Some(Errno::EXIST) => "un nom identique, aux majuscules près, existe déjà sur ce disque",
        Some(Errno::PERM) => "lien ou droits refusés par ce disque",
        Some(Errno::ACCESS) => "accès refusé",
        Some(Errno::IO) => "erreur de lecture ou d'écriture (disque débranché ?)",
        Some(Errno::NODEV) => "disque débranché",
        Some(Errno::NXIO) => "ce n'est pas un vrai fichier",
        Some(Errno::ROFS) => "disque en lecture seule",
        Some(Errno::NOENT) => "disparu entre-temps (disque débranché ?)",
        Some(Errno::NAMETOOLONG) => "nom trop long pour ce disque",
        Some(Errno::BUSY) => "un disque est ouvert dedans",
        Some(Errno::NOTEMPTY) => "un élément vient d'y être ajouté",
        _ => return e.to_string(),
    }
    .into()
}

/// Le disque ne prendra plus rien : inutile d'essayer la suite.
fn sans_espoir(e: &io::Error) -> bool {
    matches!(errno(e), Some(Errno::NOSPC | Errno::DQUOT | Errno::NODEV | Errno::ROFS))
}

// -------------------------------------------------------------------- noms

/// « archive.tar.gz » → (« archive.tar », « .gz ») ; « .bashrc » n'a pas d'extension
pub fn extension(nom: &[u8]) -> (&[u8], &[u8]) {
    let debut = nom.iter().take_while(|o| **o == b'.').count();
    match nom[debut..].iter().rposition(|o| *o == b'.') {
        Some(i) => nom.split_at(debut + i),
        None => (nom, &[]),
    }
}

/// Au plus `max` octets, sans couper un caractère en deux
pub fn raccourcir(nom: &[u8], max: usize) -> &[u8] {
    if nom.len() <= max {
        return nom;
    }
    let mut n = max;
    while n > 0 && nom[n] & 0xC0 == 0x80 && max - n < 4 {
        n -= 1;
    }
    &nom[..n]
}

fn numerote(nom: &OsStr, n: u32) -> OsString {
    let (tronc, ext) = extension(nom.as_bytes());
    let suite = format!(" ({n})");
    let ext = raccourcir(ext, 100);
    let mut v = raccourcir(tronc, 255 - suite.len() - ext.len()).to_vec();
    v.extend(suite.bytes());
    v.extend(ext);
    OsString::from_vec(v)
}

/// « rapport.pdf », ou « rapport (2).pdf » si le nom est pris
pub fn nom_libre(dossier: &Path, nom: &OsStr) -> PathBuf {
    let p = dossier.join(nom);
    if !a::existe(&p) {
        return p;
    }
    (2..).map(|n| dossier.join(numerote(nom, n))).find(|p| !a::existe(p)).expect("un nom libre")
}

pub fn verifier_nom(nom: &str) -> Result<&str, Refus> {
    let nom = nom.trim();
    if nom.is_empty() || nom == "." || nom == ".." || nom.contains(['/', '\0']) {
        return refuser("Nom impossible : pas de « / », et pas vide");
    }
    if nom.len() > 255 {
        return refuser("Nom trop long");
    }
    Ok(nom)
}

pub fn nouveau_dossier(parent: &Path, nom: &str) -> Result<PathBuf, Refus> {
    let nom = verifier_nom(nom)?;
    let p = parent.join(nom);
    match a::dossier(&p, 0o777) {
        Err(e) if errno(&e) == Some(Errno::EXIST) => refuser(format!("« {} » existe déjà", visible(nom))),
        r => Ok(r.map(|_| p)?),
    }
}

/// Le même fichier sous deux noms qui ne diffèrent que par les majuscules : une clé qui ne les distingue pas
fn meme_a_la_casse_pres(a: &Path, b: &Path) -> bool {
    let id = |p: &Path| p.metadata().ok().map(|m| (m.dev(), m.ino()));
    let cle = |p: &Path| crate::noms::cle(p.file_name().unwrap_or_default());
    cle(a) == cle(b) && id(a).is_some() && id(a) == id(b)
}

pub fn renommer(p: &Path, nom: &str) -> Result<PathBuf, Refus> {
    let nom = verifier_nom(nom)?;
    let vers = p.with_file_name(nom);
    if vers == p {
        return Ok(vers);
    }
    match a::renommer(p, &vers) {
        Err(e) if errno(&e) == Some(Errno::EXIST) => {
            // sur un disque ordinaire, deux noms d'un même fichier (lien physique) restent deux noms
            if !meme_a_la_casse_pres(p, &vers) || noms_distincts(p, &vers) {
                return refuser(format!("« {} » existe déjà", visible(nom)));
            }
            a::renommer_casse(p, &vers)?;
        }
        r => r?,
    }
    Ok(vers)
}

/// Les deux noms sont tous deux dans le dossier, tels quels.
fn noms_distincts(a: &Path, b: &Path) -> bool {
    let Some(d) = a.parent().and_then(|d| std::fs::read_dir(d).ok()) else { return true };
    let v: Vec<OsString> = d.flatten().map(|e| e.file_name()).collect();
    [a, b].iter().all(|p| p.file_name().is_some_and(|n| v.iter().any(|x| x == n)))
}

// -------------------------------------------------------------------- effacer

/// De quoi savoir si un original a changé depuis sa copie
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Empreinte {
    Dossier,
    Autre(FileType, u64, i64, i64),
}

fn empreinte_de(s: &rustix::fs::Stat) -> Empreinte {
    match FileType::from_raw_mode(s.st_mode) {
        FileType::Directory => Empreinte::Dossier,
        t => Empreinte::Autre(t, s.st_size as u64, s.st_mtime as i64, s.st_mtime_nsec as i64),
    }
}

fn empreinte(p: &Path) -> io::Result<Empreinte> {
    Ok(empreinte_de(&rustix::fs::lstat(p)?))
}

enum Quoi<'a> {
    /// Tout, même un dossier en lecture seule qu'il faut d'abord ouvrir
    Tout,
    /// Seulement ce qui a été copié et n'a pas bougé depuis
    Copie(&'a HashMap<PathBuf, Empreinte>),
}

/// Racine d'un autre disque monté là. Un sous-volume btrfs n'en est pas un.
fn autre_disque(d: BorrowedFd, nom: &CStr) -> bool {
    let s = rustix::fs::statx(d, nom, AtFlags::SYMLINK_NOFOLLOW | AtFlags::NO_AUTOMOUNT, StatxFlags::BASIC_STATS);
    s.is_ok_and(|s| s.stx_attributes.contains(StatxAttributes::MOUNT_ROOT))
}

/// Un dossier qu'on n'a pas le droit de lire : ses droits changent par une poignée, jamais à travers un lien.
fn ouvrir_de_force(d: BorrowedFd, nom: &CStr) -> io::Result<OwnedFd> {
    let o = rustix::fs::openat(d, nom, OFlags::PATH | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC, Mode::empty())?;
    let ici = format!("/proc/self/fd/{}", std::os::fd::AsRawFd::as_raw_fd(&o));
    rustix::fs::chmod(ici.as_str(), Mode::RWXU)?;
    a::ouvrir_dossier(d, nom)
}

/// `dehors` : `d` est le dossier où se trouve ce qu'on efface, pas un dossier qu'on efface ; ses droits ne changent jamais.
fn effacer_dans(d: BorrowedFd, nom: &CStr, p: &Path, quoi: &Quoi, dehors: bool) -> io::Result<()> {
    let s = match rustix::fs::statat(d, nom, AtFlags::SYMLINK_NOFOLLOW) {
        Err(Errno::NOENT) => return Ok(()),
        s => s?,
    };
    if let Quoi::Copie(vus) = quoi
        && vus.get(p) != Some(&empreinte_de(&s))
    {
        return Err(io::Error::other("un élément a changé"));
    }
    let est_dossier = FileType::from_raw_mode(s.st_mode) == FileType::Directory;
    if est_dossier {
        if autre_disque(d, nom) {
            return Err(Errno::BUSY.into());
        }
        let refuse = |e: &io::Error| matches!(errno(e), Some(Errno::ACCESS | Errno::PERM)) && matches!(quoi, Quoi::Tout);
        let sous = match a::ouvrir_dossier(d, nom) {
            Err(e) if refuse(&e) => ouvrir_de_force(d, nom)?,
            r => r?,
        };
        // les noms d'abord : on n'efface pas pendant la lecture
        let noms: Vec<_> = rustix::fs::Dir::read_from(&sous)?.map(|e| e.map(|e| e.file_name().to_owned())).collect::<Result<_, _>>()?;
        for n in noms.iter().filter(|n| !matches!(n.to_bytes(), b"." | b"..")) {
            effacer_dans(sous.as_fd(), n, &p.join(OsStr::from_bytes(n.to_bytes())), quoi, false)?;
        }
    }
    match a::retirer(d, nom, est_dossier, p) {
        Err(e) if !dehors && matches!(errno(&e), Some(Errno::ACCESS | Errno::PERM)) && matches!(quoi, Quoi::Tout) => {
            let _ = rustix::fs::fchmod(d, Mode::RWXU);
            a::retirer(d, nom, est_dossier, p)
        }
        r => r,
    }
}

fn effacer(p: &Path, quoi: &Quoi) -> io::Result<()> {
    let (Some(parent), Some(nom)) = (p.parent(), p.file_name()) else { return Err(Errno::INVAL.into()) };
    let d = ouvrir_lieu(parent)?;
    effacer_dans(d.as_fd(), &std::ffi::CString::new(nom.as_bytes())?, p, quoi, true)
}

fn ouvrir_lieu(p: &Path) -> io::Result<OwnedFd> {
    Ok(rustix::fs::open(p, OFlags::RDONLY | OFlags::DIRECTORY | OFlags::CLOEXEC, Mode::empty())?)
}

/// Supprime pour de bon : seulement ce qui est dans une corbeille, et les copies provisoires.
pub fn supprimer(p: &Path) -> io::Result<()> {
    effacer(p, &Quoi::Tout)
}

// -------------------------------------------------------------------- copier

const PROVISOIRE: &str = ".smoky-copie-";

/// `.smoky-copie-` et huit chiffres hexadécimaux, puis « - » ou rien
fn est_provisoire(nom: &OsStr) -> bool {
    let Some(r) = nom.as_bytes().strip_prefix(PROVISOIRE.as_bytes()) else { return false };
    r.len() >= 8 && r[..8].iter().all(|o| matches!(o, b'0'..=b'9' | b'a'..=b'f')) && matches!(r.get(8), None | Some(b'-'))
}

/// Verrou rendu exprès : un programme lancé au même instant hérite du dossier ouvert, et le garderait pris après sa fermeture ici.
struct Reserve(OwnedFd);

impl Drop for Reserve {
    fn drop(&mut self) {
        let _ = rustix::fs::flock(&self.0, FlockOperation::Unlock);
    }
}

/// Ouvre `dest` pour la durée d'une copie. Si aucune autre copie n'y est en cours (verrou), retire les copies provisoires
/// qu'une coupure y a laissées : jamais renommées, elles n'ont jamais remplacé un original.
fn reserver(dest: &Path) -> io::Result<Reserve> {
    let fd = ouvrir_lieu(dest)?;
    if rustix::fs::flock(&fd, FlockOperation::NonBlockingLockExclusive).is_ok() {
        for e in std::fs::read_dir(dest).into_iter().flatten().flatten() {
            if est_provisoire(&e.file_name()) {
                let _ = supprimer(&e.path());
            }
        }
    }
    // une autre fenêtre nettoie ici : un instant (5 s au plus)
    for _ in 0..50 {
        match rustix::fs::flock(&fd, FlockOperation::NonBlockingLockShared) {
            Err(Errno::WOULDBLOCK) => std::thread::sleep(Duration::from_millis(100)),
            _ => break, // pris, ou partage réseau sans verrou : rien n'y sera nettoyé
        }
    }
    Ok(Reserve(fd))
}

#[derive(Default)]
struct Suivi {
    /// Ce qui est copié, avec son empreinte d'avant
    vus: HashMap<PathBuf, Empreinte>,
    /// Fichiers copiés (original, copie), à relire avant d'effacer
    fichiers: Vec<(PathBuf, PathBuf)>,
    /// Éléments refusés, et pourquoi
    rates: Vec<(OsString, String)>,
}

fn copier_element(s: &Path, d: &Path, suivi: &mut Suivi) -> io::Result<()> {
    let avant = empreinte(s)?;
    match avant {
        Empreinte::Dossier => {
            let noms: Vec<OsString> = std::fs::read_dir(s)?.map(|e| e.map(|e| e.file_name())).collect::<Result<_, _>>()?;
            a::dossier(d, 0o700)?; // déjà là (« TD » et « td » sur une clé) : refusé, jamais fusionné
            for nom in noms {
                match copier_element(&s.join(&nom), &d.join(&nom), suivi) {
                    Err(e) if sans_espoir(&e) => return Err(e),
                    Err(e) => suivi.rates.push((nom, raison(&e))),
                    Ok(()) => {}
                }
            }
        }
        Empreinte::Autre(FileType::Symlink, ..) => a::lien(&std::fs::read_link(s)?, d)?,
        Empreinte::Autre(FileType::RegularFile, ..) => {
            let de = a::lire(s)?;
            let vers = a::creer(d)?;
            if let Err(e) = verser(de, vers, d) {
                let _ = supprimer(d); // jamais un fichier tronqué
                return Err(e);
            }
            suivi.fichiers.push((s.into(), d.into()));
        }
        Empreinte::Autre(..) => return Err(Errno::NXIO.into()),
    }
    suivi.vus.insert(s.into(), avant);
    copier_attributs(s, d);
    Ok(())
}

const MORCEAU: usize = 64 << 20;

fn verser(mut de: File, mut vers: File, d: &Path) -> io::Result<()> {
    // btrfs : la copie partage les octets de l'original, instantanée et sans place en plus
    if rustix::fs::ioctl_ficlone(&vers, &de).is_ok() {
        return Ok(());
    }
    let mut fait = false;
    while let Some(n) = a::verser(&de, &vers, MORCEAU, d)? {
        match n {
            0 if fait => return Ok(()),
            0 => break, // vide, ou fichier dont le noyau ne connaît pas la taille
            _ => fait = true,
        }
    }
    // la lecture reprend où le noyau s'est arrêté : les deux positions avancent ensemble
    let mut tampon = vec![0; 1 << 20];
    loop {
        match de.read(&mut tampon) {
            Ok(0) => return Ok(()),
            Ok(n) => a::ecrire(&mut vers, &tampon[..n], d)?,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => {}
            Err(e) => return Err(e),
        }
    }
}

/// Dates, droits et attributs. Refusés par une clé ou un partage réseau : sans gravité, le contenu est là.
fn copier_attributs(s: &Path, d: &Path) {
    let Ok(m) = rustix::fs::lstat(s) else { return };
    let lien = FileType::from_raw_mode(m.st_mode) == FileType::Symlink;
    let mut noms = vec![0u8; 64 << 10];
    let n = rustix::fs::llistxattr(s, &mut noms[..]).unwrap_or(0);
    for nom in noms[..n].split(|o| *o == 0).filter(|n| !n.is_empty() && !n.starts_with(b"security.")) {
        let mut v = vec![0u8; 64 << 10];
        if let Ok(n) = rustix::fs::lgetxattr(s, nom, &mut v[..]) {
            let _ = rustix::fs::lsetxattr(d, nom, &v[..n], rustix::fs::XattrFlags::empty());
        }
    }
    if !lien {
        let _ = rustix::fs::chmod(d, Mode::from_raw_mode(m.st_mode));
    }
    let t = |s: i64, n: i64| Timespec { tv_sec: s, tv_nsec: n as _ };
    let dates = Timestamps { last_access: t(m.st_atime as i64, m.st_atime_nsec as i64), last_modification: t(m.st_mtime as i64, m.st_mtime_nsec as i64) };
    let _ = rustix::fs::utimensat(rustix::fs::CWD, d, &dates, AtFlags::SYMLINK_NOFOLLOW);
}

/// Relit la copie sur le disque, pas en mémoire, et la compare à l'original.
fn identiques(s: &Path, d: &Path) -> io::Result<bool> {
    let (mut s, mut d) = (a::lire(s)?, a::lire(d)?);
    let _ = rustix::fs::fadvise(&d, 0, None, rustix::fs::Advice::DontNeed);
    let (mut x, mut y) = (vec![0; 1 << 20], vec![0; 1 << 20]);
    loop {
        let n = lire_plein(&mut s, &mut x)?;
        if n != lire_plein(&mut d, &mut y)? || x[..n] != y[..n] {
            return Ok(false);
        }
        if n < x.len() {
            return Ok(true);
        }
    }
}

fn lire_plein(f: &mut File, t: &mut [u8]) -> io::Result<usize> {
    let mut n = 0;
    while n < t.len() {
        match f.read(&mut t[n..]) {
            Ok(0) => break,
            Ok(k) => n += k,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => {}
            Err(e) => return Err(e),
        }
    }
    Ok(n)
}

struct Copie {
    chemin: PathBuf,
    suivi: Suivi,
}

/// Donne à `p` le premier nom libre de `dest`. Pris à l'instant par une autre appli : le suivant.
fn nommer(p: &Path, dest: &Path, nom: &OsStr) -> io::Result<PathBuf> {
    let mut essais = 0;
    loop {
        let vers = nom_libre(dest, nom);
        match a::renommer(p, &vers) {
            Err(e) if errno(&e) == Some(Errno::EXIST) && essais < 100 => essais += 1,
            r => return r.map(|_| vers),
        }
    }
}

fn hasard() -> String {
    use std::hash::{BuildHasher, Hasher};
    let h = std::collections::hash_map::RandomState::new().build_hasher().finish();
    format!("{:08x}", h as u32)
}

fn copier_sous(src: &Path, dest: &Path, nom: &OsStr, deplace: bool) -> io::Result<Copie> {
    let fd = reserver(dest)?;
    // le vrai nom est dans le provisoire : un nom refusé par le disque l'est tout de suite, pas après 4 Go
    let mut provisoire = OsString::from(format!("{PROVISOIRE}{}-", hasard()));
    provisoire.push(OsStr::from_bytes(raccourcir(nom.as_bytes(), 200)));
    let tmp = dest.join(provisoire);
    let mut suivi = Suivi::default();
    let r = (|| {
        let durable = deplace || rustix::fs::lstat(src)?.st_dev != rustix::fs::fstat(&fd.0)?.st_dev;
        copier_element(src, &tmp, &mut suivi)?;
        if durable {
            a::tout_ecrire(&fd.0, dest)?;
        }
        if deplace && suivi.rates.is_empty() {
            for (s, d) in &suivi.fichiers {
                // un original modifié entre-temps est vu, et gardé, plus loin
                if !identiques(s, d)? && empreinte(s).ok().as_ref() == suivi.vus.get(s) {
                    return Err(io::Error::other("la copie relue n'est pas identique (disque abîmé ?)"));
                }
            }
        }
        Ok((nommer(&tmp, dest, nom)?, durable))
    })();
    match r {
        Err(e) => {
            let _ = supprimer(&tmp);
            Err(e)
        }
        Ok((chemin, durable)) => {
            if durable {
                a::tout_ecrire(&fd.0, dest)?;
            }
            Ok(Copie { chemin, suivi })
        }
    }
}

fn nom_de(p: &Path) -> String {
    visible(p.file_name().unwrap_or(p.as_os_str()))
}

fn dire_rates(src: &Path, rates: &[(OsString, String)], suite: &str) -> Refus {
    let n = rates.len();
    let nom: String = visible(&rates[0].0).chars().take(40).collect();
    let (s, etc) = if n > 1 { ("s", "…") } else { ("", "") };
    Refus(format!("« {} » copié sauf {n} élément{s} ({nom}{etc}) : {}{suite}", nom_de(src), rates[0].1))
}

/// Rien n'a été ajouté ni modifié dans l'original depuis sa copie.
fn intact(p: &Path, vus: &HashMap<PathBuf, Empreinte>) -> bool {
    let e = match empreinte(p) {
        Err(e) => return e.kind() == io::ErrorKind::NotFound, // retiré entre-temps : il est dans la copie
        Ok(e) => e,
    };
    if vus.get(p) != Some(&e) {
        return false;
    }
    e != Empreinte::Dossier || std::fs::read_dir(p).is_ok_and(|d| d.into_iter().all(|e| e.is_ok_and(|e| intact(&e.path(), vus))))
}

pub enum Echec {
    Disque(io::Error),
    Dit(Refus),
}

impl From<io::Error> for Echec {
    fn from(e: io::Error) -> Self {
        Echec::Disque(e)
    }
}

/// Renomme, ou, d'un disque à l'autre, copie puis efface l'original. `impose` : ce nom précis, réservé d'avance (corbeille).
pub fn deplacer(src: &Path, dest: &Path, nom: &OsStr, impose: bool) -> Result<PathBuf, Echec> {
    let vers = dest.join(nom);
    match if impose { a::renommer(src, &vers).map(|_| vers.clone()) } else { nommer(src, dest, nom) } {
        Err(e) if errno(&e) == Some(Errno::XDEV) => {}
        r => return Ok(r?),
    }
    let mut c = copier_sous(src, dest, nom, true)?;
    let nom_src = nom_de(src);
    if !c.suivi.rates.is_empty() {
        return Err(Echec::Dit(dire_rates(src, &c.suivi.rates, " ; l'original est gardé")));
    }
    if impose && c.chemin != vers {
        a::renommer(&c.chemin, &vers)?;
        c.chemin = vers;
    }
    if !intact(src, &c.suivi.vus) {
        return Err(Echec::Dit(Refus(format!("« {nom_src} » a changé pendant la copie : la copie est faite et l'original est gardé"))));
    }
    if effacer(src, &Quoi::Copie(&c.suivi.vus)).is_err() {
        return Err(Echec::Dit(Refus(format!("« {nom_src} » est copié, mais l'original n'a pas pu être supprimé"))));
    }
    Ok(c.chemin)
}

fn reel(p: &Path) -> PathBuf {
    p.canonicalize().unwrap_or_else(|_| p.into())
}

/// `p` est `dossier`, ou quelque part dedans, liens suivis.
pub fn dedans(p: &Path, dossier: &Path) -> bool {
    reel(p).starts_with(reel(dossier))
}

/// Ce qu'une copie ou un déplacement a donné : les éléments arrivés, et l'erreur s'il y en a une (les précédents sont faits).
#[derive(Debug, Default)]
pub struct Bilan {
    pub arrives: Vec<PathBuf>,
    pub erreur: Option<Refus>,
}

/// Copie ou déplace dans `dest`. S'arrête à la première erreur ; un dossier copié sauf quelques éléments n'en est pas une,
/// c'est dit à la fin.
pub fn transferer(chemins: &[PathBuf], dest: &Path, deplace: bool) -> Bilan {
    let mut b = Bilan::default();
    let mut avis = None;
    for src in chemins {
        match un(src, dest, deplace, &mut avis) {
            Ok(p) => b.arrives.push(p),
            Err(e) => {
                b.erreur = Some(e);
                return b;
            }
        }
    }
    b.erreur = avis;
    b
}

fn un(src: &Path, dest: &Path, deplace: bool, avis: &mut Option<Refus>) -> Result<PathBuf, Refus> {
    let vu = nom_de(src);
    let Some(nom) = src.file_name().filter(|_| a::existe(src)) else { return refuser(format!("« {vu} » n'existe plus")) };
    if src.is_dir() && dedans(dest, src) {
        return refuser(format!("Impossible de mettre « {vu} » dans lui-même"));
    }
    let r = if deplace {
        if src.parent().is_some_and(|p| reel(p) == reel(dest)) {
            return Ok(src.into()); // déjà là
        }
        deplacer(src, dest, nom, false)
    } else {
        copier_sous(src, dest, nom, false).map_err(Echec::from).map(|c| {
            if !c.suivi.rates.is_empty() && avis.is_none() {
                *avis = Some(dire_rates(src, &c.suivi.rates, ""));
            }
            c.chemin
        })
    };
    r.map_err(|e| match e {
        Echec::Dit(r) => r,
        Echec::Disque(e) => Refus(format!("« {vu} » n'a pas été {} : {}", if deplace { "déplacé" } else { "copié" }, raison(&e))),
    })
}

#[cfg(test)]
mod tests;
