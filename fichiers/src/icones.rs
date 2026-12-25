//! Icônes du thème (Smoky, puis Breeze sombre) et vignettes, dessinées dans un fil à part, à la taille exacte de l'écran.
//! Nombre borné en mémoire ; une image illisible ou démesurée laisse l'icône de son type.

use image::{DynamicImage, ImageDecoder, ImageReader, Limits};
use resvg::{tiny_skia, usvg};
use slint::{Image, Rgba8Pixel, SharedPixelBuffer};
use std::collections::{HashMap, HashSet};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Condvar, Mutex, OnceLock};

pub type Pixels = SharedPixelBuffer<Rgba8Pixel>;

/// Au-delà, l'icône du type
const IMAGE_MAX: u64 = 25_000_000;
const SVG_MAX: u64 = 4_000_000;
/// Mémoire d'une image décodée, le temps de la réduire
const DECODEE_MAX: u64 = 256 << 20;
/// Images prêtes gardées : 15 Mo au plus en grille
const PRETES_MAX: usize = 400;

#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub enum Quoi {
    /// Noms à essayer, du plus précis au plus général
    Icone(Vec<String>),
    /// Contenu d'une image ; sa date : modifiée, elle est redessinée
    Vignette(PathBuf, (i64, i64)),
}

#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub struct Demande {
    pub quoi: Quoi,
    /// Côté en pixels de l'écran
    pub cote: u32,
}

/// Une image dont on montre le contenu
pub fn a_vignette(nom: &[u8], taille: u64) -> bool {
    let ext = crate::copie::extension(nom).1.to_ascii_lowercase();
    taille < IMAGE_MAX && matches!(&ext[..], b".png" | b".jpg" | b".jpeg" | b".webp" | b".gif" | b".bmp" | b".svg")
}

// -------------------------------------------------------------------- thème

struct Dossier {
    chemin: PathBuf,
    min: u32,
    max: u32,
}

/// Dossiers d'icônes, du thème choisi au plus général
fn themes() -> &'static Vec<Vec<Dossier>> {
    static T: OnceLock<Vec<Vec<Dossier>>> = OnceLock::new();
    T.get_or_init(|| {
        let bases: Vec<PathBuf> = crate::applis::dossiers_donnees().iter().map(|d| d.join("icons")).collect();
        let config = smoky_socle::fichiers::config().with_file_name("kdeglobals");
        let choisi = crate::applis::lire_cle(&config, "Icons", "Theme");
        let mut a_lire = vec![if choisi.is_empty() { "Smoky".to_string() } else { choisi }, "Smoky".into(), "breeze-dark".into(), "hicolor".into()];
        let (mut vus, mut v) = (HashSet::new(), vec![]);
        while !a_lire.is_empty() && vus.len() < 12 {
            let nom = a_lire.remove(0);
            if nom.contains('/') || !vus.insert(nom.clone()) {
                continue;
            }
            let mut theme = vec![];
            for b in &bases {
                let index = b.join(&nom).join("index.theme");
                let cle = |g: &str, c: &str| crate::applis::lire_cle(&index, g, c);
                let herite = cle("Icon Theme", "Inherits");
                a_lire.splice(0..0, herite.split(',').map(str::trim).filter(|h| !h.is_empty()).map(String::from));
                let g = crate::applis::groupes(&index);
                for (dossier, c) in &g {
                    let n = |k: &str| c.iter().find(|(x, _)| x == k).and_then(|(_, v)| v.parse::<u32>().ok());
                    let (Some(t), 1) = (n("Size"), n("Scale").unwrap_or(1)) else { continue };
                    let evolutif = c.iter().any(|(k, v)| k == "Type" && v == "Scalable");
                    let (min, max) = if evolutif { (n("MinSize").unwrap_or(t), n("MaxSize").unwrap_or(t)) } else { (t, t) };
                    theme.push(Dossier { chemin: b.join(&nom).join(dossier), min, max });
                }
            }
            v.push(theme);
        }
        v
    })
}

