//! Un document ouvert, vu de la fenêtre : un fil parle à l'atelier (atelier.rs), dans l'ordre de ce qui est voulu à l'écran, et
//! passe la main à poppler ou à libheif quand il le faut. Rien ici ne fait attendre la fenêtre.

use crate::atelier::{self, Entete, IMAGE, PDF, PHOTO, PROBLEME, REPLI};
use image::RgbImage;
use rustix::event::{PollFd, PollFlags, poll};
use std::ffi::OsString;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::time::{Duration, Instant};

/// Une page qui demande plus que cela n'est pas dessinée : fichier piégé, ou dessin démesuré
const PATIENCE: Duration = Duration::from_secs(20);
/// Ce qu'un outil peut écrire sur le disque : le cache des polices, au plus
const PETIT: u64 = 16 << 20;
const MANQUE: &str = "Ce PDF ne peut pas être affiché (protégé ou abîmé)";

/// Une image voulue
#[derive(Clone, Copy, PartialEq, Eq, Hash, Debug)]
pub enum Cle {
    /// Page entière, à cette largeur
    Page(u32, u32),
    /// Page, largeur de la page, x, y, largeur, hauteur
    Carreau(u32, u32, u32, u32, u32, u32),
    /// Largeur, hauteur
    Photo(u32, u32),
}

pub enum Nouvelle {
    Pdf(Vec<(f32, f32)>),
    Photo { l: u32, h: u32, vectoriel: bool },
    Probleme(String),
    /// `None` : impossible à dessiner
    Image(Cle, Option<RgbImage>),
}

#[derive(Default)]
struct Etat {
    voulues: Vec<Cle>,
    enfant: Option<Child>,
    fini: bool,
}

#[derive(Default)]
struct Partage {
    etat: Mutex<Etat>,
    signal: Condvar,
}

impl Partage {
    fn etat(&self) -> MutexGuard<'_, Etat> {
        self.etat.lock().unwrap_or_else(std::sync::PoisonError::into_inner)
    }
}

pub struct Document(Arc<Partage>);

impl Document {
    /// `dire` est appelé depuis le fil du document.
    pub fn ouvrir(chemin: &Path, fond: [u8; 3], dire: impl Fn(Nouvelle) + Send + 'static) -> Self {
        let partage = Arc::new(Partage::default());
        let mut f = Fil { partage: partage.clone(), chemin: chemin.into(), source: chemin.into(), fond, rapports: Vec::new(), poppler: false, dossier: None };
        std::thread::spawn(move || f.travailler(&dire));
        Document(partage)
    }

    /// Ce qu'il faut encore dessiner, le plus pressé d'abord ; remplace la demande précédente.
    pub fn vouloir(&self, cles: Vec<Cle>) {
        let mut e = self.0.etat();
        if e.voulues != cles {
            e.voulues = cles;
            self.0.signal.notify_one();
        }
    }
}

impl Drop for Document {
    fn drop(&mut self) {
        let mut e = self.0.etat();
        e.fini = true;
        if let Some(mut p) = e.enfant.take() {
            let _ = p.kill();
            let _ = p.wait();
        }
        self.0.signal.notify_one();
    }
}

struct Fil {
    partage: Arc<Partage>,
    chemin: PathBuf,
    /// Le fichier lu par l'atelier : une photo HEIC est d'abord convertie
    source: PathBuf,
    fond: [u8; 3],
    rapports: Vec<f64>,
    /// L'atelier n'ouvre pas ce PDF : poppler dessine tout
    poppler: bool,
    dossier: Option<PathBuf>,
}

impl Drop for Fil {
    fn drop(&mut self) {
        if let Some(d) = &self.dossier {
            let _ = std::fs::remove_dir_all(d);
        }
    }
}

struct Reponse(Entete, Vec<u8>);

