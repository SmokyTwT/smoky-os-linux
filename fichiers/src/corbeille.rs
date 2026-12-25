//! La corbeille, au format freedesktop.org : ce qu'on y met se restaure aussi depuis Dolphin et l'ancienne appli, et l'inverse.

use crate::appels::{self, existe};
use crate::copie::{self, Echec, Refus, raccourcir, raison, refuser};
use crate::noms::{heure_locale, visible};
use smoky_socle::temps::maintenant;
use std::ffi::{OsStr, OsString};
use std::io;
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::os::unix::fs::{DirBuilderExt, MetadataExt};
use std::path::{Path, PathBuf};

pub fn uid() -> u32 {
    rustix::process::getuid().as_raw()
}

pub fn donnees() -> PathBuf {
    let d = std::env::var_os("XDG_DATA_HOME").filter(|d| !d.is_empty()).map(PathBuf::from);
    d.unwrap_or_else(|| PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join(".local/share"))
}

/// Dossier « files » de la corbeille du compte
pub fn du_compte() -> PathBuf {
    donnees().join("Trash/files")
}

pub(crate) fn nom_de_disque() -> String {
    format!(".Trash-{}", uid())
}

fn est_lien(p: &Path) -> bool {
    p.symlink_metadata().is_ok_and(|m| m.is_symlink())
}

fn creer(p: &Path) -> io::Result<()> {
    std::fs::DirBuilder::new().recursive(true).mode(0o700).create(p)
}

/// Racine du disque qui contient `p`
fn racine(p: &Path) -> io::Result<PathBuf> {
    let mut p = p.canonicalize()?;
    let dev = p.metadata()?.dev();
    while let Some(h) = p.parent().filter(|h| h.metadata().is_ok_and(|m| m.dev() == dev)) {
        p = h.into();
    }
    Ok(p)
}

const AILLEURS: &str = "La corbeille de ce disque mène ailleurs : rien n'a été supprimé";

/// Celle du compte si le fichier est sur le même disque, sinon `<racine du disque>/.Trash-<uid>`.
fn pour(src: &Path) -> Result<PathBuf, Echec> {
    let compte = donnees().join("Trash");
    creer(&compte)?;
    if src.symlink_metadata()?.dev() == compte.metadata()?.dev() {
        preparer(&compte)?;
        return Ok(compte);
    }
    let base = racine(src.parent().unwrap_or(src))?.join(nom_de_disque());
    if [base.clone(), base.join("files"), base.join("info")].iter().any(|p| est_lien(p)) {
        return Err(Echec::Dit(Refus(AILLEURS.into())));
    }
    preparer(&base)?;
    Ok(base)
}

fn preparer(base: &Path) -> io::Result<()> {
    creer(&base.join("files"))?;
    creer(&base.join("info"))
}

/// Comme `urllib.parse.quote` : ce que lisent toutes les applis.
pub fn proteger(octets: &[u8]) -> String {
    let mut t = String::new();
    for o in octets {
        match o {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'_' | b'.' | b'-' | b'~' | b'/' => t.push(*o as char),
            _ => t += &format!("%{o:02X}"),
        }
    }
    t
}

pub fn lire_protege(t: &[u8]) -> OsString {
    let mut v = Vec::with_capacity(t.len());
    let mut i = 0;
    while i < t.len() {
        let hexa = |k: usize| t.get(k).and_then(|o| (*o as char).to_digit(16));
        if let (b'%', Some(a), Some(b)) = (t[i], hexa(i + 1), hexa(i + 2)) {
            v.push((a * 16 + b) as u8);
            i += 3;
        } else {
            v.push(t[i]);
            i += 1;
        }
    }
    OsString::from_vec(v)
}

fn fiche(base: &Path, nom: &OsStr) -> PathBuf {
    let mut n = nom.to_os_string();
    n.push(".trashinfo");
    base.join("info").join(n)
}

/// Met à la corbeille ; rend le chemin dans la corbeille.
pub fn jeter(src: &Path) -> Result<PathBuf, Refus> {
    let vu = visible(src.file_name().unwrap_or_default());
    let Some(nom) = src.file_name().filter(|_| existe(src)) else { return refuser(format!("« {vu} » n'existe plus")) };
    pour(src).and_then(|base| jeter_dans(src, nom, &base)).map_err(|e| match e {
        Echec::Dit(r) => r,
        Echec::Disque(e) => Refus(format!("« {vu} » n'a pas pu aller à la corbeille : {}", raison(&e))),
    })
}