fn trouver(noms: &[String], cote: u32) -> Option<PathBuf> {
    for nom in noms {
        // une appli peut donner un chemin
        if nom.starts_with('/') {
            if Path::new(nom).is_file() {
                return Some(nom.into());
            }
            continue;
        }
        let nom = nom.strip_suffix(".png").or(nom.strip_suffix(".svg")).unwrap_or(nom);
        if nom.is_empty() || nom.contains('/') {
            continue;
        }
        for theme in themes() {
            let ecart = |d: &Dossier| if cote < d.min { d.min - cote } else { cote.saturating_sub(d.max) };
            let ici = |d: &Dossier| ["svg", "png"].iter().map(|e| d.chemin.join(format!("{nom}.{e}"))).find(|p| p.is_file());
            let mieux = theme.iter().filter_map(|d| ici(d).map(|p| (ecart(d), p))).min_by_key(|x| x.0);
            if let Some((_, p)) = mieux {
                return Some(p);
            }
        }
        for d in crate::applis::dossiers_donnees() {
            if let Some(p) = ["svg", "png"].iter().map(|e| d.join(format!("pixmaps/{nom}.{e}"))).find(|p| p.is_file()) {
                return Some(p);
            }
        }
    }
    None
}

// -------------------------------------------------------------------- dessin

fn lire(p: &Path, max: u64) -> Option<Vec<u8>> {
    let mut v = vec![];
    crate::appels::lire(&p.canonicalize().ok()?).ok()?.take(max + 1).read_to_end(&mut v).ok()?;
    (v.len() as u64 <= max).then_some(v)
}

/// Dessine un SVG dans un carré : entier (`remplir` faux), ou coupé pour le remplir. Rien d'extérieur au fichier n'est lu.
fn svg(o: &[u8], cote: u32, remplir: bool) -> Option<Pixels> {
    let mut opt = usvg::Options::default();
    opt.image_href_resolver.resolve_string = Box::new(|_, _| None);
    let a = usvg::Tree::from_data(o, &opt).ok()?;
    let (l, h) = (a.size().width(), a.size().height());
    let k = if remplir { (cote as f32 / l).max(cote as f32 / h) } else { (cote as f32 / l).min(cote as f32 / h) };
    let mut t = tiny_skia::Pixmap::new(cote, cote)?;
    let place = tiny_skia::Transform::from_scale(k, k).post_translate((cote as f32 - l * k) / 2.0, (cote as f32 - h * k) / 2.0);
    resvg::render(&a, place, &mut t.as_mut());
    let mut p = Pixels::new(cote, cote);
    for (d, s) in p.make_mut_slice().iter_mut().zip(t.pixels()) {
        let c = s.demultiply();
        *d = Rgba8Pixel::new(c.red(), c.green(), c.blue(), c.alpha());
    }
    Some(p)
}

fn image(o: Vec<u8>, cote: u32, remplir: bool) -> Option<Pixels> {
    let mut r = ImageReader::new(std::io::Cursor::new(o)).with_guessed_format().ok()?;
    let mut limites = Limits::default();
    limites.max_alloc = Some(DECODEE_MAX);
    limites.max_image_width = Some(30_000);
    limites.max_image_height = Some(30_000);
    r.limits(limites);
    let mut d = r.into_decoder().ok()?;
    // photo prise de côté
    let sens = d.orientation().ok();
    let mut i = DynamicImage::from_decoder(d).ok()?;
    if let Some(s) = sens {
        i.apply_orientation(s);
    }
    let i = if remplir {
        // rogner d'abord : une bande de 1 × 30 000 pixels, agrandie, en ferait des milliards
        let c = i.width().min(i.height());
        i.crop_imm((i.width() - c) / 2, (i.height() - c) / 2, c, c).thumbnail_exact(cote, cote)
    } else {
        i.thumbnail(cote, cote)
    };
    let i = i.into_rgba8();
    let mut p = Pixels::new(cote, cote);
    let (x0, y0) = ((cote - i.width().min(cote)) / 2, (cote - i.height().min(cote)) / 2);
    let largeur = cote as usize;
    let sortie = p.make_mut_slice();
    for (x, y, c) in i.enumerate_pixels().filter(|(x, y, _)| *x < cote && *y < cote) {
        sortie[(y + y0) as usize * largeur + (x + x0) as usize] = Rgba8Pixel::new(c[0], c[1], c[2], c[3]);
    }
    Some(p)
}