impl Fil {
    fn travailler(&mut self, dire: &dyn Fn(Nouvelle)) {
        let ext = atelier::extension(&self.chemin);
        if ["heic", "avif"].contains(&ext.as_str())
            && let Err(p) = self.convertir(&ext)
        {
            return dire(Nouvelle::Probleme(p));
        }
        let debut = self.lancer();
        if self.partage.etat().fini {
            return;
        }
        match debut {
            Some(Reponse(e, o)) if e.quoi == PDF => {
                let n: Vec<f32> = o.chunks_exact(4).map(|n| f32::from_le_bytes([n[0], n[1], n[2], n[3]])).collect();
                let t: Vec<(f32, f32)> = n.chunks_exact(2).map(|t| (t[0], t[1])).collect();
                self.rapports = t.iter().map(|t| f64::from(t.1) / f64::from(t.0)).collect();
                dire(Nouvelle::Pdf(t));
            }
            Some(Reponse(e, _)) if e.quoi == PHOTO => dire(Nouvelle::Photo { l: e.a, h: e.b, vectoriel: ext == "svg" }),
            Some(Reponse(e, o)) if e.quoi == PROBLEME => return dire(Nouvelle::Probleme(String::from_utf8_lossy(&o).into())),
            _ if ext == "pdf" => {
                let infos = self.outil(PETIT, "pdfinfo", &["-l".into(), "9999".into(), self.chemin.clone().into()]);
                let t = atelier::tailles_poppler(&String::from_utf8_lossy(&infos.unwrap_or_default()));
                if t.is_empty() {
                    return dire(Nouvelle::Probleme(MANQUE.into()));
                }
                self.poppler = true;
                self.rapports = t.iter().map(|t| f64::from(t.1) / f64::from(t.0)).collect();
                dire(Nouvelle::Pdf(t));
            }
            _ => return dire(Nouvelle::Probleme(atelier::ILLISIBLE.into())),
        }
        loop {
            let cle = {
                let mut e = self.partage.etat();
                loop {
                    if e.fini {
                        return;
                    }
                    if !e.voulues.is_empty() {
                        break e.voulues.remove(0);
                    }
                    e = self.partage.signal.wait(e).unwrap_or_else(std::sync::PoisonError::into_inner);
                }
            };
            let image = self.dessiner(cle);
            if self.partage.etat().fini {
                return;
            }
            dire(Nouvelle::Image(cle, image));
        }
    }

    /// Démarre un atelier et lit sa première réponse.
    fn lancer(&mut self) -> Option<Reponse> {
        let p = Command::new(std::env::var_os("SMOKY_ATELIER").map_or_else(|| "/proc/self/exe".into(), PathBuf::from))
            .arg("--atelier")
            .arg(&self.source)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .ok()?;
        {
            let mut e = self.partage.etat();
            if let Some(mut ancien) = e.enfant.replace(p) {
                let _ = ancien.kill();
                let _ = ancien.wait();
            }
            if e.fini {
                return None;
            }
        }
        self.lire(PATIENCE)
    }

    fn lire(&self, patience: Duration) -> Option<Reponse> {
        let mut sortie = self.partage.etat().enfant.as_mut()?.stdout.take()?;
        let fin = Instant::now() + patience;
        let mut tete = [0; Entete::TAILLE];
        lire_exact(&mut sortie, &mut tete, fin)?;
        let e = Entete::lire(&tete);
        if e.octets as usize > 3 * atelier::PIXELS_MAX as usize + (1 << 20) {
            return None;
        }
        let mut suite = vec![0; e.octets as usize];
        lire_exact(&mut sortie, &mut suite, fin)?;
        if let Some(p) = self.partage.etat().enfant.as_mut() {
            p.stdout = Some(sortie);
        }
        Some(Reponse(e, suite))
    }

    fn demander(&self, ligne: &str) -> Option<Reponse> {
        let mut entree = self.partage.etat().enfant.as_mut()?.stdin.take()?;
        writeln!(entree, "{ligne}").ok()?;
        if let Some(p) = self.partage.etat().enfant.as_mut() {
            p.stdin = Some(entree);
        }
        self.lire(PATIENCE)
    }

    fn dessiner(&mut self, cle: Cle) -> Option<RgbImage> {
        let f = self.fond;
        let fond = format!("{:02x}{:02x}{:02x}", f[0], f[1], f[2]);
        // page, largeur de la page, zone
        let (p, large, z) = match cle {
            Cle::Photo(l, h) => return self.image(&format!("photo {l} {h} {fond}")).ok()?,
            Cle::Page(p, l) => {
                let (l, h) = atelier::taille_page(l, *self.rapports.get(p as usize)?);
                (p, l, [0, 0, l, h])
            }
            Cle::Carreau(p, large, x, y, l, h) => (p, large, [x, y, l, h]),
        };
        if !self.poppler {
            match self.image(&format!("page {p} {large} {} {} {} {}", z[0], z[1], z[2], z[3])) {
                Ok(i) => return i,
                Err(Repli) => {}
            }
        }
        let haut = (f64::from(large) * self.rapports.get(p as usize)?).round().max(1.0);
        let n = (p + 1).to_string();
        let mut a: Vec<OsString> = ["-f", &n, "-l", &n, "-cropbox", "-singlefile", "-scale-to-x"].map(OsString::from).into();
        a.extend([large.to_string().into(), "-scale-to-y".into(), haut.to_string().into()]);
        for (o, v) in ["-x", "-y", "-W", "-H"].into_iter().zip(z) {
            a.extend([o.into(), v.to_string().into()]);
        }
        a.push(self.chemin.clone().into());
        atelier::lire_ppm(&self.outil(PETIT, "pdftoppm", &a)?)
    }