fn jeter_dans(src: &Path, nom: &OsStr, base: &Path) -> Result<PathBuf, Echec> {
    // « .123.trashinfo » doit tenir en 255 octets ; le vrai nom est dans la fiche
    let (tronc, ext) = copie::extension(nom.as_bytes());
    let ext = raccourcir(ext, 100);
    let tronc = raccourcir(tronc, 235 - ext.len());
    let essai = |n: u32| {
        let milieu = if n == 1 { String::new() } else { format!(".{n}") };
        OsString::from_vec([tronc, milieu.as_bytes(), ext].concat())
    };
    // un nom libre dans files/ ET dans info/ : la fiche, créée en premier, réserve la place
    let (nom_ici, mut f) = (1..)
        .find_map(|n| {
            let ici = essai(n);
            let r = appels::creer(&fiche(base, &ici));
            match r {
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => None,
                Ok(_) if existe(&base.join("files").join(&ici)) => {
                    let _ = appels::effacer(&fiche(base, &ici));
                    None
                }
                r => Some(r.map(|f| (ici, f))),
            }
        })
        .expect("un nom libre")?;
    let r = (|| {
        let parent = src.parent().unwrap_or(src).canonicalize()?;
        // relatif à la racine du disque dans la corbeille d'un disque, absolu dans celle du compte
        let origine = match base.parent().filter(|_| base.file_name() == Some(OsStr::new(&nom_de_disque()))) {
            Some(haut) => parent.strip_prefix(haut.canonicalize()?).unwrap_or(&parent).join(nom),
            None => parent.join(nom),
        };
        let (j, m) = heure_locale(maintenant() as i64);
        let s = maintenant() % 60;
        let texte = format!("[Trash Info]\nPath={}\nDeletionDate={j}T{:02}:{:02}:{s:02}\n", proteger(origine.as_os_str().as_bytes()), m / 60, m % 60);
        appels::ecrire(&mut f, texte.as_bytes(), &fiche(base, &nom_ici))?;
        drop(f);
        copie::deplacer(src, &base.join("files"), &nom_ici, true)
    })();
    // une copie entière déjà là (d'un disque à l'autre) doit rester restaurable : elle garde sa fiche
    if r.is_err() && !existe(&base.join("files").join(&nom_ici)) {
        let _ = appels::effacer(&fiche(base, &nom_ici));
    }
    r
}

/// Remet à sa place d'origine, sans écraser. Une corbeille de clé, ou une fausse rangée dans un dossier, ne dépose rien hors
/// d'elle : seule celle du compte remet n'importe où.
pub fn restaurer(t: &Path) -> Result<PathBuf, Refus> {
    let inconnu = || Refus("Emplacement d'origine inconnu".into());
    let (base, nom) = t.parent().and_then(Path::parent).zip(t.file_name()).ok_or_else(inconnu)?;
    let info = fiche(base, nom);
    let texte = std::fs::read(&info).map_err(|_| inconnu())?;
    let origine = texte.split(|o| *o == b'\n').find_map(|l| l.strip_prefix(b"Path=")).ok_or_else(inconnu)?;
    let haut = base.parent().ok_or_else(inconnu)?;
    let origine = haut.join(lire_protege(origine.trim_ascii()));
    let (parent, nom) = origine.parent().zip(origine.file_name()).ok_or_else(inconnu)?;
    let du_compte = du_compte();
    let compte = du_compte.parent().and_then(|c| c.canonicalize().ok());
    if base.canonicalize().ok() != compte && !dessous(parent, haut) {
        return refuser("Emplacement d'origine hors de ce disque : copie l'élément où tu veux");
    }
    std::fs::create_dir_all(parent)?;
    let r = copie::deplacer(t, parent, nom, false).map_err(|e| match e {
        Echec::Dit(r) => r,
        Echec::Disque(e) => Refus::from(e),
    })?;
    let _ = appels::effacer(&info);
    Ok(r)
}

/// `p`, qui n'existe peut-être plus, est sous `haut` : ses « .. » et ses liens comptent.
fn dessous(p: &Path, haut: &Path) -> bool {
    let mut existant = p;
    let mut reste = vec![];
    while existant.symlink_metadata().is_err() {
        let (Some(h), Some(n)) = (existant.parent(), existant.file_name()) else { return false };
        reste.push(n);
        existant = h;
    }
    let (Ok(mut r), Ok(haut)) = (existant.canonicalize(), haut.canonicalize()) else { return false };
    r.extend(reste.iter().rev());
    r.starts_with(haut)
}

/// La corbeille (dossier « files ») où se trouve `p` : celle du compte ou celle d'une clé.
pub fn autour(p: &Path) -> Option<PathBuf> {
    let compte = du_compte();
    let reelle = compte.canonicalize().unwrap_or_else(|_| compte.clone());
    let de_disque = |q: &Path| q.ends_with(Path::new(&nom_de_disque()).join("files"));
    p.ancestors().find(|q| *q == compte || *q == reelle || de_disque(q)).map(Into::into)
}

/// Corbeille non vide d'une clé montée sur `montage`
pub fn du_disque(montage: &Path) -> Option<PathBuf> {
    let t = montage.join(nom_de_disque()).join("files");
    let pleine = || std::fs::read_dir(&t).is_ok_and(|mut d| d.next().is_some());
    (!est_lien(&t) && !est_lien(t.parent()?) && pleine()).then_some(t)
}

/// Supprime pour de bon le contenu d'une corbeille ; rend (supprimés, impossibles). Un élément qui résiste garde sa fiche,
/// donc son bouton Restaurer. Une fausse corbeille (lien vers des documents) est refusée.
pub fn vider(t: &Path) -> Result<(u64, u64), Refus> {
    let compte = du_compte();
    let du_compte = t == compte || compte.canonicalize().is_ok_and(|c| t == c);
    let base = t.parent().unwrap_or(t);
    if !du_compte && (est_lien(t) || est_lien(base)) {
        return refuser(AILLEURS);
    }
    let (mut n, mut rates) = (0, 0);
    for e in std::fs::read_dir(t).into_iter().flatten().flatten() {
        match copie::supprimer(&e.path()) {
            Ok(()) => n += 1,
            Err(_) => rates += 1,
        }
    }
    let info = base.join("info");
    if !est_lien(&info) {
        for e in std::fs::read_dir(&info).into_iter().flatten().flatten() {
            let nom = e.file_name();
            let nom = nom.as_bytes();
            let cible = t.join(OsStr::from_bytes(nom.strip_suffix(b".trashinfo").unwrap_or(nom)));
            if !existe(&cible) {
                let _ = appels::effacer(&e.path());
            }
        }
    }
    Ok((n, rates))
}

#[cfg(test)]
mod tests;