fn arrondir(p: &mut Pixels, rayon: f32) {
    let (l, h) = (p.width() as usize, p.height() as usize);
    for (i, c) in p.make_mut_slice().iter_mut().enumerate() {
        let d = |v: usize, n: usize| (rayon - (v as f32 + 0.5)).max(v as f32 + 0.5 - (n as f32 - rayon)).max(0.0);
        let (dx, dy) = (d(i % l, l), d(i / l, h));
        if dx > 0.0 && dy > 0.0 {
            let part = (rayon + 0.5 - dx.hypot(dy)).clamp(0.0, 1.0);
            c.a = (c.a as f32 * part) as u8;
        }
    }
}

const SECOURS: [(&str, &[u8]); 4] = [
    ("folder", include_bytes!("../ui/icones/secours-dossier.svg")),
    ("user-trash", include_bytes!("../ui/icones/secours-corbeille.svg")),
    ("drive", include_bytes!("../ui/icones/secours-disque.svg")),
    ("", include_bytes!("../ui/icones/secours-fichier.svg")),
];

/// `None` : vignette impossible, l'icône du type reste.
pub fn dessiner(d: &Demande) -> Option<Pixels> {
    #[cfg(test)]
    assert!(d.cote != 13, "décodeur en panne, pour l'essai");
    let est_svg = |o: &[u8], p: &Path| p.extension().is_some_and(|e| e.eq_ignore_ascii_case("svg")) || o.starts_with(b"<");
    match &d.quoi {
        Quoi::Vignette(p, _) => {
            let o = lire(p, IMAGE_MAX)?;
            let mut i = if est_svg(&o, p) { (o.len() as u64 <= SVG_MAX).then(|| svg(&o, d.cote, true))? } else { image(o, d.cote, true) }?;
            arrondir(&mut i, d.cote as f32 / 9.0);
            Some(i)
        }
        Quoi::Icone(noms) => {
            let theme = trouver(noms, d.cote).and_then(|p| {
                let o = lire(&p, SVG_MAX)?;
                if est_svg(&o, &p) { svg(&o, d.cote, false) } else { image(o, d.cote, false) }
            });
            theme.or_else(|| {
                let nom = noms.first().map_or("", |n| n);
                let nom = if nom.starts_with("inode-directory") || nom.starts_with("user-home") || nom.starts_with("user-desktop") { "folder" } else { nom };
                svg(SECOURS.iter().find(|s| nom.starts_with(s.0))?.1, d.cote, false)
            })
        }
    }
}

// -------------------------------------------------------------------- atelier

#[derive(Default)]
struct File {
    demandes: Vec<Demande>,
    fermee: bool,
}

/// Fil de dessin : la dernière demande passe devant, c'est elle qui est à l'écran. Il dort quand il n'y a rien à dessiner.
pub struct Atelier(Arc<(Mutex<File>, Condvar)>);

/// Demandes gardées : en défilant vite dans 10 000 photos, celles qu'on ne voit plus sont oubliées.
const FILE_MAX: usize = 150;

impl Atelier {
    pub fn nouveau(rendre: impl Fn(Demande, Option<Pixels>) + Send + Sync + 'static) -> Atelier {
        let file = Arc::new((Mutex::new(File::default()), Condvar::new()));
        tenir_apres_une_panique();
        travailler(file.clone(), Arc::new(rendre));
        Atelier(file)
    }

    /// Rend les demandes oubliées.
    fn demander(&self, d: Demande) -> Vec<Demande> {
        let mut g = self.0.0.lock().unwrap();
        g.demandes.push(d);
        let trop = g.demandes.len().saturating_sub(FILE_MAX);
        let oubliees = g.demandes.drain(..trop).collect();
        self.0.1.notify_one();
        oubliees
    }
}

