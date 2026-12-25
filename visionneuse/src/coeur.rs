//! Sans fenêtre : le dossier parcouru, la page où on en était, la corbeille, les textes. Mêmes fichiers et mêmes textes que l'ancienne
//! version en Python (tests/coeur.rs).

use serde_json::{Map, Value, json};
use std::ffi::{OsStr, OsString};
use std::fs;
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

const IMAGES: [&str; 11] = ["png", "jpg", "jpeg", "webp", "gif", "bmp", "svg", "tif", "tiff", "avif", "heic"];

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Genre {
    Photo,
    Pdf,
}

pub fn genre(p: &Path) -> Option<Genre> {
    match crate::atelier::extension(p).as_str() {
        "pdf" => Some(Genre::Pdf),
        e if IMAGES.contains(&e) => Some(Genre::Photo),
        _ => None,
    }
}

/// Un chemin, ou une adresse « file:// » donnée par une autre appli
pub fn chemin(argument: &OsStr) -> PathBuf {
    let o = argument.as_bytes();
    let p = match o.strip_prefix(b"file://") {
        Some(r) => PathBuf::from(OsString::from_vec(decoder(&r[r.iter().position(|c| *c == b'/').unwrap_or(0)..]))),
        None => PathBuf::from(argument),
    };
    p.canonicalize().unwrap_or(p)
}

fn decoder(o: &[u8]) -> Vec<u8> {
    let mut r = Vec::with_capacity(o.len());
    let mut i = 0;
    while i < o.len() {
        let code = (o[i] == b'%').then(|| o.get(i + 1..i + 3).and_then(|h| u8::from_str_radix(std::str::from_utf8(h).ok()?, 16).ok())).flatten();
        r.push(code.unwrap_or(o[i]));
        i += if code.is_some() { 3 } else { 1 };
    }
    r
}

pub fn nom(p: &Path) -> String {
    p.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()
}

/// Les photos et PDF du dossier, dans l'ordre des noms
pub fn voisins(p: &Path) -> Vec<PathBuf> {
    let Some(Ok(d)) = p.parent().map(fs::read_dir) else { return vec![p.into()] };
    let mut v: Vec<PathBuf> = d.flatten().map(|f| f.path()).filter(|f| genre(f).is_some() && f.is_file()).collect();
    v.sort_by_cached_key(|f| nom(f).to_lowercase());
    v
}

pub fn taille_lisible(n: u64) -> String {
    let mut t = n as f64;
    for u in ["o", "Ko", "Mo", "Go"] {
        if t < 1024.0 || u == "Go" {
            return if u == "o" { format!("{t:.0} o") } else { format!("{t:.1} {u}").replace('.', ",") };
        }
        t /= 1024.0;
    }
    String::new()
}

// ------------------------------------------------------------------ où on en était

const CLES_MAX: usize = 200;
const OCTETS_MAX: usize = 512 * 1024;

/// Page et hauteur dans la page de chaque PDF lu (~/.local/state/smoky, jamais dans le PDF). Même fichier que l'ancienne version ;
/// absent, abîmé ou trop gros, il est ignoré puis refait.
pub struct Positions {
    fichier: PathBuf,
    notees: Vec<(String, Value)>,
}

impl Positions {
    pub fn nouvelles() -> Self {
        let base = std::env::var_os("XDG_STATE_HOME").filter(|d| !d.is_empty()).map(PathBuf::from);
        let base = base.unwrap_or_else(|| PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join(".local/state"));
        Self::dans(base.join("smoky/visionneuse-positions.json"))
    }

    pub fn dans(fichier: PathBuf) -> Self {
        Positions { fichier, notees: Vec::new() }
    }