    /// `Err` : à dessiner autrement. L'atelier qui meurt ou traîne est relancé pour la suite.
    fn image(&mut self, demande: &str) -> Result<Option<RgbImage>, Repli> {
        match self.demander(demande) {
            Some(Reponse(e, o)) if e.quoi == IMAGE => Ok(RgbImage::from_raw(e.a, e.b, o)),
            Some(Reponse(e, _)) if e.quoi == REPLI => Err(Repli),
            Some(_) => Ok(None),
            None => {
                if !self.partage.etat().fini {
                    self.lancer();
                }
                Err(Repli)
            }
        }
    }

    /// Une photo HEIC ou AVIF, que libheif sait lire, en une image ordinaire dans un dossier privé en mémoire.
    fn convertir(&mut self, ext: &str) -> Result<(), String> {
        let base = std::env::var_os("XDG_RUNTIME_DIR").map_or_else(std::env::temp_dir, PathBuf::from);
        let d = base.join(format!("smoky-visionneuse-{}-{:?}", std::process::id(), std::thread::current().id()));
        std::os::unix::fs::DirBuilderExt::mode(&mut std::fs::DirBuilder::new(), 0o700).create(&d).map_err(|e| e.to_string())?;
        self.dossier = Some(d.clone());
        let sortie = d.join(if ext == "heic" { "photo.jpg" } else { "photo.png" });
        let mut a: Vec<OsString> = if ext == "heic" { vec!["-q".into(), "96".into()] } else { Vec::new() };
        a.extend([self.chemin.clone().into(), sortie.into()]);
        let fait = self.outil(512 << 20, "heif-dec", &a);
        if fait.is_none() && !dans_le_path("heif-dec") {
            return Err(format!("Format {} non pris en charge sur ce système", ext.to_uppercase()));
        }
        // plusieurs images dans le fichier : photo-1.jpg, photo-2.jpg…
        let mut faits: Vec<PathBuf> = std::fs::read_dir(&d).map_err(|e| e.to_string())?.flatten().map(|f| f.path()).collect();
        faits.sort();
        self.source = faits.into_iter().next().ok_or(atelier::ILLISIBLE)?;
        Ok(())
    }

    /// La sortie d'un outil lancé dans les mêmes bornes ; `None` s'il échoue ou traîne.
    fn outil(&self, ecrire: u64, nom: &str, args: &[OsString]) -> Option<Vec<u8>> {
        let mut p = Command::new(std::env::var_os("SMOKY_ATELIER").map_or_else(|| "/proc/self/exe".into(), PathBuf::from))
            .args(["--outil", &ecrire.to_string(), nom])
            .args(args)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .ok()?;
        let mut sortie = p.stdout.take()?;
        let fin = Instant::now() + PATIENCE;
        let mut tout = Vec::new();
        let mut bout = vec![0; 1 << 16];
        let entier = loop {
            if self.partage.etat().fini || tout.len() > 4 * atelier::PIXELS_MAX as usize {
                break false;
            }
            match lire_un_peu(&mut sortie, &mut bout, fin) {
                Some(0) => break true,
                Some(n) => tout.extend_from_slice(&bout[..n]),
                None => break false,
            }
        };
        if !entier {
            let _ = p.kill();
        }
        (p.wait().is_ok_and(|c| c.success()) && entier).then_some(tout)
    }
}

struct Repli;

fn dans_le_path(nom: &str) -> bool {
    std::env::var_os("PATH").is_some_and(|p| std::env::split_paths(&p).any(|d| d.join(nom).is_file()))
}

fn lire_un_peu(s: &mut (impl Read + std::os::fd::AsFd), o: &mut [u8], fin: Instant) -> Option<usize> {
    loop {
        let reste = fin.checked_duration_since(Instant::now())?;
        let t = rustix::event::Timespec { tv_sec: reste.as_secs() as i64, tv_nsec: i64::from(reste.subsec_nanos()) };
        match poll(&mut [PollFd::new(s, PollFlags::IN)], Some(&t)) {
            Ok(0) => return None,
            Ok(_) => return s.read(o).ok(),
            Err(rustix::io::Errno::INTR) => {}
            Err(_) => return None,
        }
    }
}

fn lire_exact(s: &mut (impl Read + std::os::fd::AsFd), mut o: &mut [u8], fin: Instant) -> Option<()> {
    while !o.is_empty() {
        let n = lire_un_peu(s, o, fin)?;
        if n == 0 {
            return None;
        }
        o = &mut o[n..];
    }
    Some(())
}

/// « --outil OCTETS PROGRAMME ARGUMENTS… » : se borne, puis devient ce programme.
pub fn outil(args: &[OsString]) -> std::process::ExitCode {
    use std::os::unix::process::CommandExt;
    let [octets, programme, reste @ ..] = args else { return 2.into() };
    atelier::borner(octets.to_str().and_then(|o| o.parse().ok()).unwrap_or(0));
    let e = Command::new(programme).args(reste).exec();
    eprintln!("{} : {e}", programme.display());
    std::process::ExitCode::FAILURE
}