type Rendre = Arc<dyn Fn(Demande, Option<Pixels>) + Send + Sync>;
type Releve = Box<dyn FnOnce()>;
thread_local!(static RELEVE: std::cell::RefCell<Option<Releve>> = const { std::cell::RefCell::new(None) });

fn travailler(file: Arc<(Mutex<File>, Condvar)>, rendre: Rendre) {
    std::thread::spawn(move || {
        loop {
            let d = {
                let mut g = file.0.lock().unwrap();
                loop {
                    if g.fermee {
                        return;
                    }
                    match g.demandes.pop() {
                        Some(d) => break d,
                        None => g = file.1.wait(g).unwrap(),
                    }
                }
            };
            let (f, r, d2) = (file.clone(), rendre.clone(), d.clone());
            RELEVE.set(Some(Box::new(move || {
                r(d2, None);
                travailler(f, r);
            })));
            let i = dessiner(&d);
            RELEVE.set(None);
            rendre(d, i);
        }
    });
}

/// Une image qui fait paniquer un décodeur ne coûte qu'elle-même, jamais l'appli ni la copie en cours. L'appli publiée
/// s'arrête à la première panique (`panic = "abort"`) : le fil fautif s'endort donc avant, et un autre prend sa place.
fn tenir_apres_une_panique() {
    static UNE_FOIS: std::sync::Once = std::sync::Once::new();
    UNE_FOIS.call_once(|| {
        let avant = std::panic::take_hook();
        std::panic::set_hook(Box::new(move |i| match RELEVE.take() {
            Some(releve) => {
                releve();
                // l'appli est construite sans déroulement : en sortir l'arrêterait. Le fil dort, son travail est repris.
                // (Les essais, eux, déroulent : le fil finit seul.)
                while cfg!(panic = "abort") {
                    std::thread::park();
                }
            }
            None => avant(i),
        }));
    });
}

impl Drop for Atelier {
    fn drop(&mut self) {
        self.0.0.lock().unwrap().fermee = true;
        self.0.1.notify_one();
    }
}

/// Images prêtes ; les moins vues sont oubliées d'abord.
#[derive(Default)]
pub struct Images {
    /// `None` : pas de vignette possible
    pretes: HashMap<Demande, (Option<Image>, u64)>,
    attendues: HashSet<Demande>,
    atelier: Option<Atelier>,
    horloge: u64,
}

pub enum Vue {
    Prete(Image),
    Impossible,
    EnCours,
}

impl Images {
    /// Sans atelier, dessinées sur place (captures et essais)
    pub fn nouvelles(atelier: Option<Atelier>) -> Images {
        Images { atelier, ..Default::default() }
    }

    pub fn voir(&mut self, d: Demande) -> Vue {
        self.horloge += 1;
        if let Some((i, vue)) = self.pretes.get_mut(&d) {
            *vue = self.horloge;
            return i.clone().map_or(Vue::Impossible, Vue::Prete);
        }
        match &self.atelier {
            None => {
                let i = dessiner(&d);
                self.ranger(d, i.clone());
                i.map_or(Vue::Impossible, |i| Vue::Prete(Image::from_rgba8(i)))
            }
            Some(a) => {
                if self.attendues.insert(d.clone()) {
                    for oubliee in a.demander(d) {
                        self.attendues.remove(&oubliee);
                    }
                }
                Vue::EnCours
            }
        }
    }