    fn tout(&self) -> Map<String, Value> {
        use std::io::Read;
        let mut o = Vec::new();
        let lu = fs::File::open(&self.fichier).and_then(|f| f.take(OCTETS_MAX as u64 + 1).read_to_end(&mut o));
        if lu.is_err() || o.len() > OCTETS_MAX {
            return Map::new();
        }
        match serde_json::from_slice::<Value>(&o).ok().and_then(|mut v| v.get_mut("positions").map(Value::take)) {
            Some(Value::Object(m)) => m.into_iter().filter(|(_, v)| v.is_object()).collect(),
            _ => Map::new(),
        }
    }

    /// Page (depuis 0) et hauteur dans la page. PDF remplacé par un plus court : le haut de sa dernière page.
    pub fn lire(&self, p: &Path, pages: usize) -> Option<(usize, f64)> {
        let cle = p.to_string_lossy();
        let note = self.notees.iter().find(|(c, _)| *c == cle).map(|(_, v)| v.clone());
        let v = note.or_else(|| self.tout().remove(cle.as_ref()))?;
        let page = v.get("page")?.as_u64()? as usize;
        let y = v.get("y")?.as_f64().filter(|y| (-1.0..=1.0).contains(y))?;
        (pages > 0).then(|| if page < pages { (page, y) } else { (pages - 1, 0.0) })
    }

    /// En mémoire. Un PDF seulement ouvert, resté au début, n'est pas retenu.
    pub fn noter(&mut self, p: &Path, page: usize, y: f64) {
        if page == 0 && y <= 0.01 && self.lire(p, 1).is_none() {
            return;
        }
        let cle = p.to_string_lossy().into_owned();
        let v = json!({"page": page, "y": (y.clamp(-1.0, 1.0) * 1e4).round() / 1e4});
        if self.notees.is_empty() && self.tout().iter().next_back().is_some_and(|(c, d)| *c == cle && *d == v) {
            return;
        }
        self.notees.retain(|(c, _)| *c != cle);
        self.notees.push((cle, v));
    }

    /// Rien de neuf : rien n'est écrit. Le fichier est relu d'abord : une autre fenêtre a pu noter ses propres PDF.
    pub fn enregistrer(&mut self) {
        if self.notees.is_empty() {
            return;
        }
        let mut tout: Vec<(String, Value)> = self.tout().into_iter().filter(|(c, _)| !self.notees.iter().any(|(n, _)| n == c)).collect();
        tout.extend(self.notees.iter().cloned());
        tout.drain(..tout.len().saturating_sub(CLES_MAX));
        loop {
            let m: Map<String, Value> = tout.iter().cloned().collect();
            let texte = json!({"format": 1, "positions": m}).to_string();
            if texte.len() <= OCTETS_MAX {
                if smoky_socle::fichiers::ecrire_prive(&self.fichier, texte.as_bytes()).is_ok() {
                    self.notees.clear(); // disque plein : on retentera à la prochaine
                }
                return;
            }
            tout.drain(..tout.len() / 2 + 1); // chemins démesurés
        }
    }
}

// ------------------------------------------------------------------ corbeille