    pub fn ranger(&mut self, d: Demande, p: Option<Pixels>) {
        self.attendues.remove(&d);
        if self.pretes.len() >= PRETES_MAX {
            // un quart d'un coup : pas de tri à chaque image
            let mut vues: Vec<u64> = self.pretes.values().map(|v| v.1).collect();
            let limite = *vues.select_nth_unstable(PRETES_MAX / 4).1;
            self.pretes.retain(|_, v| v.1 > limite);
        }
        self.horloge += 1;
        self.pretes.insert(d, (p.map(Image::from_rgba8), self.horloge));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::essais::Bac;

    fn vignette(p: PathBuf) -> Option<Pixels> {
        dessiner(&Demande { quoi: Quoi::Vignette(p, (0, 0)), cote: 40 })
    }

    #[test]
    fn un_decodeur_qui_panique() {
        let (tx, rx) = std::sync::mpsc::channel();
        let a = Atelier::nouveau(move |d, i| tx.send((d.cote, i.is_some())).unwrap());
        for cote in [13, 24, 13, 32] {
            a.demander(Demande { quoi: Quoi::Icone(vec!["folder".into()]), cote });
            assert_eq!(rx.recv_timeout(std::time::Duration::from_secs(10)).unwrap(), (cote, cote != 13));
        }
    }

    #[test]
    fn formats_et_images_hostiles() {
        let b = Bac::nouveau();
        let source = image::RgbImage::from_fn(300, 100, |x, _| image::Rgb(if (100..200).contains(&x) { [250, 0, 0] } else { [0, 0, 250] }));
        for ext in ["png", "jpg", "gif", "bmp", "webp"] {
            let p = b.chemin(&format!("i.{ext}"));
            source.save(&p).unwrap();
            let v = vignette(p).unwrap_or_else(|| panic!("{ext}"));
            let c = v.as_slice()[20 * 40 + 20];
            assert!(c.r > 200 && c.b < 60 && v.width() == 40, "{ext} : rognée au centre {c:?}");
            assert_eq!(v.as_slice()[0].a, 0, "coin arrondi");
        }
        // PNG qui annonce 60 000 × 60 000, texte, vide, SVG qui lit un autre fichier
        let mut geant = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\0\xea\x60\0\0\xea\x60\x08\x02\0\0\0".to_vec();
        geant.extend([0; 40]);
        for (n, o) in [("geant.png", &geant[..]), ("texte.png", b"bonjour"), ("vide.jpg", b""), ("faux.svg", b"<svg")] {
            std::fs::write(b.chemin(n), o).unwrap();
            assert!(vignette(b.chemin(n)).is_none(), "{n}");
        }
        b.ecrire("a.svg", &format!("<svg xmlns='http://www.w3.org/2000/svg' width='9' height='9'><image href='{}' width='9' height='9'/></svg>", b.chemin("i.png").display()));
        assert!(vignette(b.chemin("a.svg")).unwrap().as_slice().iter().all(|p| p.a == 0), "rien d'extérieur");
        rustix::fs::mkfifoat(rustix::fs::CWD, b.chemin("tube.png"), rustix::fs::Mode::RWXU).unwrap();
        assert!(vignette(b.chemin("tube.png")).is_none(), "sans attendre");
        assert!(a_vignette(b"a.JPEG", 9) && !a_vignette(b"a.jpg", IMAGE_MAX) && !a_vignette(b".png", 9));
    }

    #[test]
    fn icones_de_secours_et_memoire_bornee() {
        let icone = |n: &str| Demande { quoi: Quoi::Icone(vec![n.into()]), cote: 24 };
        for n in ["folder-inconnu", "user-trash-x", "drive-x", "x-y", "../../etc/passwd", ""] {
            assert!(dessiner(&icone(n)).unwrap().as_slice().iter().any(|p| p.a > 0), "{n}");
        }
        let mut i = Images::nouvelles(None);
        for n in 0..PRETES_MAX + 50 {
            i.ranger(icone(&n.to_string()), None);
            assert!(i.pretes.len() <= PRETES_MAX);
        }
        assert!(matches!(i.voir(icone(&(PRETES_MAX + 49).to_string())), Vue::Impossible));
    }

    #[test]
    fn atelier() {
        let (tx, rx) = std::sync::mpsc::channel();
        let a = Atelier::nouveau(move |d, p| drop(tx.send((d, p.is_some()))));
        let mut i = Images::nouvelles(Some(a));
        let d = Demande { quoi: Quoi::Icone(vec!["folder".into()]), cote: 16 };
        assert!(matches!(i.voir(d.clone()), Vue::EnCours));
        assert!(matches!(i.voir(d.clone()), Vue::EnCours));
        assert_eq!(rx.recv_timeout(std::time::Duration::from_secs(20)).unwrap(), (d, true));
        assert!(rx.try_recv().is_err(), "demandée une seule fois");
    }
}