/// Met le fichier à la corbeille freedesktop, d'où toutes les applis savent le remettre à sa place : celle du compte s'il est sur le
/// même disque, sinon « .Trash-<compte> » à la racine de sa clé. Il n'est jamais copié ni effacé, seulement déplacé.
pub fn jeter(p: &Path) -> Result<PathBuf, String> {
    let n = nom(p);
    let m = p.symlink_metadata().map_err(|_| format!("« {n} » n'existe plus"))?;
    let (base, racine) = corbeille(p, m.dev())?;
    let clair = |e: std::io::Error| format!("la corbeille refuse « {n} » ({e})");
    for d in ["files", "info"] {
        dossier_prive(&base.join(d)).map_err(clair)?;
    }
    let nom_entier = p.file_name().ok_or("fichier sans nom")?.as_bytes();
    let coupe = nom_entier.iter().rposition(|c| *c == b'.').filter(|i| *i > 0).unwrap_or(nom_entier.len());
    let (mut tige, ext) = (nom_entier[..coupe].to_vec(), &nom_entier[coupe..]);
    while tige.len() + ext.len() > 235 && tige.len() > 1 {
        // « .123.trashinfo » doit tenir en 255 octets, sans couper une lettre accentuée ; le vrai nom est dans Path=
        let fin = tige.iter().rposition(|c| c & 0xC0 != 0x80).unwrap_or(0);
        tige.truncate(fin.max(1));
    }
    let reel = p.parent().and_then(|d| d.canonicalize().ok()).unwrap_or_default().join(p.file_name().unwrap_or_default());
    let origine = racine.and_then(|r| reel.strip_prefix(r).ok().map(Path::to_path_buf)).unwrap_or(reel);
    let h = smoky_socle::temps::horodatage(); // 20261224-153000
    let date = format!("{}-{}-{}T{}:{}:{}", &h[..4], &h[4..6], &h[6..8], &h[9..11], &h[11..13], &h[13..15]);
    let texte = format!("[Trash Info]\nPath={}\nDeletionDate={date}\n", encoder(origine.as_os_str().as_bytes()));
    for i in 1..10_000 {
        let mut candidat = tige.clone();
        if i > 1 {
            candidat.extend(format!(".{i}").bytes());
        }
        candidat.extend(ext);
        let cible = base.join("files").join(OsStr::from_bytes(&candidat));
        candidat.extend(b".trashinfo");
        let info = base.join("info").join(OsStr::from_bytes(&candidat));
        // le nom est réservé par sa fiche, créée si elle n'existe pas
        let mut f = match fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&info) {
            Ok(f) => f,
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(clair(e)),
        };
        if cible.symlink_metadata().is_ok() {
            let _ = fs::remove_file(&info);
            continue;
        }
        return match std::io::Write::write_all(&mut f, texte.as_bytes()).and_then(|()| fs::rename(p, &cible)) {
            Ok(()) => Ok(cible),
            Err(e) => {
                let _ = fs::remove_file(&info);
                Err(clair(e))
            }
        };
    }
    Err(format!("la corbeille contient déjà trop de « {n} »"))
}

fn dossier_prive(d: &Path) -> std::io::Result<()> {
    fs::DirBuilder::new().recursive(true).mode(0o700).create(d)
}

/// La corbeille, et la racine de son disque si ce n'est pas celle du compte
fn corbeille(p: &Path, disque: u64) -> Result<(PathBuf, Option<PathBuf>), String> {
    let donnees = std::env::var_os("XDG_DATA_HOME").filter(|d| !d.is_empty()).map(PathBuf::from);
    let donnees = donnees.unwrap_or_else(|| PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join(".local/share"));
    let compte = donnees.join("Trash");
    let clair = |e: std::io::Error| format!("corbeille indisponible ({e})");
    dossier_prive(&compte).map_err(clair)?;
    if compte.metadata().map_err(clair)?.dev() == disque {
        return Ok((compte, None));
    }
    let mut racine = p.parent().and_then(|d| d.canonicalize().ok()).ok_or("dossier introuvable")?;
    while let Some(d) = racine.parent().filter(|d| d.metadata().is_ok_and(|m| m.dev() == disque)) {
        racine = d.into();
    }
    let b = racine.join(format!(".Trash-{}", rustix::process::getuid().as_raw()));
    if [b.clone(), b.join("files"), b.join("info")].iter().any(|d| d.is_symlink()) {
        return Err("la corbeille de ce disque mène ailleurs : rien n'a été supprimé".into());
    }
    Ok((b, Some(racine)))
}

fn encoder(o: &[u8]) -> String {
    use std::fmt::Write;
    let mut t = String::with_capacity(o.len());
    for c in o {
        if c.is_ascii_alphanumeric() || b"/_.-~".contains(c) {
            t.push(*c as char);
        } else {
            let _ = write!(t, "%{c:02X}");
        }
    }
    t
}
